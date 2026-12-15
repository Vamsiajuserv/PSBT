"""Consumables Stock — quantity items (oil, ghee, rice, flowers…) as a running balance.

Received = material donations from the start date + verified manual entries (incl. the
opening balance counted in the store, and temple purchases). Received is also shown split by
source — Donated / Purchased / Opening & other — while the balance stays one per item. Used = use entries. Remaining =
received − used, and a use can never take more than what remains. Nothing here is per piece;
tagged items live in stores.py.

Batches & expiry: every receipt is a batch, with an optional best-before date. Uses are
replayed in date order and each takes from the batch that expires first (no date = last),
so "left" per batch is always derived from the ledger — cancelling a use puts it back.
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..helpers import ist_today, next_code_seq
from ..models import (ConsumableMove, ConsumableUse, Donation, DonationCategory, ManualStockEntry, Setting,
                      StoreLocation, StoreReceipt, StoresDayClosing, User)
from ..security import ADMIN_ROLES, RequireModule, RequireRole, log_action, client_ip, require_admin, STORES_OFFICER
from .stores import BACKDATE_DAYS, ReasonIn, _qty, _who, consumables_cutoff, consumable_needs_receiving
from ..committee import member_out as _member_out   # the member chosen to approve (2026-12-10)

router = APIRouter(prefix="/api/stores/consumables", tags=["consumables"])
read = RequireModule("Stores")
write = RequireRole(STORES_OFFICER)            # record use: Store Manager + Administrator — Counter Staff only view (2026-11-27)
# Cancelling a use and the start date: Administrator or the Store Manager
manage = RequireRole(STORES_OFFICER)
START_KEY = "consumables_start_date"


class UseIn(BaseModel):
    category_id: int
    quantity: Decimal = Field(..., gt=0, le=1000000, decimal_places=3)   # never rounded (QA 2026-12-13, 6-4)
    purpose: str = Field(..., max_length=2000)      # 80 checked below with a plain message (QA 2026-12-13, 6-10)
    issued_to: str | None = Field(default=None, max_length=120)
    used_on: date
    notes: str | None = Field(default=None, max_length=500)
    location_id: int | None = None          # taken from this location (None = any — older screens)
    from_unplaced: bool = False             # taken from stock with no location yet (AUD-6.01, 2026-12-15)

    @field_validator("purpose")
    @classmethod
    def _purpose(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("Say what it was used for.")
        if len(v) > 80:
            raise ValueError("Used for: at most 80 characters.")
        return v


class StartIn(BaseModel):
    start_date: date


def _start(db: Session) -> date:
    row = db.query(Setting).filter(Setting.skey == START_KEY).first()
    try:
        return date.fromisoformat(row.svalue) if row and row.svalue else ist_today()
    except ValueError:
        return ist_today()


def _quantity_category(db: Session, cid: int, lock: bool = False) -> DonationCategory:
    q = db.query(DonationCategory).filter(DonationCategory.id == cid)
    if lock:
        q = q.with_for_update()   # one use at a time per item, so two counters can't overdraw it
    cat = q.first()
    if not cat or cat.type != "Material" or cat.tracking != "Quantity":
        raise HTTPException(422, "This item is not tracked by quantity (see Donation Master).")
    return cat


# Where stock came from: a "Temple purchase" entry (Stores › Add Bought Items, or an old Purchase
# Request marked received) is Purchased; every other manual entry is Opening & other.
PURCHASE_SOURCE = "Temple purchase"
SRC_DONATED, SRC_PURCHASED, SRC_OTHER = "Donated", "Purchased", "Opening & other"


def manual_source(m: ManualStockEntry) -> str:
    return SRC_PURCHASED if m.source == PURCHASE_SOURCE else SRC_OTHER


def is_count_extra(m: ManualStockEntry) -> bool:
    """Stock found by a count (more than the book): saved as a manual entry, source "Other", whose reason
    starts "Stock count:". It counts with Opening & other, but is labelled "Found in count" (QA 2026-12-13, 6-7)."""
    return (m.reason or "").startswith("Stock count:")


def is_write_off(purpose: str | None) -> bool:
    """A use entry that is not normal use: expired stock written off, or a count shortage. It still comes
    out of the balance, but reports and History show it as "Written off" (2026-12-10)."""
    return purpose in (EXPIRED_PURPOSE, COUNT_SHORT)


def donation_arrivals(db: Session, cats: list[DonationCategory], start: date) -> list[dict]:
    """What each consumable donation brought into the store, by arrival. A donation made before the store
    started receiving consumables (2026-11-27) arrived whole on its day, with no location; a later one
    arrives when the Store Manager receives it (and its rest, if it was short) — until then it waits."""
    by_name = {c.name: c for c in cats}
    cutoff = consumables_cutoff(db)
    dons = db.query(Donation).filter(Donation.donation_type == "Material", Donation.voided.isnot(True),
                                     Donation.fund.in_(list(by_name) or [""]), Donation.donated_on >= start).all()
    recs = {r.donation_id: r for r in db.query(StoreReceipt).filter(
        StoreReceipt.donation_id.in_([d.id for d in dons if consumable_needs_receiving(d, cutoff)] or [0])).all()}
    out = []
    for d in dons:
        cid = by_name[d.fund].id
        base = {"d": d, "category_id": cid, "rec": None, "location_id": None}
        if not consumable_needs_receiving(d, cutoff):
            out.append({**base, "qty": Decimal(str(d.quantity or 0)), "received": d.donated_on, "at": d.created_at})
            continue
        rec = recs.get(d.id)
        if not rec:
            out.append({**base, "qty": Decimal("0"), "received": None, "at": None,
                        "waiting": Decimal(str(d.quantity or 0))})
            continue
        for ev in _receipt_events(rec):
            out.append({**base, "rec": rec, "location_id": rec.location_id, "qty": ev[2],
                        "received": max(_ist_day(ev[1]) or d.donated_on, d.donated_on), "at": ev[1], "by": ev[3]})
    return out


def _receipt_events(rec: StoreReceipt) -> list[tuple]:
    """(action, at, qty, by) of each arrival recorded on a store receipt."""
    import json
    try:
        evs = json.loads(rec.events or "[]")
    except ValueError:
        evs = []
    out = []
    for e in evs:
        if e.get("action") in ("Received", "Received rest") and e.get("qty"):
            try:
                at = datetime.fromisoformat(e["at"]) if e.get("at") else rec.received_at
            except ValueError:
                at = rec.received_at
            out.append((e["action"], at, Decimal(str(e["qty"])), e.get("by")))
    if not out and rec.received:                      # no history kept: one arrival
        out.append(("Received", rec.received_at, Decimal(str(rec.received)), rec.received_by))
    return out


def purchase_amounts(db: Session, cat_ids: list[int]) -> dict:
    """{category id: ₹ of the shop bills} for items bought into the balance (the amount is optional)."""
    return {cid: float(v) for cid, v in (
        db.query(ManualStockEntry.category_id, func.coalesce(func.sum(ManualStockEntry.bill_amount), 0))
        .filter(ManualStockEntry.category_id.in_(cat_ids or [0]), ManualStockEntry.status == "Verified",
                ManualStockEntry.source == PURCHASE_SOURCE)
        .group_by(ManualStockEntry.category_id).all())}


def _split(don: Decimal, pur: Decimal, other: Decimal) -> dict:
    return {"received_donations": float(don), "received_purchased": float(pur), "received_other": float(other),
            "received_manual": float(pur + other), "received": float(don + pur + other)}


def _used(db: Session, cat_id: int) -> Decimal:
    v = db.query(func.coalesce(func.sum(ConsumableUse.quantity), 0)).filter(
        ConsumableUse.category_id == cat_id, ConsumableUse.status == "Active").scalar()
    return Decimal(str(v or 0))


def _balance(db: Session, cat: DonationCategory, start: date) -> dict:
    return _balance_of(cat, batches(db, cat, start), _used(db, cat.id))


def _balance_of(cat: DonationCategory, rows: list[dict], used: Decimal) -> dict:
    """_balance from already-loaded batches (no queries) — same figures."""
    total = lambda src: sum((r["qty"] for r in rows if r["source"] == src and not r.get("moved")), Decimal("0"))
    don, pur, other = total(SRC_DONATED), total(SRC_PURCHASED), total(SRC_OTHER)
    remaining = don + pur + other - used
    low = cat.low_stock_level is not None and remaining <= Decimal(str(cat.low_stock_level))
    return {"category_id": cat.id, "name": cat.name, "unit": cat.unit, **_split(don, pur, other),
            "used": float(used), "remaining": float(remaining),
            "low_stock_level": float(cat.low_stock_level) if cat.low_stock_level is not None else None, "low": low}


@router.get("")
def balances(db: Session = Depends(get_db), user=Depends(read), date_from: date | None = None, date_to: date | None = None):
    """Each active item's balance now. With date_from + date_to (Consumable Stock's period, 2026-12-10) each
    item also gets "period": opening · received by source · used · written off · closing for those dates —
    the same figures as the Consumable Stock Report (stock_report._quantity_rows)."""
    if (date_from is None) != (date_to is None):
        raise HTTPException(422, "Pick both dates.")
    if date_from and date_to < date_from:
        raise HTTPException(422, "The To date cannot be before the From date.")
    if date_from and (date_to - date_from).days > 3660:
        raise HTTPException(422, "Choose a range of at most 10 years.")
    start = _start(db)
    cats = (db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.tracking == "Quantity",
                                              DonationCategory.active.is_(True)).order_by(DonationCategory.name).all())
    pending = dict(db.query(ManualStockEntry.category_id, func.count(ManualStockEntry.id))
                   .filter(ManualStockEntry.status == "Pending Verification").group_by(ManualStockEntry.category_id).all())
    items = []
    today = ist_today()
    every = all_batches(db, cats, start)
    used = dict(db.query(ConsumableUse.category_id, func.coalesce(func.sum(ConsumableUse.quantity), 0))
                .filter(ConsumableUse.category_id.in_([c.id for c in cats] or [0]), ConsumableUse.status == "Active")
                .group_by(ConsumableUse.category_id).all())
    spent = purchase_amounts(db, [c.id for c in cats])
    names = _location_names(db)
    waiting = {}
    for a in donation_arrivals(db, cats, start):
        if a.get("waiting"):
            w = waiting.setdefault(a["category_id"], [Decimal("0"), 0])
            w[0] += a["waiting"]; w[1] += 1
    for c in cats:
        b = _balance_of(c, every[c.id], Decimal(str(used.get(c.id) or 0)))
        b["locations"] = where_kept(every[c.id], names)
        b["waiting"], b["waiting_receipts"] = float(waiting.get(c.id, [0, 0])[0]), waiting.get(c.id, [0, 0])[1]
        b["pending_manual"] = pending.get(c.id, 0)
        b["purchased_amount"] = spent.get(c.id, 0.0)
        b["track_expiry"] = bool(c.track_expiry)
        # a lot split by moves is one lot here: its left is added up over the locations (QA 2026-12-13, 6-6)
        dated = sorted((x for x in lots(every[c.id]) if x["left"] > 0 and x["expiry"]), key=lambda x: x["expiry"])
        b["next_expiry"] = _batch_dict(dated[0], c, today) if dated else None
        b["expired_left"] = float(sum((x["left"] for x in dated if x["expiry"] < today), Decimal("0")))
        items.append(b)
    # the start date is fixed once any use is recorded (set_start refuses it): the screen hides "Change" (QA 6-13)
    out = {"start_date": str(start), "items": items, "start_fixed": db.query(ConsumableUse.id).first() is not None}
    if date_from:
        from .stock_report import _quantity_rows
        rows = {r["category_id"]: r for r in _quantity_rows(db, date_from, date_to)}
        keys = ("opening", "received", "received_donated", "received_purchased", "received_other", "used", "written_off", "closing")
        for b in items:
            r = rows.get(b["category_id"])        # no row = nothing ever came in or went out
            b["period"] = {k: float(r[k]) if r else 0.0 for k in keys}
        out["period"] = {"start": str(date_from), "end": str(date_to)}
    return out


@router.get("/{cid}/ledger")
def ledger(cid: int, db: Session = Depends(get_db), user=Depends(read)):
    """Every receipt in, every use out and every move between locations, oldest first, with the
    running balance. A donation not yet received at the store is listed as waiting."""
    cat = _quantity_category(db, cid)
    start = _start(db)
    names = _location_names(db)
    out = _ledger_entries(db, cat, start, names)
    rows_now = batches(db, cat, start)
    return {**_balance_of(cat, rows_now, _used(db, cat.id)), "purchased_amount": purchase_amounts(db, [cat.id]).get(cat.id, 0.0),
            "start_date": str(start), "entries": out, "locations": where_kept(rows_now, names)}


def _people(db: Session) -> dict:
    """login → the person's name, for the "By" column (2026-12-12: History showed "qa_stores")."""
    from ..models import User
    return {u: n for u, n in db.query(User.username, User.name).all() if n}


def _ledger_entries(db: Session, cat: DonationCategory, start: date, names: dict, people: dict | None = None) -> list[dict]:
    """One item's ledger rows, oldest first, each with the balance after it (Ledger and History).
    by_name: the person's name for the login in "by" (the login itself when it is not a user)."""
    cid = cat.id
    people = _people(db) if people is None else people
    at_ = lambda lid: names.get(lid) if lid else None
    rows = []
    for a in donation_arrivals(db, [cat], start):
        d = a["d"]
        common = {"kind": "Donation", "ref": d.receipt_no, "donation_code": d.donation_code, "source": SRC_DONATED,
                  "out": None, "expiry_date": str(d.expiry_date) if d.expiry_date else None, "location": at_(a["location_id"])}
        if a.get("waiting"):
            rows.append({**common, "date": d.donated_on, "at": d.created_at, "detail": d.donor_name, "in": None,
                         "waiting": float(a["waiting"]), "status": "Waiting", "by": d.created_by})
        elif a["qty"] > 0:
            rows.append({**common, "date": a["received"], "at": a["at"] or d.created_at, "detail": d.donor_name,
                         "in": a["qty"], "status": "Active", "by": a.get("by") or d.created_by,
                         "received_by": a.get("by")})
    for m in db.query(ManualStockEntry).filter(ManualStockEntry.category_id == cid, ManualStockEntry.status == "Verified").all():
        rows.append({"date": _ist_day(m.verified_at), "at": m.verified_at, "kind": "Manual entry",
                     "ref": m.code, "detail": f"{m.source} — {m.reason} (verified by {m.verified_by})", "source": manual_source(m),
                     "in": Decimal(str(m.quantity)), "out": None, "status": "Active", "by": m.created_by,
                     "found_in_count": is_count_extra(m),
                     "expiry_date": str(m.expiry_date) if m.expiry_date else None, "location": at_(m.location_id)})
    for u in db.query(ConsumableUse).filter(ConsumableUse.category_id == cid).all():
        detail = u.purpose + (f" — issued to {u.issued_to}" if u.issued_to else "") + (f" · {u.notes}" if u.notes else "")
        if u.batch_note:
            detail += f" · Taken from {batch_text(u.batch_note, cat.unit)}"
        if u.status == "Cancelled":
            detail += f" · cancelled by {u.cancelled_by}: {u.cancel_reason}"
        rows.append({"date": u.used_on, "at": u.created_at, "kind": "Use", "ref": u.code, "id": u.id, "detail": detail, "source": None,
                     "in": None, "out": Decimal(str(u.quantity)), "status": u.status, "by": u.created_by,
                     "location": "Location not set" if u.from_unplaced else at_(u.location_id),
                     "written_off": is_write_off(u.purpose)})
    for mv in db.query(ConsumableMove).filter(ConsumableMove.category_id == cid).all():
        rows.append({"date": mv.moved_on, "at": mv.created_at, "kind": "Move", "ref": mv.code, "source": None,
                     "detail": f"{_qty(mv.quantity)} {cat.unit or ''}".strip() + f" · {at_(mv.from_location_id) or '—'} → "
                               f"{at_(mv.to_location_id) or '—'}" + (f" · {mv.note}" if mv.note else ""),
                     "in": None, "out": None, "moved": float(mv.quantity), "status": "Active", "by": mv.created_by,
                     "from": at_(mv.from_location_id), "to": at_(mv.to_location_id)})
    rows.sort(key=lambda r: (r["date"] or date.min, r["at"] or datetime.min))
    bal = Decimal("0")
    out = []
    for r in rows:
        if r["status"] == "Active":
            bal += (r["in"] or 0) - (r["out"] or 0)
        out.append({**r, "what": _what(r), "by_name": people.get(r.get("by"), r.get("by")),
                    "date": str(r["date"]) if r["date"] else None, "at": r["at"].isoformat() if r["at"] else None,
                    "in": float(r["in"]) if r["in"] is not None else None,
                    "out": float(r["out"]) if r["out"] is not None else None, "balance": float(bal)})
    return out


# History tab (client, design 1 picked 2026-12-08): every item's ledger in one list, newest first, with filters.
# what: Donated | Purchased | Opening & other (came in) · Used · Written off (expired stock, a count
# shortage — 2026-12-10) · Moved · Waiting (donation not received yet)
WRITTEN_OFF = "Written off"
HISTORY_WHAT = (SRC_DONATED, SRC_PURCHASED, SRC_OTHER, "Used", WRITTEN_OFF, "Moved", "Waiting")


def _what(e: dict) -> str:
    if e["kind"] == "Use":
        return WRITTEN_OFF if e.get("written_off") else "Used"
    if e["kind"] == "Move":
        return "Moved"
    return "Waiting" if e["status"] == "Waiting" else e["source"]


@router.get("/history")
def history(category_id: int | None = None, what: str = "", location_id: int | None = None,
            date_from: date | None = None, date_to: date | None = None, q: str = "",
            page: int = 1, size: int = 50, db: Session = Depends(get_db), user=Depends(read)):
    """What came in, went out, moved or is waiting, for every consumable — newest first. Each row keeps its
    item's balance after it. "totals" sums the whole filtered view per item (in · used · written_off ·
    waiting — used no longer includes what was written off, 2026-12-10); a
    cancelled or rejected use, or a shortage still waiting for the committee, is listed but not counted."""
    from ..helpers import validate_pagination
    page, size = validate_pagination(page, size, max_size=5000)
    if what and what not in HISTORY_WHAT:
        raise HTTPException(422, "Choose what happened from the list.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "The To date cannot be before the From date.")
    cats = _quantity_categories(db) if not category_id else [_quantity_category(db, category_id)]
    start, names, people = _start(db), _location_names(db), _people(db)
    place = names.get(location_id) if location_id else None
    if location_id and place is None:
        raise HTTPException(404, "Location not found")
    needle = q.strip().lower()
    rows = []
    for c in cats:
        for e in _ledger_entries(db, c, start, names, people):
            w = _what(e)
            day = date.fromisoformat(e["date"]) if e["date"] else None
            if what and w != what:
                continue
            if place and place not in (e.get("location"), e.get("from"), e.get("to")):
                continue
            if (date_from and (not day or day < date_from)) or (date_to and (not day or day > date_to)):
                continue
            if needle and needle not in " ".join(str(e.get(k) or "") for k in ("ref", "donation_code", "detail", "by", "by_name")).lower():
                continue
            rows.append({**e, "what": w, "category_id": c.id, "item": c.name, "unit": c.unit})
    rows.sort(key=lambda r: (r["date"] or "", r["at"] or ""), reverse=True)
    totals = {}
    for r in rows:
        t = totals.setdefault(r["category_id"], {"category_id": r["category_id"], "item": r["item"], "unit": r["unit"],
                                                 "in": 0.0, "used": 0.0, "written_off": 0.0, "waiting": 0.0})
        if r["status"] == "Active":
            t["in"] += r["in"] or 0
            t["written_off" if r["what"] == WRITTEN_OFF else "used"] += r["out"] or 0
        t["waiting"] += r.get("waiting") or 0
    return {"items": rows[(page - 1) * size: page * size], "total": len(rows),
            "totals": sorted(totals.values(), key=lambda t: t["item"]), "what": list(HISTORY_WHAT), "start_date": str(start)}


def _now() -> datetime:
    from datetime import timezone
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _location_names(db: Session) -> dict:
    return {l.id: l.name for l in db.query(StoreLocation).all()}


# ── Batches & expiry ─────────────────────────────────────────────────────────
SOON_DAYS = 7          # red: expires within a week (sidebar badge, Overview)
WATCH_DAYS = 30        # amber


def _receipts(db: Session, cats: list[DonationCategory], start: date) -> dict[int, list[dict]]:
    """Every receipt (batch) of these consumables, by category id, with where it is kept."""
    out = {c.id: [] for c in cats}
    for a in donation_arrivals(db, cats, start):
        if a["qty"] <= 0:
            continue
        d = a["d"]
        out[a["category_id"]].append({"kind": "Donation", "source": SRC_DONATED, "id": d.id, "ref": d.receipt_no,
                                      "donation_code": d.donation_code, "received": a["received"],
                                      "at": a["at"], "qty": a["qty"], "expiry": d.expiry_date,
                                      "detail": d.donor_name, "location_id": a["location_id"]})
    for m in db.query(ManualStockEntry).filter(ManualStockEntry.category_id.in_(list(out) or [0]),
                                               ManualStockEntry.status == "Verified").all():
        out[m.category_id].append({"kind": "Manual", "source": manual_source(m), "id": m.id, "ref": m.code, "received": _ist_day(m.verified_at) or start,
                                   "at": m.verified_at, "qty": Decimal(str(m.quantity)), "expiry": m.expiry_date,
                                   "detail": m.source, "location_id": m.location_id})
    return out


def _ist_day(dt: datetime | None) -> date | None:
    return (dt + timedelta(hours=5, minutes=30)).date() if dt else None


def _order(b: dict):
    """Which batch a use takes from first: the earliest best-before; undated batches last."""
    return (b["expiry"] or date.max, b["received"] or date.min, b["at"] or datetime.min, b["ref"])


# A use (and a move) takes only stock still within its best-before date (client, 2026-12-11): expired
# batches leave the store only through "Write off expired". Applied to entries made from then on (their
# fresh_only flag), so the batches of older entries replay exactly as before and past balances do not shift.


def expired_on(b: dict, on: date) -> bool:
    return bool(b["expiry"]) and b["expiry"] < on


def _take(batches: list[dict], qty: Decimal, fresh_on: date | None = None) -> list[tuple[dict, Decimal]]:
    """Take qty from the given batches, earliest expiry first; returns [(batch, taken)]. With
    `fresh_on`, batches already expired on that day are used only after every unexpired one."""
    out = []
    key = _order if fresh_on is None else (lambda b: (expired_on(b, fresh_on), _order(b)))
    for b in sorted(batches, key=key):
        if qty <= 0:
            break
        t = min(b["left"], qty)
        if t > 0:
            b["left"] -= t; qty -= t; out.append((b, t))
    return out


def all_batches(db: Session, cats: list[DonationCategory], start: date | None = None) -> dict[int, list[dict]]:
    """Every receipt of these consumables with what is left of it and where, by category id. Uses and
    moves are replayed in date order; each takes from the batches received by then, earliest expiry
    first (whatever a back-dated one cannot find there comes out of later batches). A use from a
    location — and every move — takes only from that location's batches; a move puts copies of what
    it took (same best-before) at its new location."""
    start = start or _start(db)
    rows = _receipts(db, cats, start)
    for bs in rows.values():
        for b in bs:
            b["left"] = b["qty"]
    ids = list(rows) or [0]
    events = [(u.used_on, u.created_at or datetime.min, 0, u.id, u) for u in db.query(ConsumableUse).filter(
        ConsumableUse.category_id.in_(ids), ConsumableUse.status == "Active").all()]
    events += [(m.moved_on, m.created_at or datetime.min, 1, m.id, m) for m in db.query(ConsumableMove).filter(
        ConsumableMove.category_id.in_(ids)).all()]
    events.sort(key=lambda e: e[:4])
    for on, _, is_move, _, ev in events:
        bs = rows[ev.category_id]
        need = Decimal(str(ev.quantity))
        loc = ev.from_location_id if is_move else ev.location_id
        if not is_move and getattr(ev, "from_unplaced", False):
            pool = [b for b in bs if b["location_id"] is None]          # "Location not set" only (AUD-6.01)
        else:
            pool = bs if (loc is None and not is_move) else [b for b in bs if b["location_id"] == loc]
        fresh = on if getattr(ev, "fresh_only", False) else None
        taken = _take([b for b in pool if (b["received"] or date.min) <= on], need, fresh)
        need -= sum(t for _, t in taken)
        if need > 0:
            more = _take(pool, need, fresh)
            taken += more; need -= sum(t for _, t in more)
        if need > 0 and not is_move:
            _take(bs, need)
        if is_move:
            for b, t in taken:
                bs.append({**b, "qty": t, "left": t, "location_id": ev.to_location_id, "moved": True})
    return rows


def where_kept(rows: list[dict], names: dict) -> list[dict]:
    """What is left of one consumable, by location ("—" = no location yet)."""
    left = {}
    for b in rows:
        if b["left"] > 0:
            left[b["location_id"]] = left.get(b["location_id"], Decimal("0")) + b["left"]
    return sorted(({"location_id": k, "location": names.get(k) if k else None, "left": float(v)} for k, v in left.items()),
                  key=lambda x: (x["location"] is None, (x["location"] or "").lower()))


def lots(rows: list[dict]) -> list[dict]:
    """The batches as lots: a move puts a copy of the lot at its new location, so one receipt can be
    several rows; here each receipt is one row with `left` added up over every location (QA 2026-12-13, 6-6).
    The rows are copies — the caller's batches are not changed."""
    out: dict = {}
    for b in rows:
        k = (b["kind"], b["id"])
        if k in out:
            out[k]["left"] += b["left"]
            out[k]["qty"] = max(out[k]["qty"], b["qty"])
        else:
            out[k] = {**b, "moved": False}
    return list(out.values())


def left_at(rows: list[dict], location_id: int | None) -> Decimal:
    return sum((b["left"] for b in rows if b["location_id"] == location_id and b["left"] > 0), Decimal("0"))


def batches(db: Session, cat: DonationCategory, start: date | None = None) -> list[dict]:
    return all_batches(db, [cat], start)[cat.id]


def _batch_status(expiry: date | None, today: date) -> tuple[int | None, str]:
    if not expiry:
        return None, "No date"
    days = (expiry - today).days
    return days, "Expired" if days < 0 else "Soon" if days <= SOON_DAYS else "Watch" if days <= WATCH_DAYS else "OK"


def _batch_dict(b: dict, cat: DonationCategory, today: date) -> dict:
    days, status = _batch_status(b["expiry"], today)
    return {"category_id": cat.id, "name": cat.name, "unit": cat.unit, "kind": b["kind"], "id": b["id"], "ref": b["ref"],
            "donation_code": b.get("donation_code"), "source": b.get("source"),
            "detail": b["detail"], "received": str(b["received"]) if b["received"] else None,
            "quantity": float(b["qty"]), "left": float(b["left"]),
            "expiry_date": str(b["expiry"]) if b["expiry"] else None, "days_left": days, "status": status,
            "track_expiry": bool(cat.track_expiry), "location_id": b.get("location_id"), "location": b.get("location")}


def _quantity_categories(db: Session):
    return (db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.tracking == "Quantity",
                                              DonationCategory.active.is_(True)).order_by(DonationCategory.name).all())


def expiry_counts(db: Session) -> dict:
    """Batches with stock left that expire within a week (or already have): badge + Overview."""
    today, start = ist_today(), _start(db)
    soon = expired = 0
    first = None
    cats = _quantity_categories(db)
    every = all_batches(db, cats, start)
    for c in cats:
        for b in lots(every[c.id]):        # a lot split by moves counts once (QA 2026-12-13, 6-6)
            if b["left"] <= 0 or not b["expiry"]:
                continue
            days = (b["expiry"] - today).days
            if days <= SOON_DAYS:
                soon += 1; expired += days < 0
                if first is None or b["expiry"] < first[0]:
                    first = (b["expiry"], c.name, float(b["left"]), c.unit, days)
    return {"total": soon, "expired": expired,
            "first": {"expiry_date": str(first[0]), "name": first[1], "left": first[2], "unit": first[3], "days_left": first[4]}
            if first else None}


@router.get("/batches")
def list_batches(show: str = "expiring", days: int = WATCH_DAYS, db: Session = Depends(get_db), user=Depends(read)):
    """Batches with stock left. show=expiring: dated batches expiring within `days` (or past
    it), soonest first; show=all: every batch with stock left."""
    today, start = ist_today(), _start(db)
    out = []
    cats = _quantity_categories(db)
    every = all_batches(db, cats, start)
    names = _location_names(db)
    for c in cats:
        for b in every[c.id]:
            if b["left"] <= 0:
                continue
            b["location"] = names.get(b["location_id"]) if b.get("location_id") else None
            if show == "expiring" and (not b["expiry"] or (b["expiry"] - today).days > max(0, min(days, 3650))):
                continue
            out.append(_batch_dict(b, c, today))
    out.sort(key=lambda r: (r["expiry_date"] or "9999-12-31", r["name"], r["ref"]))
    return {"items": out, "today": str(today), "soon_days": SOON_DAYS}


@router.get("/expiry/count")
def expiry_count(db: Session = Depends(get_db), user=Depends(read)):
    return expiry_counts(db)


class ExpiryIn(BaseModel):
    expiry_date: date | None = None


@router.put("/batches/{kind}/{bid}/expiry")
def set_expiry(kind: str, bid: int, body: ExpiryIn, request: Request, db: Session = Depends(get_db), user=Depends(manage)):
    """The Store Manager adds (or corrects) a batch's best-before date later."""
    if kind == "Donation":
        obj = db.get(Donation, bid)
        if not obj or obj.voided or obj.donation_type != "Material":
            raise HTTPException(404, "Receipt not found")
        cat, ref, received = _category_named(db, obj.fund), obj.receipt_no, obj.donated_on
    elif kind == "Manual":
        obj = db.get(ManualStockEntry, bid)
        if not obj or obj.status != "Verified":
            raise HTTPException(404, "Verified purchased item entry not found")
        cat, ref, received = db.get(DonationCategory, obj.category_id), obj.code, _ist_day(obj.verified_at)
    else:
        raise HTTPException(404, "Unknown batch")
    if not cat or cat.tracking != "Quantity":
        raise HTTPException(422, "Best-before dates are kept for consumables only.")
    if body.expiry_date and received and body.expiry_date < received:
        raise HTTPException(422, "The best-before date cannot be before the day it was received.")
    old = obj.expiry_date
    obj.expiry_date = body.expiry_date
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="ConsumableBatch",
               detail=f"{cat.name} {ref}: best before {old or '—'} → {body.expiry_date or '—'}", ip=client_ip(request))
    return {"kind": kind, "id": bid, "ref": ref, "expiry_date": str(body.expiry_date) if body.expiry_date else None}


def _category_named(db: Session, name: str) -> DonationCategory | None:
    return db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.name == name).first()


_LOT = re.compile(r"(\S+) ([\d.]+)(?: \(best before (\d{4})-(\d{2})-(\d{2})\))?")


def batch_text(note: str | None, unit: str | None) -> str:
    """"Taken from MSE-0002 1 (best before 2026-10-23), MSE-0007 0.5" (as stored) →
    "MSE-0002: 1 Liters, best before 23 Oct 2026; MSE-0007: 0.5 Liters" — the column wrapped over
    eight lines with a raw date and no unit (2026-12-12)."""
    if not note:
        return "-"
    body = note[len("Taken from "):] if note.startswith("Taken from ") else note
    parts = []
    for chunk in body.split(", "):
        m = _LOT.fullmatch(chunk.strip())
        if not m:
            return note
        ref, qty, y, mo, d = m.groups()
        txt = f"{ref}: {qty}" + (f" {unit}" if unit else "")
        if y:
            txt += f", best before {date(int(y), int(mo), int(d)).strftime("%d %b %Y")}"
        parts.append(txt)
    return "; ".join(parts)


def _taken_note(taken: list[tuple[dict, Decimal]], unit: str | None) -> str | None:
    parts = [f"{b['ref']} {_qty(t)}" + (f" (best before {b['expiry']})" if b["expiry"] else "") for b, t in taken]
    return ("Taken from " + ", ".join(parts)) if parts else None


def _check_on_date(db: Session, cat: DonationCategory, start: date, quantity: Decimal, used_on: date) -> None:
    """A back-dated use (2026-12-09): the stock must have been there on that day, and taking it then must not
    leave any later day's closing balance below zero (a later use already counted on it). End-of-day
    balances from the ledger: the order of entries within one day is not held against the staff."""
    day = str(used_on)
    eod: dict[str, Decimal] = {}
    carried = Decimal("0")
    for e in _ledger_entries(db, cat, start, {}):
        if e["date"] is None:
            continue
        bal = Decimal(str(e["balance"]))
        if e["date"] < day:
            carried = bal
        else:
            eod[e["date"]] = bal
    on_day = eod.get(day, carried)
    if quantity > on_day:
        raise HTTPException(422, f"Only {_qty(on_day)} {cat.unit or ''} of {cat.name} was in stock on {used_on}.".replace("  ", " "))
    later = [(d, b) for d, b in sorted(eod.items()) if d > day and quantity > b]
    if later:
        d, b = min(later, key=lambda x: x[1])
        most = min([on_day] + [v for k, v in eod.items() if k > day])
        raise HTTPException(422, f"{cat.name}: that would leave less than nothing on {d}, counting the uses after {used_on} — "
                                 f"at most {_qty(most)} {cat.unit or ''} can be entered for {used_on}.".replace("  ", " "))


def make_use(db: Session, user, cat: DonationCategory, quantity: Decimal, purpose: str, used_on: date,
             issued_to: str | None = None, notes: str | None = None, start: date | None = None,
             location_id: int | None = None, from_unplaced: bool = False) -> ConsumableUse:
    """Record a use (not committed): checks the balance, notes the batches it comes from.
    `cat` must have been fetched with lock=True."""
    start = start or _start(db)
    if used_on > ist_today():
        raise HTTPException(422, "The date of use cannot be in the future.")
    if used_on < start:
        raise HTTPException(422, f"Consumables are counted from {start}. Use a date on or after it.")
    now = batches(db, cat, start)
    remaining = _balance_of(cat, now, _used(db, cat.id))["remaining"]
    if quantity > Decimal(str(remaining)):
        raise HTTPException(422, f"Only {_qty(remaining)} {cat.unit or ''} of {cat.name} is left.".replace("  ", " "))
    _check_on_date(db, cat, start, quantity, used_on)
    pool = [b for b in now if b["left"] > 0]
    if location_id is not None:
        loc = db.get(StoreLocation, location_id)
        if not loc:
            raise HTTPException(404, "Location not found")
        have = left_at(now, location_id)
        if quantity > have:
            raise HTTPException(422, f"Only {_qty(have)} {cat.unit or ''} of {cat.name} is at {loc.name}.".replace("  ", " "))
        pool = [b for b in pool if b["location_id"] == location_id]
    elif from_unplaced:                  # AUD-6.01: only stock with no location yet, like a move from there
        have = left_at(now, None)
        if quantity > have:
            raise HTTPException(422, f"Only {_qty(have)} {cat.unit or ''} of {cat.name} is at Location not set.".replace("  ", " "))
        pool = [b for b in pool if b["location_id"] is None]
    if not is_write_off(purpose):
        # only stock still within its best-before date on the day of use (2026-12-11)
        fresh = sum((b["left"] for b in pool if not expired_on(b, used_on)), Decimal("0"))
        if quantity > fresh:
            if fresh <= 0:
                raise HTTPException(422, f"Only expired {cat.name} is left — write it off first.")
            if cat.unit:
                raise HTTPException(422, f"Only {_qty(fresh)} {cat.unit} of {cat.name} is within its best-before "
                                         "date — the rest is expired. Write it off first.")
            raise HTTPException(422, f"Only {_qty(fresh)} of {cat.name} is within its best-before date "
                                     "— the rest is expired. Write it off first.")
    taken = _take(pool, quantity, None if is_write_off(purpose) else used_on)
    seq = next_code_seq(db, "consumable_use", db.query(func.max(ConsumableUse.id)).scalar() or 0)
    u = ConsumableUse(code=f"USE-{seq:04d}", category_id=cat.id, quantity=quantity, purpose=purpose,
                      issued_to=(issued_to or "").strip() or None, used_on=used_on,
                      notes=(notes or "").strip() or None, batch_note=_taken_note(taken, cat.unit),
                      location_id=location_id, from_unplaced=bool(from_unplaced and location_id is None),
                      created_by=user.username, fresh_only=not is_write_off(purpose),
                      created_at=_now())       # exact time: uses and moves of one day replay in the order made
    db.add(u); db.flush()
    return u


EXPIRED_PURPOSE = "Expired — written off"


class WriteOffIn(BaseModel):
    quantity: Decimal = Field(..., gt=0, le=1000000, decimal_places=3)
    reason: str = Field(..., max_length=300)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason (at least 5 characters).")
        return v


@router.post("/{cid}/write-off-expired", status_code=201)
def write_off_expired(cid: int, body: WriteOffIn, request: Request, db: Session = Depends(get_db), user=Depends(manage)):
    """Take expired stock out of the balance (Store Manager / Administrator, reason kept).
    It is entered as a use "Expired — written off", so it shows in the ledger and reports."""
    cat = _quantity_category(db, cid, lock=True)
    today, start = ist_today(), _start(db)
    _check_closed(db, today)               # the write-off is dated today
    expired = sum((b["left"] for b in batches(db, cat, start) if b["expiry"] and b["expiry"] < today and b["left"] > 0),
                  Decimal("0"))
    if expired <= 0:
        raise HTTPException(409, f"No {cat.name} batch is past its best-before date.")
    if body.quantity > expired:
        raise HTTPException(422, f"Only {_qty(expired)} {cat.unit or ''} of {cat.name} is expired.".replace("  ", " "))
    u = make_use(db, user, cat, body.quantity, EXPIRED_PURPOSE, today, notes=body.reason, start=start)
    db.commit(); db.refresh(u)
    log_action(db, username=user.username, action="CREATE", entity="ConsumableUse",
               detail=f"{u.code} {cat.name} {_qty(body.quantity)} {cat.unit or ''} written off as expired — {body.reason[:80]}",
               ip=client_ip(request))
    return {"id": u.id, "code": u.code, **_balance(db, cat, start), "slip": _slip(db, u)}


def _check_use_day(db: Session, used_on: date) -> None:
    """A use date picked on the screen (client, 2026-12-10): at most 30 days back, and never on a day
    signed off in Stores Day Closing (locked, like cash Daily Closing — the Administrator reopens it)."""
    if (ist_today() - used_on).days > BACKDATE_DAYS:
        raise HTTPException(422, f"The date of use can be at most {BACKDATE_DAYS} days back.")
    if stores_day_closed(db, used_on):
        raise HTTPException(409, f"{used_on:%d %b %Y} is closed in Stores Day Closing — reopen it to record a use on that day.")


def stores_day_closed(db: Session, day: date | None) -> bool:
    """True when `day` is signed off in Stores Day Closing (status Closed; a reopened day is open)."""
    if day is None:
        return False
    return db.query(StoresDayClosing.id).filter(StoresDayClosing.closing_date == day,
                                                StoresDayClosing.status == "Closed").first() is not None


def _check_closed(db: Session, day: date | None) -> None:
    """Every consumable write that changes a day's stock figures — a write-off, a count shortage, its
    approval, a cancelled use, a move — is refused on a day signed off in Stores Day Closing, dated by the
    entry's own day, like Record use (QA 2026-12-13, 6-3). The Administrator reopens the day first."""
    if stores_day_closed(db, day):
        raise HTTPException(409, f"{day:%d %b %Y} is closed in Stores Day Closing — the Administrator must reopen it "
                                 "before its consumable stock can change.")


@router.post("/use", status_code=201)
def record_use(body: UseIn, request: Request, db: Session = Depends(get_db), user=Depends(write)):
    _check_use_day(db, body.used_on)
    cat = _quantity_category(db, body.category_id, lock=True)
    start = _start(db)
    u = make_use(db, user, cat, body.quantity, body.purpose, body.used_on, body.issued_to, body.notes, start,
                 location_id=body.location_id, from_unplaced=body.from_unplaced)
    db.commit(); db.refresh(u)
    log_action(db, username=user.username, action="CREATE", entity="ConsumableUse",
               detail=f"{u.code} {cat.name} {_qty(body.quantity)} {cat.unit or ''} — {body.purpose}", ip=client_ip(request))
    return {"id": u.id, "code": u.code, **_balance(db, cat, start), "slip": _slip(db, u)}


class MoveIn(BaseModel):
    category_id: int
    quantity: Decimal = Field(..., gt=0, le=1000000, decimal_places=3)
    from_location_id: int | None = None        # None = stock not yet in a location ("—")
    to_location_id: int
    note: str | None = Field(default=None, max_length=300)


@router.post("/move", status_code=201)
def move_stock(body: MoveIn, request: Request, db: Session = Depends(get_db), user=Depends(write)):
    """Move some of a consumable to another location (Oil Room → Kitchen). The balance is unchanged; the
    best-before dates go with it. Store Manager + Administrator."""
    _check_closed(db, ist_today())         # the move is dated today
    cat = _quantity_category(db, body.category_id, lock=True)
    to = db.get(StoreLocation, body.to_location_id)
    if not to or not to.active:
        raise HTTPException(422, "Choose an active location to move it to.")
    if body.from_location_id == body.to_location_id:
        raise HTTPException(422, "It is already kept there — choose another location.")
    names = _location_names(db)
    if body.from_location_id is not None and body.from_location_id not in names:
        raise HTTPException(404, "Location not found")
    start = _start(db)
    have = left_at(batches(db, cat, start), body.from_location_id)
    where = names.get(body.from_location_id) or "Location not set"     # the screen's words (QA 2026-12-13, 6-12)
    if body.quantity > have:
        raise HTTPException(422, f"Only {_qty(have)} {cat.unit or ''} of {cat.name} is at {where}.".replace("  ", " "))
    seq = next_code_seq(db, "consumable_move", db.query(func.max(ConsumableMove.id)).scalar() or 0)
    mv = ConsumableMove(code=f"MOV-{seq:04d}", category_id=cat.id, quantity=body.quantity,
                        from_location_id=body.from_location_id, to_location_id=to.id, moved_on=ist_today(),
                        note=(body.note or "").strip() or None, created_by=user.username, created_at=_now(),
                        fresh_only=True)
    db.add(mv); db.commit(); db.refresh(mv)
    log_action(db, username=user.username, action="CREATE", entity="ConsumableMove",
               detail=f"{mv.code} {cat.name} {_qty(body.quantity)} {cat.unit or ''} {where} → {to.name}", ip=client_ip(request))
    rows = batches(db, cat, start)
    return {"id": mv.id, "code": mv.code, "category_id": cat.id, "locations": where_kept(rows, names)}


def _slip(db: Session, u: ConsumableUse) -> dict:
    """Issue slip: printed when stock leaves the store, signed by the issuer and the receiver."""
    cat = db.get(DonationCategory, u.category_id)
    who = db.query(User).filter(User.username == u.created_by).first() if u.created_by else None
    return {"id": u.id, "code": u.code, "item": cat.name if cat else "", "unit": cat.unit if cat else "",
            "quantity": float(u.quantity), "purpose": u.purpose, "issued_to": u.issued_to,
            "used_on": str(u.used_on), "notes": u.notes, "issued_by": (who.name if who and who.name else u.created_by),
            "created_at": u.created_at.isoformat() if u.created_at else None, "status": u.status,
            "cancel_reason": u.cancel_reason, "cancelled_by": u.cancelled_by,
            "batch_note": ("Taken from " + batch_text(u.batch_note, cat.unit if cat else None)) if u.batch_note else None,
            "location": ("Location not set" if u.from_unplaced else
                         db.get(StoreLocation, u.location_id).name if u.location_id and db.get(StoreLocation, u.location_id) else None)}


@router.get("/use/{uid}")
def use_slip(uid: int, db: Session = Depends(get_db), user=Depends(read)):
    u = db.get(ConsumableUse, uid)
    if not u:
        raise HTTPException(404, "Use entry not found")
    return _slip(db, u)


@router.post("/use/{uid}/cancel")
def cancel_use(uid: int, body: ReasonIn, request: Request, db: Session = Depends(get_db), user=Depends(manage)):
    """Administrator or Store Manager reverses a wrong use entry (it stays in the ledger, marked cancelled).

    QA 2026-12-13 (6-1, 6-2): only an ACTIVE use can be cancelled — a shortage still waiting for the
    committee is decided by the committee, and a rejected one keeps the committee's reason and name. A
    write-off (expired stock written off, or a count shortage the committee approved) takes stock out as
    a loss: the Store Manager who counted / wrote it off cannot bring it back alone — only the
    Administrator may cancel it (with the reason, kept in the ledger and audit trail), as the
    Administrator may act on the committee's behalf (CLAUDE.md item 4)."""
    u = db.query(ConsumableUse).filter(ConsumableUse.id == uid).with_for_update().first()
    if not u:
        raise HTTPException(404, "Use entry not found")
    if u.status == "Cancelled":
        raise HTTPException(409, "This entry is already cancelled.")
    if u.status != "Active":
        raise HTTPException(409, "Only an active use can be cancelled — a count shortage waiting for (or rejected by) "
                                 "the committee is decided by the committee.")
    if is_write_off(u.purpose) and user.role not in ADMIN_ROLES:
        raise HTTPException(403, "A write-off can be cancelled only by the Administrator.")
    _check_closed(db, u.used_on)           # an active use counts on its own day: that day must be open
    u.status, u.cancel_reason, u.cancelled_by = "Cancelled", body.reason, _who(user)
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="ConsumableUse",
               detail=f"Cancelled {u.code}: {body.reason[:80]}", ip=client_ip(request))
    if u.purpose == COUNT_SHORT:           # nothing about this shortage is left to decide (alerts settled)
        _count_alert(db, "settled", u, db.get(DonationCategory, u.category_id), user)
    return {"id": u.id, "status": u.status}


# ── Physical count (2026-11-15) ──────────────────────────────────────────────
# The Store Manager counts what is on the shelf. Less than the book: a "Stock count shortage" use waits
# for one Committee member (never the one who counted) and only then reduces the balance. More than the
# book: a manual entry (source Other) goes to the Committee's usual verification.
COUNT_SHORT = "Stock count shortage"
PENDING = "Pending approval"
committee = RequireRole("Committee")


class CountIn(BaseModel):
    counted: Decimal = Field(..., ge=0, le=1000000, decimal_places=3)
    note: str | None = Field(default=None, max_length=300)
    # A difference (shortage, or an extra to verify) waits for this ONE committee member (2026-12-10)
    committee_member_id: int | None = None


@router.post("/{cid}/count", status_code=201)
def count_stock(cid: int, body: CountIn, request: Request, db: Session = Depends(get_db), user=Depends(manage)):
    cat = _quantity_category(db, cid, lock=True)
    start = _start(db)
    if db.query(ConsumableUse.id).filter(ConsumableUse.category_id == cat.id, ConsumableUse.status == PENDING).first():
        raise HTTPException(409, f"A count shortage of {cat.name} is already waiting for the committee.")
    # an extra found by an earlier count is still waiting for verification: counting again now would
    # add the same extra twice (2026-12-09)
    if db.query(ManualStockEntry.id).filter(ManualStockEntry.category_id == cat.id, ManualStockEntry.status == "Pending Verification",
                                            ManualStockEntry.reason.like("Stock count:%")).first():
        raise HTTPException(409, f"An extra of {cat.name} found by an earlier count is still waiting for verification.")
    book = Decimal(str(_balance(db, cat, start)["remaining"]))
    diff = body.counted - book
    note = (body.note or "").strip()
    said = f"Counted {_qty(body.counted)}, book {_qty(book)} {cat.unit or ''}".strip() + (f" — {note}" if note else "")
    if abs(diff) < Decimal("0.001"):
        log_action(db, username=user.username, action="UPDATE", entity="ConsumableCount",
                   detail=f"{cat.name}: {said} — matches", ip=client_ip(request))
        return {"result": "Matches", "book": float(book), "counted": float(body.counted)}
    if diff < 0:                           # a shortage is a use dated today (an extra waits for verification)
        _check_closed(db, ist_today())
    from ..committee import pick_member
    member = pick_member(db, body.committee_member_id,
                         "The count does not match the book — choose the committee member who will approve it.")
    if diff < 0:
        u = make_use(db, user, cat, -diff, COUNT_SHORT, ist_today(), None, said, start)
        u.status, u.committee_member_id = PENDING, member.id
        db.commit(); db.refresh(u)
        log_action(db, username=user.username, action="CREATE", entity="ConsumableUse",
                   detail=f"{u.code} {cat.name} short {_qty(-diff)} — {said}", ip=client_ip(request))
        _count_alert(db, "count", u, cat, user)
        return {"result": "Short", "code": u.code, "id": u.id, "difference": float(diff), "book": float(book)}
    seq = next_code_seq(db, "manual_stock", db.query(func.max(ManualStockEntry.id)).scalar() or 0)
    m = ManualStockEntry(code=f"MSE-{seq:04d}", category_id=cat.id, item_name=cat.name, quantity=diff, unit=cat.unit,
                         source="Other", reason=f"Stock count: found more than the book — {said}"[:500],
                         committee_member_id=member.id, created_by=user.username)
    db.add(m); db.commit(); db.refresh(m)
    log_action(db, username=user.username, action="CREATE", entity="ManualStockEntry",
               detail=f"{m.code} {cat.name} extra {_qty(diff)} — {said}", ip=client_ip(request))
    from .stores import _manual_alert
    _manual_alert(db, "manual", m, user)        # the chosen member verifies it (2026-12-10)
    return {"result": "Extra", "code": m.code, "id": m.id, "difference": float(diff), "book": float(book)}


@router.get("/count/pending")
def count_pending(db: Session = Depends(get_db), user=Depends(read)):
    rows = (db.query(ConsumableUse).filter(ConsumableUse.status == PENDING).order_by(ConsumableUse.id).all())
    cats = {c.id: c for c in db.query(DonationCategory).filter(DonationCategory.id.in_([u.category_id for u in rows] or [0])).all()}
    people = _people(db) if rows else {}         # the person who counted, by name (QA 2026-12-13, 6-14)
    return {"items": [{"id": u.id, "code": u.code, "category_id": u.category_id, "item": cats[u.category_id].name if u.category_id in cats else None,
                       "unit": cats[u.category_id].unit if u.category_id in cats else None, "quantity": float(u.quantity),
                       "notes": u.notes, "created_by": u.created_by, "created_by_name": people.get(u.created_by, u.created_by),
                       "used_on": str(u.used_on),
                       **_member_out(db, u.committee_member_id)} for u in rows],
            "total": len(rows)}


def _count_alert(db: Session, stage: str, u: ConsumableUse, cat, user, reason: str | None = None) -> None:
    from ..staff_alerts import stores_alert
    stores_alert(db, stage, entity="ConsumableUse", entity_id=u.id, actor=user,
                 params={"code": u.code, "category_id": u.category_id,   # the alert opens this item's ledger
                         "item": cat.name if cat else None, "qty": _qty(u.quantity),
                         "unit": cat.unit if cat else None, "what": "Stock count shortage", "reason": reason})


def _pending_use(db: Session, uid: int, user) -> ConsumableUse:
    u = db.query(ConsumableUse).filter(ConsumableUse.id == uid).with_for_update().first()
    if not u:
        raise HTTPException(404, "Use entry not found")
    if u.status != PENDING:
        raise HTTPException(409, "Nothing is waiting for approval on this entry.")
    from ..committee import check_approver
    # never the person who counted; only the member chosen (or the Administrator on their behalf);
    # a shortage saved before 2026-12-10 (no member): any Committee member or the Administrator
    on_behalf = check_approver(db, user, u.committee_member_id, recorded_by=u.created_by,
                               self_msg="The person who counted cannot decide on the shortage — another committee member must.")
    return u, on_behalf


@router.post("/use/{uid}/approve")
def approve_shortage(uid: int, request: Request, db: Session = Depends(get_db), user=Depends(committee)):
    u, on_behalf = _pending_use(db, uid, user)
    cat = _quantity_category(db, u.category_id, lock=True)
    left = Decimal(str(_balance(db, cat, _start(db))["remaining"]))
    if Decimal(str(u.quantity)) > left:
        raise HTTPException(409, f"Only {_qty(left)} {cat.unit or ''} of {cat.name} is left now — ask for a new count.")
    # The shortage counts on the day it was counted. If the Store Manager has closed that day since, it
    # counts on the approval day instead (never changes a signed-off day); today closed too → refused (6-3).
    moved_from = None
    if stores_day_closed(db, u.used_on):
        _check_closed(db, ist_today())
        moved_from, u.used_on = u.used_on, ist_today()
    u.status = "Active"
    who = f"{_who(user)} on behalf of {on_behalf}" if on_behalf else _who(user)
    u.notes = f"{u.notes or ''} · approved by {who}".strip(" ·")
    if moved_from:
        u.notes = f"{u.notes} · counted on {moved_from:%d %b %Y} (closed), entered on the approval day"[:1000]
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="ConsumableUse",
               detail=f"Approved {u.code} (count shortage)" + (f" on behalf of {on_behalf}" if on_behalf else ""),
               ip=client_ip(request))
    _count_alert(db, "decided", u, cat, user)
    return {"id": u.id, "status": u.status}


@router.post("/use/{uid}/reject")
def reject_shortage(uid: int, body: ReasonIn, request: Request, db: Session = Depends(get_db), user=Depends(committee)):
    u, on_behalf = _pending_use(db, uid, user)
    who = f"{_who(user)} on behalf of {on_behalf}" if on_behalf else _who(user)
    u.status, u.cancel_reason, u.cancelled_by = "Rejected", body.reason, who[:120]
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="ConsumableUse",
               detail=f"Rejected {u.code} (count shortage): {body.reason[:80]}" + (f" (on behalf of {on_behalf})" if on_behalf else ""),
               ip=client_ip(request))
    _count_alert(db, "rejected", u, db.get(DonationCategory, u.category_id), user, reason=body.reason)
    return {"id": u.id, "status": u.status}


@router.put("/start-date")
def set_start(body: StartIn, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    """The day consumables counting starts (go-live). Administrator only, and fixed once any use is
    recorded — moving it later would quietly change every balance (Stores audit, 2026-11-15)."""
    if body.start_date > ist_today():
        raise HTTPException(422, "The start date cannot be in the future.")
    if db.query(ConsumableUse.id).first():
        raise HTTPException(409, "Uses are already recorded — the start date is fixed now. Enter missing stock in Purchased Items instead.")
    row = db.query(Setting).filter(Setting.skey == START_KEY).first()
    old = row.svalue if row else None
    if not row:
        row = Setting(skey=START_KEY)
        db.add(row)
    row.svalue, row.updated_by = str(body.start_date), user.username
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="Setting",
               detail=f"Consumables start date {old} → {body.start_date}", ip=client_ip(request))
    return {"start_date": str(body.start_date)}
