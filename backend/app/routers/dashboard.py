"""Dashboard stats + reports + audit log."""
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (User, Booking, Donation, HundiCollection, Auction, Annadanam,
                      WasteSale, OpenSale, AuditLog)
from ..schemas import AuditOut
from ..security import RequireModule, RequireRole, get_current_user, log_action, client_ip
from ..helpers import fmt_ist_time, sort_expr, apply_column_filters, validate_pagination
from ..helpers import ist_day, ist_today, enforce_rate_limit, EXPORT_MAX_SIZE

router = APIRouter(prefix="/api", tags=["dashboard"])


def _fmt_fri(d: date) -> str:
    return d.strftime("%d %b %Y (Fri)")


def _recent_friday(today: date) -> date:
    # most recent Friday on/before today (Mon=0 … Fri=4)
    return today - timedelta(days=(today.weekday() - 4) % 7)


# The money dashboard is shown only to Administrator, Accountant and Committee
# (frontend access.js: '' → roles Accountant, Committee). Counter Staff land on Counter,
# Poojari on My Poojas and the Store Manager on Stores Overview, so they never need it.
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
        # Bookings: every PAID booking, even if cancelled later — the same rule as Daily Closing
        # (a cancellation is reversed by its Refund row) (QA 2026-12-13, 7-4)
        if model is Booking:
            return (Booking.payment_status == "Paid",)
        return ()

    single = (s == e)
    range_label = (s.strftime("%d %b %Y") if single
                   else f"{s.strftime('%d %b')} – {e.strftime('%d %b %Y')}")

    # ── Money by head: the one rule Daily Closing and Reports use (app/money.py, QA 2026-12-13 group D):
    # paid bookings; donations without goods; hundi = verified counts' CASH by collection date;
    # auction money paid; annadanam / other sales on the day paid; Open Sale.
    from .. import money
    recs = money.records(db, s, e)
    heads = money.head_totals(recs)
    hv = money.hundi_valuables(db, s, e)
    # "Total Weight (kg)": only sales weighed in kg (a tonne is 1,000 kg) — pieces and bundles are not
    # weight and were added in as kg (QA 2026-12-13, 4-21)
    def _kg(o):
        unit = (getattr(o, "unit", None) or "Kilogram (kg)").lower()
        qty = float(o.weight_kg or 0)
        return qty * 1000 if unit.startswith("tonne") else qty if ("kg" in unit or "kilogram" in unit) else 0.0
    waste_weight = round(sum(_kg(r.obj) for r in recs if r.head == "waste"), 3)
    annadanam_beneficiaries = int(sum(int(r.obj.plates or 0) for r in recs if r.head == "annadanam"))
    H = lambda k: heads[k]

    tiles = {
        "pooja_bookings": {"count": H("pooja")["count"], "amount": H("pooja")["amount"]},
        "donations": {"amount": H("donation")["amount"], "receipts": H("donation")["count"]},
        "hundi": {"count": H("hundi")["count"], "amount": H("hundi")["amount"], "date": range_label,
                  "valuables": hv["amount"]},   # the ₹ estimate of gold / silver — not money, not in any total
        "auction": {"amount": H("auction")["amount"], "date": range_label},
        "annadanam": {"count": H("annadanam")["count"], "beneficiaries": annadanam_beneficiaries},
        "waste": {"count": H("waste")["count"], "amount": H("waste")["amount"], "weight": waste_weight},
    }

    # ── Overview (range totals) ──
    today_overview = [
        {"label": "Pooja Bookings", "count": H("pooja")["count"], "amount": H("pooja")["amount"]},
        {"label": "Donations Received", "count": H("donation")["count"], "amount": H("donation")["amount"]},
        {"label": "Annadanam Sponsors", "count": H("annadanam")["count"], "amount": H("annadanam")["amount"]},
        {"label": "Hundi Collection", "count": H("hundi")["count"], "amount": H("hundi")["amount"]},
        {"label": "Auction Sales", "count": H("auction")["count"], "amount": H("auction")["amount"]},
        {"label": "Other Material Sales", "count": H("waste")["count"], "amount": H("waste")["amount"]},
        {"label": "Open Sale (Stores)", "count": H("open_sale")["count"], "amount": H("open_sale")["amount"]},
    ]
    money_total = {"count": sum(h["count"] for h in heads.values()),
                   "amount": float(sum(r.amount for r in recs))}
    hundi_valuables = {"label": "Hundi valuables (est.)", "count": hv["count"], "amount": hv["amount"]}

    # ── Bookings bar chart across the range (daily buckets; capped for readability) ──
    bucket_days = [s + timedelta(days=i) for i in range(span)]
    if len(bucket_days) > 31:
        bucket_days = bucket_days[-31:]          # show the most recent 31 days of the range
    lbl_fmt = "%a %d %b" if span <= 10 else "%d %b"
    days = []
    for dd in bucket_days:
        c = db.query(func.count(Booking.id)).filter(ist_day(Booking.created_at) == dd, *_live(Booking)).scalar() or 0
        days.append({"label": dd.strftime(lbl_fmt), "count": int(c)})
    this_period = H("pooja")["count"]
    # like with like: paid bookings in both periods (and in the daily bars)
    prev_period = int(db.query(func.count(Booking.id)).filter(
        ist_day(Booking.created_at) >= prev_start, ist_day(Booking.created_at) <= prev_end,
        *_live(Booking)).scalar() or 0)
    # nothing to compare with → None (the screen shows "—" / "New"), never a fake 0% (QA 2026-12-13, 7-21)
    change = money.growth_pct(this_period, prev_period)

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
    cat = {}
    for r in recs:
        if r.head == "donation":
            cat[r.obj.fund] = cat.get(r.obj.fund, 0.0) + float(r.amount)
    cat_rows = sorted(cat.items(), key=lambda x: -x[1])
    cat_total = float(sum(a for _, a in cat_rows)) or 0.0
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
    # The upcoming-festival line (Festival Master) and the almanac review lines (Pournami & Festivals)
    # were removed with those screens (2026-12-10): seasons are set in Pooja Master, and every
    # Pournami / festival day the almanac engine computes is published without a review.

    return {
        "range": {"start": s.isoformat(), "end": e.isoformat(), "label": range_label, "single": single},
        "tiles": tiles,
        "today_overview": today_overview,
        "money_total": money_total,
        "hundi_valuables": hundi_valuables,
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

    from .. import money
    heads = money.head_totals(money.records(db, start, end, ["pooja", "donation", "hundi", "annadanam"]))
    return {
        "range": {"start": str(start), "end": str(end)},
        "pooja_collection": heads["pooja"]["amount"],
        "donation_collection": heads["donation"]["amount"],
        "hundi_collection": heads["hundi"]["amount"],          # the cash part only — valuables are not money
        "annadanam_amount": heads["annadanam"]["amount"],
        "donation_80g_count": db.query(func.count(Donation.id)).filter(
            Donation.g80.is_(True), money.donation_live(), ist_day(Donation.created_at).between(start, end)).scalar() or 0,
        "bookings_count": heads["pooja"]["count"],
    }


# RATE_LIMIT rows are internal request counters for the rate limiter (helpers.enforce_rate_limit),
# not user activity — keep them out of the Audit Trail.
_NOT_RATE_LIMIT = AuditLog.action != "RATE_LIMIT"


# The lists / reports that can be downloaded or printed (the screens send these English names). Anything
# else is refused, so the Audit Trail holds only real downloads (QA 2026-12-13, 7-19).
EXPORT_SCREENS = frozenset({
    "Donation Register", "Hundi Collection Register", "Auction Register", "Annadanam Register",
    "Other Material Sales Register", "Pooja History", "Pooja Queue Report", "Pooja Performance Report",
    "Stores Day Closing", "Consumable Stock", "Consumable Stock — Expiry", "Consumable Item History",
    "Consumables History", "Report", "Audit Trail",
})
EXPORT_FORMATS = ("Excel", "PDF", "Print", "CSV")
MAX_EXPORT_RECORDS = 1_000_000


def export_screens() -> frozenset:
    """Known register screens + every report on Reports / Stores → Stock Reports."""
    from .reports import CATALOG
    from ..stock_reports import ALL_REPORTS
    return EXPORT_SCREENS | {r for g in CATALOG for r in g["reports"]} | set(ALL_REPORTS)


@router.post("/audit/export")
def record_export(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Every Download / Print of a list is recorded in the Audit Trail — who took what, with which
    filters and how many records (client, 2026-11-26): "Ravi · Donation Register · Excel · All dates
    · 2,345 records". Always under the caller's own login; only known screens and formats, sane sizes,
    at most 60 a minute per user (QA 2026-12-13, 7-19)."""
    screen = str(body.get("screen") or "").strip()
    if not screen:
        raise HTTPException(422, "Say which list was downloaded.")
    if screen not in export_screens():
        raise HTTPException(422, "This is not a list that can be downloaded.")
    fmt = str(body.get("format") or "").strip() or "Excel"
    if fmt not in EXPORT_FORMATS:
        raise HTTPException(422, "Download format must be Excel, PDF, Print or CSV.")
    summary = str(body.get("summary") or "").strip()[:600] or "All dates"   # bounded, as the audit column
    try:
        records = int(body.get("records") or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, "The record count must be a whole number.")
    if not 0 <= records <= MAX_EXPORT_RECORDS:
        raise HTTPException(422, "The record count must be a whole number.")
    enforce_rate_limit(db, f"audit_export:{user.username}", limit=60, window_minutes=1, ip=client_ip(request))
    log_action(db, username=user.username, action="EXPORT", entity=screen,
               detail=f"{fmt} · {summary} · {records} record(s)", ip=client_ip(request))
    return {"ok": True}


@router.get("/audit", response_model=list[AuditOut])
def audit(limit: int = Query(100, ge=1, le=EXPORT_MAX_SIZE), db: Session = Depends(get_db),
          user=Depends(RequireModule("Audit"))):
    # -1 was a 500 and 1000000 read every row (AUD-1.08, 2026-12-15): 1 … 10000, like every export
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
    page, size = validate_pagination(page, size)   # page 0 / negative was a 500 (QA 2026-12-13, 1-1)
    if start and end and start > end:              # was a silent empty list (QA 2026-12-13, 1-22)
        raise HTTPException(422, "The To date cannot be before the From date.")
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
