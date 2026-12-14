"""Open Sale (Stores & Inventory) — pieces still unsold after auction, sold at the counter.

Only a Committee member moves a piece to Open Sale and fixes its price (that is the approval);
the price can only be changed by the Committee too. Counter Staff and the Administrator sell
at exactly that price — one receipt (OSR-…) per piece. A piece nobody buys stays In Open Sale at
its store location (still the temple's stock) until it is sold, taken back to store by the
Committee, or marked damaged (stores.write_off).
"""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database import get_db
from .devotees import buyer_devotee
from ..helpers import assert_txn_date_open, assert_utr, ist_today, next_code_seq, validate_pagination
from ..models import DonationCategory, OpenSale, StockItem, StockMovement, StoreLocation
from ..security import RequireModule, RequireRole, log_action, client_ip, get_current_user
from .stores import _item_dict, _loc_names, _who, donation_codes, donation_code_match, take_pieces, merge_back, settle_bundle
from .stores_issue import _day_bounds_utc

router = APIRouter(prefix="/api/stores/open-sale", tags=["open-sale"])
read = RequireModule("Stores")
seller = RequireRole("Counter Staff")          # Counter Staff + Administrator


def committee_only(user=Depends(get_current_user)):
    """The Open Sale price is the Committee's decision alone — not even the Administrator's."""
    if user.role != "Committee":
        raise HTTPException(403, "Only a committee member can decide the Open Sale price.")
    return user


def _inr(v) -> str:
    from ..helpers import inr_text      # paise shown, Indian grouping (QA 2026-12-13, 4-15)
    return inr_text(v)


class MoveIn(BaseModel):
    piece_ids: list[int] = Field(..., min_length=1, max_length=500)
    price: Decimal = Field(..., gt=0, le=100000000)               # per piece — a bundle sells at this × pieces
    pieces: dict[int, int] = Field(default_factory=dict)         # bundles: how many of each go on sale (all if left out)

    @field_validator("price")
    @classmethod
    def _paise(cls, v):
        if v is not None and v != v.quantize(Decimal("0.01")):   # QA 2026-12-13, 4-16
            raise ValueError("A price can have at most 2 digits after the point (paise).")
        return v


class PriceIn(BaseModel):
    price: Decimal = Field(..., gt=0, le=100000000)

    @field_validator("price")
    @classmethod
    def _paise(cls, v):
        if v is not None and v != v.quantize(Decimal("0.01")):
            raise ValueError("A price can have at most 2 digits after the point (paise).")
        return v


class SellIn(BaseModel):
    buyer_name: str = Field(..., max_length=120)
    buyer_mobile: str | None = Field(default=None, max_length=20)
    mode: str = Field(default="Cash", pattern="^(Cash|UPI/QR Code)$")
    txn_ref: str | None = Field(default=None, max_length=60)
    pieces: int | None = Field(default=None, ge=1, le=500)      # several pieces of a bundle on sale: how many are bought
    devotee_id: int | None = None                                # picked from the devotee search (None = outsider)

    @field_validator("buyer_name")
    @classmethod
    def _name(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("Enter the buyer's name.")
        if not re.search(r"[^\W\d_]", v):              # digits only = a mobile typed into the name box
            raise ValueError("Enter the buyer's name in letters — it goes on the receipt.")
        return v

    @model_validator(mode="after")
    def _ref(self):
        if self.buyer_mobile and not re.fullmatch(r"[6-9]\d{9}", self.buyer_mobile.strip()):
            raise ValueError("Enter a valid 10-digit mobile number (starts with 6, 7, 8 or 9).")   # same words as the screen (2026-12-09)
        return self


def _move(db: Session, item: StockItem, user, action: str, detail: str) -> None:
    db.add(StockMovement(item_id=item.id, action=action, detail=detail, by=_who(user)))


def _sale_dict(s: OpenSale) -> dict:
    return {"id": s.id, "receipt_no": s.receipt_no, "stock_item_id": s.stock_item_id, "tag_id": s.tag_id,
            "item_name": s.item_name, "buyer_name": s.buyer_name, "buyer_mobile": s.buyer_mobile,
            "devotee_id": s.devotee_id, "devotee_code": s.devotee_code,
            "amount": float(s.amount), "payment_mode": s.payment_mode, "payment_ref": s.payment_ref,
            "price_set_by": s.price_set_by, "sold_by": s.sold_by, "sold_at": s.sold_at.isoformat() if s.sold_at else None}


@router.get("")
def list_open_sale(db: Session = Depends(get_db), user=Depends(read),
                   q: str = "", category_id: int | None = None, location_id: int | None = None):
    """Pieces on sale now; q matches the ID, item, donor or receipt."""
    names = _loc_names(db)
    query = db.query(StockItem).filter(StockItem.status == "In Open Sale")
    if q.strip():
        from ..helpers import like_text   # QA 2026-12-13, 5-11
        like = like_text(q)
        query = query.filter(or_(StockItem.tag_id.ilike(like, escape="\\"), StockItem.item_name.ilike(like, escape="\\"), StockItem.description.ilike(like, escape="\\"),
                                 StockItem.donor_name.ilike(like, escape="\\"), StockItem.source_ref.ilike(like, escape="\\"),
                                 donation_code_match(like)))
    if category_id:
        query = query.filter(StockItem.category_id == category_id)
    if location_id:
        query = query.filter(StockItem.location_id == location_id)
    items = query.order_by(StockItem.tag_id).all()
    codes = donation_codes(db, items)
    return {"items": [_item_dict(i, names, codes) for i in items]}


@router.get("/sales")
def list_open_sales(db: Session = Depends(get_db), user=Depends(read), q: str = "", mode: str = "",
                    date_from: date | None = None, date_to: date | None = None, page: int = 1, size: int = 25):
    """Sold in Open Sale, newest first; q matches the receipt, piece ID, item, buyer or mobile; dates are IST."""
    page, size = validate_pagination(page, size)
    query = db.query(OpenSale)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(OpenSale.receipt_no.ilike(like), OpenSale.tag_id.ilike(like), OpenSale.item_name.ilike(like),
                                 OpenSale.buyer_name.ilike(like), OpenSale.buyer_mobile.ilike(like)))
    if mode:
        query = query.filter(OpenSale.payment_mode == mode)
    start, end = _day_bounds_utc(date_from, date_to)
    if start:
        query = query.filter(OpenSale.sold_at >= start)
    if end:
        query = query.filter(OpenSale.sold_at < end)
    total, amount = query.with_entities(func.count(OpenSale.id), func.coalesce(func.sum(OpenSale.amount), 0)).one()
    rows = query.order_by(OpenSale.id.desc()).offset((page - 1) * size).limit(size).all()
    return {"items": [_sale_dict(s) for s in rows], "total": total, "amount": float(amount)}


@router.get("/count")
def open_sale_count(db: Session = Depends(get_db), user=Depends(read)):
    return {"total": int(db.query(func.coalesce(func.sum(StockItem.pieces), 0)).filter(StockItem.status == "In Open Sale").scalar() or 0)}


@router.post("/move")
def move_to_open_sale(body: MoveIn, request: Request, db: Session = Depends(get_db), user=Depends(committee_only)):
    """Committee: put pieces that came back unsold from an auction on Open Sale at a price."""
    items = db.query(StockItem).filter(StockItem.id.in_(body.piece_ids)).with_for_update().all()
    if len(items) != len(set(body.piece_ids)):
        raise HTTPException(404, "Some pieces no longer exist.")
    tracked_only = {c.id for c in db.query(DonationCategory).filter(DonationCategory.auctionable.is_(False)).all()}
    if any(i.category_id in tracked_only for i in items):
        raise HTTPException(422, "Gold / silver and other tracked-only items are never sold — they stay in store.")
    bad = [i.tag_id for i in items if i.status != "In Store" or not i.unsold_count]
    if bad:
        raise HTTPException(409, "Only pieces that came back unsold from an auction and are in store can go to Open Sale: "
                                 + ", ".join(sorted(bad)[:10]))
    now = datetime.now(timezone.utc)
    names = _loc_names(db)
    # a bundle puts only the pieces asked for on sale (no new sticker); the rest stay in it
    items = [take_pieces(db, i, body.pieces.get(i.id), user, "Open Sale") for i in items]
    for i in items:
        i.status, i.open_sale_price, i.open_sale_by, i.open_sale_at = "In Open Sale", body.price, _who(user), now
        _move(db, i, user, "Moved to Open Sale", f"price {_inr(body.price)} set by the committee; stays at {names.get(i.location_id, 'store')}")
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="StockItem",
               detail=f"Open Sale at {_inr(body.price)}: {', '.join(sorted(i.tag_id for i in items))[:200]}", ip=client_ip(request))
    from ..staff_alerts import open_sale_alert
    open_sale_alert(db, items, body.price, actor=user)     # Counter Staff sell them (2026-12-08)
    codes = donation_codes(db, items)
    return {"items": [_item_dict(i, names, codes) for i in items]}


def _on_sale(db: Session, iid: int, lock: bool = False) -> StockItem:
    q = db.query(StockItem).filter(StockItem.id == iid)
    item = (q.with_for_update() if lock else q).first()
    if not item:
        raise HTTPException(404, "Item not found")
    if item.status != "In Open Sale":
        raise HTTPException(409, f"{item.tag_id} is not in Open Sale (it is {item.status}).")
    return item


@router.put("/{iid}/price")
def change_price(iid: int, body: PriceIn, request: Request, db: Session = Depends(get_db), user=Depends(committee_only)):
    item = _on_sale(db, iid, lock=True)      # one at a time with a sale (QA 2026-12-13, 4-4)
    old = item.open_sale_price
    item.open_sale_price, item.open_sale_by, item.open_sale_at = body.price, _who(user), datetime.now(timezone.utc)
    _move(db, item, user, "Open Sale price", f"{_inr(old)} → {_inr(body.price)} (committee)")
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="StockItem",
               detail=f"Open Sale price {item.tag_id}: {_inr(old)} → {_inr(body.price)}", ip=client_ip(request))
    return _item_dict(item, _loc_names(db))


@router.post("/{iid}/back")
def back_to_store(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(committee_only)):
    """Committee takes a piece off Open Sale (e.g. to auction it again)."""
    item = _on_sale(db, iid, lock=True)      # one at a time with a sale (QA 2026-12-13, 4-4)
    item.status, item.open_sale_price = "In Store", None
    _move(db, item, user, "Back to store", f"taken off Open Sale by the committee; at {_loc_names(db).get(item.location_id, 'store')}")
    item = merge_back(db, item, user, "taken off Open Sale by the committee")   # a bundle's pieces go back into it
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="StockItem", detail=f"Off Open Sale {item.tag_id}",
               ip=client_ip(request))
    return _item_dict(item, _loc_names(db))


REPEAT_SECONDS = 10


def _refuse_repeat(db: Session, item: StockItem, body: SellIn, user) -> None:
    """A double-click / re-sent Sell must not sell twice (2026-12-09): the same clerk selling the same
    piece (or another part of the same bundle) to the same buyer within a few seconds is refused."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=REPEAT_SECONDS)   # sold_at is naive UTC
    family = [StockItem.id == item.id] + ([StockItem.bundle_id == item.bundle_id] if item.bundle_id else [])
    dup = (db.query(OpenSale.receipt_no).join(StockItem, StockItem.id == OpenSale.stock_item_id)
           .filter(or_(*family), OpenSale.sold_by == user.username, OpenSale.sold_at >= since,
                   func.lower(OpenSale.buyer_name) == body.buyer_name.lower())
           .order_by(OpenSale.id.desc()).first())
    if dup:
        raise HTTPException(409, f"{item.tag_id} was just sold to this buyer ({dup[0]}) — reload the list before selling again.")


@router.post("/{iid}/sell", status_code=201)
def sell(iid: int, body: SellIn, request: Request, db: Session = Depends(get_db), user=Depends(seller)):
    """Counter Staff / Administrator sell at the Committee's price — never another amount."""
    item = _on_sale(db, iid, lock=True)
    if body.pieces and body.pieces > (item.pieces or 1):
        raise HTTPException(422, f"{item.tag_id}: only {item.pieces} piece(s) are on sale.")
    _refuse_repeat(db, item, body, user)
    today = ist_today()                                              # the temple's day, not the server's
    assert_txn_date_open(db, today, label="today")                 # money lands today: not on a closed day
    # One UTR rule on every bill (6–40 letters / digits, never on two bills) — 2026-11-15
    ref = assert_utr(db, body.txn_ref, required=True) if body.mode == "UPI/QR Code" else None
    seq = next_code_seq(db, "open_sale_receipt", db.query(func.max(OpenSale.id)).scalar() or 0)
    # some of the pieces on sale bought: they leave as their own part, the rest stay on sale
    item = take_pieces(db, item, body.pieces, user, f"Open Sale OSR-{today.year}-{seq:04d}") if item.bundle_id else item
    n = item.pieces or 1
    name = item.description or item.item_name
    dev = buyer_devotee(db, body.devotee_id, body.buyer_mobile)       # a devotee, or None = outsider
    sale = OpenSale(receipt_no=f"OSR-{today.year}-{seq:04d}", stock_item_id=item.id, tag_id=item.tag_id,
                    item_name=(f"{name} × {n}" if n > 1 else name)[:120], buyer_name=body.buyer_name,
                    buyer_mobile=(body.buyer_mobile or "").strip() or None,
                    devotee_id=dev.id if dev else None, amount=Decimal(str(item.open_sale_price)) * n,
                    payment_mode=body.mode, payment_ref=ref,
                    price_set_by=item.open_sale_by, sold_by=user.username)
    db.add(sale); db.flush()
    item.status, item.sold_amount = "Sold", sale.amount
    settle_bundle(db, item, user)
    _move(db, item, user, "Sold (Open Sale)", f"to {body.buyer_name} for {_inr(sale.amount)} — {sale.receipt_no}, "
                                              f"{'Online' if body.mode == 'UPI/QR Code' else 'Cash'}")
    db.commit(); db.refresh(sale)
    log_action(db, username=user.username, action="CREATE", entity="OpenSale",
               detail=f"{sale.receipt_no} {item.tag_id} {body.buyer_name} ₹{sale.amount} {body.mode}", ip=client_ip(request))
    return _sale_dict(sale)
