"""Lot auctions from Stores & Inventory — tagged pieces sold to one or more buyers.

Create (2026-12-10): picked pieces go from In Store to In Auction, each with its own base price
(the lot's base is their sum), and the committee member who will be present is named — no approval
before the auction. Record result: one line per buyer (pieces + amount, never below the base of
those pieces); pieces on no line are unsold. The result waits for that member's approval (or the
Administrator's): only then sold pieces become Sold (with their share of the buyer's amount) and
unsold pieces go back to their store location, and buyers can pay. It can be corrected until a
buyer pays (an approved outcome is undone first, and it waits for approval again). Each buyer pays
separately and gets their own receipt. The single-item auction flow lives in misc.py and calls
into here for lot auctions.
"""
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from .devotees import buyer_devotee
from ..helpers import assert_txn_date_open, assert_utr, ist_today, next_code_seq
from ..models import Auction, AuctionPiece, AuctionSale, Devotee, DonationCategory, StockItem, StockMovement, StoreLocation
from ..schemas import AuctionOut, AuctionPaymentIn, AuctionStockCreate, DonationVoidIn, LotResultIn
from ..security import RequireModule, RequireRole, log_action, client_ip
from ..helpers import is_indian_mobile  # mobile / email format (2026-11-26)

router = APIRouter(prefix="/api/auctions", tags=["auction-lots"])
a_write = RequireModule("Auction", write=True)
a_pay = RequireRole("Counter Staff")
a_create = RequireRole("Counter Staff")   # the Committee approves results, it does not create (2026-11-15)
LOCKED = ("Paid", "Partially Paid")


def _who(user) -> str:
    return getattr(user, "name", None) or user.username


def _inr(v) -> str:
    from ..helpers import inr_text      # paise shown, Indian grouping (QA 2026-12-13, 4-15)
    return inr_text(v)


def _move(db: Session, item: StockItem, user, action: str, detail: str) -> None:
    db.add(StockMovement(item_id=item.id, action=action, detail=detail, by=_who(user)))


def _range(tags: list[str]) -> str:
    tags = sorted(tags)
    return tags[0] if len(tags) == 1 else f"{tags[0]} … {tags[-1]} ({len(tags)})"


def _loc_name(db: Session, lid) -> str:
    loc = db.get(StoreLocation, lid) if lid else None
    return loc.name if loc else "store"


def _lot(db: Session, aid: int) -> Auction:
    from .misc import _get_auction   # void / paid checks shared with single-item auctions
    au = _get_auction(db, aid)
    if not au.from_stock:
        raise HTTPException(409, "This is a single-item auction — record its result the usual way.")
    return au


def create_lot(db: Session, user, category_id: int, piece_ids: list[int], prices: dict | None, auction_date: date,
               start_time: str, description: str | None, notes: str | None, reauction_of: str | None = None,
               pieces: dict | None = None, *, member=None, per_piece: dict | None = None, officer=None) -> Auction:
    """Shared by create and re-auction: pieces must be In Store and of one tagged category, each with
    its own base price — `prices[id]` for the line as picked (a bundle line: for all its pieces), or
    `per_piece[id]` × the pieces on the line (re-auction). A bundle sends only `pieces[id]` of its
    pieces (all when left out) as one line of the lot — sold whole to one buyer."""
    from .stores import take_pieces
    from .misc import _au_log, present_member
    cat = db.get(DonationCategory, category_id)
    if not cat or cat.tracking != "Tagged":
        raise HTTPException(422, "Choose a tagged item type from the Stock Register.")
    if cat.auctionable is False:
        raise HTTPException(422, f"{cat.name} is tracked only — it is not auctioned (Donation Master → Can be auctioned).")
    if len(set(piece_ids)) != len(piece_ids):
        raise HTTPException(422, "A piece is picked twice.")
    items = (db.query(StockItem).filter(StockItem.id.in_(piece_ids)).order_by(StockItem.tag_id)
             .with_for_update().all())
    if len(items) != len(piece_ids):
        raise HTTPException(404, "Some picked pieces no longer exist.")
    bad = [i.tag_id for i in items if i.status != "In Store" or i.category_id != cat.id]
    if bad:
        raise HTTPException(409, f"Not available for auction (not In Store or another item type): {', '.join(sorted(bad)[:10])}")
    from .misc import check_auction_date
    check_auction_date(db, auction_date, user, start_time)   # today … the window ahead; a time still to come today
    member = member or present_member(db, None)       # the committee member present is required (2026-12-10)
    seq = next_code_seq(db, "auction", db.query(func.max(Auction.id)).scalar() or 0)
    code = f"AUC-{ist_today().year}-{str(seq).zfill(4)}"
    lines = []                                                       # (moving record, its line's base)
    for i in items:
        moving = take_pieces(db, i, (pieces or {}).get(i.id), user, f"auction {code}")
        n = moving.pieces or 1
        base = (Decimal(str(prices[i.id])) if prices is not None
                else Decimal(str((per_piece or {}).get(i.id) or 0)) * n)
        if base <= 0:
            raise HTTPException(422, "Enter a base price above ₹0 for every item.")
        lines.append((moving, base))
    count = sum((m.pieces or 1) for m, _ in lines)                  # pieces, a bundle's part counting all of its
    total = sum((b for _, b in lines), Decimal("0"))
    tags = [m.tag_id for m, _ in lines]
    au = Auction(code=code, item=f"{cat.name} × {count}",
                 description=description, base_amount=total, current_amount=total, bids=0, status="Scheduled",
                 auction_date=auction_date, start_time=start_time, notes=notes, from_stock=True,
                 stock_category_id=cat.id, reauction_of=reauction_of, created_by=user.username,
                 approval_status="Approved", committee_member_id=member.id,
                 officer_id=officer.id if officer else None, officer=officer.name if officer else None)
    _au_log(au, user, "Created", (f"Re-auction of {reauction_of} — " if reauction_of else "")
            + f"lot of {count}: {_range(tags)} — base {_inr(total)} in all; member present: {member.name}"
            + (f"; officer: {officer.name}" if officer else ""))
    db.add(au); db.flush()
    for m, base in lines:
        au.pieces.append(AuctionPiece(stock_item_id=m.id, tag_id=m.tag_id, base_price=base, pieces=m.pieces or 1))
        m.status, m.last_auction_code = "In Auction", au.code
        _move(db, m, user, "Put in auction", f"{au.code} on {auction_date} — base {_inr(base)}")
    return au


@router.post("/stock", response_model=AuctionOut, status_code=201)
def create_stock_auction(body: AuctionStockCreate, request: Request, db: Session = Depends(get_db), user=Depends(a_create)):
    from .misc import present_member, auction_officer
    member = present_member(db, body.committee_member_id)
    officer = auction_officer(db, body.officer_id)
    au = create_lot(db, user, body.category_id, body.piece_ids, {i.piece_id: i.base_price for i in body.items},
                    body.auction_date, body.start_time, (body.description or "").strip() or None,
                    (body.notes or "").strip() or None, pieces=body.pieces, member=member, officer=officer)
    db.commit(); db.refresh(au)
    log_action(db, username=user.username, action="CREATE", entity="Auction",
               detail=f"{au.code} lot {au.item}", ip=client_ip(request))
    return au


@router.put("/{aid}/lot-result", response_model=AuctionOut)
def record_lot_result(aid: int, body: LotResultIn, request: Request, db: Session = Depends(get_db), user=Depends(a_write)):
    """Record (or correct, until a buyer pays) who bought which pieces. It waits for the committee
    member present (or the Administrator) to approve it; stock moves only then."""
    from .misc import _au_log, _member_name, _send_for_approval
    from .. import staff_alerts
    au = _lot(db, aid)
    if au.reauctioned_to:
        raise HTTPException(409, f"This lot is already re-auctioned as {au.reauctioned_to} — the result cannot change.")
    from .misc import assert_auction_held
    assert_auction_held(au)                      # not before the day, nor today before its start time
    pieces = {p.id: p for p in au.pieces}
    # A Committee member sees buyers' numbers masked (app/privacy.py): a masked number sent back stands
    # for this auction's earlier buyer, or the picked devotee's — never stored masked (2026-12-07)
    from ..privacy import unmask
    earlier = [s_.buyer_mobile for s_ in au.sales]
    for line in body.lines:
        picked = db.get(Devotee, line.devotee_id) if line.devotee_id else None
        line.buyer_mobile = unmask(line.buyer_mobile, *earlier, picked.mobile if picked else None,
                                   who=line.buyer_name)
    # Each buyer's 10-digit mobile — to contact them for payment (2026-11-15)
    for line in body.lines:
        m = (line.buyer_mobile or "").strip()
        if not is_indian_mobile(m):
            raise HTTPException(422, f"{line.buyer_name}: enter the buyer's 10-digit mobile number.")
    seen: set[int] = set()
    for n, line in enumerate(body.lines, start=1):
        for pid in line.piece_ids:
            if pid not in pieces:
                raise HTTPException(422, f"Line {n}: a piece is not part of this auction.")
            if pid in seen:
                raise HTTPException(422, f"{pieces[pid].tag_id} is on more than one buyer's line.")
            seen.add(pid)
        reserve = sum((Decimal(str(pieces[pid].base_price)) for pid in line.piece_ids), Decimal("0"))
        if line.amount < reserve:
            raise HTTPException(422, f"{line.buyer_name}: {_inr(line.amount)} is below the base of {_inr(reserve)} "
                                     f"for {sum((pieces[pid].pieces or 1) for pid in line.piece_ids)} piece(s).")
    # Re-recording replaces the earlier lines (only before any buyer paid — _lot checks that). An
    # approved outcome already moved the stock: undo it first.
    corrected = au.status in ("Completed", "Unsold")
    if au.verification_status == "Verified" and corrected:
        assert_pieces_still_here(db, au)         # AUD-4.01: never sell a piece that has moved on
        undo_outcome(db, au, user)
    for p in au.pieces:
        p.result, p.sale_id, p.sold_amount = "Unsold", None, None
    au.sales.clear()
    db.flush()
    total = Decimal("0")
    for line in body.lines:
        dev = buyer_devotee(db, line.devotee_id, line.buyer_mobile)
        sale = AuctionSale(buyer_name=line.buyer_name, buyer_mobile=(line.buyer_mobile or "").strip() or None,
                           devotee_id=dev.id if dev else None, amount=line.amount)
        au.sales.append(sale); db.flush()
        for pid, part in zip(line.piece_ids, split_by_base(line.amount, [pieces[pid] for pid in line.piece_ids])):
            p = pieces[pid]
            p.result, p.sale_id, p.sold_amount = "Sold", sale.id, part
        total += line.amount
    sold = sum((pieces[pid].pieces or 1) for pid in seen)                 # pieces: a bundle's line counts all
    unsold = sum((p.pieces or 1) for p in pieces.values()) - sold
    au.status = "Completed" if body.lines else "Unsold"
    au.current_amount = total
    au.winner = (", ".join(l.buyer_name for l in body.lines)[:120]) or None
    if body.bids is not None:
        au.bids = body.bids
    _send_for_approval(au, user)
    summary = (f"Sold {sold} of {sold + unsold} to {len(body.lines)} buyer(s) for {_inr(total)}" if body.lines
               else f"Unsold — none of the {sold + unsold} pieces") + (f"; {unsold} unsold" if body.lines and unsold else "")
    summary += f" — waiting for approval by {_member_name(au)}"
    _au_log(au, user, "Result corrected" if corrected else "Result recorded", summary)
    db.commit(); db.refresh(au)
    log_action(db, username=user.username, action="UPDATE", entity="Auction", detail=f"{au.code} {summary}"[:250],
               ip=client_ip(request))
    staff_alerts.auction_alert(db, au, "result", actor=user, changed=corrected)    # the member + Administrator
    return au


def split_by_base(amount, lines) -> list[Decimal]:
    """A buyer's amount over their lines in proportion to each line's base price (a bundle part's
    base already counts its pieces), every paisa kept: the last line takes what is left over. Lines
    with no base share equally (QA 2026-12-13, 4-13 — it used to split equally regardless)."""
    amount = Decimal(str(amount))
    bases = [Decimal(str(getattr(x, "base_price", None) or 0)) for x in lines]
    if not lines:
        return []
    total = sum(bases, Decimal("0"))
    if total <= 0:
        bases, total = [Decimal("1")] * len(lines), Decimal(len(lines))
    parts = [(amount * b / total).quantize(Decimal("0.01"), rounding=ROUND_DOWN) for b in bases[:-1]]
    return parts + [amount - sum(parts, Decimal("0"))]


def _left_this_lot(db: Session, au: Auction, p, item: StockItem) -> str | None:
    """Why a piece of an approved result is no longer this lot's to re-sell, or None (AUD-4.01, 2026-12-15).
    After approval a sold piece stays Sold; an unsold one is back In Store (or merged into its bundle) and
    may since have gone to Open Sale, another lot, a write-off, an issue slip, …"""
    from .stores import MERGED
    if item is None:
        return "it is no longer in stock"
    if item.last_auction_code != au.code:
        return f"it is now in {item.last_auction_code}" if item.last_auction_code else "it has left this auction"
    if p.result == "Sold":
        return None if item.status == "Sold" else f"it is now {item.status}"
    if item.status == "In Store":
        return None
    if item.status == MERGED:
        root = db.query(StockItem).filter(StockItem.id == item.bundle_id).with_for_update().first() if item.bundle_id else None
        if root is None:
            return "its bundle is gone"
        if root.status != "In Store":
            return f"its bundle {root.tag_id} is now {root.status}"
        if (root.pieces or 0) < (item.tagged_pieces or 1):
            return f"its pieces are no longer all in bundle {root.tag_id}"
        return None
    if item.status == "Sold":
        return "it was sold in Open Sale"
    return f"it is now {item.status}"


def assert_pieces_still_here(db: Session, au: Auction) -> None:
    """Lock the lot's pieces and refuse a correction once any of them has moved on (409)."""
    ids = [p.stock_item_id for p in au.pieces]
    items = {i.id: i for i in db.query(StockItem).filter(StockItem.id.in_(ids)).with_for_update().populate_existing()}
    for p in au.pieces:
        why = _left_this_lot(db, au, p, items.get(p.stock_item_id))
        if why:
            raise HTTPException(409, f"{p.tag_id} has left this auction ({why}) — the result can no longer be corrected.")


def apply_outcome(db: Session, au: Auction, user) -> str:
    """The result is approved (2026-12-10): sold pieces become Sold, unsold pieces go back to their store."""
    from .stores import merge_back, settle_bundle
    buyers = {s.id: s.buyer_name for s in au.sales}
    sold = unsold = 0
    for p in au.pieces:                          # AUD-4.01: every piece must still be in this auction
        item = db.query(StockItem).filter(StockItem.id == p.stock_item_id).with_for_update().first()
        if item is None or item.status != "In Auction" or item.last_auction_code != au.code:
            raise HTTPException(409, f"{p.tag_id} is no longer in this auction "
                                     f"({item.status if item else 'not in stock'}) — the result cannot be approved.")
    for p in au.pieces:
        item = db.get(StockItem, p.stock_item_id)
        if p.result == "Sold":
            item.status, item.sold_amount = "Sold", p.sold_amount
            _move(db, item, user, "Sold", f"to {buyers.get(p.sale_id)} for {_inr(p.sold_amount)} in {au.code}")
            settle_bundle(db, item, user)
            sold += p.pieces or 1
        else:
            item.status = "In Store"
            item.unsold_count = (item.unsold_count or 0) + 1
            _move(db, item, user, "Unsold", f"in {au.code}, back to {_loc_name(db, item.location_id)}")
            merge_back(db, item, user, f"unsold in {au.code}")     # a bundle's pieces go back into it
            unsold += p.pieces or 1
    return f"{sold} sold to {len(au.sales)} buyer(s) for {_inr(au.current_amount)}, {unsold} back to store"


def undo_outcome(db: Session, au: Auction, user) -> None:
    """Correcting a recorded result: this lot's pieces go back to In Auction first."""
    from .stores import MERGED, unmerge
    for p in au.pieces:
        item = db.get(StockItem, p.stock_item_id)
        if item.last_auction_code != au.code:
            continue
        if item.status == MERGED and p.result != "Sold":           # unsold pieces went back into their bundle
            unmerge(db, item, user, f"{au.code} result corrected")
        if item.status == "Sold":
            item.status, item.sold_amount = "In Auction", None
        elif item.status == "In Store" and p.result != "Sold":
            item.status = "In Auction"
            item.unsold_count = max((item.unsold_count or 1) - 1, 0)
        else:
            continue
        _move(db, item, user, "Result corrected", f"{au.code} — back in the auction")


def release_pieces(db: Session, au: Auction, user, why: str) -> None:
    """Auction voided: every piece still tied to it returns to its store location."""
    from .stores import merge_back
    for p in au.pieces:
        item = db.get(StockItem, p.stock_item_id)
        if item.status in ("In Auction", "Sold") and item.last_auction_code == au.code:
            item.status, item.sold_amount = "In Store", None
            _move(db, item, user, "Back to store", f"{why} — {au.code}; back to {_loc_name(db, item.location_id)}")
            merge_back(db, item, user, f"{why} — {au.code}")


@router.post("/{aid}/sales/{sid}/payment", response_model=AuctionOut)
def collect_sale_payment(aid: int, sid: int, body: AuctionPaymentIn, request: Request,
                         db: Session = Depends(get_db), user=Depends(a_pay)):
    """One buyer pays for their pieces and gets their own receipt."""
    from .misc import _au_log
    # Lock the auction and this buyer's row so a repeated request cannot record the payment twice
    au = db.query(Auction).filter(Auction.id == aid).with_for_update(of=Auction).first()
    if not au or not au.from_stock:
        raise HTTPException(404, "Lot auction not found")
    if au.status != "Completed":
        raise HTTPException(409, "Payment can only be collected once the result is recorded.")
    from .misc import assert_result_approved
    assert_result_approved(au)                       # the member present approved it (2026-12-10)
    db.query(AuctionSale).filter(AuctionSale.id == sid).with_for_update().first()
    sale = next((s for s in au.sales if s.id == sid), None)
    if not sale:
        raise HTTPException(404, "Buyer not found in this auction")
    if sale.payment_status == "Paid":
        raise HTTPException(409, f"{sale.buyer_name} has already paid ({sale.receipt_no}).")
    if sale.payment_status == "Not Paid":
        raise HTTPException(409, f"{sale.buyer_name} was marked as not paying — their pieces went back to the store.")
    assert_txn_date_open(db, ist_today(), label="payment date")   # money is collected today
    ref = assert_utr(db, body.txn_ref, required=True) if body.mode == "UPI/QR Code" else None   # one rule everywhere
    seq = next_code_seq(db, "auction_receipt", db.query(func.max(Auction.id)).filter(Auction.receipt_no.isnot(None)).scalar() or 0)
    sale.receipt_no = f"AUCR-{ist_today().year}-{str(seq).zfill(4)}"
    sale.payment_status, sale.payment_mode = "Paid", body.mode
    sale.payment_ref = ref
    sale.paid_at, sale.paid_by = datetime.now(timezone.utc), user.username
    au.payment_status = _lot_payment(au)
    all_paid = au.payment_status == "Paid"
    if all_paid:
        au.paid_at, au.paid_by = sale.paid_at, user.username
    for p in au.pieces:
        if p.sale_id == sale.id:
            _move(db, db.get(StockItem, p.stock_item_id), user, "Paid", f"{sale.receipt_no} — {sale.buyer_name}")
    _au_log(au, user, "Payment collected", f"{sale.receipt_no} {sale.buyer_name} {_inr(sale.amount)} {sale.payment_mode}")
    db.commit(); db.refresh(au)
    log_action(db, username=user.username, action="UPDATE", entity="Auction",
               detail=f"Payment {sale.receipt_no} {au.code} {sale.buyer_name} ₹{sale.amount} {sale.payment_mode}",
               ip=client_ip(request))
    return au


def _lot_payment(au: Auction) -> str:
    """Paid once every buyer who is still buying has paid (a buyer marked "Not Paid" is out)."""
    live = [s for s in au.sales if s.payment_status != "Not Paid"]
    paid = [s for s in live if s.payment_status == "Paid"]
    if live and len(paid) == len(live):
        return "Paid"
    return "Partially Paid" if paid else "Pending"


@router.post("/{aid}/sales/{sid}/not-paid", response_model=AuctionOut)
def buyer_did_not_pay(aid: int, sid: int, body: DonationVoidIn, request: Request,
                      db: Session = Depends(get_db), user=Depends(RequireRole())):
    """A lot buyer did not pay (2026-11-15): the Administrator cancels that buyer's purchase with a
    reason — kept on record — and their pieces go back to the store (unsold), ready to re-auction.
    The other buyers' purchases are untouched."""
    from .misc import _au_log
    # Locked like collect_sale_payment (QA 2026-12-13, 4-1): "did not pay" and "collect payment" sent
    # together are handled one after the other, so a paid buyer is never also marked as not paying
    au = db.query(Auction).filter(Auction.id == aid).with_for_update(of=Auction).populate_existing().first()
    if not au or not au.from_stock or au.status == "Void":
        raise HTTPException(404, "Lot auction not found")
    db.query(AuctionSale).filter(AuctionSale.id == sid).with_for_update().populate_existing().first()
    sale = next((s for s in au.sales if s.id == sid), None)
    if not sale:
        raise HTTPException(404, "Buyer not found in this auction")
    from .misc import assert_result_approved
    assert_result_approved(au)
    if sale.payment_status != "Pending":
        if sale.payment_status == "Paid":
            raise HTTPException(409, f"{sale.buyer_name} has already paid ({sale.receipt_no}).")
        raise HTTPException(409, f"{sale.buyer_name} was already marked as not paying.")
    back = []
    for p in au.pieces:
        if p.sale_id != sale.id:
            continue
        item = db.get(StockItem, p.stock_item_id)
        p.result, p.sold_amount = "Unsold", None
        if item and item.last_auction_code == au.code and item.status == "Sold":
            item.status, item.sold_amount = "In Store", None
            item.unsold_count = (item.unsold_count or 0) + 1
            _move(db, item, user, "Back to store", f"{sale.buyer_name} did not pay in {au.code}; back to {_loc_name(db, item.location_id)}")
            back.append(item.tag_id)
            from .stores import merge_back
            merge_back(db, item, user, f"{sale.buyer_name} did not pay in {au.code}")
    sale.payment_status = "Not Paid"
    au.current_amount = sum((Decimal(str(s.amount)) for s in au.sales if s.payment_status != "Not Paid"), Decimal("0"))
    if not any(s.payment_status != "Not Paid" for s in au.sales):
        au.status = "Unsold"
    au.payment_status = _lot_payment(au) if au.status != "Unsold" else "Pending"
    detail = f"{sale.buyer_name} ({sale.buyer_mobile or '—'}) did not pay {_inr(sale.amount)} — {body.reason}; {len(back)} piece(s) back to store"
    _au_log(au, user, "Buyer did not pay", detail)
    db.commit(); db.refresh(au)
    log_action(db, username=user.username, action="UPDATE", entity="Auction", detail=f"{au.code}: {detail}"[:250],
               ip=client_ip(request))
    return au
