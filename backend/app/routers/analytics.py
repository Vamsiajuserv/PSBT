"""Analytics & Graph Trends API - comprehensive analytics for all temple operations."""
from datetime import date, datetime, timedelta
from typing import Literal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, case
from sqlalchemy.orm import Session

from ..helpers import ist_day, ist_today
from ..database import get_db
from ..models import (Booking, Donation, HundiCollection, Auction, Annadanam,
                      WasteSale, Devotee)
from ..security import RequireModule
from .. import money

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
read = RequireModule("Reports")  # Anyone with Reports access can view analytics


def _parse_date(v: str) -> date | None:
    try:
        return datetime.strptime(v, "%Y-%m-%d").date() if v else None
    except ValueError:
        return None


def _as_date(v) -> date:
    """An IST-day value from the DB: a date on Postgres, an ISO string on SQLite."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _period_label(d: date, granularity: str) -> str:
    """Weekly: ISO year + ISO week ("2027-W01" for 1 Jan 2027 that falls in week 1 of
    2027, and "2026-W53" when it still belongs to the last week of 2026), so labels sort
    in time order. Monthly: "YYYY-MM"."""
    if granularity == "weekly":
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    return f"{d.year}-{d.month:02d}"


def _bucket(daily, granularity: str) -> list[dict]:
    """Roll (IST date, count, amount) rows up into weeks or months, in time order."""
    out: dict[str, dict] = {}
    for d, c, a in daily:
        key = _period_label(d, granularity)
        b = out.setdefault(key, {"date": key, "count": 0, "amount": 0.0})
        b["count"] += c
        b["amount"] += a
    return [out[k] for k in sorted(out)]


def _comparison_periods(today: date, period: str):
    """(current_start, current_end, prev_start, prev_end). The current period runs to
    today, so the previous one covers the same number of days from its own start
    (capped at its end) — e.g. 1–9 Dec against 1–9 Nov, not against all of November."""
    if period == "day":
        return today, today, today - timedelta(days=1), today - timedelta(days=1)
    if period == "week":
        current_start = today - timedelta(days=today.weekday())
        prev_start = current_start - timedelta(days=7)
    elif period == "month":
        current_start = today.replace(day=1)
        prev_start = (current_start - timedelta(days=1)).replace(day=1)
    else:  # year
        current_start = today.replace(month=1, day=1)
        prev_start = current_start.replace(year=current_start.year - 1)
    prev_period_end = current_start - timedelta(days=1)
    prev_end = min(prev_start + (today - current_start), prev_period_end)
    return current_start, today, prev_start, prev_end


def _live_filters(model):
    """The money rule every screen shares (app/money.py, QA 2026-12-13 group D) as SQL filters for the
    breakdown / top lists. Date filters are added by the caller."""
    if model is Donation:
        return (money.donation_live(),)
    if model is Annadanam:
        return (Annadanam.voided.isnot(True),)
    if model is HundiCollection:   # money counted only once the committee verified it
        return (HundiCollection.verification_status == "Verified",)
    if model is Auction:   # money counted once paid (2026-11-15)
        return (Auction.status != "Void", Auction.payment_status == "Paid")
    if model is WasteSale:
        return (money.waste_live(),)
    if model is Booking:   # paid, even if cancelled later — as Daily Closing (QA 2026-12-13, 7-4)
        return (Booking.payment_status == "Paid",)
    return ()


# Every money head shown on Analytics (Open Sale too — QA 2026-12-13, 7-5)
METRICS = ("pooja", "donation", "hundi", "auction", "annadanam", "waste", "open_sale")
MetricName = Literal["all", "pooja", "donation", "hundi", "auction", "annadanam", "waste", "open_sale"]


def _range(start: str, end: str):
    s = _parse_date(start) or (ist_today() - timedelta(days=30))
    e = _parse_date(end) or ist_today()
    if s > e:
        s, e = e, s
    return s, e


def _daily(recs, head: str) -> list[tuple[date, int, float]]:
    """(IST day, count, amount) rows of one head, in day order."""
    acc: dict[date, list] = {}
    for r in recs:
        if r.head == head and r.day:
            b = acc.setdefault(r.day, [0, 0.0])
            b[0] += 1
            b[1] += float(r.amount)
    return [(d, c, a) for d, (c, a) in sorted(acc.items())]


def _stats(recs) -> dict:
    """{head: {count, amount}} for every metric."""
    out = {k: {"count": 0, "amount": 0.0} for k in METRICS}
    for r in recs:
        out[r.head]["count"] += 1
        out[r.head]["amount"] += float(r.amount)
    return out


def _previous_range(s: date, e: date) -> tuple[date, date]:
    """The range of the same length just before [s, e] (1–30 Nov → 2–31 Oct)."""
    span = (e - s).days + 1
    return s - timedelta(days=span), s - timedelta(days=1)


@router.get("/trends")
def get_trends(
    metric: MetricName = "all",
    granularity: Literal["daily", "weekly", "monthly"] = "daily",
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Time-series of money collected per head (app/money.py), by IST day; weeks and months are
    bucketed from those IST days."""
    s, e = _range(start, end)
    heads = METRICS if metric == "all" else (metric,)
    recs = money.records(db, s, e, heads)

    def points(head):
        daily = _daily(recs, head)
        if granularity == "daily":
            return [{"date": str(d), "count": c, "amount": a} for d, c, a in daily]
        return _bucket(daily, granularity)

    result = {"range": {"start": str(s), "end": str(e)}, "granularity": granularity, "metric": metric}
    if metric == "all":
        for k in METRICS:
            result[k] = points(k)
    else:
        result["data"] = points(metric)
    return result


@router.get("/breakdown")
def get_breakdown(
    metric: Literal["donation", "pooja", "hundi", "auction", "waste"] = "donation",
    dimension: str = "category",  # category, type, fund, status, plan, mode
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Breakdown of a money head by a dimension — the same money as everywhere else."""
    s, e = _range(start, end)
    result = {"range": {"start": str(s), "end": str(e)}, "metric": metric, "dimension": dimension, "items": []}

    def items(pairs, default):
        agg: dict = {}
        for label, amt in pairs:
            b = agg.setdefault(label or default, [0, 0.0])
            b[0] += 1
            b[1] += amt
        rows = sorted(agg.items(), key=lambda x: -x[1][1])
        total = sum(a for _, (_, a) in rows) or 1
        return [{"label": k, "count": c, "amount": a, "pct": round(a / total * 100, 1)} for k, (c, a) in rows]

    if metric == "donation" and dimension in ("category", "fund", "type", "mode"):
        recs = money.records(db, s, e, ["donation"])
        if dimension in ("category", "fund"):
            result["items"] = items(((r.obj.fund, float(r.amount)) for r in recs), "Uncategorized")
        elif dimension == "type":
            result["items"] = items(((r.obj.donation_type, float(r.amount)) for r in recs), "Cash")
        else:
            result["items"] = items(((money.mode_group(r.mode), float(r.amount)) for r in recs), "Cash")
    elif metric == "pooja" and dimension in ("category", "plan", "pooja"):
        recs = money.records(db, s, e, ["pooja"])
        attr, default = {"category": ("category", "General"), "plan": ("plan_name", "One-Time"),
                         "pooja": ("seva_name", "")}[dimension]
        result["items"] = items(((getattr(r.obj, attr), float(r.amount)) for r in recs), default)
        if dimension == "pooja":
            result["items"] = result["items"][:15]
    elif metric == "hundi" and dimension == "status":
        # every count but the voided ones, by collection date — its CASH part (valuables are not money)
        rows = (db.query(HundiCollection).filter(HundiCollection.collected_on.between(s, e),
                                                 HundiCollection.verification_status != "Voided").all())
        result["items"] = items(((h.verification_status, float(money.hundi_split(h)[0])) for h in rows), "Pending")
    elif metric == "waste" and dimension == "material":
        recs = money.records(db, s, e, ["waste"])
        agg: dict = {}
        for r in recs:
            b = agg.setdefault(r.obj.material, [0, 0.0, 0.0])
            b[0] += 1; b[1] += float(r.amount); b[2] += float(r.obj.weight_kg or 0)
        total = sum(v[1] for v in agg.values()) or 1
        result["items"] = [{"label": m, "count": c, "amount": a, "weight": w, "pct": round(a / total * 100, 1)}
                           for m, (c, a, w) in sorted(agg.items(), key=lambda x: -x[1][1])]

    result["total_count"] = sum(i.get("count", 0) for i in result["items"])
    result["total_amount"] = sum(i.get("amount", 0) for i in result["items"])
    return result


def _growth(current, previous):
    """% change; None when the previous period had nothing (the screen shows "—" / "New")."""
    return money.growth_pct(current, previous)


@router.get("/comparison")
def get_comparison(
    metric: MetricName = "all",
    period: Literal["day", "week", "month", "year"] = "month",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Compare the current period so far with the same days of the previous one."""
    today = ist_today()
    current_start, current_end, prev_start, prev_end = _comparison_periods(today, period)
    heads = METRICS if metric == "all" else (metric,)
    curr_all = _stats(money.records(db, current_start, current_end, heads))
    prev_all = _stats(money.records(db, prev_start, prev_end, heads))

    result = {
        "period": period,
        "current": {"start": str(current_start), "end": str(current_end)},
        "previous": {"start": str(prev_start), "end": str(prev_end)},
        "metrics": {}
    }
    for key in heads:
        curr, prev = curr_all[key], prev_all[key]
        result["metrics"][key] = {
            "current": curr, "previous": prev,
            "growth_count": _growth(curr["count"], prev["count"]),
            "growth_amount": _growth(curr["amount"], prev["amount"]),
        }
    if metric == "all":
        tc = sum(curr_all[k]["amount"] for k in METRICS)
        tp = sum(prev_all[k]["amount"] for k in METRICS)
        result["total"] = {"current_amount": tc, "previous_amount": tp, "growth": _growth(tc, tp)}
    return result


@router.get("/top")
def get_top_performers(
    type: Literal["poojas", "donations", "devotees", "materials"] = "poojas",
    limit: int = Query(10, ge=1, le=50),
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Top performers by money collected in the period."""
    s, e = _range(start, end)
    result = {"range": {"start": str(s), "end": str(e)}, "type": type, "items": []}

    def top(pairs):
        agg: dict = {}
        for key, amt, extra in pairs:
            b = agg.setdefault(key, [0, 0.0, 0.0])
            b[0] += 1; b[1] += amt; b[2] += extra
        return sorted(agg.items(), key=lambda x: -x[1][1])[:limit]

    if type == "poojas":
        rows = top((r.obj.seva_name, float(r.amount), 0) for r in money.records(db, s, e, ["pooja"]))
        result["items"] = [{"rank": i + 1, "name": n, "count": c, "amount": a} for i, (n, (c, a, _)) in enumerate(rows)]
    elif type == "donations":
        rows = top((r.obj.fund or "General", float(r.amount), 0) for r in money.records(db, s, e, ["donation"]))
        result["items"] = [{"rank": i + 1, "name": f, "count": c, "amount": a} for i, (f, (c, a, _)) in enumerate(rows)]
    elif type == "devotees":
        # Top devotees by pooja booking spend in the period
        rows = (db.query(Devotee.name, Devotee.code, func.coalesce(func.sum(Booking.amount), 0))
                .join(Booking, Booking.devotee_id == Devotee.id)
                .filter(*money.booking_filter(s, e))
                .group_by(Devotee.id, Devotee.name, Devotee.code)
                .order_by(func.sum(Booking.amount).desc()).limit(limit).all())
        result["items"] = [{"rank": i + 1, "name": n, "code": c, "amount": float(a)} for i, (n, c, a) in enumerate(rows)]
    elif type == "materials":
        rows = top((r.obj.material, float(r.amount), float(r.obj.weight_kg or 0)) for r in money.records(db, s, e, ["waste"]))
        result["items"] = [{"rank": i + 1, "name": m, "count": c, "amount": a, "weight": w}
                           for i, (m, (c, a, w)) in enumerate(rows)]
    return result


@router.get("/payment-modes")
def get_payment_modes(
    granularity: Literal["daily", "weekly", "monthly"] = "daily",
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Money collected by payment mode — EVERY head (hundi cash counts as Cash) and every mode
    (Cash, Online/UPI, Card, Cheque, Bank Transfer), so the total equals the money total
    (QA 2026-12-13, 7-13). `cash` / `upi` keep the two-way split (upi = everything not cash)."""
    s, e = _range(start, end)
    recs = money.records(db, s, e)
    modes = {m: {"count": 0, "amount": 0.0} for m in money.MODES}
    for r in recs:
        modes[r.group]["count"] += 1
        modes[r.group]["amount"] += float(r.amount)
    total = sum(m["amount"] for m in modes.values())
    cash = modes["Cash"]["amount"]
    upi = total - cash
    pct = lambda v: round(v / total * 100, 1) if total else 0.0
    result = {"range": {"start": str(s), "end": str(e)}, "granularity": granularity, "includes_hundi": True}
    result["summary"] = {
        "cash": {"amount": cash, "pct": pct(cash)},
        "upi": {"amount": upi, "pct": pct(upi)},
        "total": total,
        "modes": [{"mode": m, "count": v["count"], "amount": v["amount"], "pct": pct(v["amount"])}
                  for m, v in modes.items() if v["count"] or v["amount"]],
    }
    days: dict = {}
    for r in recs:
        if not r.day:
            continue
        b = days.setdefault(r.day, {"cash": 0.0, "upi": 0.0})
        b["cash" if r.cash else "upi"] += float(r.amount)
    if granularity == "daily":
        result["trend"] = [{"date": str(d), **v} for d, v in sorted(days.items())]
    else:
        out: dict = {}
        for d, v in sorted(days.items()):
            k = _period_label(d, granularity)
            b = out.setdefault(k, {"date": k, "cash": 0.0, "upi": 0.0})
            b["cash"] += v["cash"]; b["upi"] += v["upi"]
        result["trend"] = [out[k] for k in sorted(out)]
    return result


@router.get("/hundi-funnel")
def get_hundi_funnel(
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Hundi pipeline: Collected → Verified → Deposited, by COLLECTION date (as Daily Closing and the
    hundi register), in CASH — the valuables go to the vault and are given on their own."""
    s, e = _range(start, end)
    rows = (db.query(HundiCollection).filter(HundiCollection.collected_on.between(s, e),
                                             HundiCollection.verification_status != "Voided").all())

    def agg(pred):
        sel = [h for h in rows if pred(h)]
        return {"count": len(sel), "amount": float(sum(money.hundi_split(h)[0] for h in sel))}

    collected = agg(lambda h: True)
    verified = agg(lambda h: h.verification_status == "Verified")
    deposited = agg(lambda h: h.deposit_status == "Deposited")
    return {
        "range": {"start": str(s), "end": str(e)},
        "funnel": {"collected": collected, "verified": verified, "deposited": deposited},
        "pending": {
            "verification": agg(lambda h: h.verification_status == "Pending Verification"),
            "deposit": agg(lambda h: h.verification_status == "Verified" and h.deposit_status != "Deposited"),
        },
        "valuables": money.hundi_valuables(db, s, e),   # ₹ estimate, not money
        "conversion": {
            "collected_to_verified": round(verified["count"] / max(collected["count"], 1) * 100, 1),
            "verified_to_deposited": round(deposited["count"] / max(verified["count"], 1) * 100, 1),
        }
    }


@router.get("/summary")
def get_analytics_summary(
    start: str = "", end: str = "",
    db: Session = Depends(get_db), user=Depends(read)
):
    """Money collected per head for the period (app/money.py — the same figures as Daily Closing and
    Consolidated Summary), each compared with the previous range of the same length (QA 2026-12-13,
    7-11: the tile's amount and its % now cover the same selected range)."""
    s, e = _range(start, end)
    ps, pe = _previous_range(s, e)
    cur = _stats(money.records(db, s, e))
    prev = _stats(money.records(db, ps, pe))
    total_revenue = sum(cur[k]["amount"] for k in METRICS)
    total_transactions = sum(cur[k]["count"] for k in METRICS)
    prev_total = sum(prev[k]["amount"] for k in METRICS)
    metrics = {k: {**cur[k], "previous_amount": prev[k]["amount"], "previous_count": prev[k]["count"],
                   "growth_amount": _growth(cur[k]["amount"], prev[k]["amount"])} for k in METRICS}

    new_devotees = db.query(func.count(Devotee.id)).filter(ist_day(Devotee.created_at) >= s, ist_day(Devotee.created_at) <= e).scalar() or 0

    return {
        "range": {"start": str(s), "end": str(e)},
        "previous": {"start": str(ps), "end": str(pe)},
        "total_revenue": total_revenue,
        "total_transactions": total_transactions,
        "avg_transaction": round(total_revenue / max(total_transactions, 1), 2),
        "previous_revenue": prev_total,
        "growth": _growth(total_revenue, prev_total),
        "new_devotees": int(new_devotees),
        "metrics": metrics,
        "hundi_valuables": money.hundi_valuables(db, s, e),   # ₹ estimate — not in total_revenue
        "revenue_share": {k: round(cur[k]["amount"] / max(total_revenue, 1) * 100, 1) for k in METRICS},
    }
