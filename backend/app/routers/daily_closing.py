"""Daily Closing — end-of-day reconciliation across all collection heads."""
import json
from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (Booking, Donation, HundiCollection, Auction, Annadanam, WasteSale,
                      DailyClosing, Setting, Refund, OpenSale)
from ..security import RequireModule, log_action, client_ip
from ..schemas import DailyClosingCloseIn, DailyClosingReopenIn, CASH_DENOMINATIONS
from ..helpers import ist_today
from ..helpers import ist_day, ist_paid_day

router = APIRouter(prefix="/api/daily-closing", tags=["daily-closing"])
read = RequireModule("Reports")

DEFAULT_OPENING = 25000.0


def _opening_cash(db):
    row = db.query(Setting).filter(Setting.skey == "opening_cash").first()
    try:
        return float(row.svalue) if row and row.svalue not in (None, "") else DEFAULT_OPENING
    except (TypeError, ValueError):
        return DEFAULT_OPENING


def _head(db, name, model, amount_col, stamp, on, mode_attr=None, force=None, extra_filter=None):
    q = db.query(model).filter(stamp == on)
    if extra_filter is not None:
        q = q.filter(extra_filter)
    rows = q.all()
    cash = upi = Decimal("0")           # accumulate money in Decimal, never float
    cash_cnt = upi_cnt = 0
    for r in rows:
        a = Decimal(str(getattr(r, amount_col) or 0))
        if not a.is_finite():           # a bad stored row (NaN / Infinity) never breaks the day (QA 2026-12-13, 4-2)
            continue
        if force == "cash":
            is_cash = True
        elif force == "upi":
            is_cash = False
        elif mode_attr:
            # Cash unless the payment mode explicitly names a digital method.
            # A missing/blank mode counts as cash (expected in the drawer) rather
            # than silently inflating the UPI column, which the old code did.
            is_cash = (getattr(r, mode_attr, None) or "Cash").strip().lower() == "cash"
        else:
            is_cash = True
        if is_cash:
            cash += a; cash_cnt += 1
        else:
            upi += a; upi_cnt += 1
    return {"name": name, "cash": float(cash), "upi": float(upi), "total": float(cash + upi),
            "count": cash_cnt + upi_cnt, "cash_cnt": cash_cnt, "upi_cnt": upi_cnt}


def _auction_head(db, on) -> dict:
    """Auction money actually collected on `on` — single auctions and each lot buyer, by payment mode."""
    from .misc import auction_receipts
    cash = upi = Decimal("0")
    cash_cnt = upi_cnt = 0
    for r in auction_receipts(db, on, on):
        if r["mode"] == "Cash":
            cash += r["amount"]; cash_cnt += 1
        else:
            upi += r["amount"]; upi_cnt += 1
    return {"name": "Auction Receipts", "cash": float(cash), "upi": float(upi), "total": float(cash + upi),
            "count": cash_cnt + upi_cnt, "cash_cnt": cash_cnt, "upi_cnt": upi_cnt}


def _modules(db, on):
    """The counter's heads for the day — the money actually collected, by the one rule every screen
    shares (app/money.py, QA 2026-12-13 group D): paid bookings even if cancelled later (a cancellation
    is reversed by its Refund row); donations without voided ones and without goods (Material);
    auction money paid that day by payment mode; annadanam / other sales on the day paid (a rejected
    other sale stays until voided); Open Sale. Hundi is not counter money — see _hundi_day."""
    from .. import money
    totals = money.head_totals(money.records(db, on, on, money.COUNTER_HEADS))
    heads = []
    for key in money.COUNTER_HEADS:
        t = totals[key]
        heads.append({"name": money.HEADS[key], "cash": t["cash"], "upi": t["upi"],
                      "total": float(Decimal(str(t["cash"])) + Decimal(str(t["upi"]))),
                      "count": t["count"], "cash_cnt": t["cash_cnt"], "upi_cnt": t["upi_cnt"]})
    heads += [
        {"name": "Accommodation Receipts", "cash": 0.0, "upi": 0.0, "total": 0.0, "count": 0, "cash_cnt": 0, "upi_cnt": 0},
        {"name": "Other Receipts", "cash": 0.0, "upi": 0.0, "total": 0.0, "count": 0, "cash_cnt": 0, "upi_cnt": 0},
    ]
    return heads


def _hundi_day(db, on) -> dict:
    """Hundi counted on this day (2026-11-15): VERIFIED counts only and only their cash part — the
    valuables go to the vault, and none of it passes through the counter drawer, so it is kept out
    of the counter's totals and the expected cash."""
    from .misc import hundi_cash
    rows = (db.query(HundiCollection)
            .filter(HundiCollection.collected_on == on, HundiCollection.verification_status == "Verified").all())
    pending = (db.query(func.count(HundiCollection.id))
               .filter(HundiCollection.collected_on == on, HundiCollection.verification_status == "Pending Verification").scalar() or 0)
    cash = sum((hundi_cash(h) for h in rows), Decimal("0"))
    return {"name": "Hundi Collections", "cash": float(cash), "count": len(rows), "pending_count": int(pending),
            "deposited": float(sum((hundi_cash(h) for h in rows if h.deposit_status == "Deposited"), Decimal("0")))}


def _summary(db, on):
    modules = _modules(db, on)
    money = {"cash": Decimal("0"), "upi": Decimal("0"), "total": Decimal("0")}
    counts = {"count": 0, "cash_cnt": 0, "upi_cnt": 0}
    for m in modules:
        for k in money:
            money[k] += Decimal(str(m[k]))
        for k in counts:
            counts[k] += m[k]
    opening = Decimal(str(_opening_cash(db)))
    # Refunds (money paid back out) for the day. Cash refunds leave the drawer, so
    # they reduce the expected cash; total refunds reduce net collections.
    refunds = Decimal(str(db.query(func.coalesce(func.sum(Refund.amount), 0))
                          .filter(Refund.refund_date == on).scalar() or 0))
    cash_refunds = Decimal(str(db.query(func.coalesce(func.sum(Refund.amount), 0))
                              .filter(Refund.refund_date == on,
                                      func.lower(func.coalesce(Refund.mode, "cash")) == "cash").scalar() or 0))
    expected_cash = opening + money["cash"] - cash_refunds
    total_amt = money["total"]
    return {
        "modules": modules,
        "total": {"cash": float(money["cash"]), "upi": float(money["upi"]), "total": float(total_amt), "count": counts["count"]},
        "cash_pct": round(float(money["cash"]) / float(total_amt) * 100, 2) if total_amt else 0,
        "upi_pct": round(float(money["upi"]) / float(total_amt) * 100, 2) if total_amt else 0,
        "cash_txns": counts["cash_cnt"], "upi_txns": counts["upi_cnt"],
        "opening_cash": float(opening), "refunds": float(refunds), "cash_refunds": float(cash_refunds),
        "expected_cash": float(expected_cash),
        "net_collections": float(total_amt - refunds),
        "hundi": _hundi_day(db, on),   # not in the totals above — goes to the bank
    }


def _money(v) -> float:
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return f if f == f and f not in (float("inf"), float("-inf")) else 0.0


def _count(v):
    """A saved count, or None when it was never saved (shown as "—", never as 0 — AUD-7.01)."""
    return None if v is None else int(_money(v))


def _stored_modules(row: DailyClosing):
    """The per-head figures saved when the day was closed, or None when the row has none (or they are
    unreadable). Each head is cleaned to the shape the screen reads. Older closings saved other shapes
    (AUD-7.01, 2026-12-15): {"head", "amount", "count"} and heads with no counts — read them as they are."""
    try:
        raw = json.loads(row.breakdown) if row.breakdown else None
    except (TypeError, ValueError):
        return None
    if not isinstance(raw, list):
        return None
    out = []
    for m in raw:
        name = (m.get("name") or m.get("head")) if isinstance(m, dict) else None
        if not name:
            continue
        cash, upi = _money(m.get("cash")), _money(m.get("upi"))
        stored_total = m.get("total") if m.get("total") is not None else m.get("amount")
        total = _money(stored_total) if stored_total is not None else cash + upi
        cash_cnt, upi_cnt = _count(m.get("cash_cnt")), _count(m.get("upi_cnt"))
        count = _count(m.get("count"))
        if count is None and cash_cnt is not None and upi_cnt is not None:
            count = cash_cnt + upi_cnt
        out.append({"name": str(name), "cash": cash, "upi": upi, "total": total, "count": count,
                    "cash_cnt": cash_cnt, "upi_cnt": upi_cnt})
    return out or None


def _closed_snapshot(row: DailyClosing, live: dict) -> dict:
    """The figures signed off for a closed day, in the summary's shape: the totals, opening cash, refunds,
    expected / actual cash and difference from the closing row; the heads from its stored breakdown (a row
    with none — older closings — shows the heads as they are now, the totals still the signed ones).
    `live_total` / `changed_since_closing` tell the screen when today's figures for the day differ."""
    total, cash, upi = _money(row.total_amount), _money(row.cash_amount), _money(row.upi_amount)
    opening = _money(row.opening_cash) if row.opening_cash is not None else live["opening_cash"]
    refunds = _money(row.refunds) if row.refunds is not None else live["refunds"]
    expected = _money(row.expected_cash) if row.expected_cash is not None else opening + cash - live["cash_refunds"]
    actual = _money(row.actual_cash)
    # AUD-7.01: only what was signed off — never today's live heads or counts under the signed totals.
    # Heads not saved: none shown (the screen says so); counts not saved: None ("—").
    modules = _stored_modules(row)
    stored_heads = modules is not None
    if not stored_heads:
        modules = []
    split = stored_heads and all(m["cash_cnt"] is not None and m["upi_cnt"] is not None for m in modules)
    cash_txns = sum(m["cash_cnt"] for m in modules) if split else None
    upi_txns = sum(m["upi_cnt"] for m in modules) if split else None
    count = row.txn_count if row.txn_count is not None else (cash_txns + upi_txns if split else None)
    lt = live["total"]
    changed = (round(lt["total"] - total, 2) != 0 or round(lt["cash"] - cash, 2) != 0
               or round(lt["upi"] - upi, 2) != 0 or (count is not None and lt["count"] != count)
               or round(live["refunds"] - refunds, 2) != 0)
    return {
        "modules": modules,
        "total": {"cash": cash, "upi": upi, "total": total, "count": count},
        "cash_pct": round(cash / total * 100, 2) if total else 0,
        "upi_pct": round(upi / total * 100, 2) if total else 0,
        "cash_txns": cash_txns, "upi_txns": upi_txns,
        # cash refunds are not stored on their own: expected = opening + cash − cash refunds
        # never more cash refunds than the refunds signed off (AUD-7.01: an old row with expected cash 0 showed
        # "(−) Cash Refunds ₹1,005.20" on a day with no refund at all)
        "opening_cash": opening, "refunds": refunds,
        "cash_refunds": round(min(max(opening + cash - expected, 0.0), max(refunds, 0.0)), 2),
        "expected_cash": expected,
        "difference": _money(row.difference) if row.difference is not None else round(actual - expected, 2),
        "net_collections": round(total - refunds, 2),
        "hundi": live["hundi"],          # never part of the signed counter figures; shown as it is now
        "snapshot": True, "breakdown_saved": stored_heads,
        # the saved heads do not add up to the signed total (78 of 80 old demo-era closings on the copy) — the
        # screen says so instead of showing figures that silently disagree (AUD-7.01)
        "heads_match_total": (not stored_heads) or abs(sum(m["total"] for m in modules) - total) < 0.5,
        "live_total": lt["total"], "live_expected_cash": live["expected_cash"],
        "changed_since_closing": changed,
    }


@router.get("/summary")
def summary(day: date | None = None, db: Session = Depends(get_db), user=Depends(read)):
    on = day or ist_today()
    # A future day has no collections yet and cannot be closed — don't present it
    # as an "Open" day with a pre-computed cash position.
    if on > ist_today():
        raise HTTPException(422, "Future dates cannot be selected. Choose today or a past date.")
    s = _summary(db, on)
    existing = db.query(DailyClosing).filter(DailyClosing.closing_date == on).first()
    if existing:
        # A closed day shows exactly what was signed off, never figures recomputed now (QA 2026-12-13, 7-3)
        s = _closed_snapshot(existing, s)
    s["date"] = str(on)
    s["closed"] = bool(existing)
    s["closed_by"] = existing.closed_by if existing else None
    s["closed_at"] = existing.closed_at.isoformat() if existing and existing.closed_at else None
    # Open day: actual cash is unknown until staff count the drawer — never pre-fill it
    # with the expected amount (that made every closing show a ₹0 difference).
    s["actual_cash"] = float(existing.actual_cash) if existing else None
    s["denominations"] = json.loads(existing.denominations) if existing and existing.denominations else None
    s["closing_notes"] = existing.notes if existing else None
    # Stores & Inventory reminder: the day's material donations whose pieces have no IDs yet.
    # A warning only — the day can still be closed; they stay in Receive & Tag.
    from .stores import untagged_donations
    s["untagged_material"] = untagged_donations(db, on)
    return s


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    today = ist_today()
    month_start = today.replace(day=1)
    s = _summary(db, today)
    closings_month = db.query(func.count(DailyClosing.id)).filter(DailyClosing.closing_date >= month_start).scalar() or 0
    last = db.query(DailyClosing).order_by(DailyClosing.closing_date.desc()).first()
    return {"today_total": s["total"]["total"], "today_txns": s["total"]["count"],
            "closings_this_month": closings_month, "last_closed": str(last.closing_date) if last else None}


@router.get("")
def list_closings(db: Session = Depends(get_db), user=Depends(read)):
    rows = db.query(DailyClosing).order_by(DailyClosing.closing_date.desc()).limit(60).all()
    return {"items": [{"id": r.id, "closing_date": str(r.closing_date), "total_amount": float(r.total_amount or 0),
                       "cash_amount": float(r.cash_amount or 0), "upi_amount": float(r.upi_amount or 0),
                       "txn_count": r.txn_count, "difference": float(r.difference or 0), "status": r.status,
                       "closed_by": r.closed_by,
                       "closed_at": r.closed_at.isoformat() if r.closed_at else None} for r in rows]}


@router.post("/close")
def close_day(body: DailyClosingCloseIn, request: Request, db: Session = Depends(get_db),
              user=Depends(RequireModule("Reports", write=True))):
    # Phase 1 Security (API-002): Typed schema ensures validated input
    on = body.date or ist_today()
    if on > ist_today():
        raise HTTPException(422, "A future day cannot be closed.")
    # A missed past day is view-only for Accountant / Committee; only Admin may close it.
    if on < ist_today() and user.role not in ("Admin", "Administrator"):
        raise HTTPException(403, "Past days are view-only. Only Admin can close a missed day.")
    if body.denominations is not None:
        # The note/coin count is the source of truth — recompute, never trust a client total.
        counted = sum(CASH_DENOMINATIONS[k] * c for k, c in body.denominations.items())
    elif body.actual_cash is not None:
        counted = body.actual_cash
    else:
        raise HTTPException(422, "Enter the actual cash in hand (counted) before closing the day.")
    if db.query(DailyClosing).filter(DailyClosing.closing_date == on).first():
        raise HTTPException(409, "This day is already closed.")
    s = _summary(db, on)
    actual = float(counted)
    if round(actual - s["expected_cash"], 2) != 0 and not (body.notes or "").strip():
        raise HTTPException(422, "The counted cash does not match the expected cash. "
                                 "Enter a closing note explaining the difference.")
    dc = DailyClosing(
        closing_date=on, total_amount=Decimal(str(s["total"]["total"])),
        cash_amount=Decimal(str(s["total"]["cash"])), upi_amount=Decimal(str(s["total"]["upi"])),
        txn_count=s["total"]["count"], opening_cash=Decimal(str(s["opening_cash"])),
        refunds=Decimal(str(s["refunds"])), expected_cash=Decimal(str(s["expected_cash"])),
        actual_cash=Decimal(str(actual)), difference=Decimal(str(actual - s["expected_cash"])),
        breakdown=json.dumps(s["modules"]),
        # an all-zero count is kept as {} (a ₹0 drawer, counted) — QA 2026-12-13, 7-23
        denominations=json.dumps(body.denominations) if body.denominations is not None else None,
        notes=body.notes, closed_by=user.username)
    db.add(dc); db.commit(); db.refresh(dc)
    log_action(db, username=user.username, action="UPDATE", entity="DailyClosing",
               detail=f"Closed {on} · ₹{s['total']['total']:.2f}", ip=client_ip(request))
    return {"ok": True, "id": dc.id, "date": str(on)}


@router.post("/reopen")
def reopen_day(body: DailyClosingReopenIn, request: Request, db: Session = Depends(get_db),
               user=Depends(RequireModule("Reports", write=True))):
    """Reopen a previously closed day. Admin only."""
    # Check if user is Admin (Phase 1 Security: AUTHZ-001 recommends decorator)
    if user.role not in ("Admin", "Administrator"):
        raise HTTPException(403, "Only Admin can reopen a closed day.")

    # Phase 1 Security (API-002): Typed schema ensures validated date
    on = body.date or ist_today()
    existing = db.query(DailyClosing).filter(DailyClosing.closing_date == on).first()
    if not existing:
        raise HTTPException(404, "This day is not closed.")

    db.delete(existing)
    db.commit()
    log_action(db, username=user.username, action="DELETE", entity="DailyClosing",
               detail=f"Reopened {on}", ip=client_ip(request))
    return {"ok": True, "date": str(on)}
