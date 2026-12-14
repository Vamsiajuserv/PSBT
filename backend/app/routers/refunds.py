"""Refunds — money paid back out (e.g. a cancelled paid booking). Feeds Daily Closing."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Booking, Donation, Refund
from ..security import RequireModule, require_admin, log_action, client_ip
from ..schemas import PaymentMode
from ..helpers import next_code_seq, assert_positive, assert_txn_date_open, ist_today, ist_date_of

router = APIRouter(prefix="/api/refunds", tags=["refunds"])
# Money-handling roles, and whoever opens Daily Closing (Reports — e.g. the Committee) can view
# refunds: the day's refunds table there was silently empty for them (2026-12-08). Read only.
read = RequireModule("Counter", "Reports")
# Manual refunds are Administrator-only and must point at a real paid record (a cancelled
# booking's refund is created by the cancel itself, which is also Administrator-only).
REFUNDABLE = ("Booking", "Donation")
PAYMENT_MODES = tuple(m.value for m in PaymentMode)


def record_refund(db: Session, *, entity_type, entity_id, entity_code, amount, mode,
                  reason, created_by, on=None) -> Refund:
    """Create (but not commit) a refund row. Caller validates the amount is positive.
    Money paid out belongs to the temple's (IST) day, which must not be closed already."""
    on = on or ist_today()
    assert_txn_date_open(db, on, label="refund date")
    seq = next_code_seq(db, "refund", db.query(func.max(Refund.id)).scalar() or 0)
    r = Refund(refund_code=f"REF-{str(seq).zfill(6)}", entity_type=entity_type,
               entity_id=entity_id, entity_code=entity_code, amount=Decimal(str(amount)),
               mode=mode or "Cash", reason=reason, refund_date=on,
               created_by=created_by)
    db.add(r)
    return r


def refunded_so_far(db: Session, entity_type: str, entity_id: int) -> Decimal:
    """Total already paid back for one booking / donation."""
    done = db.query(func.coalesce(func.sum(Refund.amount), 0)).filter(
        Refund.entity_type == entity_type, Refund.entity_id == entity_id).scalar() or 0
    return Decimal(str(done))


def _dict(r: Refund) -> dict:
    return {
        "id": r.id, "refund_code": r.refund_code, "entity_type": r.entity_type,
        "entity_id": r.entity_id, "entity_code": r.entity_code, "amount": float(r.amount),
        "mode": r.mode, "reason": r.reason,
        "refund_date": str(r.refund_date) if r.refund_date else None,
        "created_by": r.created_by,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


class RefundIn(BaseModel):
    entity_type: str
    entity_id: int | None = None
    entity_code: str | None = None
    amount: float
    mode: str | None = None          # default: the original payment's mode
    reason: str | None = None
    refund_date: str | None = None


def _day(v: str) -> date:
    """A YYYY-MM-DD date from the request; 422 (not a server error) when it is not a real date."""
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        raise HTTPException(422, "Invalid date format. Use YYYY-MM-DD")


@router.get("")
def list_refunds(start: str = "", end: str = "", db: Session = Depends(get_db), user=Depends(read)):
    q = db.query(Refund)
    if start:
        q = q.filter(Refund.refund_date >= _day(start))
    if end:
        q = q.filter(Refund.refund_date <= _day(end))
    rows = q.order_by(Refund.id.desc()).limit(500).all()
    return {"items": [_dict(r) for r in rows], "total": len(rows)}


def _refundable(db: Session, body: "RefundIn"):
    """The paid record being refunded (locked), how much of it can still be refunded and the (IST)
    day it was paid."""
    if body.entity_type not in REFUNDABLE or not body.entity_id:
        raise HTTPException(422, "A refund must be for a specific paid booking or donation.")
    if body.entity_type == "Booking":
        rec = db.query(Booking).filter(Booking.id == body.entity_id).with_for_update().first()
        if not rec or rec.payment_status != "Paid":
            raise HTTPException(404, "Paid booking not found.")
        paid, code, mode = rec.amount, rec.receipt_no or rec.booking_code, rec.payment_method
        paid_day = ist_date_of(rec.created_at)          # a booking is paid when it is billed
    else:
        rec = db.query(Donation).filter(Donation.id == body.entity_id).with_for_update().first()
        if not rec or rec.voided or rec.donation_type == "Material":
            raise HTTPException(404, "Cash donation not found.")
        paid, code, mode = rec.amount, rec.receipt_no, rec.mode
        paid_day = rec.donated_on or ist_date_of(rec.created_at)
    return code, mode, Decimal(str(paid or 0)) - refunded_so_far(db, body.entity_type, body.entity_id), paid_day


@router.post("", status_code=201)
def create_refund(body: RefundIn, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    # Rounded to paise first, so ₹0.001 is refused as zero instead of saved as a ₹0.00 refund (QA 2026-12-13, 3-19)
    try:
        body.amount = float(Decimal(str(body.amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "Refund amount must be greater than zero.")
    assert_positive(body.amount, "Refund amount")
    # Paid back in one of the payment modes (free text 40 letters long used to give a 500 — QA 3-19)
    if body.mode is not None and body.mode not in PAYMENT_MODES:
        raise HTTPException(422, "Refund mode must be Cash, UPI/QR Code, Card, Bank Transfer, Cheque or Online.")
    reason = (body.reason or "").strip()
    if len(reason) < 5:
        raise HTTPException(422, "Enter the reason for the refund (at least 5 characters).")
    code, mode, left, paid_day = _refundable(db, body)
    if Decimal(str(body.amount)) > left:
        raise HTTPException(422, f"Only ₹{left:,.2f} of {code} can still be refunded.")
    on = _day(body.refund_date) if body.refund_date else ist_today()
    # Money is paid back on or after the day it was paid (client, 2026-12-10)
    if paid_day and on < paid_day:
        raise HTTPException(422, f"The refund date cannot be before the payment date ({paid_day:%d %b %Y}).")
    assert_txn_date_open(db, on, label="refund date")
    r = record_refund(db, entity_type=body.entity_type, entity_id=body.entity_id,
                      entity_code=code, amount=body.amount, mode=body.mode or mode,
                      reason=reason, created_by=user.username, on=on)
    db.commit(); db.refresh(r)
    log_action(db, username=user.username, action="CREATE", entity="Refund",
               detail=f"{r.refund_code} {r.entity_type} {code} ₹{r.amount} — {reason[:80]}", ip=client_ip(request))
    return _dict(r)
