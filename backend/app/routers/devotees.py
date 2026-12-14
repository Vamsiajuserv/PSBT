"""Devotee master-record management."""
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, or_, func, text
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Devotee, FamilyMember, Booking, Donation, Annadanam, Auction
from ..schemas import DevoteeCreate, DevoteeUpdate, DevoteeOut, PAN_UNCHANGED
from ..security import RequireModule, require_admin, log_action, client_ip
from ..helpers import gen_code, next_code_seq, validate_pagination, encrypt_pan, sort_expr
from ..helpers import is_indian_mobile, clean_mobile, clean_email  # mobile / email format (2026-11-26)
from ..helpers import ist_date_of, ist_today, mask_pan
from ..helpers import clean_text   # one input rule (QA 2026-12-13, group C)

router = APIRouter(prefix="/api/devotees", tags=["devotees"])

read = RequireModule("Devotees")
write = RequireModule("Devotees", write=True)


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    total = db.query(func.count(Devotee.id)).scalar() or 0
    active = db.query(func.count(Devotee.id)).filter(Devotee.status == "Active").scalar() or 0
    month_start = ist_today().replace(day=1)
    new_month = db.query(func.count(Devotee.id)).filter(Devotee.registered_on >= month_start).scalar() or 0
    repeat = db.query(func.count(func.distinct(Booking.devotee_id))).scalar() or 0
    # Devotee-Management KPIs (doc §Devotee Management)
    recent = db.query(func.count(Devotee.id)).filter(
        Devotee.registered_on >= ist_today() - timedelta(days=30)).scalar() or 0
    with_donations = db.query(func.count(func.distinct(Donation.devotee_id))).filter(
        Donation.devotee_id.isnot(None)).scalar() or 0
    annadanam_beneficiaries = db.query(func.coalesce(func.sum(Annadanam.plates), 0)).filter(Annadanam.voided.isnot(True)).scalar() or 0
    return {"total": total, "active": active, "new_this_month": new_month, "repeat": repeat,
            "recent_registrations": recent, "with_donations": with_donations,
            "annadanam_beneficiaries": int(annadanam_beneficiaries)}


# Devotee search (name + mobile) is only for screens that link a devotee to a record:
# Devotees, Counter / Other Sales (Counter), Donations, Auction and Annadanam. Roles
# holding none of these — Poojari (Sevas, Bookings) and Store Manager (Stores) — are refused.
lookup_reader = RequireModule("Devotees", "Counter", "Donations", "Auction", "Annadanam")


@router.get("/lookup")
def lookup_devotees(q: str = "", size: int = 10,
                    db: Session = Depends(get_db), user=Depends(lookup_reader)):
    """Lightweight devotee lookup for typeahead/linking purposes.

    Needs one of the modules in lookup_reader (Administrator always passes).
    Returns only basic devotee info: id, code, name, name_te, mobile.
    Used by the Counter, Donations, Auction, Annadanam, Other Sales and Devotees screens.
    """
    if not q or len(q.strip()) < 1:
        return {"items": []}
    # Limit size to prevent abuse
    size = min(size, 15)
    like = f"%{q}%"
    query = db.query(Devotee).filter(
        Devotee.status == "Active",
        or_(Devotee.name.ilike(like), Devotee.mobile.ilike(like), Devotee.code.ilike(like))
    )
    # Relevance ordering: name starting with query first
    rank = case((Devotee.name.ilike(f"{q}%"), 0), (Devotee.name.ilike(like), 1), else_=2)
    rows = query.order_by(rank, Devotee.id.desc()).limit(size).all()
    return {"items": [{"id": d.id, "code": d.code, "name": d.name, "name_te": d.name_te, "mobile": d.mobile} for d in rows]}


def buyer_devotee(db: Session, devotee_id: int | None, mobile: str | None):
    """The devotee an auction / Open Sale buyer is (2026-11-27): the one picked from the search, else the
    one devotee whose mobile is exactly the buyer's — so the same person is never kept as both a devotee
    and an outsider. None = an outsider. A family sharing one mobile (several devotees) is not guessed."""
    if devotee_id:
        d = db.get(Devotee, devotee_id)
        if not d or d.status != "Active":
            raise HTTPException(422, "That devotee was not found — search again, or enter the buyer by hand.")
        return d
    m = (mobile or "").strip()
    if not m:
        return None
    rows = db.query(Devotee).filter(Devotee.mobile == m, Devotee.status == "Active").limit(2).all()
    return rows[0] if len(rows) == 1 else None


@router.get("/buyer-lookup")
def buyer_lookup(q: str = "", db: Session = Depends(get_db), user=Depends(lookup_reader)):
    """Auction / Open Sale buyer box (2026-11-27): devotees first, then outsiders who bought before
    (name + mobile from earlier auction / Open Sale buyers — suggested again, never added to Devotees)."""
    from ..models import AuctionSale, OpenSale
    t = (q or "").strip()
    if len(t) < 3:
        return {"items": []}
    like = f"%{t}%"
    devs = (db.query(Devotee).filter(Devotee.status == "Active",
                                     or_(Devotee.name.ilike(like), Devotee.mobile.ilike(like), Devotee.code.ilike(like)))
            .order_by(case((Devotee.name.ilike(f"{t}%"), 0), else_=1), Devotee.id.desc()).limit(6).all())
    items = [{"kind": "devotee", "id": d.id, "code": d.code, "name": d.name, "name_te": d.name_te, "mobile": d.mobile}
             for d in devs]
    seen = {d.mobile for d in devs}
    past = []
    for model, at in ((AuctionSale, AuctionSale.created_at), (OpenSale, OpenSale.sold_at)):
        past += (db.query(model.buyer_name, model.buyer_mobile, at)
                 .filter(model.devotee_id.is_(None), model.buyer_mobile.isnot(None),
                         or_(model.buyer_name.ilike(like), model.buyer_mobile.ilike(like)))
                 .order_by(at.desc()).limit(20).all())
    past.sort(key=lambda r: r[2] or datetime.min, reverse=True)
    for name, mobile, _ in past:                       # latest name per mobile
        if mobile in seen or len(items) >= 8:
            continue
        seen.add(mobile)
        items.append({"kind": "buyer", "id": None, "code": None, "name": name, "name_te": None, "mobile": mobile})
    return {"items": items}


# Column mapping for server-side sorting
SORT_COLUMNS = {
    "code": Devotee.code,
    "name": Devotee.name,
    "mobile": Devotee.mobile,
    "city": Devotee.city,
    "status": Devotee.status,
    "registered_on": Devotee.registered_on,
    "last_visit": Devotee.last_visit,
}


@router.get("", response_model=dict)
def list_devotees(q: str = "", status: str = "", city: str = "",
                  sort_by: str = "", sort_dir: str = "desc",
                  page: int = 1, size: int = 20,
                  db: Session = Depends(get_db), user=Depends(read)):
    # Validate pagination parameters (DoS prevention)
    page, size = validate_pagination(page, size)
    query = db.query(Devotee)
    order = [Devotee.id.desc()]
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Devotee.name.ilike(like), Devotee.mobile.ilike(like),
                                 Devotee.code.ilike(like)))
        # Relevance: name starting with the query first, then name contains,
        # then mobile/code matches — newest first within each band (DEF-004).
        rank = case((Devotee.name.ilike(f"{q}%"), 0), (Devotee.name.ilike(like), 1), else_=2)
        order = [rank, Devotee.id.desc()]
    if status:
        query = query.filter(Devotee.status == status)
    if city:
        query = query.filter(Devotee.city == city)
    total = query.count()

    # An explicitly chosen column sort overrides the search-relevance ordering
    if sort_by and sort_by in SORT_COLUMNS:
        col = sort_expr(SORT_COLUMNS[sort_by])
        if sort_dir == "asc":
            order = [col.asc(), Devotee.id]
        else:
            order = [col.desc(), Devotee.id.desc()]

    rows = query.order_by(*order).offset((page - 1) * size).limit(size).all()
    return {"total": total, "page": page, "size": size,
            "items": [DevoteeOut.model_validate(r).model_dump() for r in rows]}


@router.get("/{did}", response_model=DevoteeOut)
def get_devotee(did: int, db: Session = Depends(get_db), user=Depends(read)):
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    return d


@router.get("/{did}/summary")
def devotee_summary(did: int, db: Session = Depends(get_db), user=Depends(read)):
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    total_bookings = db.query(func.count(Booking.id)).filter(Booking.devotee_id == did).scalar() or 0
    total_donations = db.query(func.count(Donation.id)).filter(Donation.devotee_id == did, Donation.voided.isnot(True)).scalar() or 0
    spent = _paid_booking_total(db, db.query(Booking).filter(Booking.devotee_id == did).all())
    spent += float(db.query(func.coalesce(func.sum(Donation.amount), 0)).filter(Donation.devotee_id == did, Donation.voided.isnot(True)).scalar() or 0)
    return {"total_bookings": total_bookings, "total_donations": total_donations,
            "total_spent": float(spent)}


def _paid_booking_total(db: Session, bookings) -> float:
    """Money a devotee really paid for poojas: paid bookings only, cancelled ones left out, and any
    refund paid back on a booking taken off (cancelled / unpaid bookings used to be counted)."""
    paid = [b for b in bookings if b.payment_status == "Paid" and b.status != "Cancelled"]
    if not paid:
        return 0.0
    from ..models import Refund
    refunded = dict(db.query(Refund.entity_id, func.coalesce(func.sum(Refund.amount), 0))
                    .filter(Refund.entity_type == "Booking", Refund.entity_id.in_([b.id for b in paid]))
                    .group_by(Refund.entity_id).all())
    return float(sum(max(float(b.amount or 0) - float(refunded.get(b.id) or 0), 0) for b in paid))


@router.get("/{did}/history")
def devotee_history(did: int, db: Session = Depends(get_db), user=Depends(read)):
    """Full temple history for a devotee — poojas + donations (doc §Devotee history)."""
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    bookings = db.query(Booking).filter(Booking.devotee_id == did).order_by(Booking.id.desc()).all()
    donations = db.query(Donation).filter(Donation.devotee_id == did, Donation.voided.isnot(True)).order_by(Donation.id.desc()).all()
    return {
        "devotee": {"id": d.id, "code": d.code, "name": d.name, "name_te": d.name_te, "mobile": d.mobile},
        "bookings": [{"booking_code": b.booking_code, "pooja": b.seva_name, "plan": b.plan_name,
                      "amount": float(b.amount), "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
                      "status": b.status, "receipt_no": b.receipt_no} for b in bookings],
        "donations": [{"receipt_no": dn.receipt_no, "fund": dn.fund, "type": dn.donation_type,
                       "amount": float(dn.amount), "date": str(dn.donated_on) if dn.donated_on else None} for dn in donations],
    }


@router.get("/{did}/detail")
def devotee_detail(did: int, db: Session = Depends(get_db), user=Depends(read)):
    """Full devotee profile + per-module activity (doc §Devotee Management)."""
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")

    bookings = db.query(Booking).filter(Booking.devotee_id == did).order_by(Booking.id.desc()).all()
    donations = db.query(Donation).filter(Donation.devotee_id == did, Donation.voided.isnot(True)).order_by(Donation.id.desc()).all()
    # annadanam / auction: linked by devotee_id or (legacy) donor/winner name match
    annadanam = db.query(Annadanam).filter(
        Annadanam.voided.isnot(True),
        or_(Annadanam.devotee_id == did, Annadanam.donor == d.name)).order_by(Annadanam.id.desc()).all()
    # single-item auctions only: a lot auction's buyers are listed from its buyer lines below (2026-11-27)
    auctions = db.query(Auction).filter(
        Auction.from_stock.isnot(True),
        or_(Auction.devotee_id == did, Auction.winner == d.name)).order_by(Auction.id.desc()).all()

    def money(v):
        return float(v or 0)

    # Every list is latest first by its own date (client, 2026-11-26). An annadanam's date is the day it
    # was paid (paid_at is IST, created_at UTC — both sent as UTC for the screen's stamp); its optional
    # "annadanam on" date is a separate column.
    old = datetime.min
    def anna_paid_utc(a):
        return (a.paid_at - timedelta(hours=5, minutes=30)) if a.paid_at else a.created_at
    annadanam.sort(key=lambda a: (anna_paid_utc(a) or old, a.id), reverse=True)
    donations.sort(key=lambda x: (str(x.donated_on or ''), x.created_at or old, x.id), reverse=True)
    bookings.sort(key=lambda b: (b.created_at or old, b.id), reverse=True)
    auctions.sort(key=lambda a: (str(a.closes_on or ''), a.id), reverse=True)
    # Lot auctions and Open Sale (2026-11-27): what this devotee bought from the store
    from ..models import AuctionSale, OpenSale
    bought = [{"code": au.code, "item": au.item, "amount": money(s.amount),
               "status": "Paid" if s.payment_status == "Paid" else "Pending payment",
               "date": str(ist_date_of(s.paid_at or s.created_at)) if (s.paid_at or s.created_at) else None}
              for s, au in db.query(AuctionSale, Auction).join(Auction, Auction.id == AuctionSale.auction_id)
              .filter(AuctionSale.devotee_id == did, AuctionSale.payment_status != "Not Paid").all()]
    bought += [{"code": o.receipt_no, "item": f"{o.item_name} · {o.tag_id} (Open Sale)", "amount": money(o.amount),
                "status": "Paid", "date": str(ist_date_of(o.sold_at)) if o.sold_at else None}
               for o in db.query(OpenSale).filter(OpenSale.devotee_id == did).all()]
    bought.sort(key=lambda x: x["date"] or "", reverse=True)

    stats = {
        "bookings": {"count": len(bookings), "amount": _paid_booking_total(db, bookings)},
        "donations": {"count": len(donations), "amount": sum(money(x.amount) for x in donations)},
        "annadanam": {"count": len(annadanam), "persons": sum(int(a.plates or 0) for a in annadanam)},
        "auction": {"count": len(auctions) + len(bought),
                    "amount": sum(money(a.current_amount) for a in auctions) + sum(b["amount"] for b in bought)},
    }
    total_txns = len(bookings) + len(donations) + len(annadanam) + len(auctions) + len(bought)

    return {
        "devotee": {
            "id": d.id, "code": d.code, "name": d.name, "name_te": d.name_te, "mobile": d.mobile, "email": d.email,
            "address": d.address, "city": d.city, "gothram": d.gothram, "nakshatram": d.nakshatram,
            "preferred_language": d.preferred_language, "status": d.status,
            # The profile cards, Notes box and Edit form read these; without them a save erased them
            "rasi": d.rasi, "dob": str(d.dob) if d.dob else None, "notes": d.notes,
            "pan_number": mask_pan(d.pan_number),   # masked like every other devotee response
            "registered_on": str(d.registered_on) if d.registered_on else None,
            "last_visit": str(d.last_visit) if d.last_visit else None,
            "total_transactions": total_txns,
            "family": [{"id": fm.id, "name": fm.name, "relation": fm.relation,
                        "mobile": fm.mobile, "age_dob": fm.age_dob} for fm in d.family],
        },
        "stats": stats,
        "bookings": [{"booking_code": b.booking_code, "pooja": b.seva_name, "plan": b.plan_name,
                      "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
                      "time_slot": b.time_slot, "amount": money(b.amount), "status": b.status,
                      "ticket_no": b.ticket_no or b.receipt_no,
                      "booked_on": b.created_at.isoformat() if b.created_at else None} for b in bookings],
        "donations": [{"receipt_no": x.receipt_no, "fund": x.fund, "type": x.donation_type,
                       "amount": money(x.amount), "mode": x.mode, "g80": x.g80,
                       "date": str(x.donated_on) if x.donated_on else None} for x in donations],
        "annadanam": [{"code": a.code, "plates": a.plates, "amount": money(a.amount), "occasion": a.occasion,
                       "donated_at": anna_paid_utc(a).isoformat() if anna_paid_utc(a) else None,
                       "scheduled_on": str(a.scheduled_on) if a.scheduled_on else None,
                       "date": (str(ist_date_of(anna_paid_utc(a))) if anna_paid_utc(a) else None)} for a in annadanam],
        "auction": [{"code": a.code, "item": a.item, "amount": money(a.current_amount),
                     "status": a.status, "date": str(a.closes_on) if a.closes_on else None} for a in auctions]
                   + bought,
    }


def _highest_code(db: Session) -> int:
    """Number of the highest DEV- code issued so far (codes are zero-padded, so text order works).
    The DEV-9xxxxxxx series belongs to generated demo data and is ignored."""
    top = (db.query(func.max(Devotee.code))
           .filter(Devotee.code.like("DEV-%"), Devotee.code < "DEV-9").scalar())
    try:
        return int(top.split("-", 1)[1]) if top else 12458
    except (ValueError, IndexError):
        return 12458


def next_devotee_code(db: Session) -> str:
    """Devotee codes are never reused, even after a delete: they come from the atomic
    counter, seeded once from the highest code already issued."""
    top = _highest_code(db)
    # Codes issued by the old count-based numbering may be ahead of the counter — lift it once.
    db.execute(text("UPDATE counters SET value = :v WHERE name = 'devotee' AND value < :v"), {"v": top})
    seq = next_code_seq(db, "devotee", top)
    while db.query(Devotee).filter(Devotee.code == gen_code("DEV-", seq, 8)).first():   # safety net
        seq = next_code_seq(db, "devotee", seq)
    return gen_code("DEV-", seq, 8)


def new_devotee(db: Session, **fields) -> Devotee:
    """A new devotee record with the next code (added to the session, not committed).
    Used by Devotee Management and by Counter Billing for a first-time devotee."""
    d = Devotee(code=next_devotee_code(db), **fields)
    db.add(d)
    return d


ANONYMOUS = {"", "anonymous", "అజ్ఞాత", "అనామక"}


def link_devotee_by_mobile(db: Session, name: str | None, mobile: str | None) -> int | None:
    """One devotee per phone: the devotee already registered on this mobile, or — when a name is
    given — a newly registered one. None for a missing / foreign-format mobile or an anonymous
    donor with no record. Used by Counter Billing and Donations (2026-11-15)."""
    mobile = (mobile or "").strip()
    name = (name or "").strip()
    if not is_indian_mobile(mobile):        # 10 digits starting 6–9 — never a devotee on "1234567890"
        return None
    d = db.query(Devotee).filter(Devotee.mobile == mobile).order_by(Devotee.id).first()
    if d is None:
        if name.lower() in ANONYMOUS:
            return None
        d = new_devotee(db, name=name, mobile=mobile)
        db.flush()
    return d.id


def _check_devotee_form(data: dict) -> None:
    """The Add / Edit Devotee form's rules, kept on the server too (FORM-RULES 2026-12-09): a name in
    letters (2–120), a Telugu name without English letters, a date of birth not in the future, short
    free-text fields. 422 with the screen's message; `data` is cleaned in place."""
    import re
    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise HTTPException(422, "Name is required")
        if re.search(r"\d", name):
            raise HTTPException(422, "Name cannot contain numbers")
        if len(name) < 2:
            raise HTTPException(422, "Name must be at least 2 characters")
        if len(name) > 120:
            raise HTTPException(422, "The name can be at most 120 letters.")
        data["name"] = name
    if re.search(r"[A-Za-z]", data.get("name_te") or ""):
        raise HTTPException(422, "Type the name in Telugu letters, or leave it blank.")
    if data.get("dob") and data["dob"] > ist_today():
        raise HTTPException(422, "The date of birth cannot be in the future.")
    if data.get("dob") and data["dob"].year < 1900:          # a typo year such as 0199 (2026-12-10)
        raise HTTPException(422, "Check the year of the date of birth.")
    # QA 2026-12-13 (2-15): a cleared mobile, an unknown status / language and over-long text were 500s or saved
    if "mobile" in data and not data["mobile"]:
        raise HTTPException(422, "Mobile number is required.")
    if "status" in data and data["status"] not in ("Active", "Inactive"):
        raise HTTPException(422, "Status must be Active or Inactive.")
    if "preferred_language" in data and data["preferred_language"] not in ("English", "Telugu"):
        raise HTTPException(422, "Preferred language must be English or Telugu.")
    if data.get("name_te") and len(data["name_te"]) > 160:
        raise HTTPException(422, "The Telugu name can be at most 160 letters.")
    for k, n, msg in (("city", 80, "City can be at most 80 letters."),
                      ("gothram", 80, "Gothram can be at most 80 letters."),
                      ("nakshatram", 80, "Nakshatram can be at most 80 letters."),
                      ("rasi", 80, "Rasi can be at most 80 letters."),
                      ("address", 500, "Address can be at most 500 letters."),
                      ("notes", 1000, "Notes can be at most 1000 letters.")):
        if data.get(k) and len(data[k]) > n:
            raise HTTPException(422, msg)


def _check_family_member(body: dict) -> dict:
    """A family member: the devotee name rule (letters, 2–120), short relation / age (QA 2026-12-13, 2-15)."""
    import re
    if not isinstance(body, dict):
        raise HTTPException(422, "Family member name is required")
    name = " ".join(str(body.get("name") or "").split())
    if not name:
        raise HTTPException(422, "Family member name is required")
    if re.search(r"\d", name):
        raise HTTPException(422, "Name cannot contain numbers")
    if len(name) < 2:
        raise HTTPException(422, "Name must be at least 2 characters")
    if len(name) > 120:
        raise HTTPException(422, "The name can be at most 120 letters.")
    return {"name": name,
            "relation": clean_text(body.get("relation"), "Relation", max_len=40, required=False),
            "mobile": clean_mobile(body.get("mobile")),
            "age_dob": clean_text(body.get("age_dob"), "Age / date of birth", max_len=40, required=False)}


@router.post("", response_model=DevoteeOut, status_code=201)
def create_devotee(body: DevoteeCreate, request: Request,
                   db: Session = Depends(get_db), user=Depends(write)):
    # Check for duplicate mobile number
    existing = db.query(Devotee).filter(Devotee.mobile == body.mobile).first()
    if existing:
        raise HTTPException(409, f"A devotee with mobile number {body.mobile} already exists (Code: {existing.code})")
    data = body.model_dump(exclude={"family"})
    _check_devotee_form(data)
    # Phase 1 Security (PRIV-001): Encrypt PAN at rest
    if data.get("pan_number"):
        data["pan_number"] = encrypt_pan(data["pan_number"])
    family = [_check_family_member(fm.model_dump()) for fm in body.family]
    d = new_devotee(db, **data)
    for fm in family:
        d.family.append(FamilyMember(**fm))
    db.add(d)
    db.commit()
    db.refresh(d)
    log_action(db, username=user.username, action="CREATE", entity="Devotee",
               detail=f"{d.code} {d.name}", ip=client_ip(request))
    return d


@router.put("/{did}", response_model=DevoteeOut)
def update_devotee(did: int, body: DevoteeUpdate, request: Request,
                   db: Session = Depends(get_db), user=Depends(write)):
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    # Check for duplicate mobile number if mobile is being updated
    if body.mobile and body.mobile != d.mobile:
        existing = db.query(Devotee).filter(Devotee.mobile == body.mobile, Devotee.id != did).first()
        if existing:
            raise HTTPException(409, f"A devotee with mobile number {body.mobile} already exists (Code: {existing.code})")
    changes = body.model_dump(exclude_unset=True)
    _check_devotee_form(changes)
    for k, v in changes.items():
        if k == "email":
            v = clean_email(v)              # the edit form's email is checked here too (2026-11-26)
        if k == "pan_number" and v == PAN_UNCHANGED:
            continue   # the masked PAN came back from the edit form: keep the stored one
        # Phase 1 Security (PRIV-001): Encrypt PAN at rest
        if k == "pan_number" and v:
            v = encrypt_pan(v)
        setattr(d, k, v)
    db.commit()
    db.refresh(d)
    log_action(db, username=user.username, action="UPDATE", entity="Devotee",
               detail=f"{d.code} {d.name}", ip=client_ip(request))
    return d


@router.post("/{did}/family", status_code=201)
def add_family_member(did: int, body: dict, request: Request,
                      db: Session = Depends(get_db), user=Depends(write)):
    """Add a family member to a devotee (previously seed-only, so ceremonies could
    not name a real beneficiary for families registered after go-live)."""
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    fields = _check_family_member(body)
    name = fields["name"]
    fm = FamilyMember(devotee_id=did, **fields)
    db.add(fm); db.commit(); db.refresh(fm)
    log_action(db, username=user.username, action="UPDATE", entity="Devotee",
               detail=f"Added family member {name} to {d.name}", ip=client_ip(request))
    return {"id": fm.id, "name": fm.name, "relation": fm.relation,
            "mobile": fm.mobile, "age_dob": fm.age_dob}


@router.delete("/{did}/family/{fid}", status_code=204)
def remove_family_member(did: int, fid: int, request: Request,
                         db: Session = Depends(get_db), user=Depends(write)):
    fm = db.get(FamilyMember, fid)
    if not fm or fm.devotee_id != did:
        raise HTTPException(404, "Family member not found")
    log_action(db, username=user.username, action="UPDATE", entity="Devotee",
               detail=f"Removed family member {fm.name}", ip=client_ip(request))
    db.delete(fm); db.commit()


@router.delete("/{did}", status_code=204)
def delete_devotee(did: int, request: Request,
                   db: Session = Depends(get_db), user=Depends(require_admin)):
    d = db.get(Devotee, did)
    if not d:
        raise HTTPException(404, "Devotee not found")
    # A devotee with history is never deleted — receipts, tickets and plans point at them.
    held = {label: db.query(func.count(model.id)).filter(model.devotee_id == did).scalar() or 0
            for label, model in (("booking", Booking), ("donation", Donation),
                                 ("Annadanam", Annadanam), ("auction", Auction))}
    held = {k: v for k, v in held.items() if v}
    if held:
        what = ", ".join(f"{v} {k}{'s' if v > 1 and k != 'Annadanam' else ''}" for k, v in held.items())
        raise HTTPException(409, f"{d.name} ({d.code}) has {what} on record and cannot be deleted. "
                                 "Edit the details instead.")
    log_action(db, username=user.username, action="DELETE", entity="Devotee",
               detail=f"{d.code} {d.name}", ip=client_ip(request))
    db.delete(d)
    db.commit()
