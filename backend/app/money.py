"""Money actually collected — ONE rule per head, shared by Daily Closing, Reports, the Dashboard and
Analytics so the same money reads the same everywhere (QA 2026-12-13, group D).

The rule is Daily Closing's:
  * Pooja bookings: every PAID booking on the IST day it was booked, even if it was cancelled later
    (a cancellation is reversed by its Refund row on the refund date, never by dropping the collection).
  * Donations: not voided, and never Material — goods are not money, even when an amount / estimate
    was stored on the row.
  * Annadanam: not voided, on the day it was paid (paid_at is IST clock time; else created_at).
  * Other material sales: status "Paid" (a legacy "Recorded" row was never paid; a Void is dropped).
    A REJECTED sale stays counted until the Administrator voids it — the vendor paid (waste.delete_sale).
  * Open Sale (Stores): every sale, on its IST day.
  * Auctions: what buyers actually PAID, on the IST day paid — single auctions and every lot buyer
    (misc.auction_receipts).
  * Hundi: VERIFIED counts on their collection date, CASH part only (notes, coins). Gold / silver /
    valuables go to the vault — their ₹ estimate is never money; `hundi_valuables` gives it on its own.
Every day is the IST calendar day.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import and_
from sqlalchemy.orm import Session, selectinload

from .helpers import ist_date_of, ist_day, ist_paid_day
from .models import Annadanam, Booking, Donation, HundiCollection, OpenSale, WasteSale

# head key → the name Daily Closing / Consolidated Summary use for it (order = screen order)
HEADS = OrderedDict([
    ("pooja", "Pooja Bookings"),
    ("donation", "Donations"),
    ("hundi", "Hundi Collections"),
    ("auction", "Auction Receipts"),
    ("annadanam", "Annadanam Donations"),
    ("waste", "Other Material Sales"),
    ("open_sale", "Open Sale (Stores)"),
])
COUNTER_HEADS = tuple(k for k in HEADS if k != "hundi")   # hundi goes to the bank, not the drawer

# The payment modes money is split into (Payment Mode Analysis, Analytics)
MODES = ("Cash", "Online", "Card", "Cheque", "Bank Transfer")


def is_cash(mode) -> bool:
    """Cash unless the payment mode names another method; a blank mode is cash (Daily Closing's rule)."""
    return (mode or "Cash").strip().lower() == "cash"


def mode_group(mode) -> str:
    """One of MODES: Cash, Card, Cheque, Bank Transfer; every digital method (UPI, UPI/QR Code,
    Online, …) reads as "Online"."""
    if is_cash(mode):
        return "Cash"
    m = mode.strip().lower()
    if m == "card":
        return "Card"
    if m in ("cheque", "check", "dd", "demand draft"):
        return "Cheque"
    if m in ("bank transfer", "neft", "rtgs", "imps"):
        return "Bank Transfer"
    return "Online"


def paid_day(paid_at, created_at) -> date | None:
    """Python twin of helpers.ist_paid_day: paid_at is IST clock time already; else the UTC created_at."""
    return paid_at.date() if paid_at else ist_date_of(created_at)


# ── SQL filters, one per head ────────────────────────────────────────────────
def booking_filter(start, end):
    return (ist_day(Booking.created_at).between(start, end), Booking.payment_status == "Paid")


def donation_live():
    """Donations that are money: not voided, not goods."""
    return and_(Donation.voided.isnot(True), Donation.donation_type != "Material")


def donation_filter(start, end):
    return (ist_day(Donation.created_at).between(start, end), donation_live())


def annadanam_filter(start, end):
    return (ist_paid_day(Annadanam.paid_at, Annadanam.created_at).between(start, end), Annadanam.voided.isnot(True))


def waste_live():
    """Other sales that are money: paid and not voided (a rejected sale is still counted until voided)."""
    return WasteSale.status == "Paid"


def waste_filter(start, end):
    return (ist_paid_day(WasteSale.paid_at, WasteSale.created_at).between(start, end), waste_live())


def open_sale_filter(start, end):
    return (ist_day(OpenSale.sold_at).between(start, end),)


def hundi_filter(start, end):
    return (HundiCollection.collected_on.between(start, end), HundiCollection.verification_status == "Verified")


def donation_money(d) -> Decimal:
    """A donation's money: 0 for goods (Material) and for a voided row."""
    if d.voided or d.donation_type == "Material":
        return Decimal("0")
    return Decimal(str(d.amount or 0))


def hundi_split(h) -> tuple[Decimal, Decimal]:
    """(cash, valuables estimate) of one count."""
    from .routers.misc import _calc_cash_valuables
    return _calc_cash_valuables(h.items)


# ── One collected-money record ───────────────────────────────────────────────
@dataclass
class Rec:
    head: str          # a HEADS key
    day: date | None   # the IST day the money counts on
    amount: Decimal
    mode: str          # stored mode ("Cash" for hundi)
    code: str | None
    party: str | None
    ref: str | None
    obj: Any = None

    @property
    def cash(self) -> bool:
        return is_cash(self.mode)

    @property
    def group(self) -> str:
        return mode_group(self.mode)


def _dec(v) -> Decimal | None:
    """A stored amount as Decimal; None for a bad row (NaN / Infinity), which is left out — a bad
    stored row never breaks the day (QA 2026-12-13, 4-2)."""
    try:
        d = Decimal(str(v or 0))
    except Exception:   # noqa: BLE001
        return None
    return d if d.is_finite() else None


def records(db: Session, start: date, end: date, heads: Iterable[str] | None = None) -> list[Rec]:
    """Every collected-money record in [start, end] (IST days), for the chosen heads (default all)."""
    want = set(heads or HEADS)
    out: list[Rec] = []

    def add(rec: Rec):
        if rec.amount is not None:
            out.append(rec)
    if "pooja" in want:
        for b in db.query(Booking).filter(*booking_filter(start, end)).all():
            add(Rec("pooja", ist_date_of(b.created_at), _dec(b.amount), b.payment_method or "Cash",
                           b.receipt_no or b.ticket_no or b.booking_code, b.devotee_name, b.payment_ref, b))
    if "donation" in want:
        for d in db.query(Donation).filter(*donation_filter(start, end)).all():
            add(Rec("donation", ist_date_of(d.created_at), _dec(d.amount), d.mode or "Cash",
                           d.receipt_no, d.donor_name, d.txn_ref, d))
    if "annadanam" in want:
        for a in db.query(Annadanam).filter(*annadanam_filter(start, end)).all():
            add(Rec("annadanam", paid_day(a.paid_at, a.created_at), _dec(a.amount), a.mode or "Cash",
                           a.code, a.donor, a.txn_ref, a))
    if "waste" in want:
        for s in db.query(WasteSale).filter(*waste_filter(start, end)).all():
            add(Rec("waste", paid_day(s.paid_at, s.created_at), _dec(s.amount), s.mode or "Cash",
                           s.code, s.vendor_name, s.txn_ref, s))
    if "open_sale" in want:
        for s in db.query(OpenSale).filter(*open_sale_filter(start, end)).order_by(OpenSale.id).all():
            add(Rec("open_sale", ist_date_of(s.sold_at), _dec(s.amount), s.payment_mode or "Cash",
                           s.receipt_no, s.buyer_name, s.payment_ref, s))
    if "auction" in want:
        from .routers.misc import auction_receipts
        for r in auction_receipts(db, start, end):
            add(Rec("auction", r["day"], _dec(r["amount"]), r["mode"] or "Cash",
                           r["code"], r["buyer"], r["ref"], r))
    if "hundi" in want:
        for h in (db.query(HundiCollection).options(selectinload(HundiCollection.items))
                  .filter(*hundi_filter(start, end)).all()):
            cash, _val = hundi_split(h)
            add(Rec("hundi", h.collected_on, _dec(cash), "Cash", h.code, "Hundi (Anonymous)", None, h))
    return out


def hundi_valuables(db: Session, start: date, end: date) -> dict:
    """Verified counts' valuables in [start, end] by collection date: the ₹ ESTIMATE of gold / silver /
    jewellery. Goes to the vault — never added to a money total."""
    n, total = 0, Decimal("0")
    for h in (db.query(HundiCollection).options(selectinload(HundiCollection.items))
              .filter(*hundi_filter(start, end)).all()):
        _cash, val = hundi_split(h)
        if val:
            n += 1
            total += val
    return {"count": n, "amount": float(total)}


def head_totals(recs: Iterable[Rec]) -> "OrderedDict[str, dict]":
    """Per head: count, amount, cash / online split (Decimal kept inside, floats out)."""
    acc = OrderedDict((k, {"count": 0, "amount": Decimal("0"), "cash": Decimal("0"), "upi": Decimal("0"),
                           "cash_cnt": 0, "upi_cnt": 0}) for k in HEADS)
    for r in recs:
        a = acc[r.head]
        a["count"] += 1
        a["amount"] += r.amount
        if r.cash:
            a["cash"] += r.amount; a["cash_cnt"] += 1
        else:
            a["upi"] += r.amount; a["upi_cnt"] += 1
    return OrderedDict((k, {**v, "amount": float(v["amount"]), "cash": float(v["cash"]), "upi": float(v["upi"])})
                       for k, v in acc.items())


def summary(db: Session, start: date, end: date) -> dict:
    """Per-head totals for [start, end] plus the grand total (hundi cash included) and the hundi
    valuables estimate on its own."""
    heads = head_totals(records(db, start, end))
    return {"heads": heads,
            "total": {"count": sum(h["count"] for h in heads.values()),
                      "amount": float(sum(Decimal(str(h["amount"])) for h in heads.values()))},
            "hundi_valuables": hundi_valuables(db, start, end)}


def growth_pct(current: float, previous: float):
    """% change, or None when there is nothing to compare with (the screen shows "—" / "new")."""
    if not previous:
        return None
    return round((current - previous) / previous * 100, 2)
