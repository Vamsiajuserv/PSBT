"""Donation management — cash / material / sponsorship (doc §Donation Management)."""
import re
from decimal import Decimal
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, func

from ..helpers import ist_today, next_code_seq, assert_positive, assert_txn_date_open, validate_pagination, EXPORT_MAX_SIZE, encrypt_pan, enforce_rate_limit, sort_expr, apply_column_filters, assert_utr, day_is_closed
from ..helpers import ist_day, ist_date_of
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Donation, Devotee
from ..schemas import DonationCreate, DonationOut, DonationVoidIn
from ..security import RequireModule, require_admin, log_action, client_ip, ADMIN_ROLES
from ..helpers import clean_mobile  # mobile / email format (2026-11-26)
from ..helpers import ONLINE_MODES, assert_payment_ref, indian_number   # every non-cash mode needs its reference (QA 2026-12-13, 3-8)
from ..helpers import to_number, clean_text, MAX_QTY   # one input rule (QA 2026-12-13, group C)

# Phase 1 Security (API-004): Rate limits for donation operations
DONATION_CREATE_RATE_LIMIT = 30  # max donations per minute per user
DONATION_RATE_WINDOW_MIN = 1

router = APIRouter(prefix="/api/donations", tags=["donations"])
read = RequireModule("Donations")
write = RequireModule("Donations", write=True)

DON_BASE = 1249   # first donation reads DON-0001249 to match the running counter


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    today = ist_today()
    month_start = today.replace(day=1)

    def amt(**f):
        # money only: goods (Material) are not money even when an amount was stored (QA 2026-12-13, 3-2)
        from ..money import donation_live
        q = db.query(func.coalesce(func.sum(Donation.amount), 0)).filter(donation_live())
        if f.get("on"):
            q = q.filter(ist_day(Donation.created_at) == f["on"])
        if f.get("since"):
            q = q.filter(ist_day(Donation.created_at) >= f["since"])
        return float(q.scalar() or 0)

    def cnt(**f):
        q = db.query(func.count(Donation.id)).filter(Donation.voided.isnot(True))
        if f.get("on"):
            q = q.filter(ist_day(Donation.created_at) == f["on"])
        if f.get("since"):
            q = q.filter(ist_day(Donation.created_at) >= f["since"])
        if f.get("type"):
            q = q.filter(Donation.donation_type == f["type"])
        if f.get("g80"):
            q = q.filter(Donation.g80.is_(True))
        return int(q.scalar() or 0)

    return {
        "today": {"count": cnt(on=today), "amount": amt(on=today)},
        "month": {"count": cnt(since=month_start), "amount": amt(since=month_start)},
        "month_amount": amt(since=month_start),
        "cash": cnt(type="Cash"), "material": cnt(type="Material"), "sponsorship": cnt(type="Sponsorship"),
        "g80_count": cnt(g80=True),
    }


# Column mapping for server-side sorting
SORT_COLUMNS = {
    "code": Donation.donation_code,
    "donor_name": Donation.donor_name,
    "donation_type": Donation.donation_type,
    "category_name": Donation.fund,
    "amount": Donation.amount,
    "mode": Donation.mode,
    "donated_on": func.coalesce(Donation.donated_on, ist_day(Donation.created_at)),
    "receipt_no": Donation.receipt_no,
    "created_at": Donation.created_at,
}


def _status_filter(query, model, status: str):
    """Register view (QA 2026-12-13, 3-17): voided receipts stay in the register, as the void dialog
    says — "" lists the valid ones (default), "voided" only the voided ones, "all" both."""
    status = (status or "").strip().lower()
    if status == "voided":
        return query.filter(model.voided.is_(True))
    if status == "all":
        return query
    if status:
        raise HTTPException(422, "Status must be all or voided.")
    return query.filter(model.voided.isnot(True))


@router.get("", response_model=dict)
def list_donations(q: str = "", type: str = "", category: str = "", mode: str = "",
                   start: date | None = None, end: date | None = None, status: str = "",
                   sort_by: str = "", sort_dir: str = "desc", col_filters: str = "",
                   page: int = 1, size: int = 50,
                   db: Session = Depends(get_db), user=Depends(read)):
    # Validate pagination parameters (DoS prevention); the export asks for every row (QA 2026-12-13, 7-2)
    page, size = validate_pagination(page, size, max_size=EXPORT_MAX_SIZE)
    query = _status_filter(db.query(Donation), Donation, status)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Donation.donor_name.ilike(like), Donation.receipt_no.ilike(like),
                                 Donation.donation_code.ilike(like), Donation.mobile.ilike(like)))
    if type:
        query = query.filter(Donation.donation_type == type)
    if category:
        query = query.filter(Donation.fund == category)
    if mode:
        # "Online" covers every way an online payment was stored (QA 2026-12-13, 3-22)
        query = query.filter(Donation.mode.in_(ONLINE_MODES) if mode in ONLINE_MODES else Donation.mode == mode)
    donated = func.coalesce(Donation.donated_on, ist_day(Donation.created_at))
    if start:
        query = query.filter(donated >= start)
    if end:
        query = query.filter(donated <= end)
    # Column-filter dropdowns apply to the whole result set, not just the visible page
    query = apply_column_filters(query, col_filters, SORT_COLUMNS)
    total = query.count()

    # Apply server-side sorting
    if sort_by and sort_by in SORT_COLUMNS:
        col = sort_expr(SORT_COLUMNS[sort_by])
        if sort_dir == "asc":
            query = query.order_by(col.asc(), Donation.id)
        else:
            query = query.order_by(col.desc(), Donation.id.desc())
    else:
        query = query.order_by(Donation.id.desc())

    rows = query.offset((page - 1) * size).limit(size).all()
    items = [DonationOut.model_validate(r).model_dump() for r in rows]
    _attach_stock(db, rows, items)
    return {"total": total, "page": page, "size": size, "items": items}


def _attach_stock(db: Session, rows: list[Donation], items: list[dict]) -> None:
    """Material rows: where the goods went in Stores & Inventory — "Tagged" pieces (with how
    many are tagged so far) or a "Quantity" balance under Consumables Stock — so the list can
    link a donation to its items. Two queries for the whole page."""
    from ..models import DonationCategory, StockItem
    mats = [r for r in rows if r.donation_type == "Material"]
    if not mats:
        return
    cats = {c.name: c for c in db.query(DonationCategory).filter(
        DonationCategory.type == "Material", DonationCategory.name.in_({r.fund for r in mats})).all()}
    pieces = dict(db.query(StockItem.donation_id, func.sum(StockItem.tagged_pieces))          # a bundle counts its pieces
                  .filter(StockItem.donation_id.in_([r.id for r in mats]), StockItem.bundle_id.is_(None))
                  .group_by(StockItem.donation_id).all())
    for r, d in zip(rows, items):
        cat = cats.get(r.fund) if r.donation_type == "Material" else None
        if cat and cat.tracking in ("Tagged", "Quantity"):
            d["stock"] = {"tracking": cat.tracking, "category_id": cat.id, "pieces": pieces.get(r.id, 0)}


def _whole_rupees(d):
    """New donations are in whole rupees, as on the screen — the owner's rule (15 Dec 2026, Q-VAL-3.A).
    250 and 250.00 pass; 250.50 is refused, never rounded. Only new donations: the 3 older rows with
    paise (RCPT-1938/1939/1945) are kept as they are, and refunds still take 2 decimals so they can be
    refunded in full."""
    if d is not None and d != d.to_integral_value():
        raise HTTPException(422, "Whole rupees only — remove the paise.")
    return d


def _value_metal(db: Session, data: dict) -> None:
    """Goods at the counter: the value the devotee states (optional, ₹ ≥ 0), printed as such on
    the receipt — gold / silver too since 2026-11-20 (client): grams stay mandatory, there is no
    purity and no daily rate. Either way the value is kept apart from `amount` — goods are not cash."""
    data["item_desc"] = (data.get("item_desc") or "").strip() or None
    data["purity"] = data["rate_per_g"] = None       # no purity / rate any more (client, 2026-11-20)
    data["est_value"] = data.get("est_value") or None


COUNT_UNITS = ("nos", "piece", "pieces", "packet", "count", "number")


def _check_material_qty(db: Session, data: dict) -> None:
    """Goods at the counter (2026-11-15): the quantity is above zero; the unit is the category's own
    (Donation Master) — a typed "500 ml" of oil once went into a balance kept in Litres; pieces are
    whole numbers (2.5 sarees can never be tagged)."""
    from ..models import DonationCategory
    from .stores import _is_weight
    cat = db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.name == data.get("fund")).first()
    if cat and (cat.unit or "").strip():
        data["unit"] = cat.unit.strip()
    q = data.get("quantity")
    if q is None:
        return
    q = Decimal(str(q))
    if q <= 0:
        raise HTTPException(422, "The quantity must be more than zero.")
    if q > Decimal("1000000"):
        raise HTTPException(422, "The quantity is too large — check the number.")
    unit = (data.get("unit") or "").strip().lower()
    whole = (cat is not None and cat.tracking == "Tagged" and not _is_weight(cat.unit)) or unit in COUNT_UNITS
    if whole and q != q.to_integral_value():
        raise HTTPException(422, f"Enter a whole number of {data.get('unit') or 'pieces'}.")
    data["quantity"] = q


def _check_expiry(db: Session, data: dict) -> None:
    """A best-before date is kept only for consumables (quantity items) and is today or later."""
    from ..models import DonationCategory
    if not data.get("expiry_date"):
        return
    cat = (db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.name == data.get("fund"))
           .first())
    if not cat or cat.tracking != "Quantity":
        data["expiry_date"] = None
        return
    # Today or later (client, 2026-12-10) — goods already past it are not taken in as a donation
    if data["expiry_date"] < ist_today():
        raise HTTPException(422, "The best-before date cannot be before today.")


def _check_category(db: Session, data: dict) -> None:
    """The category must be one in Donation Master, in use, and of the donation's kind (Cash /
    Material / Sponsorship) — a typed or switched-off name would split the reports (2026-11-15)."""
    from ..models import DonationCategory
    kind = getattr(data.get("donation_type"), "value", data.get("donation_type")) or "Cash"
    fund = (data.get("fund") or "").strip()
    cat = db.query(DonationCategory).filter(DonationCategory.name == fund, DonationCategory.type == kind).first()
    if cat is None:
        raise HTTPException(422, f"Choose a {kind} category from Donation Master.")
    if not cat.active:
        raise HTTPException(422, f"'{cat.name}' is not in use at present — choose another category.")
    data["fund"] = cat.name


def _check_date(db: Session, data: dict, user) -> None:
    """Counter Staff record today's donations; the Administrator may date one up to N days back
    (Settings › Donations & Payments) — never in the future (decision Q1)."""
    from .settings import donation_backdate_days
    today = ist_today()
    day = data.get("donated_on") or today
    data["donated_on"] = day
    if day >= today:
        return
    if user.role not in ADMIN_ROLES:
        raise HTTPException(422, "Donations are recorded for today — ask the Administrator to enter an earlier date.")
    days = donation_backdate_days(db)
    if (today - day).days > days:
        raise HTTPException(422, f"A donation can be dated at most {days} days back (Settings › Donations & Payments).")


def is_medical_fund(fund: str | None) -> bool:
    """A Medical donation fund (by name, e.g. "Medical Donation") — the only kind with 80G."""
    return "medical" in (fund or "").lower()


def is_80g(fund: str | None, donation_type: str | None) -> bool:
    """80G is for Medical MONEY donations only (QA 2026-12-13, 3-9; user 2026-12-14): goods given to a
    Medical category (medicines, equipment) carry no deductible amount under Section 80G — they get the
    normal receipt and the PAN stays optional."""
    kind = getattr(donation_type, "value", donation_type)
    return is_medical_fund(fund) and kind != "Material"


@router.post("", response_model=DonationOut, status_code=201)
def create_donation(body: DonationCreate, request: Request,
                    db: Session = Depends(get_db), user=Depends(write)):
    # Phase 1 Security (API-004): Rate limit donation creation
    enforce_rate_limit(db, f"donation_create:{user.username}", limit=DONATION_CREATE_RATE_LIMIT,
                       window_minutes=DONATION_RATE_WINDOW_MIN, ip=client_ip(request))
    data = body.model_dump()
    confirmed = data.pop("confirmed", False)
    # The donor's name is required, as on the screen (FORM-RULES 2026-12-09)
    data["donor_name"] = (data.get("donor_name") or "").strip()
    if not data["donor_name"]:
        raise HTTPException(422, "Please enter the donor name.")
    if len(data["donor_name"]) > 120:
        raise HTTPException(422, "The donor name can be at most 120 letters.")
    if data.get("notes") and len(data["notes"]) > 250:
        raise HTTPException(422, "Notes can be at most 250 letters.")
    # Money at most ₹99,999,999 with 2 decimals, a quantity with at most 2 (the columns' size) — refused,
    # never rounded or a 500 (QA 2026-12-13, 3-5 / 3-18). Zero / negative keep their own messages below.
    data["amount"] = _whole_rupees(to_number(data.get("amount") or 0, "Donation amount", places=2, positive=False))
    if data.get("quantity") is not None:
        data["quantity"] = to_number(data["quantity"], "Quantity", places=2, max_value=MAX_QTY, positive=False)
    if data.get("est_value") is not None:
        data["est_value"] = _whole_rupees(to_number(data["est_value"], "Estimated value", places=2, allow_zero=True))
    data["unit"] = clean_text(data.get("unit"), "Unit", max_len=20, required=False)
    _check_category(db, data)
    _check_date(db, data, user)
    # Walk-in donor's mobile: link the devotee on that number, or register them (one devotee per phone)
    data["mobile"] = clean_mobile(data.get("mobile"), foreign_needs_code=True)
    if not data.get("devotee_id") and data["mobile"]:
        from .devotees import link_devotee_by_mobile
        data["devotee_id"] = link_devotee_by_mobile(db, data.get("donor_name"), data["mobile"])
    elif data.get("devotee_id") and not data["mobile"]:
        dev = db.get(Devotee, data["devotee_id"])
        data["mobile"] = dev.mobile if dev else None
    # Cash/sponsorship donations must carry a positive amount; material donations
    # are recorded by quantity, not cash. Reject back-dating onto a closed day.
    if data.get("donation_type") == "Material":
        _check_material_qty(db, data)
        if not data.get("quantity") or not (data.get("unit") or "").strip():
            raise HTTPException(422, "Material donations require a quantity and a unit.")
        if float(data.get("amount") or 0) < 0:
            raise HTTPException(422, "Donation amount cannot be negative.")
        data["mode"] = "-"   # no payment for goods (matches existing material rows)
        # Goods are never money (QA 2026-12-13, D; user 2026-12-14): an amount sent for goods is the value
        # the devotee stated — kept as the estimated value (when none was given), never as cash
        if float(data.get("amount") or 0) > 0 and data.get("est_value") is None:
            data["est_value"] = data["amount"]
        data["amount"] = 0
        _value_metal(db, data)
        _check_expiry(db, data)
    else:
        assert_positive(data.get("amount"), "Donation amount")
        data["purity"] = data["item_desc"] = data["expiry_date"] = None
        # Every non-cash mode carries its reference: Online its UTR (never on two bills), a cheque its
        # number, a card its reference — kept on the receipt (QA 2026-12-13, 3-8)
        data["txn_ref"] = assert_payment_ref(db, data.get("mode"), data.get("txn_ref"))
        # A very large amount is confirmed at the counter first (Settings › Donations & Payments)
        from .settings import donation_confirm_amount
        limit = donation_confirm_amount(db)
        if limit and float(data["amount"]) > limit and not confirmed:
            raise HTTPException(409, f"₹{indian_number(data['amount'])} is more than ₹{indian_number(limit)} — check the amount and confirm it to record this donation.")
    # 80G tax exemption applies ONLY to Medical money donations, and there it is mandatory: a Medical
    # money donation always issues an 80G receipt and needs a valid PAN and the donor's address (Form
    # 10BD / 10BE — QA 2026-12-13, 3-10). Every other donation (cash, sponsorship, annadanam, and goods —
    # Medical goods too, 3-9) has no 80G and the PAN / address stay optional.
    data["address"] = clean_text(data.get("address"), "Address", max_len=250, required=False)
    if is_80g(data.get("fund"), data.get("donation_type")):
        data["g80"] = True
    if data.get("g80"):
        if data.get("donation_type") == "Material" and is_medical_fund(data.get("fund")):
            raise HTTPException(422, "80G is only for money donations — goods (medicines, equipment…) get the normal receipt.")
        if not is_medical_fund(data.get("fund")):
            raise HTTPException(422, "80G tax exemption applies only to Medical donations.")
        pan = (data.get("pan") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan):
            raise HTTPException(422, "A valid PAN (e.g. ABCDE1234F) is required for an 80G receipt.")
        if not data["address"] or len(data["address"]) < 10:
            raise HTTPException(422, "Enter the donor's full address — it is required on an 80G receipt.")
        # Phase 1 Security (PRIV-001): Encrypt PAN at rest
        data["pan"] = encrypt_pan(pan)
    elif (data.get("pan") or "").strip():
        # An optional PAN must still be a real one (client, 2026-11-26) — a wrong one was stored as typed,
        # unencrypted; it is refused now, and a valid one is encrypted like an 80G PAN.
        pan = data["pan"].strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan):
            raise HTTPException(422, "Invalid PAN format (e.g. ABCDE1234F) — correct it or leave it blank.")
        data["pan"] = encrypt_pan(pan)
    else:
        data["pan"] = None
    assert_txn_date_open(db, data.get("donated_on"), label="donation date")
    assert_txn_date_open(db, ist_today(), label="today")   # money lands today (closing buckets by created_at)
    seq = next_code_seq(db, "donation", DON_BASE + (db.query(func.max(Donation.id)).scalar() or 0))
    d = Donation(donation_code=f"DON-{str(seq).zfill(7)}", receipt_no=f"RCPT-{seq}",
                 created_by=user.username, **data)
    db.add(d)
    if d.devotee_id:
        dev = db.get(Devotee, d.devotee_id)
        if dev:
            dev.last_visit = ist_today()
    db.commit()
    db.refresh(d)
    log_action(db, username=user.username, action="CREATE", entity="Donation",
               detail=f"{d.fund} ₹{d.amount}", ip=client_ip(request))
    dev = db.get(Devotee, d.devotee_id) if d.devotee_id else None
    from .. import notifications as notif
    notif.notify(db, "donation_received", {
        "devotee": d.donor_name, "devotee_te": dev.name_te if dev else None, "fund": d.fund, "amount": f"{float(d.amount or 0):.2f}",
        "receipt": d.receipt_no,
    }, mobile=(dev.mobile if dev else None), email=(dev.email if dev else None),
        entity="Donation", entity_id=d.id, created_by=user.username)
    from ..staff_alerts import donation_alert
    donation_alert(db, d)          # live bell alert for Admin / Accounts / Stores (by kind)
    return d


def _assert_stock_allows_void(db: Session, d: Donation) -> None:
    """Stores & Inventory: a material donation already counted in stock cannot simply
    disappear — tagged pieces would be left without a receipt, and a used consumable
    would go below zero."""
    from ..models import DonationCategory, StockItem, StoreReceipt
    tagged = db.query(func.sum(StockItem.tagged_pieces)).filter(StockItem.donation_id == d.id,
                                                                StockItem.bundle_id.is_(None)).scalar() or 0
    if tagged:
        raise HTTPException(409, f"{tagged} piece(s) from {d.receipt_no} are already in the Stock Register — "
                                 "this receipt can no longer be voided.")
    # The store has recorded what arrived (e.g. "Fewer arrived"): the goods are the store's now (2026-11-15)
    if db.query(StoreReceipt.id).filter(StoreReceipt.donation_id == d.id).first():
        raise HTTPException(409, f"The store has already recorded the goods of {d.receipt_no} — it can no longer be voided.")
    cat = db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.name == d.fund).first()
    if cat and cat.tracking == "Quantity":
        from .consumables import _balance, _start
        from .stores import _qty
        start = _start(db)
        from .stores import consumables_cutoff, consumable_needs_receiving
        # not yet received at the store (2026-11-27): it is not in the balance, so voiding it takes nothing away
        if d.donated_on and d.donated_on >= start and not consumable_needs_receiving(d, consumables_cutoff(db)):
            left = Decimal(str(_balance(db, cat, start)["remaining"]))
            if left - Decimal(str(d.quantity or 0)) < 0:
                raise HTTPException(409, f"{d.fund}: only {_qty(left)} {cat.unit or ''} is left in Consumables Stock — "
                                         f"voiding this {_qty(d.quantity or 0)} would make the balance negative.")


@router.delete("/{did}", status_code=204)
def delete_donation(did: int, body: DonationVoidIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(require_admin)):
    """Soft-void: keep the money record (marked voided) instead of erasing it, so the
    receipt register and audit trail stay intact. The Administrator must give a reason
    (at least 5 characters); it is kept on the donation and in the audit trail."""
    # Locked like the refund (refunds._refundable): a void and a refund sent together run one after the
    # other, so the second sees the first — the money can no longer be taken out twice (VAL-3.03)
    d = (db.query(Donation).filter(Donation.id == did).with_for_update().populate_existing().first())
    if not d:
        raise HTTPException(404, "Donation not found")
    if d.voided:
        raise HTTPException(409, "This donation is already voided.")
    # A closed day is final (decision Q2): its closing must keep matching the register
    for day in {d.donated_on, ist_date_of(d.created_at) if d.created_at else None} - {None}:
        if day_is_closed(db, day):
            raise HTTPException(409, f"{day:%d %b %Y} is closed in Daily Closing — reopen that day in Daily Closing to void this receipt.")
    # A refund already took (part of) this money out on its own day; voiding would take the full
    # amount out again — the books would count the refunded part twice.
    from .refunds import refunded_so_far
    refunded = refunded_so_far(db, "Donation", d.id)
    if refunded > 0:
        raise HTTPException(409, f"₹{refunded:,.2f} of this donation was already refunded — it cannot also be voided "
                                 "(the refunded money would be taken out twice).")
    if d.donation_type == "Material":
        _assert_stock_allows_void(db, d)
    d.voided = True
    d.void_reason = body.reason
    log_action(db, username=user.username, action="UPDATE", entity="Donation",
               detail=f"Voided {d.receipt_no} — Reason: {body.reason}", ip=client_ip(request))
    db.commit()
    # its alert ("QA3 Gold Void · Gold · 5 Grams") stays in nobody's bell as unread (QA 2026-12-13, 3-20)
    from ..staff_alerts import settle_entity
    settle_entity(db, "Donation", d.id)
