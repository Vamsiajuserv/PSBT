"""Reports — generate tabular reports across all temple activities (doc §Reports)."""
from collections import OrderedDict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (Booking, Donation, HundiCollection, Auction, Annadanam, WasteSale, OpenSale,
                      Festival, Devotee, PoojaPlan, Pooja, Refund, BookingPerformance)
from ..security import RequireModule, client_ip
from ..helpers import mask_pan, enforce_rate_limit, fmt_ist_datetime
from ..helpers import ist_day, ist_paid_day, ist_date_of, ist_today

router = APIRouter(prefix="/api/reports", tags=["reports"])
read = RequireModule("Reports")

# Report row limits to prevent OOM with large datasets
MAX_REPORT_ROWS = 10000  # Maximum rows per report
MAX_DATE_RANGE_DAYS = 366  # Maximum date range for reports (1 year)


def _to_decimal(val) -> Decimal:
    """Convert a value to Decimal for precise financial calculations.
    Handles None, Decimal, float, int, and string inputs."""
    if val is None:
        return Decimal(0)
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except (TypeError, ValueError):
        return Decimal(0)


def _to_money(val) -> float:
    """Convert to money value (2 decimal places) for JSON serialization.
    Uses Decimal internally for precision, then rounds to float for output."""
    d = _to_decimal(val).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return float(d)

# Report catalog — 4 consolidated categories for cleaner UI
CATALOG = [
    {"key": "pooja", "label": "Pooja Reports", "reports": [
        "Daily Pooja Summary",
        "Pooja Booking Register",
        "Pooja-wise Collection",
        "Plan-wise Collection",
        "Poojari Performance",
        "Lifetime/Yearly Register",
        "Scheduled Poojas",
        "Cancelled Bookings Report",
    ]},
    {"key": "donation", "label": "Donation Reports", "reports": [
        "Daily Donation Summary",
        "Donation Register",
        "Category-wise Donations",
        "80G Donations Report",
        "Annadanam Register",
        "Annadanam Summary",
        "Top Donors Report",
    ]},
    {"key": "collection", "label": "Collection Reports", "reports": [
        "Hundi Collection Register",
        "Hundi Bank Deposits",
        "Auction Summary",
        "Auction Register",
        "Other Sales Register",
        "Other Sales Summary",
    ]},
    {"key": "general", "label": "General Reports", "reports": [
        "Daily Cash Collection",
        "Consolidated Summary",
        "Receipt Register",
        "Festival Collection",
        "Monthly Trends",
        "Payment Mode Analysis",
    ]},
    # Stock reports (2026-12-12, app/stock_reports.py) — the same ones as Stores → Stock Reports
    {"key": "stores", "label": "Stores Reports", "reports": [
        "Stock Summary", "Where the Pieces Are", "Pieces Received Register", "Pieces Sold Register",
        "Write-off Register", "Items Lent Out Register", "Stock Value by Location",
        "Consumable Summary", "Consumable Use Register", "Consumables Received Register",
        "Expiry & Write-off Register", "Low Stock Report",
    ]},
]

M = lambda k, label: {"key": k, "label": label, "type": "money"}
N = lambda k, label: {"key": k, "label": label, "type": "num"}
T = lambda k, label: {"key": k, "label": label, "type": "text"}


@router.get("/catalog")
def catalog(user=Depends(read)):
    return {"categories": CATALOG}


def _stamp(model):
    """The IST day a record belongs to. Annadanam / Other sales paid_at is IST clock time; an
    auction's paid_at and every created_at are UTC (2026-11-15)."""
    if model in (Annadanam, WasteSale):
        return ist_paid_day(model.paid_at, model.created_at)
    if hasattr(model, "paid_at"):
        return ist_day(func.coalesce(model.paid_at, model.created_at))
    return ist_day(model.created_at)


def _daily_summary(db, model, amount_attr, start, end, mode_attr=None, cash_val="Cash", count_persons=None):
    """Group records by date with amount + cash/UPI split."""
    stamp = _stamp(model)
    rows = db.query(model).filter(stamp.between(start, end), *_live_cond(model)).all()
    buckets = OrderedDict()
    for r in sorted(rows, key=lambda x: (getattr(x, "paid_at", None) or x.created_at)):
        d = (getattr(r, "paid_at", None) or r.created_at).date()
        b = buckets.setdefault(d, {"count": 0, "persons": 0, "amount": 0.0, "cash": 0.0, "upi": 0.0})
        amt = float(getattr(r, amount_attr) or 0)
        b["count"] += 1
        if count_persons:
            b["persons"] += int(getattr(r, count_persons) or 0)
        b["amount"] += amt
        is_cash = (getattr(r, mode_attr, None) == cash_val) if mode_attr else True
        b["cash" if is_cash else "upi"] += amt
    return buckets


def rep_daily(db, model, amount_attr, start, end, mode_attr, label, subtitle, persons=False, count_label=None):
    """Day-wise summary. `count_label` names what the count column counts — each
    report passes its own (donations are not bookings); the screen, PDF and Excel
    all take their headers from here."""
    buckets = _daily_summary(db, model, amount_attr, start, end, mode_attr, count_persons=("plates" if persons else None))
    cols = [T("date", "Date"), N("count", count_label or ("No. of Records" if persons else "No. of Bookings"))]
    if persons:
        cols.append(N("persons", "Persons"))
    cols += [M("amount", "Collection Amount (₹)"), M("cash", "Cash (₹)"), M("upi", "Online (₹)")]
    rows, tot = [], {"count": 0, "persons": 0, "amount": 0.0, "cash": 0.0, "upi": 0.0}
    for d, b in buckets.items():
        rows.append({"date": d.strftime("%d %b %Y"), **b})
        for k in tot:
            tot[k] += b.get(k, 0)
    total = {"date": "Total", "count": tot["count"], "persons": tot["persons"],
             "amount": tot["amount"], "cash": tot["cash"], "upi": tot["upi"]}
    return {"title": label, "subtitle": subtitle, "columns": cols, "rows": rows, "total": total}


def auction_receipts(db, start, end):
    from .misc import auction_receipts as _rc
    return _rc(db, start, end)


def hundi_cash(h):
    from .misc import hundi_cash as _cash
    return _cash(h)


def _live_cond(model):
    """Filter conditions that exclude soft-voided / non-collected records from reports."""
    if model is Donation:
        return (Donation.voided.isnot(True),)
    if model is Annadanam:
        return (Annadanam.voided.isnot(True),)
    if model is Auction:
        return (Auction.status != "Void",)
    if model is WasteSale:
        return (WasteSale.status != "Void",)
    if model is HundiCollection:   # the register lists every status except counts voided by mistake
        return (HundiCollection.verification_status != "Voided",)
    return ()


def _range(model, start, end, db, limit=MAX_REPORT_ROWS):
    """Query model records within date range with limit to prevent OOM."""
    stamp = _stamp(model)
    return (db.query(model).filter(stamp.between(start, end), *_live_cond(model))
            .order_by(model.id.desc()).limit(limit).all())


# ── Pooja booking money: one rule, shared with Daily Closing ─────────────────
# A booking's money counts as collected when payment was received (Paid), on the
# booking's created date — even if the booking was cancelled later. A later
# cancellation is not erased from the day it was collected; the money paid back
# is a Refund row, reported in its own column on the refund date. This is exactly
# how Daily Closing builds its "Pooja Bookings" head, so the pooja reports and the
# closing figures agree. Unpaid (Pending/Failed) bookings are never income.
def _paid_bookings(db, start, end, limit=MAX_REPORT_ROWS):
    return (db.query(Booking)
            .filter(ist_day(Booking.created_at).between(start, end), Booking.payment_status == "Paid")
            .order_by(Booking.id.desc()).limit(limit).all())


def _paid_booking_filter(start, end):
    return (ist_day(Booking.created_at).between(start, end), Booking.payment_status == "Paid")


def _booking_refunds(db, start, end):
    """Booking refunds paid out in [start, end] (by refund date, as Daily Closing
    does), as (refund, booking) pairs; booking is None if it no longer exists."""
    refunds = (db.query(Refund)
               .filter(Refund.entity_type == "Booking", Refund.refund_date.between(start, end)).all())
    ids = {r.entity_id for r in refunds if r.entity_id}
    bmap = {b.id: b for b in db.query(Booking).filter(Booking.id.in_(ids)).all()} if ids else {}
    return [(r, bmap.get(r.entity_id)) for r in refunds]


_DELETED_BOOKING = SimpleNamespace(seva_name="(Deleted booking)", plan_name="(Deleted booking)", category=None)


def _is_cash(mode) -> bool:
    """Cash unless a digital mode is named — the same rule as Daily Closing."""
    return (mode or "Cash").strip().lower() == "cash"


def _open_sales(db, start, end):
    """Open Sale (Stores) receipts in [start, end] — same day rule as Daily Closing."""
    return db.query(OpenSale).filter(ist_day(OpenSale.sold_at).between(start, end)).order_by(OpenSale.id).all()


def mode_label(mode) -> str:
    """Display name for a stored payment mode: UPI / QR Code payments read as "Online"."""
    mode = mode or "Cash"
    return "Online" if mode in ("UPI", "UPI/QR Code") else mode


def _collection_rows(db, start, end, key_of, base_of):
    """Group paid bookings + their refunds by key_of(booking) into rows carrying
    count / completed / cancelled / amount / refunds / net."""
    agg = OrderedDict()

    def row(b):
        k = key_of(b)
        return agg.setdefault(k, {**base_of(b), "count": 0, "completed": 0, "cancelled": 0,
                                  "amount": 0.0, "refunds": 0.0})
    for b in _paid_bookings(db, start, end):
        a = row(b)
        a["count"] += 1
        a["amount"] += float(b.amount or 0)
        if b.status == "Completed":
            a["completed"] += 1
        elif b.status == "Cancelled":
            a["cancelled"] += 1
    for rf, b in _booking_refunds(db, start, end):
        # Refunds of bookings removed by older versions (now bookings are only
        # voided) still left the drawer — keep them in the totals, on their own row.
        row(b if b is not None else _DELETED_BOOKING)["refunds"] += float(rf.amount or 0)
    return [{**a, "net": a["amount"] - a["refunds"]} for a in agg.values()]


def _sum_total(rows, label_key, label, keys):
    t = {k: "" for k in (rows[0].keys() if rows else [label_key])}
    t[label_key] = label
    for k in keys:
        t[k] = sum(r[k] for r in rows)
    return t


def _goods_value(d) -> float:
    """The value a devotee stated for goods (gold / silver too — client, 2026-11-20): shown in its
    own column, never added to the cash Amount. 0 for cash and for goods without one."""
    return float(d.est_value or 0) if d.donation_type == "Material" else 0.0


def generate(report, start, end, db):
    # ══════════════════════════════════════════════════════════════════════════
    # POOJA REPORTS
    # ══════════════════════════════════════════════════════════════════════════

    if report == "Daily Pooja Summary":
        days = OrderedDict()

        def day(d):
            return days.setdefault(d, {"count": 0, "completed": 0, "cancelled": 0,
                                       "cash": 0.0, "upi": 0.0, "amount": 0.0, "refunds": 0.0})
        for b in _paid_bookings(db, start, end):
            if not b.created_at:
                continue
            r, amt = day(ist_date_of(b.created_at)), float(b.amount or 0)
            r["count"] += 1
            r["amount"] += amt
            r["cash" if _is_cash(b.payment_method) else "upi"] += amt
            if b.status == "Completed":
                r["completed"] += 1
            elif b.status == "Cancelled":
                r["cancelled"] += 1
        for rf, _b in _booking_refunds(db, start, end):
            day(rf.refund_date)["refunds"] += float(rf.amount or 0)
        rows = [{"date": d.strftime("%d %b %Y"), **v, "net": v["amount"] - v["refunds"]}
                for d, v in sorted(days.items())]
        return {
            "title": "Daily Pooja Summary",
            "subtitle": "Day-wise paid pooja bookings (cash / online), refunds paid out and net collection — matches Daily Closing.",
            "columns": [
                T("date", "Date"), N("count", "Paid Bookings"), N("completed", "Completed"),
                N("cancelled", "Cancelled"), M("cash", "Cash (₹)"), M("upi", "Online (₹)"),
                M("amount", "Collected (₹)"), M("refunds", "Refunds (₹)"), M("net", "Net (₹)"),
            ],
            "rows": rows,
            "total": _sum_total(rows, "date", "Total", ["count", "completed", "cancelled", "cash", "upi",
                                                         "amount", "refunds", "net"]),
        }

    if report == "Pooja Booking Register":
        rows = _paid_bookings(db, start, end)
        data = []
        for b in rows:
            mode = b.payment_method or "Cash"
            amt = float(b.amount or 0)
            data.append({
                "receipt": b.receipt_no or "-",
                "ticket": b.ticket_no or "-",
                "date": fmt_ist_datetime(b.created_at),
                "devotee": b.devotee_name or "-",
                "mobile": b.mobile or "-",
                "pooja": b.seva_name or "-",
                "plan": b.plan_name or "-",
                "scheduled": b.scheduled_date.strftime("%d %b %Y") if b.scheduled_date else "-",
                "slot": b.time_slot or "-",
                "poojari": b.poojari_name or "-",
                "mode": mode_label(mode),
                "txn_ref": b.payment_ref or "-",
                "amount": amt,
                "status": b.status or "-",
            })
        total = {
            "receipt": "Total", "ticket": "", "date": "", "devotee": "", "mobile": "",
            "pooja": "", "plan": "", "scheduled": "", "slot": "", "poojari": "",
            "mode": "", "txn_ref": "", "amount": sum(r["amount"] for r in data), "status": "",
        }
        return {
            "title": "Pooja Booking Register",
            "subtitle": "Paid bookings (receipts issued) with devotee, schedule and payment details. Cancelled bookings stay listed; their refunds are in the Cancelled Bookings Report.",
            "columns": [
                T("receipt", "Receipt#"), T("ticket", "Ticket#"), T("date", "Date/Time"),
                T("devotee", "Devotee"), T("mobile", "Mobile"), T("pooja", "Pooja"),
                T("plan", "Plan"), T("scheduled", "Scheduled"), T("slot", "Slot"),
                T("poojari", "Poojari"), T("mode", "Mode"), T("txn_ref", "UTR"),
                M("amount", "Amount (₹)"), T("status", "Status"),
            ],
            "rows": data, "total": total,
        }

    if report == "Pooja-wise Collection":
        data = _collection_rows(db, start, end, key_of=lambda b: b.seva_name or "Unknown",
                                base_of=lambda b: {"pooja": b.seva_name or "Unknown", "category": b.category or "-"})
        return {
            "title": "Pooja-wise Collection",
            "subtitle": "Paid bookings and collection per pooja; refunds paid out in the period are shown separately.",
            "columns": [T("pooja", "Pooja Name"), T("category", "Category"), N("count", "Paid Bookings"),
                        N("completed", "Completed"), N("cancelled", "Cancelled"), M("amount", "Collected (₹)"),
                        M("refunds", "Refunds (₹)"), M("net", "Net (₹)")],
            "rows": data,
            "total": _sum_total(data, "pooja", "Total", ["count", "completed", "cancelled", "amount", "refunds", "net"]),
        }

    if report == "Plan-wise Collection":
        data = _collection_rows(db, start, end, key_of=lambda b: b.plan_name or "Unknown",
                                base_of=lambda b: {"plan": b.plan_name or "Unknown"})
        return {
            "title": "Plan-wise Collection",
            "subtitle": "Paid bookings and collection per plan type (Daily/Monthly/Yearly/Lifetime); refunds shown separately.",
            "columns": [T("plan", "Plan Name"), N("count", "Paid Bookings"), N("cancelled", "Cancelled"),
                        M("amount", "Collected (₹)"), M("refunds", "Refunds (₹)"), M("net", "Net (₹)")],
            "rows": data,
            "total": _sum_total(data, "plan", "Total", ["count", "cancelled", "amount", "refunds", "net"]),
        }

    if report == "Poojari Performance":
        rows = _paid_bookings(db, start, end)
        agg = OrderedDict()
        blank = lambda key: {"poojari": key, "assigned": 0, "performed": 0, "completed": 0, "pending": 0, "amount": 0.0}
        for b in rows:
            if not b.poojari_name or b.status == "Cancelled":
                continue
            key = b.poojari_name
            a = agg.setdefault(key, blank(key))
            a["assigned"] += 1
            a["amount"] += float(b.amount or 0)
            if b.status == "Completed":
                a["completed"] += 1
            elif b.status not in ("Cancelled",):
                a["pending"] += 1
        # Actual work: performances recorded in the period, credited to whoever
        # performed them (which may differ from the assigned poojari when covering).
        performed = (db.query(BookingPerformance.poojari_name, func.count(BookingPerformance.id))
                     .filter(BookingPerformance.performed_on.between(start, end),
                             BookingPerformance.poojari_name.isnot(None))
                     .group_by(BookingPerformance.poojari_name).all())
        for name, cnt in performed:
            agg.setdefault(name, blank(name))["performed"] = cnt
        data = list(agg.values())
        total = {"poojari": "Total", "assigned": sum(r["assigned"] for r in data),
                 "performed": sum(r["performed"] for r in data),
                 "completed": sum(r["completed"] for r in data), "pending": sum(r["pending"] for r in data),
                 "amount": sum(r["amount"] for r in data)}
        return {
            "title": "Poojari Performance",
            "subtitle": "Bookings assigned to each poojari, and poojas they actually performed in the period.",
            "columns": [T("poojari", "Poojari"), N("assigned", "Assigned"), N("performed", "Performed"),
                        N("completed", "Completed"), N("pending", "Pending"), M("amount", "Total Amount (₹)")],
            "rows": data, "total": total
        }

    if report == "Scheduled Poojas":
        from datetime import timedelta
        # Show upcoming 30 days by default, or use provided range
        rows = (db.query(Booking)
                .filter(Booking.scheduled_date.between(start, end), Booking.status != "Cancelled")
                .order_by(Booking.scheduled_date, Booking.time_slot).all())
        data = [{
            "date": b.scheduled_date.strftime("%d %b %Y") if b.scheduled_date else "-",
            "slot": b.time_slot or "-",
            "pooja": b.seva_name or "-",
            "devotee": b.devotee_name or "-",
            "mobile": b.mobile or "-",
            "poojari": b.poojari_name or "-",
            "status": b.status or "-",
        } for b in rows]
        return {
            "title": "Scheduled Poojas",
            "subtitle": "Upcoming scheduled poojas for the selected period.",
            "columns": [T("date", "Date"), T("slot", "Slot"), T("pooja", "Pooja"), T("devotee", "Devotee"),
                        T("mobile", "Mobile"), T("poojari", "Poojari"), T("status", "Status")],
            "rows": data, "total": None
        }

    if report == "Cancelled Bookings Report":
        rows = (db.query(Booking)
                .filter(ist_day(Booking.created_at).between(start, end), Booking.status == "Cancelled")
                .order_by(Booking.id.desc()).all())
        ids = [b.id for b in rows]
        refunded = {}
        if ids:
            for rf in db.query(Refund).filter(Refund.entity_type == "Booking", Refund.entity_id.in_(ids)).all():
                refunded[rf.entity_id] = refunded.get(rf.entity_id, 0.0) + float(rf.amount or 0)
        data = [{
            "ticket": b.ticket_no or b.booking_code or "-",
            "date": b.created_at.strftime("%d %b %Y") if b.created_at else "-",
            "devotee": b.devotee_name or "-",
            "pooja": b.seva_name or "-",
            "payment": b.payment_status or "-",
            "amount": float(b.amount or 0) if b.payment_status == "Paid" else 0.0,
            "refunded": refunded.get(b.id, 0.0),
            "retained": (float(b.amount or 0) - refunded.get(b.id, 0.0)) if b.payment_status == "Paid" else 0.0,
            "cancelled_by": b.created_by or "-",
        } for b in rows]
        total = {"ticket": "Total", "date": "", "devotee": "", "pooja": "", "payment": "",
                 "amount": sum(r["amount"] for r in data), "refunded": sum(r["refunded"] for r in data),
                 "retained": sum(r["retained"] for r in data), "cancelled_by": ""}
        return {
            "title": "Cancelled Bookings Report",
            "subtitle": "Cancelled bookings with the amount collected, refunded and retained (unpaid bookings collected nothing).",
            "columns": [T("ticket", "Ticket#"), T("date", "Booking Date"), T("devotee", "Devotee"),
                        T("pooja", "Pooja"), T("payment", "Payment"), M("amount", "Collected (₹)"),
                        M("refunded", "Refunded (₹)"), M("retained", "Retained (₹)"),
                        T("cancelled_by", "Booked By")],
            "rows": data, "total": total
        }
    # ══════════════════════════════════════════════════════════════════════════
    # DONATION REPORTS
    # ══════════════════════════════════════════════════════════════════════════

    if report == "Daily Donation Summary":
        return rep_daily(db, Donation, "amount", start, end, "mode",
                         "Daily Donation Summary", "Day-wise donation collection for the selected period.",
                         count_label="No. of Donations")

    if report == "Donation Register":
        rows = _range(Donation, start, end, db)
        data = [{
            "receipt": d.receipt_no or "-",
            "date": (d.donated_on or ist_date_of(d.created_at)).strftime("%d %b %Y"),
            "donor": d.donor_name or "-",
            "mobile": d.mobile or "-",
            "category": d.fund or "-",
            "notes": d.notes or "-",
            "amount": float(d.amount or 0),
            "est_value": _goods_value(d),
            "mode": mode_label(d.mode),
            "txn_ref": d.txn_ref or "-",
            "g80": "Yes" if d.g80 else "No",
        } for d in rows]
        total = {"receipt": "Total", "date": "", "donor": "", "mobile": "", "category": "",
                 "notes": "", "amount": sum(r["amount"] for r in data),
                 "est_value": sum(r["est_value"] for r in data), "mode": "", "txn_ref": "", "g80": ""}
        return {
            "title": "Donation Register",
            "subtitle": "Complete donation ledger with donor details and payment info.",
            "columns": [
                T("receipt", "Receipt#"), T("date", "Date"), T("donor", "Donor"), T("mobile", "Mobile"),
                T("category", "Category"), T("notes", "Notes"), M("amount", "Amount (₹)"),
                M("est_value", "Goods value (₹)"), T("mode", "Mode"), T("txn_ref", "UTR"), T("g80", "80G")
            ],
            "rows": data, "total": total
        }

    if report == "Category-wise Donations":
        rows = _range(Donation, start, end, db)
        agg = OrderedDict()
        for d in rows:
            key = d.fund or "General"
            a = agg.setdefault(key, {"category": key, "count": 0, "amount": 0.0, "est_value": 0.0})
            a["count"] += 1
            a["amount"] += float(d.amount or 0)
            a["est_value"] += _goods_value(d)
        data = list(agg.values())
        total = {"category": "Total", "count": sum(r["count"] for r in data), "amount": sum(r["amount"] for r in data),
                 "est_value": sum(r["est_value"] for r in data)}
        return {
            "title": "Category-wise Donations",
            "subtitle": "Donations grouped by fund/category.",
            "columns": [T("category", "Category"), N("count", "Donations"), M("amount", "Amount (₹)"),
                        M("est_value", "Goods value (₹)")],
            "rows": data, "total": total
        }

    if report == "80G Donations Report":
        rows = [d for d in _range(Donation, start, end, db) if d.g80]
        data = [{
            "receipt": d.receipt_no or "-",
            "date": (d.donated_on or ist_date_of(d.created_at)).strftime("%d %b %Y"),
            "donor": d.donor_name or "-",
            # Phase 1 Security (PRIV-001): Mask PAN in reports
            "pan": mask_pan(d.pan) or "-",
            "address": d.address or "-",
            "amount": float(d.amount or 0),
        } for d in rows]
        total = {"receipt": "Total", "date": "", "donor": "", "pan": "", "address": "",
                 "amount": sum(r["amount"] for r in data)}
        return {
            "title": "80G Donations Report",
            "subtitle": "Tax-deductible donations eligible for 80G certificate.",
            "columns": [T("receipt", "Receipt#"), T("date", "Date"), T("donor", "Donor"),
                        T("pan", "PAN"), T("address", "Address"), M("amount", "Amount (₹)")],
            "rows": data, "total": total
        }

    if report == "Annadanam Register":
        rows = _range(Annadanam, start, end, db)
        data = [{
            "receipt": a.code or "-",
            "date": ((a.paid_at or a.created_at).date()).strftime("%d %b %Y"),
            "sponsor": a.donor or "-",
            "mobile": a.mobile or "-",
            "persons": a.plates or 0,
            "amount": float(a.amount or 0),
            "mode": mode_label(a.mode),
            "occasion": a.occasion or "-",
        } for a in rows]
        total = {"receipt": "Total", "date": "", "sponsor": "", "mobile": "",
                 "persons": sum(r["persons"] for r in data), "amount": sum(r["amount"] for r in data),
                 "mode": "", "occasion": ""}
        return {
            "title": "Annadanam Register",
            "subtitle": "Food sponsorship details with person count.",
            "columns": [T("receipt", "Receipt#"), T("date", "Date"), T("sponsor", "Sponsor"),
                        T("mobile", "Mobile"), N("persons", "Persons"), M("amount", "Amount (₹)"),
                        T("mode", "Mode"), T("occasion", "Occasion")],
            "rows": data, "total": total
        }

    if report == "Annadanam Summary":
        return rep_daily(db, Annadanam, "amount", start, end, "mode",
                         "Annadanam Summary", "Day-wise annadanam sponsorship summary.", persons=True)

    if report == "Top Donors Report":
        # Aggregate donations by donor
        rows = _range(Donation, start, end, db)
        agg = {}
        for d in rows:
            key = (d.donor_name or "Anonymous", d.mobile or "")
            a = agg.setdefault(key, {"donor": d.donor_name or "Anonymous", "mobile": d.mobile or "-",
                                     "count": 0, "amount": 0.0, "last_date": None})
            a["count"] += 1
            a["amount"] += float(d.amount or 0)
            dt = d.donated_on or (ist_date_of(d.created_at) if d.created_at else None)
            if dt and (not a["last_date"] or dt > a["last_date"]):
                a["last_date"] = dt
        data = sorted(agg.values(), key=lambda x: x["amount"], reverse=True)[:50]  # Top 50
        for r in data:
            r["last_date"] = r["last_date"].strftime("%d %b %Y") if r["last_date"] else "-"
        total = {"donor": "Total", "mobile": "", "count": sum(r["count"] for r in data),
                 "amount": sum(r["amount"] for r in data), "last_date": ""}
        return {
            "title": "Top Donors Report",
            "subtitle": "Top 50 donors by total contribution.",
            "columns": [T("donor", "Donor"), T("mobile", "Mobile"), N("count", "Donations"),
                        M("amount", "Total Amount (₹)"), T("last_date", "Last Donation")],
            "rows": data, "total": total
        }

    if report == "Lifetime/Yearly Register":
        # Derive from the configured Life Long / Yearly plan validity
        ll_ids = [pid for (pid,) in db.query(PoojaPlan.id).filter(
            PoojaPlan.validity_type.in_(["Life Long", "Yearly", "Year"])
        ).all()]
        rows = []
        if ll_ids:
            bks = (db.query(Booking).filter(Booking.plan_id.in_(ll_ids), *_paid_booking_filter(start, end))
                   .order_by(Booking.id.desc()).all())
            dev_ids = [b.devotee_id for b in bks if b.devotee_id]
            devmap = {d.id: d for d in db.query(Devotee).filter(Devotee.id.in_(dev_ids)).all()} if dev_ids else {}
            for b in bks:
                dv = devmap.get(b.devotee_id)
                rows.append({
                    "code": b.booking_code or "-",
                    "devotee": b.devotee_name or "-",
                    "mobile": b.mobile or (dv.mobile if dv else "-") or "-",
                    "pooja": b.seva_name or "-",
                    "plan": b.plan_name or "-",
                    "gothram": (dv.gothram if dv else None) or "-",
                    "nakshatram": (dv.nakshatram if dv else None) or "-",
                    "registered": b.created_at.strftime("%d %b %Y") if b.created_at else "-",
                    "valid_until": b.valid_until.strftime("%d %b %Y") if b.valid_until else "Lifetime",
                    "amount": float(b.amount or 0),
                    "status": b.status or "-",
                })
        total = {"code": "Total", "devotee": "", "mobile": "", "pooja": "", "plan": "",
                 "gothram": "", "nakshatram": "", "registered": "", "valid_until": "",
                 "amount": sum(r["amount"] for r in rows), "status": ""}
        return {
            "title": "Lifetime/Yearly Register",
            "subtitle": "Devotees enrolled in long-term validity poojas.",
            "columns": [
                T("code", "Booking ID"), T("devotee", "Devotee"), T("mobile", "Mobile"),
                T("pooja", "Pooja"), T("plan", "Plan"), T("gothram", "Gothram"),
                T("nakshatram", "Nakshatram"), T("registered", "Registered On"),
                T("valid_until", "Valid Until"), M("amount", "Amount (₹)"), T("status", "Status")
            ],
            "rows": rows, "total": total
        }

    # ══════════════════════════════════════════════════════════════════════════
    # COLLECTION REPORTS
    # ══════════════════════════════════════════════════════════════════════════

    if report == "Hundi Collection Register":
        rows = _range(HundiCollection, start, end, db)
        data = [{
            "code": h.code or "-",
            "date": (h.collected_on or ist_date_of(h.created_at)).strftime("%d %b %Y"),
            "amount": float(h.counted_amount or 0),
            "verified_by": h.verified_by or "-",
            "verification": h.verification_status or "-",
            "deposit": h.deposit_status or "-",
        } for h in rows]
        total = {"code": "Total", "date": "", "amount": sum(r["amount"] for r in data),
                 "verified_by": "", "verification": "", "deposit": ""}
        return {
            "title": "Hundi Collection Register",
            "subtitle": "All hundi collections with verification status.",
            "columns": [T("code", "Hundi ID"), T("date", "Collection Date"), M("amount", "Amount (₹)"),
                        T("verified_by", "Verified By"), T("verification", "Verification"), T("deposit", "Deposit Status")],
            "rows": data, "total": total
        }

    if report == "Hundi Bank Deposits":
        q = (db.query(HundiCollection).filter(HundiCollection.deposit_status == "Deposited",
             HundiCollection.deposited_on.isnot(None), HundiCollection.deposited_on.between(start, end))
             .order_by(HundiCollection.deposited_on.desc()).all())
        data = [{
            "code": h.code or "-",
            "cdate": h.collected_on.strftime("%d %b %Y") if h.collected_on else "-",
            "amount": float(h.counted_amount or 0),
            "bank": h.bank_name or "-",
            "ref": h.bank_ref or "-",
            "ddate": h.deposited_on.strftime("%d %b %Y") if h.deposited_on else "-",
            "by": h.verified_by or "-",
        } for h in q]
        total = {"code": "Total", "cdate": "", "amount": sum(r["amount"] for r in data),
                 "bank": "", "ref": "", "ddate": "", "by": ""}
        return {
            "title": "Hundi Bank Deposits",
            "subtitle": "Hundi collections deposited into the bank.",
            "columns": [T("code", "Hundi ID"), T("cdate", "Collection Date"), M("amount", "Amount (₹)"),
                        T("bank", "Bank"), T("ref", "Challan/Ref"), T("ddate", "Deposited On"), T("by", "Verified By")],
            "rows": data, "total": total
        }

    if report == "Auction Summary":
        rows = _range(Auction, start, end, db)
        agg = OrderedDict((s, {"status": s, "count": 0, "amount": 0.0}) for s in ["Scheduled", "In Progress", "Completed"])
        for a in rows:
            b = agg.setdefault(a.status, {"status": a.status, "count": 0, "amount": 0.0})
            b["count"] += 1; b["amount"] += float(a.current_amount or 0)
        data = [v for v in agg.values() if v["count"]]
        total = {"status": "Total", "count": sum(r["count"] for r in data), "amount": sum(r["amount"] for r in data)}
        return {
            "title": "Auction Summary",
            "subtitle": "Auction status summary for the selected period.",
            "columns": [T("status", "Status"), N("count", "No. of Auctions"), M("amount", "Highest Bid Total (₹)")],
            "rows": data, "total": total
        }
    if report == "Auction Register":
        rows = _range(Auction, start, end, db)
        data = [{
            "code": a.code or "-",
            "item": a.item or "-",
            "date": (a.auction_date or (ist_date_of(a.created_at) if a.created_at else None)),
            "bidders": a.bids or 0,
            "amount": float(a.current_amount or 0),
            "bidder": a.winner or "-",
            "mobile": a.winner_mobile or "-",
            "status": a.status or "-"
        } for a in rows]
        for d in data:
            d["date"] = d["date"].strftime("%d %b %Y") if d["date"] else "-"
        total = {
            "code": "Total", "item": "", "date": "", "bidders": sum(r["bidders"] for r in data),
            "amount": sum(r["amount"] for r in data), "bidder": "", "mobile": "", "status": ""
        }
        return {
            "title": "Auction Register",
            "subtitle": "Item-wise auction ledger with winner details.",
            "columns": [
                T("code", "Auction ID"), T("item", "Item"), T("date", "Auction Date"),
                N("bidders", "Bidders"), M("amount", "Winning Bid (₹)"), T("bidder", "Winner"),
                T("mobile", "Mobile"), T("status", "Status")
            ],
            "rows": data, "total": total
        }
    if report == "Other Sales Register":
        rows = _range(WasteSale, start, end, db)
        data = [{
            "receipt": s.code or "-",
            "date": ((s.paid_at or s.created_at).date()).strftime("%d %b %Y") if (s.paid_at or s.created_at) else "-",
            "vendor": s.vendor_name or "-",
            "material": s.material or "-",
            "qty": float(s.weight_kg or 0),
            "rate": float(s.rate or 0),
            "amount": float(s.amount or 0),
            "mode": mode_label(s.mode),
            "status": s.status or "-",
        } for s in rows]
        total = {
            "receipt": "Total", "date": "", "vendor": "", "material": "",
            "qty": sum(r["qty"] for r in data), "rate": "",
            "amount": sum(r["amount"] for r in data), "mode": "", "status": ""
        }
        return {
            "title": "Other Sales Register",
            "subtitle": "Other material sales ledger with vendor details.",
            "columns": [
                T("receipt", "Receipt#"), T("date", "Date"), T("vendor", "Vendor"),
                T("material", "Material"), N("qty", "Qty (kg)"), M("rate", "Rate (₹)"),
                M("amount", "Amount (₹)"), T("mode", "Mode"), T("status", "Status")
            ],
            "rows": data, "total": total
        }

    if report == "Other Sales Summary":
        # Group by material type
        rows = _range(WasteSale, start, end, db)
        agg = OrderedDict()
        for s in rows:
            key = s.material or "Unknown"
            a = agg.setdefault(key, {"material": key, "count": 0, "qty": 0.0, "amount": 0.0})
            a["count"] += 1
            a["qty"] += float(s.weight_kg or 0)
            a["amount"] += float(s.amount or 0)
        data = list(agg.values())
        total = {
            "material": "Total", "count": sum(r["count"] for r in data),
            "qty": sum(r["qty"] for r in data), "amount": sum(r["amount"] for r in data)
        }
        return {
            "title": "Other Sales Summary",
            "subtitle": "Material-wise other sales summary.",
            "columns": [
                T("material", "Material"), N("count", "Transactions"),
                N("qty", "Total Qty (kg)"), M("amount", "Amount (₹)")
            ],
            "rows": data, "total": total
        }

    if report == "Daily Cash Collection":
        # Transaction-level across heads that carry a real payment mode. Cash vs Online
        # buckets only (no invented modes); UTR shown only where the source row has one.
        # Hundi is included as cash (no per-txn UTR). Auction money is counted when paid, by its
        # payment mode and UTR (2026-11-15).
        tx = []

        def add(dobj, ref, head, party, mode, utr, amt, is_cash):
            tx.append({"_d": dobj, "date": dobj.strftime("%d %b %Y") if dobj else "-", "ref": ref or "-",
                       "head": head, "party": party or "-", "mode": mode_label(mode) if mode else "-", "utr": utr or "-",
                       "cash": (amt if is_cash else 0.0), "online": (0.0 if is_cash else amt),
                       "amount": amt})
        for b in db.query(Booking).filter(*_paid_booking_filter(start, end)).all():
            m = b.payment_method or "Cash"
            add(ist_date_of(b.created_at) if b.created_at else None, b.receipt_no or b.ticket_no or b.booking_code,
                "Pooja Booking", b.devotee_name, m, b.payment_ref, float(b.amount or 0), m == "Cash")
        for d in db.query(Donation).filter(ist_day(Donation.created_at).between(start, end), Donation.voided.isnot(True)).all():
            dt = d.donated_on or (ist_date_of(d.created_at) if d.created_at else None)
            add(dt, d.receipt_no, "Donation", d.donor_name, d.mode, d.txn_ref, float(d.amount or 0), d.mode == "Cash")
        for a in db.query(Annadanam).filter(
                Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).all():
            dt = (a.paid_at or a.created_at)
            add(dt.date() if dt else None, a.code, "Annadanam", a.donor, a.mode, a.txn_ref, float(a.amount or 0), a.mode == "Cash")
        for s in db.query(WasteSale).filter(
                ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end), WasteSale.status != "Void").all():
            dt = (s.paid_at or s.created_at)
            add(dt.date() if dt else None, s.code, "Other Sale", s.vendor_name, s.mode, s.txn_ref, float(s.amount or 0), s.mode == "Cash")
        for s in _open_sales(db, start, end):
            add((ist_date_of(s.sold_at) if s.sold_at else None), s.receipt_no, "Open Sale (Stores)", s.buyer_name, s.payment_mode, s.payment_ref,
                float(s.amount or 0), s.payment_mode == "Cash")
        for r in auction_receipts(db, start, end):
            add(r["day"], r["code"], "Auction", r["buyer"], r["mode"], r["ref"], float(r["amount"]), r["mode"] == "Cash")
        # Hundi: verified counts, their cash part only (valuables are not cash) — 2026-11-15
        for h in db.query(HundiCollection).filter(HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified").all():
            add(h.collected_on, h.code, "Hundi Collection", "Hundi (Anonymous)", "Cash", None, float(hundi_cash(h)), True)
        tx.sort(key=lambda r: r["_d"] or date.min, reverse=True)
        for r in tx:
            r.pop("_d", None)
        total = {"date": "Total", "ref": "", "head": "", "party": "", "mode": "", "utr": "",
                 "cash": sum(r["cash"] for r in tx), "online": sum(r["online"] for r in tx),
                 "amount": sum(r["amount"] for r in tx)}
        return {"title": "Daily Cash Collection",
                "subtitle": "Counter collections (Cash and Online with UTR) across all heads for the selected period.",
                "columns": [T("date", "Date"), T("ref", "Receipt / Ref No."), T("head", "Head"), T("party", "Party"),
                            T("mode", "Payment Mode"), T("utr", "UTR / Txn Ref"), M("cash", "Cash (₹)"),
                            M("online", "Online (₹)"), M("amount", "Total (₹)")],
                "rows": tx, "total": total}

    if report == "Festival Collection":
        fests = db.query(Festival).filter(Festival.start_date.isnot(None), Festival.end_date.isnot(None)).all()
        rows = []
        for f in fests:
            if f.end_date < start or f.start_date > end:
                continue
            pids = [int(x) for x in (f.pooja_ids or "").split(",") if x.strip().isdigit()]
            if not pids:
                continue
            from sqlalchemy import and_ as _and, or_ as _or
            bks = (db.query(Booking).filter(
                   _or(Booking.festival_id == f.id,
                       _and(Booking.festival_id.is_(None),
                            Booking.pooja_id.in_(pids),
                            Booking.scheduled_date.isnot(None),
                            Booking.scheduled_date.between(f.start_date, f.end_date))),
                   Booking.status != "Cancelled", Booking.payment_status == "Paid").all())
            pnames = [p.name for p in db.query(Pooja).filter(Pooja.id.in_(pids)).all()]
            period = (f.start_date.strftime("%d %b %Y") if f.start_date == f.end_date
                      else f"{f.start_date.strftime('%d %b')} – {f.end_date.strftime('%d %b %Y')}")
            rows.append({
                "festival": f.name,
                "period": period,
                "poojas": ", ".join(pnames) or "-",
                "count": len(bks),
                "completed": sum(1 for b in bks if b.status == "Completed"),
                "amount": sum(float(b.amount or 0) for b in bks)
            })
        total = {
            "festival": "Total", "period": "", "poojas": "",
            "count": sum(r["count"] for r in rows),
            "completed": sum(r["completed"] for r in rows),
            "amount": sum(r["amount"] for r in rows)
        }
        return {
            "title": "Festival Collection",
            "subtitle": "Bookings and collection for festival-associated poojas.",
            "columns": [
                T("festival", "Festival"), T("period", "Period"), T("poojas", "Associated Poojas"),
                N("count", "Bookings"), N("completed", "Completed"), M("amount", "Collection (₹)")
            ],
            "rows": rows, "total": total
        }

    if report == "Receipt Register":
        rows = []
        for b in db.query(Booking).filter(ist_day(Booking.created_at).between(start, end),
                                          Booking.receipt_no.isnot(None)).all():
            rows.append({"_d": b.created_at, "receipt": b.receipt_no,
                         "date": b.created_at.strftime("%d %b %Y") if b.created_at else "-", "type": "Pooja",
                         "party": b.devotee_name, "amount": float(b.amount or 0), "mode": b.payment_method or "Cash"})
        for d in db.query(Donation).filter(ist_day(Donation.created_at).between(start, end), Donation.voided.isnot(True)).all():
            dt = d.donated_on or (ist_date_of(d.created_at) if d.created_at else None)
            rows.append({"_d": d.created_at, "receipt": d.receipt_no, "date": dt.strftime("%d %b %Y") if dt else "-",
                         "type": "Donation", "party": d.donor_name, "amount": float(d.amount or 0), "mode": d.mode})
        for a in db.query(Annadanam).filter(
                Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).all():
            dt = (a.paid_at or a.created_at)
            rows.append({"_d": dt, "receipt": a.code, "date": dt.strftime("%d %b %Y") if dt else "-",
                         "type": "Annadanam", "party": a.donor, "amount": float(a.amount or 0), "mode": a.mode})
        for s in db.query(WasteSale).filter(
                ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end), WasteSale.status != "Void").all():
            dt = (s.paid_at or s.created_at)
            rows.append({"_d": dt, "receipt": s.code, "date": dt.strftime("%d %b %Y") if dt else "-",
                         "type": "Other Sale", "party": s.vendor_name, "amount": float(s.amount or 0), "mode": s.mode})
        for s in _open_sales(db, start, end):
            dt = (ist_date_of(s.sold_at) if s.sold_at else None)
            rows.append({"_d": s.sold_at, "receipt": s.receipt_no, "date": dt.strftime("%d %b %Y") if dt else "-",
                         "type": "Open Sale (Stores)", "party": s.buyer_name, "amount": float(s.amount or 0), "mode": s.payment_mode})
        rows.sort(key=lambda r: r["_d"] or datetime.min, reverse=True)
        for r in rows:
            r.pop("_d", None)
        total = {"receipt": "Total", "date": "", "type": "", "party": "",
                 "amount": sum(r["amount"] for r in rows), "mode": ""}
        return {"title": "Receipt Register",
                "subtitle": "All receipts issued across pooja, donation, annadanam and other sales.",
                "columns": [T("receipt", "Receipt No."), T("date", "Date"), T("type", "Type"), T("party", "Party"),
                            M("amount", "Amount (₹)"), T("mode", "Payment Mode")],
                "rows": rows, "total": total}

    if report == "Monthly Trends":
        # Month-wise collection trend across all heads
        months, y, m = [], start.year, start.month
        while (y, m) <= (end.year, end.month):
            months.append(f"{y:04d}-{m:02d}")
            m = 1 if m == 12 else m + 1
            y = y + 1 if m == 1 else y
        buckets = OrderedDict((mk, {"pooja": 0.0, "donation": 0.0, "hundi": 0.0,
                                    "auction": 0.0, "annadanam": 0.0, "waste": 0.0, "open_sale": 0.0}) for mk in months)

        def bump(dobj, key, amt):
            mk = dobj.strftime("%Y-%m") if dobj else None
            if mk in buckets:
                buckets[mk][key] += amt
        for b in db.query(Booking).filter(*_paid_booking_filter(start, end)).all():
            bump(ist_date_of(b.created_at) if b.created_at else None, "pooja", float(b.amount or 0))
        for d in db.query(Donation).filter(ist_day(Donation.created_at).between(start, end), Donation.voided.isnot(True)).all():
            bump(d.donated_on or (ist_date_of(d.created_at) if d.created_at else None), "donation", float(d.amount or 0))
        for h in db.query(HundiCollection).filter(HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified").all():
            bump(h.collected_on, "hundi", float(h.counted_amount or 0))
        for r in auction_receipts(db, start, end):         # money paid, on the day it was paid
            bump(r["day"], "auction", float(r["amount"]))
        for a in db.query(Annadanam).filter(
                Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).all():
            dt = (a.paid_at or a.created_at)
            bump(dt.date() if dt else None, "annadanam", float(a.amount or 0))
        for s in db.query(WasteSale).filter(
                ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end), WasteSale.status != "Void").all():
            dt = (s.paid_at or s.created_at)
            bump(dt.date() if dt else None, "waste", float(s.amount or 0))
        for s in _open_sales(db, start, end):
            bump((ist_date_of(s.sold_at) if s.sold_at else None), "open_sale", float(s.amount or 0))
        rows, tot = [], {"pooja": 0.0, "donation": 0.0, "hundi": 0.0, "auction": 0.0,
                         "annadanam": 0.0, "waste": 0.0, "open_sale": 0.0, "total": 0.0}
        for mk, v in buckets.items():
            row_total = sum(v.values())
            label = datetime.strptime(mk + "-01", "%Y-%m-%d").strftime("%b %Y")
            rows.append({"month": label, **v, "total": row_total})
            for k in v:
                tot[k] += v[k]
            tot["total"] += row_total
        total = {"month": "Total", **tot}
        return {
            "title": "Monthly Trends",
            "subtitle": "Month-wise collection trend across all heads.",
            "columns": [
                T("month", "Month"), M("pooja", "Pooja (₹)"), M("donation", "Donations (₹)"),
                M("hundi", "Hundi (₹)"), M("auction", "Auction (₹)"), M("annadanam", "Annadanam (₹)"),
                M("waste", "Other Sales (₹)"), M("open_sale", "Open Sale (₹)"), M("total", "Total (₹)")
            ],
            "rows": rows, "total": total
        }

    if report == "Consolidated Summary":
        # Summary of all collections across heads for the period
        pooja_amt = sum(float(b.amount or 0) for b in db.query(Booking).filter(
            *_paid_booking_filter(start, end)).all())
        pooja_count = db.query(Booking).filter(*_paid_booking_filter(start, end)).count()

        donation_amt = sum(float(d.amount or 0) for d in db.query(Donation).filter(
            ist_day(Donation.created_at).between(start, end), Donation.voided.isnot(True)).all())
        donation_count = db.query(Donation).filter(
            ist_day(Donation.created_at).between(start, end), Donation.voided.isnot(True)).count()

        hundi_amt = sum(float(h.counted_amount or 0) for h in db.query(HundiCollection).filter(
            HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified").all())
        hundi_count = db.query(HundiCollection).filter(
            HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified").count()

        _rcpts = auction_receipts(db, start, end)            # money paid in the period (2026-11-15)
        auction_amt = sum(float(r["amount"]) for r in _rcpts)
        auction_count = len(_rcpts)

        annadanam_amt = sum(float(a.amount or 0) for a in db.query(Annadanam).filter(
            Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).all())
        annadanam_count = db.query(Annadanam).filter(
            Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).count()

        waste_amt = sum(float(s.amount or 0) for s in db.query(WasteSale).filter(
            ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end),
            WasteSale.status != "Void").all())
        waste_count = db.query(WasteSale).filter(
            ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end),
            WasteSale.status != "Void").count()
        osales = _open_sales(db, start, end)

        data = [
            {"head": "Pooja Bookings", "count": pooja_count, "amount": pooja_amt},
            {"head": "Donations", "count": donation_count, "amount": donation_amt},
            {"head": "Hundi Collections", "count": hundi_count, "amount": hundi_amt},
            {"head": "Auctions", "count": auction_count, "amount": auction_amt},
            {"head": "Annadanam", "count": annadanam_count, "amount": annadanam_amt},
            {"head": "Other Sales", "count": waste_count, "amount": waste_amt},
            {"head": "Open Sale (Stores)", "count": len(osales), "amount": sum(float(s.amount or 0) for s in osales)},
        ]
        total = {
            "head": "Grand Total",
            "count": sum(r["count"] for r in data),
            "amount": sum(r["amount"] for r in data)
        }
        return {
            "title": "Consolidated Summary",
            "subtitle": "Overall collection summary across all heads.",
            "columns": [T("head", "Head"), N("count", "Transactions"), M("amount", "Amount (₹)")],
            "rows": data, "total": total
        }

    if report == "Payment Mode Analysis":
        # Analyze payment modes across all heads
        modes = {"Cash": 0.0, "Card": 0.0, "Bank Transfer": 0.0, "Cheque": 0.0, "Online": 0.0}
        mode_counts = {"Cash": 0, "Card": 0, "Bank Transfer": 0, "Cheque": 0, "Online": 0}

        for b in db.query(Booking).filter(*_paid_booking_filter(start, end)).all():
            m = b.payment_method or "Cash"
            if m not in modes:
                m = "Online" if m != "Cash" else "Cash"
            modes[m] = modes.get(m, 0) + float(b.amount or 0)
            mode_counts[m] = mode_counts.get(m, 0) + 1

        for d in db.query(Donation).filter(ist_day(Donation.created_at).between(start, end),
                                           Donation.voided.isnot(True)).all():
            m = d.mode or "Cash"
            if m not in modes:
                m = "Online" if m != "Cash" else "Cash"
            modes[m] = modes.get(m, 0) + float(d.amount or 0)
            mode_counts[m] = mode_counts.get(m, 0) + 1

        for a in db.query(Annadanam).filter(
                Annadanam.voided.isnot(True), ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end)).all():
            m = a.mode or "Cash"
            if m not in modes:
                m = "Online" if m != "Cash" else "Cash"
            modes[m] = modes.get(m, 0) + float(a.amount or 0)
            mode_counts[m] = mode_counts.get(m, 0) + 1

        for s in db.query(WasteSale).filter(
                ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end),
                WasteSale.status != "Void").all():
            m = s.mode or "Cash"
            if m not in modes:
                m = "Online" if m != "Cash" else "Cash"
            modes[m] = modes.get(m, 0) + float(s.amount or 0)
            mode_counts[m] = mode_counts.get(m, 0) + 1

        for s in _open_sales(db, start, end):
            m = "Cash" if s.payment_mode == "Cash" else "Online"
            modes[m] += float(s.amount or 0)
            mode_counts[m] += 1

        # Hundi as cash: verified counts, their cash part only
        for h in db.query(HundiCollection).filter(HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified").all():
            modes["Cash"] += float(hundi_cash(h))
            mode_counts["Cash"] += 1
        # Auction money paid in the period, by its payment mode
        for r in auction_receipts(db, start, end):
            m = "Cash" if r["mode"] == "Cash" else "Online"
            modes[m] += float(r["amount"])
            mode_counts[m] += 1

        total_amt = sum(modes.values())
        data = []
        for m in ["Cash", "Card", "Bank Transfer", "Cheque", "Online"]:
            if modes.get(m, 0) > 0 or mode_counts.get(m, 0) > 0:
                pct = (modes[m] / total_amt * 100) if total_amt > 0 else 0
                data.append({
                    "mode": m,
                    "count": mode_counts[m],
                    "amount": modes[m],
                    "percent": f"{pct:.1f}%"
                })
        total = {
            "mode": "Total",
            "count": sum(r["count"] for r in data),
            "amount": sum(r["amount"] for r in data),
            "percent": "100%"
        }
        return {
            "title": "Payment Mode Analysis",
            "subtitle": "Collection breakdown by payment mode.",
            "columns": [
                T("mode", "Payment Mode"), N("count", "Transactions"),
                M("amount", "Amount (₹)"), T("percent", "% Share")
            ],
            "rows": data, "total": total
        }

    return {"title": report, "subtitle": "No data.", "columns": [], "rows": [], "total": None}


@router.get("/generate")
def generate_report(report: str, request: Request, start: date | None = None, end: date | None = None,
                    db: Session = Depends(get_db), user=Depends(read)):
    # Phase 1 Security (API-004): Rate limit report generation (max 60 per minute per user —
    # the Reports screen regenerates on every report change, so 20 blocked normal browsing)
    # Reports can be heavy queries, so rate limiting prevents DoS via repeated report generation
    enforce_rate_limit(db, f"report_generate:{user.username}", limit=60, window_minutes=1,
                       ip=client_ip(request))
    end = end or ist_today()
    start = start or end.replace(day=1)

    # Validate date range to prevent excessively large queries
    if start > end:
        raise HTTPException(422, "Start date cannot be after end date.")
    days = (end - start).days
    if days > MAX_DATE_RANGE_DAYS:
        raise HTTPException(422,
                            f"Date range too large ({days} days). Maximum is {MAX_DATE_RANGE_DAYS} days. "
                            "Please narrow your date range or use Monthly Trends for longer periods.")

    from ..stock_reports import ALL_REPORTS, generate as stock_generate
    out = stock_generate(db, report, start, end) if report in ALL_REPORTS else generate(report, start, end, db)
    out["range"] = {"start": str(start), "end": str(end)}
    out["limits"] = {"max_rows": MAX_REPORT_ROWS, "max_days": MAX_DATE_RANGE_DAYS}
    return out
