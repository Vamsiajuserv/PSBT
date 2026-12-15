"""In-app staff alerts (the header bell), delivered live over Server-Sent Events.

`push_alert()` saves one StaffAlert for the given roles; every open screen of those roles gets it
within about a second through `GET /api/alerts/stream` (routers/alerts.py). Saved alerts stay, so
someone who was logged out sees them in the bell when they come back.

Which donations alert whom (client decision 2026-11-13):

* Medical donation (80G)          → Administrator + Accountant
* Gold / Silver (material)        → Store Manager + Administrator
* Other material (oil, rice …)    → Store Manager
* Sponsorship                     → Administrator
* Annadanam sponsorship           → Administrator
* Cash of `alert_big_donation_amount` or more (Settings, default ₹10,000; 0 = off) → Administrator
* Normal cash donations and new devotees → no alert (routine; dashboard / daily closing instead)

Hundi counts (client decision 2026-11-13), all in the "hundi" category (`params.stage`):

* Count saved / corrected & resubmitted → the 2+ assigned committee members' own logins
  ("waiting for your approval") + Administrator (FYI)
* Rejected by a member                  → Administrator + the login that counted it (to correct)
* Fully approved (Verified)             → Counter Staff + Administrator (deposit the cash / store the
  valuables); Accountant: information only, stage "verified_info" (2026-12-08)

Auctions (client decision 2026-12-10), category "auction" (`params.stage`):

* Created / re-auction → no alert (no approval before the auction any more)
* Result recorded / corrected (Sold or Unsold) → the login(s) of the committee member chosen as
  present ("waiting for your approval") + Administrator; no login → Administrator only
* Result approved / rejected (the member, or the Administrator on their behalf) → Counter Staff +
  Administrator; the "waiting" alert is marked read for the member and the Administrators
* Older alerts may still carry the 2026-11-13 stages approve / approved / rejected (the screen keeps their text).

Other Sales (waste / scrap material, money already collected), category "other_sale":

* Sale recorded              → the ONE committee member chosen on the form (their login) + Administrator
  (client rule 2026-12-10, app/committee.py); a sale saved before that with no member → the whole Committee
* Verified (or voided)       → no alert; the "waiting" alert is marked read for the member and the Administrators
* Rejected                   → Counter Staff + Administrator (with the reason)

Stores approvals (write-off, gold / silver change, count shortage, manual entry with no bill, fewer
arrived) follow the same rule: the "waiting" alert goes to the chosen member's login + Administrator
(`_approvers()`); only that member, or the Administrator on their behalf, decides it. Rows with no member
(saved before 2026-12-10) still go to / may be decided by any Committee member or the Administrator.

Every alert opens the record it is about (2026-12-10): `record_link()` builds the link from the alert's
entity / params — a detail page, or the list filtered to that record with `focus=` (the screen scrolls
to the row and highlights it). `as_dict()` applies it to older saved alerts too.

Several app instances: each stream re-reads the table every few seconds, so an alert saved by
another instance still arrives in seconds; on the same instance `bump()` wakes it at once.
Best effort: an alert never fails the donation that triggered it.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from .helpers import ist_now

log = logging.getLogger(__name__)

ADMIN = "Administrator"
ACCOUNTANT = "Accountant"
STORES = "Store Manager"
BIG_KEY = "alert_big_donation_amount"
BIG_DEFAULT = Decimal(10000)
KEEP_DAYS = 90            # alerts older than this are hidden and then deleted (client 2026-11-13)

# Alert pages group alerts by category (= the event), in this order.
CATEGORIES = ["hundi", "auction", "other_sale", "stores_approval", "open_sale", "valuable", "material", "medical", "sponsorship",
              "annadanam", "donation_big", "inquiry"]
COMMITTEE = "Committee"
COUNTER = "Counter Staff"

# ── Same-instance wake-up: a counter the streams watch (cheap, thread safe) ──
_lock = threading.Lock()
_version = 0


def bump() -> None:
    global _version
    with _lock:
        _version += 1


def version() -> int:
    return _version


# ── Who sees what ──
def role_of(user) -> str:
    """The role an alert is addressed to ("Admin" is the legacy name of Administrator)."""
    return ADMIN if user.role in ("Admin", ADMIN) else (user.role or "")


def cutoff() -> datetime:
    return ist_now() - timedelta(days=KEEP_DAYS)


def visible(query, user):
    """Filter a StaffAlert query to the alerts this user receives — by role, or addressed to this
    login by id (`users`) — from the last KEEP_DAYS days."""
    from sqlalchemy import or_
    from .models import StaffAlert
    mine = StaffAlert.roles.like(f"%,{role_of(user)},%")
    if getattr(user, "id", None) is not None:
        mine = or_(mine, StaffAlert.users.like(f"%,{user.id},%"))
    return query.filter(mine, StaffAlert.created_at >= cutoff())


def purge(db: Session) -> int:
    """Delete alerts (and their read marks) older than KEEP_DAYS."""
    from .models import StaffAlert, StaffAlertRead
    old = [i for (i,) in db.query(StaffAlert.id).filter(StaffAlert.created_at < cutoff()).limit(1000).all()]
    if old:
        db.query(StaffAlertRead).filter(StaffAlertRead.alert_id.in_(old)).delete(synchronize_session=False)
        db.query(StaffAlert).filter(StaffAlert.id.in_(old)).delete(synchronize_session=False)
        db.commit()
    return len(old)


def push_alert(db: Session, event: str, title: str, roles: list[str], *, body: str | None = None,
               params: dict | None = None, link: str | None = None, entity: str | None = None,
               entity_id: int | None = None, created_by: str | None = None, users: list[int] | None = None):
    """Save one alert for these roles (and / or these user ids) and wake the open streams.
    Never raises."""
    from .models import StaffAlert
    users = [int(u) for u in dict.fromkeys(users or []) if u is not None]
    if not roles and not users:
        return None
    try:
        link = record_link(event, entity, entity_id, params, link)     # the record itself (2026-12-10)
        a = StaffAlert(created_at=ist_now(), event=event, title=title, body=body,
                       roles="," + ",".join(dict.fromkeys(roles)) + ",",
                       users=("," + ",".join(map(str, users)) + ",") if users else None,
                       params=json.dumps(params or {}, ensure_ascii=False, default=str), link=link,
                       entity=entity, entity_id=entity_id, created_by=created_by)
        db.add(a)
        db.commit()
        bump()
    except Exception:                      # never break the caller
        log.exception("staff alert %s failed", event)
        db.rollback()
        return None
    try:
        purge(db)
    except Exception:
        log.exception("staff alert purge failed")
        db.rollback()
    return a


def staff_names(db: Session, rows) -> dict:
    """login → the person's name for the alerts' "Recorded by" (QA 2026-12-13, 5-16 / 6-14: it showed "qa_stores")."""
    from .models import User
    logins = {a.created_by for a in rows if getattr(a, "created_by", None)}
    return {u: n for u, n in db.query(User.username, User.name).filter(User.username.in_(logins)).all() if n} if logins else {}


def as_dict(a, read: bool, names: dict | None = None) -> dict:
    try:
        params = json.loads(a.params or "{}")
    except ValueError:
        params = {}
    try:                                   # alerts saved before 2026-12-10 open their record too
        link = record_link(a.event, a.entity, a.entity_id, params, a.link)
    except Exception:
        link = a.link
    return {"id": a.id, "event": a.event, "title": a.title, "body": a.body, "params": params,
            "link": link, "entity": a.entity, "entity_id": a.entity_id, "created_by": a.created_by,
            "created_by_name": (names or {}).get(a.created_by, a.created_by),
            "created_at": a.created_at.isoformat(timespec="seconds") if a.created_at else None, "read": read}


def unread_count(db: Session, user) -> int:
    from .models import StaffAlert, StaffAlertRead
    q = visible(db.query(StaffAlert.id), user).outerjoin(
        StaffAlertRead, (StaffAlertRead.alert_id == StaffAlert.id) & (StaffAlertRead.user_id == user.id))
    return q.filter(StaffAlertRead.id.is_(None)).count()


def fetch(db: Session, user, *, after: int | None = None, limit: int = 30) -> list[dict]:
    """This user's alerts, newest first (only those with id > `after` when given)."""
    from .models import StaffAlert, StaffAlertRead
    q = visible(db.query(StaffAlert), user)
    if after is not None:
        q = q.filter(StaffAlert.id > after)
    rows = q.order_by(StaffAlert.id.desc()).limit(limit).all()
    read = {r for (r,) in db.query(StaffAlertRead.alert_id).filter(
        StaffAlertRead.user_id == user.id, StaffAlertRead.alert_id.in_([a.id for a in rows]))} if rows else set()
    names = staff_names(db, rows)
    return [as_dict(a, a.id in read, names) for a in rows]


def _unread_join(q, user):
    from .models import StaffAlert, StaffAlertRead
    return q.outerjoin(StaffAlertRead, (StaffAlertRead.alert_id == StaffAlert.id) & (StaffAlertRead.user_id == user.id))


def page(db: Session, user, *, category: str | None = None, unread_only: bool = False,
         start: date | None = None, end: date | None = None, q: str | None = None,
         offset: int = 0, limit: int = 50) -> dict:
    """The Alerts page: this user's alerts filtered by date / search (and category / unread),
    newest first, with per-category counts (all and unread) for the side list."""
    from sqlalchemy import func, or_
    from .models import StaffAlert, StaffAlertRead

    def base(query):
        query = visible(query, user)
        if start:
            query = query.filter(StaffAlert.created_at >= datetime.combine(start, time.min))
        if end:
            query = query.filter(StaffAlert.created_at < datetime.combine(end + timedelta(days=1), time.min))
        if q and q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(or_(StaffAlert.title.ilike(like), StaffAlert.body.ilike(like), StaffAlert.params.ilike(like)))
        return query

    counts, unread = {}, {}
    for ev, n, u in _unread_join(base(db.query(StaffAlert.event, func.count(StaffAlert.id),
                                              func.count(StaffAlert.id) - func.count(StaffAlertRead.id))), user
                                 ).group_by(StaffAlert.event).all():
        counts[ev], unread[ev] = n, u
    rows_q = base(db.query(StaffAlert))
    if category:
        rows_q = rows_q.filter(StaffAlert.event == category)
    if unread_only:
        rows_q = _unread_join(rows_q, user).filter(StaffAlertRead.id.is_(None))
    total = rows_q.count()
    rows = rows_q.order_by(StaffAlert.id.desc()).offset(offset).limit(limit).all()
    read = {r for (r,) in db.query(StaffAlertRead.alert_id).filter(
        StaffAlertRead.user_id == user.id, StaffAlertRead.alert_id.in_([a.id for a in rows]))} if rows else set()
    order = [c for c in CATEGORIES if c in counts] + sorted(c for c in counts if c not in CATEGORIES)
    names = staff_names(db, rows)
    return {"items": [as_dict(a, a.id in read, names) for a in rows], "total": total,
            "categories": [{"key": c, "count": counts[c], "unread": unread[c]} for c in order],
            "all": sum(counts.values()), "all_unread": sum(unread.values()), "keep_days": KEEP_DAYS}


def mark_read(db: Session, user, ids: list[int] | None = None, category: str | None = None) -> int:
    """Mark these alerts (or, with no ids, all of this user's alerts) read. Returns how many."""
    from .models import StaffAlert, StaffAlertRead
    q = visible(db.query(StaffAlert.id), user).outerjoin(
        StaffAlertRead, (StaffAlertRead.alert_id == StaffAlert.id) & (StaffAlertRead.user_id == user.id)
    ).filter(StaffAlertRead.id.is_(None))
    if ids is not None:
        q = q.filter(StaffAlert.id.in_(ids))
    if category:
        q = q.filter(StaffAlert.event == category)
    now = ist_now()
    todo = [i for (i,) in q.all()]
    for i in todo:
        db.add(StaffAlertRead(alert_id=i, user_id=user.id, read_at=now))
    db.commit()
    return len(todo)


def mark_entity_read(db: Session, user, entity: str, entity_id: int) -> int:
    """This user has dealt with that record (e.g. approved the hundi count): mark its alerts read."""
    from .models import StaffAlert
    if getattr(user, "id", None) is None:
        return 0
    try:
        ids = [i for (i,) in visible(db.query(StaffAlert.id), user).filter(
            StaffAlert.entity == entity, StaffAlert.entity_id == entity_id).all()]
        return mark_read(db, user, ids) if ids else 0
    except Exception:                      # the action itself is already saved
        log.exception("marking %s %s alerts read failed", entity, entity_id)
        db.rollback()
        return 0


def mark_entity_read_for_role(db: Session, role: str, entity: str, entity_id: int) -> None:
    """Someone of this role dealt with the record (e.g. one Committee member approved the auction):
    its alerts to that role are marked read for every active user of the role."""
    from .models import StaffAlert, StaffAlertRead, User
    try:
        ids = [i for (i,) in db.query(StaffAlert.id).filter(
            StaffAlert.roles.like(f"%,{role},%"), StaffAlert.entity == entity, StaffAlert.entity_id == entity_id)]
        if not ids:
            return
        users = [u for (u,) in db.query(User.id).filter(User.role == role, User.is_active.is_(True))]
        done = set(db.query(StaffAlertRead.alert_id, StaffAlertRead.user_id).filter(
            StaffAlertRead.alert_id.in_(ids), StaffAlertRead.user_id.in_(users or [0])).all())
        now = ist_now()
        for a in ids:
            for u in users:
                if (a, u) not in done:
                    db.add(StaffAlertRead(alert_id=a, user_id=u, read_at=now))
        db.commit()
        bump()
    except Exception:
        log.exception("marking %s %s alerts read for %s failed", entity, entity_id, role)
        db.rollback()


def settle_entity(db: Session, entity: str, entity_id: int, *, stages: tuple[str, ...] | None = None) -> int:
    """The record was decided / voided (QA 2026-12-13, 7-10 / 3-20): its alerts (only those whose
    params.stage is in `stages`, when given) are marked read for EVERY recipient — each active login of the
    roles it was addressed to and each login it named — not only for the person who acted. So nobody keeps a
    "waiting for your approval" for a count another member, or the Administrator, already decided.
    Best effort; returns how many read marks were added."""
    from .models import StaffAlert, StaffAlertRead, User
    try:
        rows = db.query(StaffAlert).filter(StaffAlert.entity == entity, StaffAlert.entity_id == entity_id).all()
        if stages is not None:
            def stage_of(a):
                try:
                    return (json.loads(a.params or "{}") or {}).get("stage")
                except ValueError:
                    return None
            rows = [a for a in rows if stage_of(a) in stages]
        if not rows:
            return 0
        split = lambda csv: [x for x in (csv or "").split(",") if x]     # noqa: E731
        roles = {r for a in rows for r in split(a.roles)}
        if ADMIN in roles:
            roles.add("Admin")                     # the legacy name of the Administrator role
        by_role: dict[str, list[int]] = {}
        for uid, role in db.query(User.id, User.role).filter(User.role.in_(roles or [""]), User.is_active.is_(True)).all():
            by_role.setdefault(ADMIN if role == "Admin" else role, []).append(uid)
        ids = [a.id for a in rows]
        done = set(db.query(StaffAlertRead.alert_id, StaffAlertRead.user_id).filter(StaffAlertRead.alert_id.in_(ids)).all())
        now, added = ist_now(), 0
        for a in rows:
            who = {u for r in split(a.roles) for u in by_role.get(r, [])}
            who |= {int(x) for x in split(a.users) if x.isdigit()}
            for u in who:
                if (a.id, u) not in done:
                    db.add(StaffAlertRead(alert_id=a.id, user_id=u, read_at=now)); added += 1
        db.commit()
        if added:
            bump()
        return added
    except Exception:
        log.exception("settling %s %s alerts failed", entity, entity_id)
        db.rollback()
        return 0


# ── Donation rules ──
def big_amount(db: Session) -> Decimal | None:
    """The cash amount from which the Administrator is alerted (None = switched off)."""
    from .models import Setting
    row = db.query(Setting).filter(Setting.skey == BIG_KEY).first()
    raw = (row.svalue if row else None)
    if raw is None or str(raw).strip() == "":
        return BIG_DEFAULT
    try:
        v = Decimal(str(raw).replace(",", "").strip())
    except Exception:
        return BIG_DEFAULT
    return v if v > 0 else None


def _num(v) -> str:
    v = Decimal(str(v or 0))
    return f"{v:,.0f}" if v == v.to_integral_value() else f"{v:,.2f}"


def _safe(fn):
    """The donation is already saved: an alert problem is logged, never raised."""
    def run(db, row):
        try:
            fn(db, row)
        except Exception:
            log.exception("staff alert for %s failed", getattr(row, "id", None))
            db.rollback()
    run.__doc__ = fn.__doc__
    return run


@_safe
def donation_alert(db: Session, d) -> None:
    """Alert the right roles about a donation just recorded (see the module doc)."""
    from .models import DonationCategory
    from .routers.donations import is_80g
    from .routers.metal_rates import metal_of
    common = dict(entity="Donation", entity_id=d.id, created_by=d.created_by)
    p = {"donor": d.donor_name, "fund": d.fund, "amount": _num(d.amount), "receipt": d.receipt_no,
         "code": d.donation_code}
    if is_80g(d.fund, d.donation_type):        # Medical goods go to the Stores like other goods (3-9)
        push_alert(db, "medical", "Medical donation (80G)", [ADMIN, ACCOUNTANT], params=p,
                   body=f"{d.donor_name} · ₹{p['amount']} · {d.receipt_no}", link="/admin/donations", **common)
        return
    if d.donation_type == "Material":
        qty = f"{_num(d.quantity)} {d.unit or ''}".strip()
        p.update(qty=qty, quantity=_num(d.quantity), unit=d.unit, item=d.item_desc or d.fund)
        metal = metal_of(d.fund)
        cat = db.query(DonationCategory).filter(DonationCategory.type == "Material",
                                                DonationCategory.name == d.fund).first()
        tagged = bool(cat and cat.tracking == "Tagged") or bool(metal)
        link = "/admin/stores/pending"   # consumables too: received in Receive & Tag since 2026-11-27 (2026-12-08)
        if metal:
            p.update(metal=metal, value=_num(d.est_value) if d.est_value else None)
            push_alert(db, "valuable", f"{metal} donation", [STORES, ADMIN], params=p, link=link,
                       body=f"{d.donor_name} · {p['item']} · {qty}", **common)
        else:
            push_alert(db, "material", "Material donation", [STORES], params={**p, "tagged": tagged},
                       body=f"{d.donor_name} · {p['item']} · {qty}", link=link, **common)
        return
    if d.donation_type == "Sponsorship":
        push_alert(db, "sponsorship", "Sponsorship donation", [ADMIN], params=p,
                   body=f"{d.donor_name} · {d.fund} · ₹{p['amount']}", link="/admin/donations", **common)
        return
    limit = big_amount(db)
    if limit is not None and Decimal(str(d.amount or 0)) >= limit:
        push_alert(db, "donation_big", "Big donation", [ADMIN], params={**p, "limit": _num(limit)},
                   body=f"{d.donor_name} · {d.fund} · ₹{p['amount']}", link="/admin/donations", **common)


@_safe
def annadanam_alert(db: Session, a) -> None:
    """An Annadanam sponsorship (Annadanam screen) → Administrator, so the food can be planned."""
    p = {"donor": a.donor, "persons": a.plates, "amount": _num(a.amount), "receipt": a.code,
         "date": a.scheduled_on.isoformat() if a.scheduled_on else None, "occasion": a.occasion}
    push_alert(db, "annadanam", "Annadanam sponsorship", [ADMIN], params=p, link="/admin/annadanam",
               body=f"{a.donor} · {a.plates} persons · ₹{p['amount']}", entity="Annadanam",
               entity_id=a.id, created_by=a.created_by)


def inquiry_alert(db: Session, msg) -> None:
    """A website Contact-page inquiry → Administrator (audit AUD-1.12, 2026-12-15). E-mail to the office is
    only sent when SMTP is configured, and live had none, so inquiries reached no one; the bell always works."""
    text = (msg.message or "").strip()
    p = {"name": msg.name, "mobile": msg.mobile, "email": msg.email, "subject": msg.subject,
         "message": text[:500] + ("…" if len(text) > 500 else "")}
    # the whole inquiry is in the alert itself: no "View" link, and no staff login recorded it
    push_alert(db, "inquiry", "Website inquiry", [ADMIN], params=p,
               body=f"{msg.name} · {msg.subject or 'General'}", entity="ContactMessage", entity_id=msg.id)


# ── Hundi ──
def _hundi_params(db: Session, h) -> dict:
    from .routers.misc import _calc_cash_valuables
    cash, valuables = _calc_cash_valuables(h.items)
    return {"code": h.code, "amount": _num(h.counted_amount), "cash": _num(cash), "valuables": _num(valuables),
            "date": h.collected_on.isoformat() if h.collected_on else None,
            "members": h.committee_members, "counted_by": h.created_by}


def list_link(path: str, **params) -> str:
    """A list screen's link that shows every date (blank start / end — the lists open on this
    month) with the given filters, e.g. /admin/auction?approval=Pending&start=&end= (2026-12-08)."""
    from urllib.parse import urlencode, quote
    return f"{path}?{urlencode({**params, 'start': '', 'end': ''}, quote_via=quote)}"


def _url(path: str, **params) -> str:
    from urllib.parse import urlencode, quote
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return f"{path}?{urlencode(params, quote_via=quote)}" if params else path


def record_link(event: str | None, entity: str | None, entity_id, params: dict | None,
                link: str | None = None) -> str | None:
    """Where an alert opens (2026-12-10): the exact record it is about, not just the module. A list screen
    gets a filter that surely shows the record (its code, every date — the lists open on this month) and
    `focus=<the row's data-focus-id>`, which the screen scrolls to and highlights (hooks/useFocusRow.js).
    Worked out from the alert's entity / params, so alerts saved before this keep working too;
    `link` (the saved one) is the fallback."""
    p = params or {}
    code, stage = p.get("code"), p.get("stage")
    if entity == "Donation":
        if event in ("valuable", "material"):              # received and tagged in Receive & Tag
            return _url("/admin/stores/pending", tab="tag", focus=f"Donation-{entity_id}") if entity_id else link
        ref = code or p.get("receipt")
        return list_link("/admin/donations", q=ref, focus=ref) if ref else link
    if entity == "Annadanam" and p.get("receipt"):
        return list_link("/admin/annadanam", q=p["receipt"], focus=p["receipt"])
    screens = {"Hundi": "/admin/hundi", "Auction": "/admin/auction", "WasteSale": "/admin/waste-sales"}
    if entity in screens and code:
        return list_link(screens[entity], q=code, focus=code)
    if entity == "ManualStockEntry" and code:
        return _url("/admin/stores/manual", q=code, focus=code)
    if entity == "StoreReceipt" and code:
        return _url("/admin/stores/pending", tab="short", focus=code)
    if entity == "MissingCase" and p.get("tag"):
        if stage == "rejected":                            # the piece's own history shows the decision
            from urllib.parse import quote
            return f"/admin/stores/item/{quote(p['tag'], safe='')}"
        return _url("/admin/stores/missing", q=p["tag"], focus=p["tag"])
    if entity == "ConsumableUse" and code:
        if stage == "rejected":                            # recounted in Consumables: the item's ledger on it
            return _url("/admin/stores/consumables", item=p.get("category_id"), q=code, focus=code)
        # decided in Write-offs & Approvals; `item` lets that screen open the item's history instead when the
        # shortage is no longer waiting (QA 2026-12-13, 7-24: an already-decided one opened an empty list)
        return _url("/admin/stores/missing", focus=code, item=p.get("category_id"))
    if entity == "StockItem" and event == "open_sale" and p.get("tags"):
        return _url("/admin/stores/open-sale", focus=p["tags"].split(",")[0].strip())
    return link


def hundi_alert(db: Session, h, stage: str, *, actor=None, reason: str | None = None) -> None:
    """Hundi count alerts (see the module doc). stage: submitted | resubmitted | rejected | verified.
    Best effort — the count is already saved."""
    try:
        _hundi_alert(db, h, stage, actor, reason)
    except Exception:
        log.exception("hundi alert %s for %s failed", stage, getattr(h, "id", None))
        db.rollback()


def _hundi_alert(db: Session, h, stage: str, actor, reason) -> None:
    from .models import User
    from .routers.misc import _assigned_ids
    p = {**_hundi_params(db, h), "stage": stage}
    who = (getattr(actor, "name", None) or getattr(actor, "username", None)) if actor else None
    # Every stage opens this count itself, whatever its date (record_link — 2026-12-10)
    common = dict(params=p, link=list_link("/admin/hundi", q=h.code), entity="Hundi", entity_id=h.id,
                  created_by=getattr(actor, "username", None) or h.created_by)
    line = f"{h.code} · ₹{p['amount']}"
    if stage in ("submitted", "resubmitted"):
        ids = _assigned_ids(db, h)
        approvers = [u for (u,) in db.query(User.id).filter(User.committee_member_id.in_(ids or [0]),
                                                           User.is_active.is_(True)).all()]
        push_alert(db, "hundi", "Hundi count waiting for your approval", [], users=approvers,
                   body=f"{line} · counted by {h.created_by}", **{**common, "params": {**p, "stage": "approve",
                                                                                    "resubmitted": stage == "resubmitted"}})
        push_alert(db, "hundi", "Hundi count corrected and resubmitted" if stage == "resubmitted" else "Hundi counted",
                   [ADMIN], body=f"{line} · approvers: {h.committee_members}", **common)
    elif stage == "rejected":
        p.update(by=who, reason=reason)
        counter = db.query(User.id).filter(User.username == h.created_by, User.is_active.is_(True)).first() \
            if h.created_by else None
        push_alert(db, "hundi", "Hundi count rejected", [ADMIN], users=[counter[0]] if counter else [],
                   body=f"{line} · by {who}: {reason}", **common)
    elif stage == "verified":
        p.update(by=h.verified_by)
        # Counter Staff + Administrator deposit the cash / store the valuables (h_write); the
        # Accountant is only told — an information-only stage, no deposit instruction (2026-12-08)
        push_alert(db, "hundi", "Hundi count approved", [COUNTER, ADMIN],
                   body=f"{line} · approved by {h.verified_by}", **common)
        push_alert(db, "hundi", "Hundi count approved", [ACCOUNTANT],
                   body=f"{line} · approved by {h.verified_by}", **{**common, "params": {**p, "stage": "verified_info"}})


# ── Auctions ──
def auction_alert(db: Session, au, stage: str, *, actor=None, reason: str | None = None,
                  changed: bool = False) -> None:
    """Auction result alerts (see the module doc). stage: result | result_approved | result_rejected.
    Best effort — the auction is already saved."""
    try:
        _auction_alert(db, au, stage, actor, reason, changed)
    except Exception:
        log.exception("auction alert %s for %s failed", stage, getattr(au, "id", None))
        db.rollback()


def _member_logins(db: Session, au, but: str | None = None) -> list[int]:
    """The chosen member's active login(s); `but`: leave out this username (the recorder, AUD-4.03)."""
    from .models import User
    if not au.committee_member_id:
        return []
    q = db.query(User.id).filter(User.committee_member_id == au.committee_member_id, User.is_active.is_(True))
    if but:
        q = q.filter(User.username != but)
    return [u for (u,) in q.all()]


def _member_usernames(db: Session, au) -> set[str]:
    from .models import User
    if not au.committee_member_id:
        return set()
    return {u for (u,) in db.query(User.username).filter(User.committee_member_id == au.committee_member_id).all()}


def settle_auction_result(db: Session, au) -> None:
    """The result was approved / rejected (or the auction voided): the "waiting for your approval"
    alerts of this auction are marked read for the member's login(s) and every Administrator."""
    from .models import StaffAlert, StaffAlertRead, User
    try:
        ids = [i for (i,) in db.query(StaffAlert.id).filter(
            StaffAlert.entity == "Auction", StaffAlert.entity_id == au.id,
            StaffAlert.params.like('%"stage": "result"%'))]
        if not ids:
            return
        users = set(_member_logins(db, au)) | {u for (u,) in db.query(User.id).filter(
            User.role.in_((ADMIN, "Admin")), User.is_active.is_(True))}
        done = set(db.query(StaffAlertRead.alert_id, StaffAlertRead.user_id).filter(
            StaffAlertRead.alert_id.in_(ids)).all())
        now = ist_now()
        for a in ids:
            for u in users:
                if (a, u) not in done:
                    db.add(StaffAlertRead(alert_id=a, user_id=u, read_at=now))
        db.commit()
        bump()
    except Exception:
        log.exception("settling auction %s result alerts failed", getattr(au, "id", None))
        db.rollback()


def _auction_alert(db: Session, au, stage, actor, reason, changed) -> None:
    lot = bool(au.from_stock)
    member = au.committee_member.name if au.committee_member else None
    p = {"stage": stage, "code": au.code, "item": au.item, "base": _num(au.base_amount),
         "pieces": len(au.pieces) if lot else None, "status": au.status,
         "amount": _num(au.current_amount) if au.status == "Completed" else None, "winner": au.winner,
         "date": au.auction_date.isoformat() if au.auction_date else None,
         "by": (getattr(actor, "name", None) or getattr(actor, "username", None)) if actor else None,
         "member": member, "member_te": au.committee_member.name_te if au.committee_member else None,
         "changed": changed}
    # Links show this auction whatever its date — the screen opens on this month (2026-12-08)
    common = dict(link=list_link("/admin/auction", q=au.code), entity="Auction", entity_id=au.id,
                  created_by=getattr(actor, "username", None) or au.created_by)
    outcome = f"Sold to {au.winner} for ₹{p['amount']}" if au.status == "Completed" else "Unsold"
    line = f"{au.code} · {au.item} · {outcome}"
    if stage == "result":
        settle_auction_result(db, au)                    # an earlier "waiting" alert of this result is replaced
        # The member present recorded it themselves: they may not approve it (maker-checker), so the alert
        # goes to the Administrator only, and says so (AUD-4.03, 2026-12-15 — user decision).
        by_member = bool(au.result_by and au.result_by in _member_usernames(db, au))
        if by_member:
            p["admin_approves"] = True
        push_alert(db, "auction", "Auction result waiting for your approval", [ADMIN],
                   users=_member_logins(db, au, but=au.result_by),
                   params=p, body=f"{line} · member present: {member or '—'} · recorded by {p['by'] or '—'}"
                               + (" · the member present recorded it — the Administrator approves" if by_member else ""),
                   **common)
        return
    settle_auction_result(db, au)
    if stage == "result_approved":
        push_alert(db, "auction", "Auction result approved", [COUNTER, ADMIN], params=p,
                   body=f"{line} · approved by {au.verified_by}", **common)
    elif stage == "result_rejected":
        p["reason"] = reason
        push_alert(db, "auction", "Auction result rejected", [COUNTER, ADMIN], params=p,
                   body=f"{line} · rejected by {au.verified_by}: {reason}", **common)


# ── Approvals addressed to ONE committee member (client rule 2026-12-10, app/committee.py) ──
def _approvers(db: Session, member_id: int | None) -> tuple[list[str], list[int]]:
    """(roles, user ids) for a "waiting for approval" alert: the chosen member's login(s) + the
    Administrator (who may approve on the member's behalf). A request with no member (saved before
    2026-12-10) still goes to the whole Committee."""
    from .committee import member_logins
    if not member_id:
        return [COMMITTEE], []
    return [ADMIN], member_logins(db, member_id)


def _member_params(db: Session, member_id: int | None) -> dict:
    from .models import CommitteeMember
    m = db.get(CommitteeMember, member_id) if member_id else None
    return {"member": m.name, "member_te": m.name_te} if m else {}


def settle_approval(db: Session, entity: str, entity_id: int, member_id: int | None = None) -> None:
    """The request was decided (or voided): its "waiting" alerts are marked read for the chosen member's
    login(s), every Administrator and (older alerts addressed to the whole role) every Committee member."""
    from .committee import member_logins
    from .models import StaffAlert, StaffAlertRead
    mark_entity_read_for_role(db, COMMITTEE, entity, entity_id)
    mark_entity_read_for_role(db, ADMIN, entity, entity_id)
    users = member_logins(db, member_id)
    if not users:
        return
    try:
        ids = [i for (i,) in db.query(StaffAlert.id).filter(StaffAlert.entity == entity, StaffAlert.entity_id == entity_id)]
        done = set(db.query(StaffAlertRead.alert_id, StaffAlertRead.user_id).filter(
            StaffAlertRead.alert_id.in_(ids or [0]), StaffAlertRead.user_id.in_(users)).all())
        now = ist_now()
        for a in ids:
            for u in users:
                if (a, u) not in done:
                    db.add(StaffAlertRead(alert_id=a, user_id=u, read_at=now))
        db.commit()
        bump()
    except Exception:
        log.exception("settling %s %s approval alerts failed", entity, entity_id)
        db.rollback()


# ── Other Sales (waste / scrap material) ──
def other_sale_alert(db: Session, s, stage: str, *, actor=None, reason: str | None = None) -> None:
    """stage: verify (sale recorded) | rejected. Best effort — the sale is already saved."""
    try:
        p = {"stage": stage, "code": s.code, "material": s.material, "qty": _num(s.weight_kg),
             "unit": s.unit, "amount": _num(s.amount), "buyer": s.vendor_name,
             "mode": s.mode, "by": (getattr(actor, "name", None) or getattr(actor, "username", None)) if actor else None,
             "recorded_by": s.created_by}
        # Links open the list with no date limit — the screen opens on this month (2026-12-08)
        common = dict(params=p, link=list_link("/admin/waste-sales", q=s.code), entity="WasteSale", entity_id=s.id,
                      created_by=getattr(actor, "username", None) or s.created_by)
        line = f"{s.code} · {s.material} · ₹{p['amount']} · {s.vendor_name}"
        mid = getattr(s, "committee_member_id", None)
        if stage == "verify":
            p.update(_member_params(db, mid))
            roles, users = _approvers(db, mid)
            push_alert(db, "other_sale", "Other sale waiting for verification", roles, users=users, body=line,
                       **common)
        elif stage == "rejected":
            settle_approval(db, "WasteSale", s.id, mid)
            p["reason"] = reason
            push_alert(db, "other_sale", "Other sale rejected by the committee", [COUNTER, ADMIN],
                       body=f"{line} · {reason}", **common)
    except Exception:
        log.exception("other sale alert %s for %s failed", stage, getattr(s, "id", None))
        db.rollback()


# ── Stores approvals (client decision 2026-11-15, category "stores_approval") ──────────────────
# A Committee member approves what the store asks for: a write-off (damaged, or missing reported
# lost), a change to a gold / silver piece (a lower weight, the weight found on return — no
# purity since 2026-11-20, client) and a stock-count shortage. One member deciding clears it for every member; a rejection
# tells the Store Manager + Administrator with the reason. Called after the caller's own commit.
STORES_TITLES = {
    "write_off": "Write-off waiting for approval",
    "change": "Gold / silver change waiting for approval",
    "count": "Stock count shortage waiting for approval",
    "rejected": "Stores request rejected by the committee",
    "manual": "Stock entry waiting for verification",          # 2026-12-08
    "shortage": "Fewer items arrived at the store",            # 2026-12-08
}
# Where each alert opens (2026-12-08): the screen the request is decided on
STORES_LINKS = {"ManualStockEntry": "/admin/stores/manual", "StoreReceipt": "/admin/stores/pending?tab=short"}


def _stores_member(db: Session, entity: str, entity_id: int) -> int | None:
    from . import models
    model = getattr(models, entity, None)
    row = db.get(model, entity_id) if model is not None and entity_id else None
    return getattr(row, "committee_member_id", None)


def stores_alert(db: Session, stage: str, *, entity: str, entity_id: int, params: dict, actor=None) -> None:
    """stage: write_off | change | count | manual | shortage (→ the chosen committee member's login(s) +
    Administrator, 2026-12-10; no member on an older request → the whole Committee) · decided / settled
    (clears it for them) · rejected (→ Store Manager + Administrator). params: tag / code, item, what,
    qty, unit, reason. Best effort."""
    try:
        by = (getattr(actor, "name", None) or getattr(actor, "username", None)) if actor else None
        p = {"stage": stage, **{k: v for k, v in params.items() if v is not None}, "by": by}
        # a count shortage is approved in Write-offs & Approvals with the rest (2026-12-07); its rejection
        # goes back to the Store Manager, who recounts in Consumables
        link = ("/admin/stores/consumables" if entity == "ConsumableUse" and stage == "rejected"
                else STORES_LINKS.get(entity, "/admin/stores/missing"))
        if entity == "ManualStockEntry":     # opens the list on the entries it is about (2026-12-08)
            link += "?status=Rejected" if stage == "rejected" else "?status=Pending%20Verification"
        common = dict(params=p, link=link,
                      entity=entity, entity_id=entity_id, created_by=getattr(actor, "username", None))
        line = " · ".join(str(x) for x in (p.get("tag") or p.get("code"), p.get("item"), p.get("what"), p.get("reason")) if x)
        # Addressed to the committee member chosen on the request (2026-12-10) + the Administrator;
        # a request saved before then (no member) still goes to the whole Committee
        mid = _stores_member(db, entity, entity_id)
        if stage in ("write_off", "change", "count", "manual", "shortage"):
            p.update(_member_params(db, mid))
            roles, users = _approvers(db, mid)
            if stage == "shortage" and ADMIN not in roles:
                roles = roles + [ADMIN]
            push_alert(db, "stores_approval", STORES_TITLES[stage], roles, users=users, body=line, **common)
        elif stage in ("settled", "decided", "rejected"):
            settle_approval(db, entity, entity_id, mid)
            if stage == "rejected":
                push_alert(db, "stores_approval", STORES_TITLES["rejected"], [STORES, ADMIN], body=line, **common)
    except Exception:
        log.exception("stores alert %s for %s %s failed", stage, entity, entity_id)
        db.rollback()


# ── Open Sale (client decision 2026-12-08, category "open_sale") ─────────────────────────────────
# The Committee puts unsold pieces on Open Sale at a price → Counter Staff, who sell them.
def open_sale_alert(db: Session, items: list, price, *, actor=None) -> None:
    try:
        tags = sorted(i.tag_id for i in items)
        names = sorted({i.item_name for i in items if i.item_name})
        # n = pieces, not records: a bundle part of 3 is 3 (2026-12-09)
        p = {"n": sum((getattr(i, "pieces", None) or 1) for i in items), "price": _num(price), "tags": ", ".join(tags[:5]) + (" …" if len(tags) > 5 else ""),
             "item": names[0] if len(names) == 1 else None,
             "by": (getattr(actor, "name", None) or getattr(actor, "username", None)) if actor else None}
        push_alert(db, "open_sale", "Pieces put on Open Sale", [COUNTER], params=p, link="/admin/stores/open-sale",
                   body=" · ".join(x for x in (p["tags"], f"₹{p['price']}") if x),
                   entity="StockItem", entity_id=items[0].id if items else None, created_by=getattr(actor, "username", None))
    except Exception:
        log.exception("open sale alert failed")
        db.rollback()
