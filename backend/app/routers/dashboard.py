"""Dashboard stats + reports + audit log."""
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (User, Booking, Donation, HundiCollection, Auction, Annadanam,
                      WasteSale, OpenSale, AuditLog, Festival)
from ..schemas import AuditOut
from ..security import RequireModule, RequireRole, ADMIN_ROLES, get_current_user, log_action, client_ip
from ..helpers import fmt_ist_time, sort_expr, apply_column_filters
from ..helpers import ist_day, ist_today
from .almanac import pending_review_count, pending_review_count_for_year

router = APIRouter(prefix="/api", tags=["dashboard"])


def _fmt_fri(d: date) -> str:
    return d.strftime("%d %b %Y (Fri)")


def _recent_friday(today: date) -> date:
    # most recent Friday on/before today (Mon=0 … Fri=4)
    return today - timedelta(days=(today.weekday() - 4) % 7)


# The money dashboard is shown only to Administrator, Accountant and Committee
# (frontend access.js: '' → roles Accountant, Committee). Counter Staff land on Counter,
# Poojari on My Poojas and the Stores Officer on Stores Overview, so they never need it.
dashboard_reader = RequireRole("Accountant", "Committee")


@router.get("/dashboard")
def dashboard(start: str = "", end: str = "", day: str = "",
              db: Session = Depends(get_db), user=Depends(dashboard_reader)):
    """KPI dashboard over an inclusive [start, end] date range.

    Back-compat: `day=YYYY-MM-DD` selects a single date; no params → today.
    Every figure (tiles, overview, chart, donations-by-category) is computed for
    the selected range; "upcoming" and "alerts" stay relative to the real today.
    """
    def _parse(v):
        try:
            return datetime.strptime(v, "%Y-%m-%d").date() if v else None
        except ValueError:
            return None

    real_today = ist_today()
    s, e = _parse(start), _parse(end)
    if day and not (s or e):
        s = e = _parse(day)
    if s is None and e is None:
        s = e = real_today
    elif s is None:
        s = e
    elif e is None:
        e = s
    if s > e:
        s, e = e, s
    span = (e - s).days + 1
    prev_start, prev_end = s - timedelta(days=span), s - timedelta(days=1)

    def _live(model):
        # Exclude soft-voided / non-collected records so KPIs reconcile with Daily Closing.
        if model is Donation:
            return (Donation.voided.isnot(True),)
        if model is Annadanam:
            return (Annadanam.voided.isnot(True),)
        if model is HundiCollection:   # counted once the committee verified it
            return (HundiCollection.verification_status == "Verified",)
        if model is Auction:   # money counted once paid (2026-11-15)
            return (Auction.status != "Void", Auction.payment_status == "Paid")
        if model is WasteSale:
            return (WasteSale.status == "Paid",)
        if model is Booking:
            return (Booking.payment_status == "Paid", Booking.status != "Cancelled")
        return ()

    def _rng(model):
        return (ist_day(model.created_at) >= s, ist_day(model.created_at) <= e, *_live(model))

    def csum(col, model):
        return float(db.query(func.coalesce(func.sum(col), 0)).filter(*_rng(model)).scalar() or 0)

    def ccount(model):
        return int(db.query(func.count(model.id)).filter(*_rng(model)).scalar() or 0)

    single = (s == e)
    range_label = (s.strftime("%d %b %Y") if single
                   else f"{s.strftime('%d %b')} – {e.strftime('%d %b %Y')}")

    # ── KPI tiles (range totals) ──
    booking_amt = csum(Booking.amount, Booking)
    donation_amt = csum(Donation.amount, Donation)
    hundi_amt = csum(HundiCollection.counted_amount, HundiCollection)
    # Auction money by the day it was PAID — single auctions and each lot buyer (as in Daily Closing)
    from .misc import auction_receipts
    _auc = auction_receipts(db, s, e)
    auction_amt = float(sum(r["amount"] for r in _auc))
    waste_amt = csum(WasteSale.amount, WasteSale)
    waste_weight = csum(WasteSale.weight_kg, WasteSale)
    _os_rng = (ist_day(OpenSale.sold_at) >= s, ist_day(OpenSale.sold_at) <= e)
    _os_amt = float(db.query(func.coalesce(func.sum(OpenSale.amount), 0)).filter(*_os_rng).scalar() or 0)
    _os_count = int(db.query(func.count(OpenSale.id)).filter(*_os_rng).scalar() or 0)
    annadanam_count = ccount(Annadanam)
    annadanam_beneficiaries = int(db.query(func.coalesce(func.sum(Annadanam.plates), 0))
                                  .filter(*_rng(Annadanam)).scalar() or 0)

    tiles = {
        "pooja_bookings": {"count": ccount(Booking), "amount": booking_amt},
        "donations": {"amount": donation_amt, "receipts": ccount(Donation)},
        "hundi": {"count": ccount(HundiCollection), "amount": hundi_amt, "date": range_label},
        "auction": {"amount": auction_amt, "date": range_label},
        "annadanam": {"count": annadanam_count, "beneficiaries": annadanam_beneficiaries},
        "waste": {"count": ccount(WasteSale), "amount": waste_amt, "weight": waste_weight},
    }

    # ── Overview (range totals) ──
    today_overview = [
        {"label": "Pooja Bookings", "count": ccount(Booking), "amount": booking_amt},
        {"label": "Donations Received", "count": ccount(Donation), "amount": donation_amt},
        {"label": "Annadanam Sponsors", "count": annadanam_count, "amount": csum(Annadanam.amount, Annadanam)},
        {"label": "Hundi Collection", "count": ccount(HundiCollection), "amount": hundi_amt},
        {"label": "Auction Sales", "count": len(_auc), "amount": auction_amt},
        {"label": "Other Material Sales", "count": ccount(WasteSale), "amount": waste_amt},
        {"label": "Open Sale (Stores)", "count": _os_count, "amount": _os_amt},
    ]

    # ── Bookings bar chart across the range (daily buckets; capped for readability) ──
    bucket_days = [s + timedelta(days=i) for i in range(span)]
    if len(bucket_days) > 31:
        bucket_days = bucket_days[-31:]          # show the most recent 31 days of the range
    lbl_fmt = "%a %d %b" if span <= 10 else "%d %b"
    days = []
    for dd in bucket_days:
        c = db.query(func.count(Booking.id)).filter(ist_day(Booking.created_at) == dd, *_live(Booking)).scalar() or 0
        days.append({"label": dd.strftime(lbl_fmt), "count": int(c)})
    this_period = ccount(Booking)
    # like with like: paid, not-cancelled bookings in both periods (and in the daily bars)
    prev_period = int(db.query(func.count(Booking.id)).filter(
        ist_day(Booking.created_at) >= prev_start, ist_day(Booking.created_at) <= prev_end,
        *_live(Booking)).scalar() or 0)
    change = round(((this_period - prev_period) / prev_period * 100), 2) if prev_period else 0.0

    # ── Recent pooja bookings ──
    recent = db.query(Booking).order_by(Booking.id.desc()).limit(5).all()
    recent_bookings = [{
        "pooja": b.seva_name, "plan": b.plan_name, "devotee": b.devotee_name,
        "time": fmt_ist_time(b.created_at),
        "status": b.status,    # same words and colours as All bookings (Confirmed / Completed / …)
    } for b in recent]

    # ── Upcoming special (Occasion) poojas — relative to the real today ──
    up = (db.query(Booking.seva_name, Booking.plan_name, Booking.scheduled_date, func.count(Booking.id))
          .filter(Booking.category == "Occasion", Booking.scheduled_date >= real_today,
                  Booking.status != "Cancelled")
          .group_by(Booking.seva_name, Booking.plan_name, Booking.scheduled_date)
          .order_by(Booking.scheduled_date).limit(5).all())
    upcoming_special = [{
        "day": d.strftime("%d") if d else "", "month": d.strftime("%b").upper() if d else "",
        "pooja": name, "plan": plan, "count": int(cnt),
    } for (name, plan, d, cnt) in up]

    # ── Donations by category (over the range) ──
    cat_rows = (db.query(Donation.fund, func.coalesce(func.sum(Donation.amount), 0))
                .filter(*_rng(Donation))
                .group_by(Donation.fund).order_by(func.sum(Donation.amount).desc()).all())
    cat_total = float(sum(float(a) for _, a in cat_rows)) or 0.0
    donations_by_category = {
        "total": cat_total,
        "items": [{"fund": f, "amount": float(a), "pct": round(float(a) / cat_total * 100) if cat_total else 0}
                  for f, a in cat_rows],
    }

    # ── Important alerts — derived from live data, not hardcoded claims ──
    alerts = []
    pend_ver = db.query(func.count(HundiCollection.id)).filter(
        HundiCollection.verification_status == "Pending Verification").scalar() or 0
    if pend_ver:
        # `text` stays for any non-UI consumer; `key`/`params` let the client
        # build the sentence in the reader's language. A sentence assembled
        # here can only ever be English.
        alerts.append({"type": "hundi", "key": "hundi_pending_verification",
                       "params": {"count": pend_ver},
                       "text": f"{pend_ver} hundi collection(s) awaiting committee verification"})
    pend_dep = db.query(func.count(HundiCollection.id)).filter(
        HundiCollection.verification_status == "Verified",
        HundiCollection.deposit_status == "Pending Deposit").scalar() or 0   # "N/A" = no cash to deposit
    if pend_dep:
        alerts.append({"type": "hundi", "key": "hundi_pending_deposit",
                       "params": {"count": pend_dep},
                       "text": f"{pend_dep} verified collection(s) pending bank deposit"})
    open_auc = db.query(func.count(Auction.id)).filter(
        Auction.status.in_(["Scheduled", "In Progress"])).scalar() or 0
    if open_auc:
        alerts.append({"type": "auction", "key": "auction_open",
                       "params": {"count": open_auc},
                       "text": f"{open_auc} auction(s) open — record the result when concluded"})
    next_fest = (db.query(Festival).filter(Festival.status == "Active",
                                           Festival.start_date.isnot(None),
                                           Festival.start_date >= real_today)
                 .order_by(Festival.start_date).first())
    # Only the Administrator enters committee prices (Festival Master is admin-only) (2026-12-08)
    if next_fest and user.role in ADMIN_ROLES:
        alerts.append({"type": "festival", "key": "festival_upcoming", "link": "/admin/festivals",
                       "params": {"festival": next_fest.name,
                                  "date": next_fest.start_date.strftime('%d %b %Y')},
                       "text": f"{next_fest.name} begins {next_fest.start_date.strftime('%d %b %Y')} — confirm committee prices in the Festival Master"})

    # Flagged Pournami / Amavasya / festival days (close calls) awaiting the Administrator's check against TTD.
    if user.role in ADMIN_ROLES:
        pending_almanac = pending_review_count(db)     # the next four months
        if pending_almanac:
            alerts.append({"type": "almanac", "key": "almanac_review",
                           "params": {"count": pending_almanac},
                           "text": f"{pending_almanac} almanac date(s) to confirm against the TTD calendar"})
        # From October, a reminder to review next year once the TTD calendar is out
        if real_today.month >= 10:
            nxt = real_today.year + 1
            pending_next = pending_review_count_for_year(db, nxt)
            if pending_next:
                alerts.append({"type": "almanac", "key": "almanac_next_year",
                               "params": {"count": pending_next, "year": nxt},
                               "text": f"Review the {nxt} almanac: {pending_next} date(s) to check against the TTD calendar"})

    return {
        "range": {"start": s.isoformat(), "end": e.isoformat(), "label": range_label, "single": single},
        "tiles": tiles,
        "today_overview": today_overview,
        "week_chart": {"days": days, "this_week": this_period, "last_week": prev_period, "change_pct": change},
        "recent_bookings": recent_bookings,
        "upcoming_special": upcoming_special,
        "donations_by_category": donations_by_category,
        "alerts": alerts,
    }


@router.get("/reports/summary")
def reports_summary(start: date | None = None, end: date | None = None,
                    db: Session = Depends(get_db),
                    user=Depends(RequireModule("Reports"))):
    end = end or ist_today()
    start = start or end.replace(day=1)

    def _live2(model):
        if model is Donation:
            return (Donation.voided.isnot(True),)
        if model is Annadanam:
            return (Annadanam.voided.isnot(True),)
        if model is HundiCollection:   # counted once the committee verified it
            return (HundiCollection.verification_status == "Verified",)
        if model is Auction:   # money counted once paid (2026-11-15)
            return (Auction.status != "Void", Auction.payment_status == "Paid")
        if model is WasteSale:
            return (WasteSale.status == "Paid",)
        if model is Booking:
            return (Booking.payment_status == "Paid", Booking.status != "Cancelled")
        return ()

    def sum_between(model, col):
        return float(db.query(func.coalesce(func.sum(col), 0)).filter(
            ist_day(model.created_at).between(start, end), *_live2(model)).scalar() or 0)

    return {
        "range": {"start": str(start), "end": str(end)},
        "pooja_collection": sum_between(Booking, Booking.amount),
        "donation_collection": sum_between(Donation, Donation.amount),
        "hundi_collection": sum_between(HundiCollection, HundiCollection.counted_amount),
        "annadanam_amount": sum_between(Annadanam, Annadanam.amount),
        "donation_80g_count": db.query(func.count(Donation.id)).filter(
            Donation.g80.is_(True), Donation.voided.isnot(True), ist_day(Donation.created_at).between(start, end)).scalar() or 0,
        "bookings_count": db.query(func.count(Booking.id)).filter(
            ist_day(Booking.created_at).between(start, end)).scalar() or 0,
    }


# RATE_LIMIT rows are internal request counters for the rate limiter (helpers.enforce_rate_limit),
# not user activity — keep them out of the Audit Trail.
_NOT_RATE_LIMIT = AuditLog.action != "RATE_LIMIT"


@router.post("/audit/export")
def record_export(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Every Download / Print of a list is recorded in the Audit Trail — who took what, with which
    filters and how many records (client, 2026-11-26): "Ravi · Donation Register · Excel · All dates
    · 2,345 records"."""
    screen = str(body.get("screen") or "").strip()[:60]
    if not screen:
        raise HTTPException(422, "Say which list was downloaded.")
    fmt = str(body.get("format") or "").strip()[:20] or "Download"
    summary = str(body.get("summary") or "").strip()[:600] or "All dates"
    try:
        records = max(0, int(body.get("records") or 0))
    except (TypeError, ValueError):
        records = 0
    log_action(db, username=user.username, action="EXPORT", entity=screen,
               detail=f"{fmt} · {summary} · {records} record(s)", ip=client_ip(request))
    return {"ok": True}


@router.get("/audit", response_model=list[AuditOut])
def audit(limit: int = 100, db: Session = Depends(get_db),
          user=Depends(RequireModule("Audit"))):
    return db.query(AuditLog).filter(_NOT_RATE_LIMIT).order_by(AuditLog.id.desc()).limit(limit).all()


@router.get("/audit/stats")
def audit_stats(db: Session = Depends(get_db), user=Depends(RequireModule("Audit"))):
    today = ist_today()
    total = db.query(func.count(AuditLog.id)).filter(_NOT_RATE_LIMIT).scalar() or 0
    today_c = db.query(func.count(AuditLog.id)).filter(_NOT_RATE_LIMIT, ist_day(AuditLog.ts) == today).scalar() or 0
    logins = db.query(func.count(AuditLog.id)).filter(AuditLog.action == "LOGIN").scalar() or 0
    users = db.query(func.count(func.distinct(AuditLog.username))).filter(_NOT_RATE_LIMIT).scalar() or 0
    return {"total": total, "today": today_c, "logins": logins, "users": users}


# Column mapping for server-side sorting / column filters (Audit Trail)
AUDIT_SORT_COLUMNS = {
    "ts": AuditLog.ts,
    "username": AuditLog.username,
    "action": AuditLog.action,
    "entity": AuditLog.entity,
    "status": AuditLog.status,
}


@router.get("/audit/search")
def audit_search(q: str = "", action: str = "", entity: str = "", username: str = "",
                 start: date | None = None, end: date | None = None,
                 sort_by: str = "", sort_dir: str = "desc", col_filters: str = "",
                 page: int = 1, size: int = 20,
                 db: Session = Depends(get_db), user=Depends(RequireModule("Audit"))):
    query = db.query(AuditLog).filter(_NOT_RATE_LIMIT)
    if q:
        like = f"%{q}%"
        query = query.filter((AuditLog.detail.ilike(like)) | (AuditLog.username.ilike(like)) | (AuditLog.entity.ilike(like)))
    if action:
        query = query.filter(AuditLog.action == action)
    if entity:
        query = query.filter(AuditLog.entity == entity)
    if username:
        query = query.filter(AuditLog.username == username)
    if start:
        query = query.filter(ist_day(AuditLog.ts) >= start)
    if end:
        query = query.filter(ist_day(AuditLog.ts) <= end)
    query = apply_column_filters(query, col_filters, AUDIT_SORT_COLUMNS)
    total = query.count()
    if sort_by in AUDIT_SORT_COLUMNS:
        col = sort_expr(AUDIT_SORT_COLUMNS[sort_by])
        query = query.order_by(col.asc(), AuditLog.id) if sort_dir == "asc" else query.order_by(col.desc(), AuditLog.id.desc())
    else:
        query = query.order_by(AuditLog.id.desc())
    rows = query.offset((page - 1) * size).limit(size).all()
    entities = [e[0] for e in db.query(AuditLog.entity).distinct().all() if e[0]]
    # Attach the actor's display name so the trail can be read in either
    # language. `username` is still the authoritative identity and is returned
    # unchanged — the name is presentation only.
    names = {u.username: (u.name, u.name_te)
             for u in db.query(User).filter(User.username.in_({r.username for r in rows if r.username})).all()}
    items = []
    for r in rows:
        d = AuditOut.model_validate(r).model_dump()
        nm = names.get(r.username)
        d["actor_name"], d["actor_name_te"] = (nm[0], nm[1]) if nm else (None, None)
        items.append(d)
    return {"total": total, "page": page, "size": size,
            "items": items, "entities": sorted(entities)}
