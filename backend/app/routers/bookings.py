"""Pooja bookings + counter billing.

Counter Staff can create bookings (billing) but cannot cancel/delete —
those are Admin-only, matching the frozen role matrix.
"""
import json
import re
import threading
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import Integer, case, cast, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db, SessionLocal
from ..models import Booking, BookingPerformance, Devotee, PoojaPlan, Seva, Pooja, Festival, Poojari
from ..schemas import BookingCreate, BookingOut, QuickCreateBookingIn, BulkQuickCreateBookingIn
from ..security import RequireModule, require_admin, log_action, client_ip, ADMIN_ROLES
from ..helpers import assert_utr, booking_code, ticket_no, next_code_seq, assert_positive, assert_txn_date_open, plan_terms, validate_pagination, enforce_rate_limit, ist_today, ist_now, parse_slot_bounds, normalize_slot, slot_is_over, sort_expr, apply_column_filters
from ..helpers import ist_day, ist_date_of, to_number
from .settings import time_slots, max_advance_days
from .poojas import plan_slots
from .refunds import record_refund, refunded_so_far
from .almanac import assert_pournami, off_tithi_reason
from . import almanac as _almanac
from .. import notifications as notif
from ..pooja_batches import assign_batch, options as batch_options, parse_half, is_fixed, NO_LIST_CATEGORIES
from ..helpers import clean_mobile  # mobile / email format (2026-11-26)


def _booking_notify_sync(booking_id, event, username):
    """Background thread worker for sending booking notifications."""
    try:
        db = SessionLocal()
        try:
            b = db.get(Booking, booking_id)
            if not b:
                return
            dev = db.get(Devotee, b.devotee_id) if b.devotee_id else None
            notif.notify(db, event, notif.booking_ctx(db, b, dev), mobile=b.mobile or (dev.mobile if dev else None), email=(dev.email if dev else None),
                entity="Booking", entity_id=b.id, created_by=username)
        finally:
            db.close()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Background notification failed: {e}")


def _booking_notify(db, b, event, user):
    """Fire-and-forget notification - runs in background thread to avoid blocking."""
    username = getattr(user, "username", None)
    thread = threading.Thread(target=_booking_notify_sync, args=(b.id, event, username), daemon=True)
    thread.start()


def _is_lifetime_plan(plan_name: str | None) -> bool:
    """Check if plan name indicates a Lifetime/Life Long plan."""
    if not plan_name:
        return False
    return bool(__import__('re').search(r'life\s*long|life\s*time|lifetime', plan_name, __import__('re').IGNORECASE))


def _check_lifetime_duplicate(db: Session, devotee_id: int | None, mobile: str | None,
                               pooja_id: int, plan: PoojaPlan) -> None:
    """Raise HTTPException if devotee already has an active Lifetime booking for this pooja.

    BLOCKING: For Lifetime plans, duplicate bookings are not allowed - the devotee already
    has a permanent booking for this pooja. Unlike Monthly plans where users can acknowledge
    and proceed, Lifetime duplicates are a hard block.
    """
    if not plan or not _is_lifetime_plan(plan.plan_name):
        return  # Only check for Lifetime plans

    if not devotee_id and not mobile:
        return  # Cannot check without identification

    # Check for existing active Lifetime bookings for the same pooja
    filters = [
        Booking.pooja_id == pooja_id,
        Booking.status.notin_(["Cancelled", "Completed"]),
        or_(Booking.valid_until.is_(None), Booking.valid_until >= ist_today()),
    ]
    # Also check by plan_name pattern (in case plan_id differs between Lifetime plans)
    filters.append(or_(
        Booking.plan_id == plan.id,
        Booking.plan_name.ilike('%life%long%'),
        Booking.plan_name.ilike('%lifetime%')
    ))

    if devotee_id:
        filters.append(Booking.devotee_id == devotee_id)
    elif mobile:
        filters.append(Booking.mobile == mobile.strip())

    existing = db.query(Booking).filter(*filters).first()

    if existing:
        raise HTTPException(409, dup_message(existing, existing.plan_name or "Life Long"))


# Duplicate messages name the pooja first (client, 2026-11-26): with several poojas ticked, the staff
# see which one is blocked — "Abhishekam: Ravi already has an active Monthly booking (BK-1, valid until 25 Dec 2026)."
def _who(b) -> str:
    return b.devotee_name or "This devotee"


def dup_message(b, plan_name) -> str:
    code = b.ticket_no or b.booking_code
    if b.valid_until:
        return f"{b.seva_name}: {_who(b)} already has an active {plan_name} booking ({code}, valid until {b.valid_until:%d %b %Y})."
    return f"{b.seva_name}: {_who(b)} already has an active {plan_name} booking ({code})."


def cover_message(b, day) -> str:
    code = b.ticket_no or b.booking_code
    return f"{b.seva_name}: {_who(b)}'s active {b.plan_name} booking ({code}, valid until {b.valid_until:%d %b %Y}) already covers {day:%d %b %Y}."


def _is_entitlement(plan, start) -> bool:
    """Monthly / yearly / lifetime plans: one devotee may hold only one at a time."""
    allowed, end = plan_terms(plan, start)
    return allowed is None or (end is not None and (end - start).days >= 27)


def _find_overlapping_plan(db: Session, devotee_id, mobile, pooja_id, plan, start, lock=False):
    """An active booking of the same pooja + plan whose validity overlaps a new one
    starting on `start`. A plan that ends before `start` does not block a renewal."""
    if not plan or not pooja_id or not _is_entitlement(plan, start):
        return None
    mobile = (mobile or "").strip()
    if not devotee_id and not mobile:
        return None
    if devotee_id and lock:
        # Serialise concurrent bookings for the same devotee
        db.query(Devotee).filter(Devotee.id == devotee_id).with_for_update().first()
    _, end = plan_terms(plan, start)
    who = [Booking.devotee_id == devotee_id] if devotee_id else []
    if mobile:
        who.append(Booking.mobile == mobile)
    q = db.query(Booking).filter(
        Booking.pooja_id == pooja_id,
        Booking.plan_id == plan.id,
        Booking.status.notin_(["Cancelled", "Completed"]),
        or_(*who),
        or_(Booking.valid_until.is_(None), Booking.valid_until >= start),
    )
    if end is not None:
        q = q.filter(or_(Booking.scheduled_date.is_(None), Booking.scheduled_date <= end))
    return q.first()


def _find_covering_plan(db: Session, devotee_id, mobile, pooja_id, plan, day):
    """An active per-day plan (Monthly, or an N-day plan) of the same pooja that
    already performs it on `day`. A single-performance booking (Daily / One-Time)
    on such a day would book the devotee twice for the same pooja, so it is
    blocked the same way a second Monthly is."""
    if not pooja_id or plan_terms(plan, day)[0] != 1:
        return None
    mobile = (mobile or "").strip()
    who = [Booking.devotee_id == devotee_id] if devotee_id else []
    if mobile:
        who.append(Booking.mobile == mobile)
    if not who:
        return None
    rows = db.query(Booking).filter(
        Booking.pooja_id == pooja_id,
        Booking.status.notin_(["Cancelled", "Completed"]),
        or_(*who),
        Booking.scheduled_date <= day,
        Booking.valid_until >= day,
        Booking.performances_allowed.isnot(None),
    ).order_by(Booking.id).all()
    for b in rows:
        window = (b.valid_until - b.scheduled_date).days + 1
        # one performance per day across the window, with performances left
        if window > 1 and b.performances_allowed >= window and (b.performances_done or 0) < b.performances_allowed:
            return b
    return None


def _check_date_and_slot(db: Session, start: date, slot: str | None, plan=None, *,
                         strict=True) -> str | None:
    """Booking date must be today or later and within the admin's days-ahead limit.

    A plan with fixed timings (Pooja Master) takes one of its own slots — its only
    slot is applied automatically, and with several the operator must pick one.
    A plan without them may take one of the Settings slots, or none. For today the
    slot must not be over. `strict=False` keeps a slot the booking already holds."""
    today = ist_today()
    if start < today:
        raise HTTPException(422, "The scheduled date cannot be in the past — bookings start from today.")
    max_days = max_advance_days(db)
    if max_days is not None and start > today + timedelta(days=max_days):
        raise HTTPException(422, f"Poojas can be booked at most {max_days} days ahead.")
    slot = (slot or "").strip()
    fixed = plan_slots(plan)
    if fixed:
        slot = normalize_slot(slot) or slot
        if not slot:
            if len(fixed) == 1:
                slot = fixed[0]
            elif strict:
                raise HTTPException(422, "Select a time slot for this pooja.")
            else:
                return None
        elif strict and slot not in fixed:
            raise HTTPException(422, f"This pooja's timings are fixed — choose one of: {', '.join(fixed)}.")
    else:
        if not slot:
            return None
        if strict and slot not in time_slots(db):
            raise HTTPException(422, "Select a time slot from the list configured in Settings.")
    if start == today and slot_is_over(slot, ist_now().time()):
        raise HTTPException(422, f"Today's {slot} slot is already over. Choose a later slot or another date.")
    return slot


def _daily_multi_day(plan, start: date) -> bool:
    """Monthly / Life Long and the like: the devotee pays once and comes at the same slot every day.
    (Yearly plans are performed on fixed dates, not daily, so they are not included.)"""
    if plan is None:
        return False
    allowed, until = plan_terms(plan, start)
    return allowed is None or (allowed > 1 and until is not None and (until - start).days < 300)


def _starts_tomorrow(db: Session, plan, start: date, slot: str | None) -> bool:
    """A multi-day plan booked for today whose chosen fixed time has already passed today starts tomorrow in
    the same slot
    instead of being refused (client, 2026-11-18). One-day poojas are still refused: the devotee picks
    another time. Advance Booking only since 2026-12-10: Counter Billing is strictly today — a time that
    is over is refused there with "book it in Advance Booking" (see _counter_today_only)."""
    if start != ist_today() or not _daily_multi_day(plan, start) or getattr(plan, "tithi_type", None):
        return False          # a Pournami / Amavasya plan is tied to its day — it is never moved
    fixed = plan_slots(plan)
    slot = normalize_slot((slot or "").strip()) or (slot or "").strip()
    if not slot and len(fixed) == 1:
        slot = fixed[0]
    if not fixed or slot not in fixed or not is_fixed(slot):
        return False          # a missing / foreign slot is refused by the normal checks
    return slot_is_over(slot, ist_now().time())


def _festival_windows(fests) -> str:
    """"Karthika Masam: 22 Oct 2026 to 20 Nov 2026" — dates as the screens show them (QA 2026-12-13, 2-23)."""
    return "; ".join(f"{f.name}: {f.start_date:%d %b %Y} to {f.end_date:%d %b %Y}" for f in fests)


def _apply_booking_rules(db: Session, data: dict, plan, *, require_devotee_for_long_term=False,
                         counter=False) -> None:
    """Server-side booking rules shared by Advance Booking and Counter Billing.
    Mutates `data`: normalised date/slot, authoritative amount, festival link,
    validity and performance quota, and the scheduled poojari when none was
    chosen. Raises HTTPException on any violation. `counter`: a Counter Billing line — it is for
    today only and is never moved to tomorrow (client, 2026-12-10; see _counter_today_only)."""
    today = ist_today()
    if "mobile" in data:   # a typed mobile must be a valid Indian one; a foreign one only with its +code
        data["mobile"] = clean_mobile(data.get("mobile"), foreign_needs_code=True)
    if counter and not data.get("mobile"):   # the Counter screen requires it — so does the server (QA 2026-12-13, 2-14)
        raise HTTPException(422, "Enter the mobile number.")
    # The pooja and plan billed must be real, offered, and belong together — the price comes
    # from the plan, so a plan of another pooja would bill the wrong amount (audit 2026-11-15).
    pj = db.get(Pooja, data["pooja_id"]) if data.get("pooja_id") else None
    if data.get("pooja_id") and pj is None:
        raise HTTPException(404, "Pooja not found")
    if plan is not None:
        if pj is None:
            pj = db.get(Pooja, plan.pooja_id)
            data["pooja_id"] = plan.pooja_id
        elif plan.pooja_id != pj.id:
            raise HTTPException(422, f"The {plan.plan_name} plan does not belong to {pj.name}.")
        if not plan.active:
            raise HTTPException(422, f"The {plan.plan_name} plan of {pj.name} is not offered at present.")
    if pj is not None and not pj.active:
        raise HTTPException(422, f"{pj.name} is not offered at present.")
    # The ticket names what was billed: pooja and plan names come from the master, not the request
    if pj is not None:
        data["seva_name"] = pj.name
    if plan is not None:
        data["plan_name"] = plan.plan_name
    start = data.get("scheduled_date") or today
    if isinstance(start, str):
        start = date.fromisoformat(start)
    if not counter and _starts_tomorrow(db, plan, start, data.get("time_slot")):
        start = start + timedelta(days=1)
    data["scheduled_date"] = start
    data["time_slot"] = _check_date_and_slot(db, start, data.get("time_slot"), plan)
    assert_pournami(db, plan, start)

    # Festival poojas must fall inside their festival window; the committee's
    # per-festival price, when configured, is authoritative.
    fest_fee = None
    fest_match = None
    if pj and not data.get("category"):
        data["category"] = pj.category   # the ticket's devotee notes go by category
    if pj and pj.category == "Festival":
        fests = (db.query(Festival)
                 .filter(Festival.status == "Active",
                         Festival.start_date.isnot(None), Festival.end_date.isnot(None)).all())
        linked = [f for f in fests if str(pj.id) in [x.strip() for x in (f.pooja_ids or "").split(",")]]
        if linked:
            match = next((f for f in linked if f.start_date <= start <= f.end_date), None)
            if match is None:
                windows = _festival_windows(linked)
                raise HTTPException(422, f"This festival pooja must be scheduled within its festival window ({windows}).")
            data["festival_id"] = match.id
            fest_match = match
            if plan and plan.committee_decided and match.plan_fees:
                try:
                    fees = json.loads(match.plan_fees)
                except (TypeError, ValueError):
                    fees = {}
                fee = fees.get(str(plan.id))
                if fee is not None and float(fee) > 0:
                    fest_fee = float(fee)

    # Amount integrity — never trust the client's amount for a priced plan
    if plan:
        if plan.committee_decided:
            if fest_fee is None:   # the counter cannot set its own price
                raise HTTPException(422, f"The committee has not decided the price of {pj.name if pj else 'this pooja'} ({plan.plan_name}) yet.")
            data["amount"] = fest_fee
        elif plan.fee is not None:
            data["amount"] = plan.fee
        else:   # no rate in the Pooja Master: never bill the amount the screen sent (QA 2026-12-13, 2-7)
            raise HTTPException(422, f"No rate is set for {pj.name if pj else 'this pooja'} ({plan.plan_name}) — "
                                     f"enter its rate in Pooja Master first.")
    assert_positive(data.get("amount"), "Amount")

    assert_txn_date_open(db, start, allow_future=True, label="scheduled date")
    assert_txn_date_open(db, today, label="today")

    # Validity window + performance quota (server-authoritative)
    allowed, valid_until = plan_terms(plan, start)
    data["performances_allowed"] = allowed
    data["performances_done"] = 0
    if plan or data.get("valid_until") is None:
        data["valid_until"] = valid_until
    # A festival plan joined mid-festival (client, 2026-11-26): full plan fee, valid from the booked day
    # to the festival's last day, one pooja a day — Karthika Masam Full Month booked on 26 Nov runs
    # 26 Nov → 9 Dec (14 poojas). (Was decision D4: refused unless the whole plan fitted.)
    if fest_match is not None:
        allowed, valid_until = clip_to_festival(allowed, valid_until, start, fest_match)
        data["performances_allowed"], data["valid_until"] = allowed, valid_until

    # Yearly plans: the pooja dates are fixed at booking (decision D5) — Yearly Once on the booked
    # date; Yearly Thrice on three dates picked within its year, the first being the booked date.
    dates = data.pop("perform_dates", None)
    yearly = bool(plan) and allowed is not None and valid_until is not None and (valid_until - start).days >= 300
    if yearly and allowed == 1:
        data["perform_dates"] = start.isoformat()
    elif yearly:
        picked = sorted({date.fromisoformat(d) if isinstance(d, str) else d for d in (dates or [])} | {start})
        if len(picked) != allowed:
            raise HTTPException(422, f"Pick the {allowed} dates of the {plan.plan_name} poojas — book it from Advance Booking.")
        if picked[0] != start or picked[-1] > valid_until:
            raise HTTPException(422, f"The {plan.plan_name} pooja dates must fall between {start:%d %b %Y} and {valid_until:%d %b %Y}.")
        data["perform_dates"] = ",".join(d.isoformat() for d in picked)

    if data.get("pooja_id") and plan:
        _check_lifetime_duplicate(db, data.get("devotee_id"), data.get("mobile"), data["pooja_id"], plan)

    long_term = allowed is None or (valid_until and (valid_until - start).days >= 300)
    if plan and long_term and require_devotee_for_long_term and not data.get("devotee_id"):
        raise HTTPException(422, "Long-term poojas (Life Long / Yearly) require a registered devotee — link or add the devotee first.")

    dup = _find_overlapping_plan(db, data.get("devotee_id"), data.get("mobile"),
                                 data.get("pooja_id"), plan, start, lock=True)
    if dup:
        raise HTTPException(409, dup_message(dup, plan.plan_name))
    cover = _find_covering_plan(db, data.get("devotee_id"), data.get("mobile"), data.get("pooja_id"), plan, start)
    if cover:
        raise HTTPException(409, cover_message(cover, start))

    # Half-hour pooja list: the current half-hour (the next one once its list was sent to the
    # poojari); a fixed-time pooja keeps its own; a half-hour the counter picked (today or later) is used.
    # Festival and vehicle poojas have no slot and are on no list (the ticket scan records the visit).
    data["batch_slot"] = (None if (pj is not None and pj.category in NO_LIST_CATEGORIES)
                          else assign_batch(db, start, data.get("time_slot"), data.get("batch_slot")))

    # No poojari chosen → the booking goes to ALL poojaris (client, 2026-11-25). The Poojari Schedule
    # no longer fills one in; a poojari is chosen only for a special pooja.


PAY_MODES = {"cash": "Cash", "upi/qr code": "UPI/QR Code", "upi": "UPI/QR Code", "online": "UPI/QR Code"}


def _payment_mode(method: str | None) -> str:
    """Only Cash and Online are taken at the counter (decision D8) — anything else ("Free", "Card")
    would be counted as online money in Daily Closing without a payment behind it."""
    mode = PAY_MODES.get((method or "Cash").strip().lower())
    if mode is None:
        raise HTTPException(422, "Payment mode must be Cash or Online.")
    return mode


def _check_utr(db: Session, utr: str | None, mode: str) -> str | None:
    """UPI transaction reference (shared rule, helpers.assert_utr): required for every booking
    paid online — Counter Billing and Advance Booking alike (client, 2026-11-20; the counter was
    optional before, decision D7) — and never on two bills."""
    if mode != "UPI/QR Code":
        return None
    return assert_utr(db, utr, required=True)


def _sync_sankalpam(d: Devotee, b: Booking) -> None:
    """A paid booking's Sankalpam and the devotee's saved one (client, 2026-12-10): a gothram /
    nakshatram / rasi typed on the bill is saved on the devotee for next time — in the same
    transaction, so it is kept even when the counter user may not edit devotees. A blank never wipes a
    saved value; a blank gothram / nakshatram on the booking takes the saved one, as before."""
    for f in ("gothram", "nakshatram", "rasi"):
        v = (getattr(b, f) or "").strip()
        if v:
            setattr(b, f, v)
            setattr(d, f, v)
        elif f != "rasi":
            setattr(b, f, getattr(d, f))


def _link_counter_devotee(db: Session, data: dict) -> None:
    """One devotee per phone: a counter bill for a mobile with no devotee linked uses the
    devotee already registered on that number, or registers the devotee — so the bookings
    show on the devotee's page from the first visit (audit 2026-11-15)."""
    if data.get("devotee_id"):
        return
    from .devotees import link_devotee_by_mobile
    did = link_devotee_by_mobile(db, data.get("devotee_name"), data.get("mobile"))
    if did:
        data["devotee_id"] = did


router = APIRouter(prefix="/api/bookings", tags=["bookings"])

read = RequireModule("Bookings")
bill = RequireModule("Counter", write=True)   # billing counter


def clip_to_festival(allowed, valid_until, start: date, fest):
    """A festival plan never runs past the festival's last day: the validity ends there and the
    quota shrinks to one pooja a day for the days left (a 1-Day plan is unchanged)."""
    if fest is None or fest.end_date is None or valid_until is None or valid_until <= fest.end_date:
        return allowed, valid_until
    valid_until = fest.end_date
    days_left = (valid_until - start).days + 1
    if allowed is not None:
        allowed = max(1, min(allowed, days_left))
    return allowed, valid_until


def _counter_today_only(db: Session, plan, data: dict) -> None:
    """Counter Billing books TODAY's poojas only (client, 2026-11-25/26). A pooja whose time today is over,
    a Pournami plan on another day, a festival pooja outside its festival — all are refused with one
    message: "Today's … slot is closed — please book in advance" (future dates go through Advance
    Booking).
    Strictly today for EVERY pooja (client, 2026-12-10): a time already over today or a later date is
    refused with "Today's time for <pooja> is over — book it in Advance Booking." — Monthly / Life Long
    plans no longer start tomorrow at the counter (the 2026-11-18 rule now holds for Advance Booking
    only)."""
    today = ist_today()
    pj = db.get(Pooja, data.get("pooja_id") or getattr(plan, "pooja_id", None)) if (data.get("pooja_id") or plan) else None
    category = getattr(pj, "category", None) or data.get("category") or ""
    name = data.get("seva_name") or getattr(pj, "name", None) or getattr(plan, "plan_name", "this pooja")
    tithi = (getattr(plan, "tithi_type", None) or "").strip() if plan else ""
    slots = plan_slots(plan) if plan is not None else []
    chosen = (data.get("time_slot") or "").strip()
    chosen = normalize_slot(chosen) or chosen
    check = [chosen] if chosen and (chosen in slots or not slots) else slots
    # The message names the pooja and its time (client, 2026-11-26): "Today's Rudrabhishekam (08:30 AM) slot…"
    if check:
        name = f"{name} ({', '.join(check)})"
    closed_msg = f"Today's {name} slot is closed — please book in advance."
    over_msg = f"Today's time for {name} is over — book it in Advance Booking."
    if tithi:
        nxt = _almanac.almanac_days(db, today + timedelta(days=1), today + timedelta(days=60), (tithi,))
        when = f": {nxt[0].event_date:%d %b %Y}" if nxt else ""
        closed_msg = f"Today's {name} slot is closed — please book in advance for the next {tithi}{when}."
        over_msg = closed_msg            # a Pournami plan names its next Pournami day (client, 2026-11-26)
        if not _almanac.almanac_days(db, today, today, (tithi,)):
            raise HTTPException(422, closed_msg)
    if category == "Festival" and pj is not None:
        linked = [f for f in db.query(Festival).filter(Festival.status == "Active", Festival.start_date.isnot(None),
                                                         Festival.end_date.isnot(None)).all()
                  if str(pj.id) in [x.strip() for x in (f.pooja_ids or "").split(",")]]
        if linked and not any(f.start_date <= today <= f.end_date for f in linked):
            raise HTTPException(422, closed_msg)
    now = ist_now().time()
    if check and all(slot_is_over(s, now) for s in check):
        raise HTTPException(422, over_msg)
    # Never change a date silently: a past date is refused by the normal rules; a later date is for
    # Advance Booking.
    day = data.get("scheduled_date") or today
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if day > today:
        raise HTTPException(422, over_msg)
    data["scheduled_date"] = day


# Column mapping for server-side sorting
SORT_COLUMNS = {
    "booking_code": Booking.booking_code,
    "seva_name": Booking.seva_name,
    "devotee_name": Booking.devotee_name,
    "plan_name": Booking.plan_name,
    "scheduled_date": Booking.scheduled_date,
    "time_slot": Booking.time_slot,          # sorted by the slot's time, see list_bookings
    "amount": Booking.amount,
    "status": Booking.status,
    "ticket_no": Booking.ticket_no,
    "created_at": Booking.created_at,
}


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    today = ist_today()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    def cnt(since=None, on=None):
        q = db.query(func.count(Booking.id))
        if on is not None:
            q = q.filter(ist_day(Booking.created_at) == on)
        if since is not None:
            q = q.filter(ist_day(Booking.created_at) >= since)
        return q.scalar() or 0

    def amt(since=None, on=None):
        q = db.query(func.coalesce(func.sum(Booking.amount), 0))
        if on is not None:
            q = q.filter(ist_day(Booking.created_at) == on)
        if since is not None:
            q = q.filter(ist_day(Booking.created_at) >= since)
        return float(q.scalar() or 0)

    tickets_month = db.query(func.count(Booking.id)).filter(
        Booking.ticket_no.isnot(None), ist_day(Booking.created_at) >= month_start).scalar() or 0
    upcoming = db.query(func.count(Booking.id)).filter(
        Booking.scheduled_date >= today, Booking.scheduled_date <= today + timedelta(days=7),
        Booking.status != "Cancelled").scalar() or 0

    return {
        "today": {"count": cnt(on=today), "amount": amt(on=today)},
        "week": {"count": cnt(since=week_start), "amount": amt(since=week_start)},
        "month": {"count": cnt(since=month_start), "amount": amt(since=month_start)},
        "tickets_month": tickets_month,
        "upcoming": upcoming,
        # kept for the older Bookings KPI cards
        "total": cnt(on=today), "amount": amt(on=today),
        "confirmed": db.query(func.count(Booking.id)).filter(
            ist_day(Booking.created_at) == today, Booking.status == "Confirmed").scalar() or 0,
        "pending": db.query(func.count(Booking.id)).filter(
            ist_day(Booking.created_at) == today, Booking.status == "Pending").scalar() or 0,
    }


@router.get("", response_model=dict)
def list_bookings(q: str = "", status: str = "", payment: str = "",
                  pooja: str = "", plan: str = "", start: date | None = None, end: date | None = None,
                  sort_by: str = "", sort_dir: str = "desc", col_filters: str = "",
                  page: int = 1, size: int = 50, hour: str = "", slot: str = "", half: str = "",
                  by: str = "", db: Session = Depends(get_db), user=Depends(read)):
    """start / end: the pooja date (scheduled_date); by="booked" filters on the day it was booked
    instead (the Dashboard's "Pooja Bookings" count). `summary` covers every matching booking, not
    just the page: the count per status (ignoring the status filter, for the status tabs) and the
    amount collected (paid, not cancelled).
    hour: a 1-hour window ("17" = 5–6 PM, "-1" = Temple hours) by each booking's slot;
    slot: one exact slot ("05:30 PM"); half: one half-hour pooja list ("06:30" = 6:30–7:00 AM).
    Sorting by Date & Time orders a day's bookings by time."""
    # Validate pagination parameters (DoS prevention)
    page, size = validate_pagination(page, size)
    query = db.query(Booking)
    use_relevance_sort = False
    if q:
        like = f"%{q}%"
        pre = f"{q}%"
        query = query.filter(or_(Booking.devotee_name.ilike(like),
                                 Booking.booking_code.ilike(like),
                                 Booking.ticket_no.ilike(like),
                                 Booking.seva_name.ilike(like),
                                 Booking.mobile.ilike(like)))
        use_relevance_sort = True
    if payment:
        query = query.filter(Booking.payment_status == payment)
    if pooja:
        query = query.filter(Booking.seva_name == pooja)
    if plan:
        query = query.filter(Booking.plan_name == plan)
    # booked: the IST day the bill was made (created_at is UTC); else the pooja's own date
    day_expr = ist_day(Booking.created_at) if by == "booked" else func.date(Booking.scheduled_date)
    if start:
        query = query.filter(day_expr >= start)
    if end:
        query = query.filter(day_expr <= end)
    if slot.strip():
        query = query.filter(Booking.time_slot == (normalize_slot(slot) or slot.strip()))
    if hour.strip():
        query = query.filter(Booking.time_slot.in_(_slots_in_hour(db, hour)))
    if half.strip():
        h = parse_half(half)
        if h is None:
            raise HTTPException(422, "Choose a half-hour slot from the list.")
        query = query.filter(Booking.batch_slot == h)
    # Column-filter dropdowns apply to the whole result set, not just the visible page
    query = apply_column_filters(query, col_filters, SORT_COLUMNS)
    by_status = {st: n for st, n in query.with_entities(Booking.status, func.count(Booking.id))
                 .group_by(Booking.status).all()}
    if status:
        query = query.filter(Booking.status == status)
    total = query.count()
    collected = query.filter(Booking.payment_status == "Paid", Booking.status != "Cancelled") \
        .with_entities(func.coalesce(func.sum(Booking.amount), 0)).scalar()

    # Apply server-side sorting
    if use_relevance_sort and q:
        # Relevance: exact-ish identifier/devotee matches first, then pooja-name
        # matches, then the rest — so the two match kinds don't interleave (DEF-005).
        pre = f"{q}%"
        rank = case(
            (or_(Booking.booking_code.ilike(pre), Booking.ticket_no.ilike(pre),
                 Booking.devotee_name.ilike(pre), Booking.mobile.ilike(pre)), 0),
            (Booking.seva_name.ilike(pre), 1),
            else_=2,
        )
        query = query.order_by(rank, Booking.id.desc())
    elif sort_by and sort_by in SORT_COLUMNS:
        col = _slot_minutes() if sort_by == "time_slot" else sort_expr(SORT_COLUMNS[sort_by])
        # Date & Time: within a day, by the slot's time (09:30 AM before 05:30 PM)
        then = [_slot_minutes()] if sort_by == "scheduled_date" else []
        # id tie-breaker keeps page boundaries stable when many rows share a date
        if sort_dir == "asc":
            query = query.order_by(col.asc().nullslast(), *[t.asc().nullslast() for t in then], Booking.id)
        else:
            query = query.order_by(col.desc().nullslast(), *[t.desc().nullslast() for t in then], Booking.id.desc())
    else:
        query = query.order_by(Booking.id.desc())

    rows = query.offset((page - 1) * size).limit(size).all()
    # The booking stores the devotee's name as text at booking time; the Telugu
    # spelling lives on the devotee record, so attach it for display.
    te = {d.id: d.name_te for d in db.query(Devotee)
          .filter(Devotee.id.in_({r.devotee_id for r in rows if r.devotee_id})).all()}
    items = []
    for r in rows:
        d = BookingOut.model_validate(r).model_dump()
        d["devotee_name_te"] = te.get(r.devotee_id)
        items.append(d)
    return {"total": total, "page": page, "size": size, "items": items,
            "summary": {"by_status": by_status, "all": sum(by_status.values()), "collected": float(collected or 0)}}


def _slot_minutes():
    """Minutes after midnight of a booking's slot start ("05:30 PM…" → 1050), for sorting by
    time; NULL for no slot or one not in the canonical "hh:mm AM" form."""
    t = Booking.time_slot
    hh, mm = cast(func.substr(t, 1, 2), Integer), cast(func.substr(t, 4, 2), Integer)
    pm = case((func.substr(t, 7, 2) == "PM", 12), else_=0)
    return case((t.like("__:__ _M%"), (hh % 12 + pm) * 60 + mm), else_=None)


def _slots_in_hour(db: Session, hour: str) -> list[str]:
    """Every slot text bookings hold that falls in this 1-hour window ("-1" = Temple hours)."""
    from .poojaris import slot_hour
    try:
        h = int(hour)
    except ValueError:
        raise HTTPException(422, "Choose an hour from the list.")
    return [sl for (sl,) in db.query(Booking.time_slot).filter(Booking.time_slot.isnot(None)).distinct()
            if slot_hour(sl) == h]       # an empty IN matches nothing


@router.get("/slot-options")
def slot_options(pooja: str = "", db: Session = Depends(get_db), user=Depends(read)):
    """Time Slot filter of All bookings: every hour and exact slot of the Pooja Master (or of
    one pooja, by name), plus slots bookings already hold — read live, so a new pooja or
    timing appears at once. hour -1 = Temple hours (6 AM – 9 PM)."""
    from .poojaris import _master_slots, slot_hour
    pid = None
    if pooja:
        pj = db.query(Pooja).filter(Pooja.name == pooja).first()
        pid = pj.id if pj else 0
    master, open_timing = _master_slots(db, pid) if pid != 0 else ([], False)
    slots = {sl for _, _, sl in master} | (set(time_slots(db)) if open_timing else set())
    booked = db.query(Booking.time_slot).filter(Booking.time_slot.isnot(None))
    if pooja:
        booked = booked.filter(Booking.seva_name == pooja)
    slots |= {sl for (sl,) in booked.distinct()}
    hours = {}
    for sl in slots:
        h = slot_hour(sl)
        if h is not None:
            hours.setdefault(h, set()).add(sl)
    by_start = lambda sl: (parse_slot_bounds(sl) or (None,))[0] or datetime.max.time()
    from ..pooja_batches import range_halves
    halves = set(range_halves(db)) | {h for (h,) in db.query(Booking.batch_slot).filter(Booking.batch_slot.isnot(None)).distinct()}
    return {"hours": [{"hour": h, "slots": sorted(hours[h], key=lambda sl: (by_start(sl), sl))} for h in sorted(hours)],
            "halves": sorted(halves)}


@router.get("/batch-options")
def batch_options_for(day: date | None = None, time_slot: str = "", pooja_id: int | None = None,
                      plan_id: int | None = None,
                      db: Session = Depends(get_db), user=Depends(RequireModule("Bookings", "Counter"))):
    """The half-hour pooja lists a booking of this pooja time can go on: the Counter shows the
    one it will get (`auto`), Advance Booking lets the operator pick one (`options`; ones already
    over are shown but not selectable). With `pooja_id`, also the poojari the Poojari Schedule
    will assign when none is chosen — shown before paying (Advance Booking P10)."""
    day = day or ist_today()
    slot = (time_slot or "").strip() or None
    plan = db.get(PoojaPlan, plan_id) if plan_id else None
    tomorrow = _starts_tomorrow(db, plan, day, slot)
    # A multi-day plan whose chosen time is already gone today starts tomorrow: show tomorrow's lists
    out = batch_options(db, day + timedelta(days=1) if tomorrow else day, slot)
    out["starts_tomorrow"] = tomorrow
    out["start_date"] = str(day + timedelta(days=1) if tomorrow else day)
    # No "as scheduled" poojari any more: an unchosen poojari means all poojaris (client, 2026-11-25)
    out["scheduled_poojari"] = None
    return out


@router.post("", response_model=BookingOut, status_code=201)
def create_booking(body: BookingCreate, request: Request,
                   db: Session = Depends(get_db), user=Depends(bill)):
    data = body.model_dump()
    # This endpoint takes no payment, so it only creates an unpaid (Pending) booking. A client could
    # send status / payment_status "Paid" and get a ticket with no money taken; paid bookings come only
    # from the counter's billing (mode checked, UTR for UPI) or /payments/verify (2026-12-09).
    if (data.get("payment_status") or "Pending") != "Pending" or (data.get("status") or "Pending") != "Pending":
        raise HTTPException(422, "A new booking is created unpaid. Take the payment at the Counter (Cash, or UPI with its UTR).")
    data["status"] = "Pending"
    data["payment_status"] = "Pending"

    # Validate foreign keys before booking creation
    if data.get("devotee_id"):
        dev = db.get(Devotee, data["devotee_id"])
        if not dev:
            raise HTTPException(404, "Devotee not found")
    if data.get("seva_id"):
        sv = db.get(Seva, data["seva_id"])
        if not sv:
            raise HTTPException(404, "Seva not found")
    if data.get("pooja_id"):
        pj = db.get(Pooja, data["pooja_id"])
        if not pj:
            raise HTTPException(404, "Pooja not found")
    if data.get("plan_id"):
        pl = db.get(PoojaPlan, data["plan_id"])
        if not pl:
            raise HTTPException(404, "Pooja plan not found")

    plan = db.get(PoojaPlan, data["plan_id"]) if data.get("plan_id") else None
    if not plan and data.get("seva_id"):
        sv = db.get(Seva, data["seva_id"])
        if sv and sv.amount and float(data.get("amount") or 0) < float(sv.amount):
            raise HTTPException(422, f"Amount is below this service's fee (₹{sv.amount}).")
    _apply_booking_rules(db, data, plan, require_devotee_for_long_term=True)

    seq = next_code_seq(db, "booking", db.query(func.max(Booking.id)).scalar() or 0)
    code = booking_code(seq)
    # Receipt/ticket is issued only once payment is confirmed (see /payments/verify).
    b = Booking(booking_code=code, receipt_no=None, created_by=user.username, **data)
    db.add(b)
    if b.devotee_id:
        d = db.get(Devotee, b.devotee_id)
        if d:
            d.last_visit = ist_today()
            # Sankalpam details ride on the ticket — copy from the devotee record
            # unless the operator supplied them explicitly.
            if not b.gothram:
                b.gothram = d.gothram
            if not b.nakshatram:
                b.nakshatram = d.nakshatram
    db.commit()
    db.refresh(b)
    log_action(db, username=user.username, action="CREATE", entity="Booking",
               detail=f"{b.seva_name} ₹{b.amount} ({b.status})", ip=client_ip(request))
    return b   # notified once paid (/payments/verify)


def _same_day_booking(db: Session, devotee_id, mobile, pooja_id, day):
    """A paid, not-cancelled booking of the same pooja on the same day for this devotee
    (matched by devotee id or mobile) — reported as a warning, never a block."""
    if not pooja_id or not (devotee_id or mobile):
        return None
    who = []
    if devotee_id:
        who.append(Booking.devotee_id == devotee_id)
    if mobile:
        who.append(Booking.mobile == mobile)
    return (db.query(Booking).filter(Booking.pooja_id == pooja_id, Booking.scheduled_date == day,
                                     Booking.status != "Cancelled", Booking.payment_status == "Paid", or_(*who))
            .order_by(Booking.id.desc()).first())


@router.get("/check-duplicate")
def check_duplicate(pooja_id: int, plan_id: int,
                    devotee_id: int | None = None, mobile: str | None = None,
                    scheduled_date: date | None = None,
                    db: Session = Depends(get_db), user=Depends(read)):
    """Does the devotee (by id, or mobile) already hold a monthly / yearly / lifetime
    plan for this pooja that overlaps a new one starting on `scheduled_date`?"""
    plan = db.get(PoojaPlan, plan_id)
    start = scheduled_date or ist_today()
    dup = _find_overlapping_plan(db, devotee_id, mobile, pooja_id, plan, start)
    if not dup:
        cover = _find_covering_plan(db, devotee_id, mobile, pooja_id, plan, start)
        if not cover:
            same = _same_day_booking(db, devotee_id, mobile, pooja_id, start)
            if not same:
                return {"has_duplicate": False}
            # Not a block — a devotee may book the same pooja twice (e.g. for family);
            # the counter just confirms it is intended.
            return {"has_duplicate": False, "same_day": {
                "existing_booking": same.booking_code, "ticket_no": same.ticket_no,
                "plan_name": same.plan_name, "devotee_name": same.devotee_name,
                "message": f"{same.devotee_name} already has {same.seva_name} on {start} ({same.ticket_no or same.booking_code})."}}
        return {
            "has_duplicate": True,
            "covered_by": cover.plan_name,
            "existing_booking": cover.booking_code,
            "ticket_no": cover.ticket_no,
            "plan_name": plan.plan_name if plan else None,
            "booked_on": str(cover.scheduled_date) if cover.scheduled_date else None,
            "valid_until": str(cover.valid_until) if cover.valid_until else None,
            "pooja_name": cover.seva_name,
            "message": cover_message(cover, start),
        }
    return {
        "has_duplicate": True,
        "existing_booking": dup.booking_code,
        "ticket_no": dup.ticket_no,
        "plan_name": plan.plan_name,
        "booked_on": str(dup.scheduled_date) if dup.scheduled_date else (str(ist_date_of(dup.created_at)) if dup.created_at else None),
        "valid_until": str(dup.valid_until) if dup.valid_until else None,
        "pooja_name": dup.seva_name,
        "message": dup_message(dup, plan.plan_name),
    }


@router.get("/active-plans")
def active_plans(devotee_id: int | None = None, mobile: str | None = None,
                 db: Session = Depends(get_db), user=Depends(read)):
    """The devotee's running Monthly / N-Day / Yearly / Life Long plans, so the pooja pickers can tag
    each pooja they already hold (client, 2026-11-26) — with several poojas ticked, the blocked one
    stands out. Only a note: the booking rules themselves are unchanged."""
    mobile = (mobile or "").strip()
    who = [Booking.devotee_id == devotee_id] if devotee_id else []
    if mobile:
        who.append(Booking.mobile == mobile)
    if not who:
        return {"items": []}
    today = ist_today()
    rows = db.query(Booking).filter(
        or_(*who), Booking.pooja_id.isnot(None),
        Booking.status.notin_(["Cancelled", "Completed"]),
        or_(Booking.valid_until.is_(None), Booking.valid_until >= today),
    ).order_by(Booking.valid_until.desc()).all()
    out, seen = [], set()
    for b in rows:
        multi = b.valid_until is None or (b.scheduled_date is not None and b.valid_until > b.scheduled_date)
        if not multi or (b.pooja_id, b.plan_name) in seen:
            continue
        seen.add((b.pooja_id, b.plan_name))
        out.append({"pooja_id": b.pooja_id, "pooja_name": b.seva_name, "plan_name": b.plan_name,
                    "booking_code": b.booking_code, "ticket_no": b.ticket_no,
                    "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
                    "valid_until": str(b.valid_until) if b.valid_until else None})
    return {"items": out}


def _ticket_key(col):
    """A ticket/receipt/booking code with case, dashes and spaces ignored, so a typed
    'tkt2026006361' or 'tkt-2026-006361' finds TKT-2026-006361."""
    return func.upper(func.replace(func.replace(col, "-", ""), " ", ""))


@router.get("/lookup")
def lookup_ticket(ticket: str, db: Session = Depends(get_db), user=Depends(read)):
    """Ticket verification for the Poojari: resolve a ticket / receipt / booking code
    to its booking and a plain validity verdict (valid for today, already performed,
    payment pending, wrong day, cancelled), plus the devotee's repeat-visit info.

    verdict_code (+ verdict_date) lets the screen word and translate the verdict;
    verdict stays as the English sentence. A slot that is over today is only flagged
    (slot_passed) — the pooja may still be performed late."""
    code = "".join((ticket or "").split()).replace("-", "").upper()
    if not code:
        raise HTTPException(400, "Enter a ticket / receipt number to verify.")
    # A Bill No. (the QR of a slip with several poojas): every pooja of the bill, each with its verdict
    bill = (db.query(Booking).filter(_ticket_key(Booking.bill_no) == code).order_by(Booking.id).all()
            if code.startswith("BILL") else [])
    if bill:
        items = [_ticket_view(db, x, user) for x in bill]
        return {"bill": True, "bill_no": bill[0].bill_no, "devotee_name": bill[0].devotee_name,
                "mobile": bill[0].mobile,
                # a cancelled line was taken off the bill — not part of what it now totals
                "total": sum(i["amount"] for i in items if i["status"] != "Cancelled"),
                "valid_count": sum(1 for i in items if i["valid"]), "items": items}
    b = (db.query(Booking)
         .filter(or_(_ticket_key(Booking.ticket_no) == code, _ticket_key(Booking.receipt_no) == code,
                     _ticket_key(Booking.booking_code) == code))
         .order_by(Booking.id.desc()).first())
    if not b:
        raise HTTPException(404, "No booking found for this ticket / receipt number.")
    return _ticket_view(db, b, user)


def _next_perform_day(db: Session, b: Booking, today: date):
    """The next day this booking may be performed (its next booked date, or its plan's next tithi
    day) — shown with Verify Ticket's "not today" verdict — or None."""
    fixed = _almanac.booked_dates(b)
    if fixed:
        nxt = next((d for d in fixed if d > today), None)
    else:
        tithi = _almanac.booking_tithi(db, b)
        days = _almanac.almanac_days(db, today + timedelta(days=1), today + timedelta(days=45), (tithi,)) if tithi else []
        nxt = days[0].event_date if days else None
    return nxt if nxt and not (b.valid_until and nxt > b.valid_until) else None


def _ticket_view(db: Session, b: Booking, user) -> dict:
    """One booking as Verify Ticket shows it: details plus a plain validity verdict."""
    today = ist_today()
    allowed = b.performances_allowed
    done = b.performances_done or 0
    remaining = None if allowed is None else max(0, allowed - done)
    vdate = None
    if b.status == "Cancelled":
        vcode, verdict, ok = "cancelled", "Cancelled — not valid", False
    elif b.payment_status != "Paid":
        vcode, verdict, ok = "unpaid", "Payment pending — send to counter", False
    elif b.status == "Completed" or (remaining is not None and remaining <= 0):
        vcode, verdict, ok = "completed", "All performances completed", False
    elif b.valid_until and today > b.valid_until:
        vcode, vdate, ok = "expired", b.valid_until, False
        verdict = f"Expired on {b.valid_until:%d %b %Y}"
    elif b.scheduled_date and today < b.scheduled_date:
        vcode, vdate, ok = "not_started", b.scheduled_date, False
        verdict = f"Not started — valid from {b.scheduled_date:%d %b %Y}"
    elif b.last_performed_on == today:
        vcode, verdict, ok = "done_today", "Already performed today", False
    elif (off := off_tithi_reason(db, b, today)):
        # Not a day this pooja is performed (Sai Vratam off Pournami, a Yearly plan off its booked
        # dates) — the same rule recording a performance uses; it used to say "Valid" (2026-12-09)
        vcode, verdict, ok = "not_today", off, False
        vdate = _next_perform_day(db, b, today)
    else:
        vcode, verdict, ok = "valid", "Valid — proceed with the pooja", True

    perf = None
    if b.last_performed_on == today:
        perf = (db.query(BookingPerformance)
                .filter(BookingPerformance.booking_id == b.id, BookingPerformance.performed_on == today).first())
    slot = parse_slot_bounds(b.time_slot) if b.time_slot else None
    slot_passed = bool(ok and slot and ist_now().time() > slot[1])

    visits, last_visit = 0, None
    if b.devotee_id:
        # Other completed visits by this devotee (this ticket itself is not a "previous" visit)
        cnt, last = (db.query(func.count(Booking.id), func.max(Booking.scheduled_date))
                     .filter(Booking.devotee_id == b.devotee_id, Booking.id != b.id,
                             Booking.status == "Completed").first())
        visits, last_visit = (cnt or 0), (str(last) if last else None)
    return {
        "id": b.id, "booking_code": b.booking_code, "ticket_no": b.ticket_no or b.receipt_no,
        "devotee_name": b.devotee_name, "mobile": b.mobile,
        "pooja": b.seva_name, "plan": b.plan_name, "category": b.category,
        "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
        "time_slot": b.time_slot, "batch_slot": b.batch_slot, "status": b.status, "payment_status": b.payment_status,
        "amount": float(b.amount or 0), "poojari_name": b.poojari_name,
        "gothram": b.gothram, "nakshatram": b.nakshatram, "beneficiary_name": b.beneficiary_name,
        "vehicle_no": b.vehicle_no,
        "valid_until": str(b.valid_until) if b.valid_until else None,
        "performances_allowed": allowed, "performances_done": done, "remaining": remaining,
        "valid": ok, "verdict": verdict, "verdict_code": vcode,
        "verdict_date": str(vdate) if vdate else None,
        "slot_passed": slot_passed,
        "performed_today": {
            "poojari_name": perf.poojari_name, "performed_by": perf.performed_by,
            "performed_at": perf.performed_at.isoformat() if perf.performed_at else None,
            "can_undo": user.role in ADMIN_ROLES or perf.performed_by == user.username,
        } if perf else None,
        "visits": visits, "last_visit": last_visit, "repeat": visits > 0,
        "bill_no": b.bill_no,
    }


@router.get("/{bid}", response_model=BookingOut)
def get_booking(bid: int, db: Session = Depends(get_db), user=Depends(read)):
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    return b


@router.post("/{bid}/complete", response_model=BookingOut)
def complete_booking(bid: int, request: Request, db: Session = Depends(get_db),
                     user=Depends(RequireModule("Bookings", write=True))):
    """Record ONE performance of a paid pooja. Multi-performance poojas (Monthly,
    Yearly Thrice, N-Day, Life Long) consume one performance per call — at most once
    per calendar day — and Complete only when the quota is exhausted. Single-perform
    poojas complete on the first call. Allowed for Administrator/Counter Staff/Poojari."""
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    if b.status == "Cancelled":
        raise HTTPException(409, "This booking is cancelled")
    if b.payment_status != "Paid":
        raise HTTPException(409, "Only a paid booking can be marked performed")
    if b.status == "Completed":
        raise HTTPException(409, "All performances for this ticket are already completed")
    today = ist_today()
    if b.scheduled_date and today < b.scheduled_date:
        raise HTTPException(409, f"This pooja starts on {b.scheduled_date}")
    if b.valid_until and today > b.valid_until:
        raise HTTPException(409, f"This ticket expired on {b.valid_until}")
    if b.last_performed_on == today:
        raise HTTPException(409, "This pooja has already been performed today — the next performance can be recorded tomorrow.")
    reason = off_tithi_reason(db, b, today)          # Sai Vratam: only on Pournami
    if reason:
        raise HTTPException(409, reason)
    allowed = b.performances_allowed
    done = (b.performances_done or 0)
    # DEF-005: Handle legacy bookings where performances_allowed was never set.
    # - Life Long poojas: allowed stays None (unlimited)
    # - All other plans (One-Time, Monthly, etc.): default to 1 if not set
    # - Bookings without a plan_name (direct sevas): default to 1 (one-time)
    is_life_long = b.plan_name and "life" in (b.plan_name or "").lower()
    if allowed is None and not is_life_long:
        allowed = 1
        b.performances_allowed = 1
    if allowed is not None and done >= allowed:
        raise HTTPException(409, f"All {allowed} performances already completed")
    perf = record_performance(db, b, user, today)
    quota = allowed if allowed is not None else "∞"
    try:
        db.commit()
    except IntegrityError:   # a second tap for the same booking + day raced this one
        db.rollback()
        raise HTTPException(409, "This pooja has already been performed today.")
    db.refresh(b)
    by = f" by {perf.poojari_name}" if perf.poojari_name else ""
    log_action(db, username=user.username, action="UPDATE", entity="Booking",
               detail=f"Performed {b.booking_code} ({b.performances_done}/{quota}){by}", ip=client_ip(request))
    _booking_notify(db, b, "pooja_completed", user)
    return b


def _performer(db: Session, b: Booking, user) -> Poojari | None:
    """Who performed it: the signed-in poojari, else the booking's assigned poojari
    (an administrator or counter recording on a poojari's behalf)."""
    if user.role == "Poojari" and getattr(user, "poojari_id", None):
        p = db.get(Poojari, user.poojari_id)
        if p:
            return p
    return db.get(Poojari, b.poojari_id) if b.poojari_id else None


def record_performance(db: Session, b: Booking, user, day: date) -> BookingPerformance:
    """Consume one performance of `b` on `day` and log who performed it. The caller
    has already checked eligibility and commits. Any poojari may cover any pooja;
    an unassigned booking is taken by the poojari who performs it, so its remaining
    days (Monthly, Life Long…) appear in their queue."""
    p = _performer(db, b, user)
    b.performances_done = (b.performances_done or 0) + 1
    b.last_performed_on = day
    if b.performances_allowed is not None and b.performances_done >= b.performances_allowed:
        b.status = "Completed"    # quota exhausted → terminal
    if p and not b.poojari_id:
        b.poojari_id, b.poojari_name = p.id, p.name
    perf = BookingPerformance(booking_id=b.id, performed_on=day, poojari_id=p.id if p else None,
                              poojari_name=p.name if p else None, performed_by=user.username)
    db.add(perf)
    return perf


@router.post("/{bid}/undo-performed", response_model=BookingOut)
def undo_performed(bid: int, request: Request, db: Session = Depends(get_db),
                   user=Depends(RequireModule("Bookings", write=True))):
    """Reverse today's 'Mark Performed' on a booking (a mistaken tap) and give the
    performance back. Only today's entry, and only by whoever recorded it or an
    administrator. A completion notification already sent is not recalled."""
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    today = ist_today()
    perf = (db.query(BookingPerformance)
            .filter(BookingPerformance.booking_id == b.id, BookingPerformance.performed_on == today).first())
    if not perf or b.last_performed_on != today:
        raise HTTPException(409, "Only a performance recorded today can be undone.")
    if user.role not in ADMIN_ROLES and perf.performed_by != user.username:
        raise HTTPException(403, "Only the person who recorded this performance, or an administrator, can undo it.")
    db.delete(perf)
    b.performances_done = max(0, (b.performances_done or 0) - 1)
    if b.status == "Completed":
        b.status = "Confirmed"
    b.last_performed_on = (db.query(func.max(BookingPerformance.performed_on))
                           .filter(BookingPerformance.booking_id == b.id, BookingPerformance.performed_on < today)
                           .scalar())
    db.commit()
    db.refresh(b)
    log_action(db, username=user.username, action="UPDATE", entity="Booking",
               detail=f"Undid today's performance of {b.booking_code} ({b.performances_done} done)", ip=client_ip(request))
    return b


def _moved_dates(b: Booking, old: date | None, nd: date, allowed, valid_until, picked=None) -> str | None:
    """The pooja dates fixed at booking (Yearly plans) moved with a reschedule (QA 2026-12-13, 2-4 — they
    were kept, so the pooja was never performed and Verify refused the new date). One date → the new date.
    Several (Yearly Thrice) → the dates sent (`perform_dates`, checked like at booking: the new date first,
    all within the validity), else every date moved by the same number of days."""
    fixed = _almanac.booked_dates(b)
    if not fixed:
        return b.perform_dates
    if len(fixed) == 1 or allowed == 1:
        return nd.isoformat()
    if picked:
        try:
            dates = sorted({date.fromisoformat(str(d).strip()) for d in picked} | {nd})
        except ValueError:
            raise HTTPException(422, "Invalid pooja date")
        if len(dates) != len(fixed):
            raise HTTPException(422, f"Pick the {len(fixed)} dates of the {b.plan_name} poojas.")
    else:
        shift = nd - (old or fixed[0])
        dates = sorted(d + shift for d in fixed)
    if dates[0] != nd or (valid_until is not None and dates[-1] > valid_until):
        last = valid_until or dates[-1]
        raise HTTPException(422, f"The {b.plan_name} pooja dates must fall between {nd:%d %b %Y} and {last:%d %b %Y}.")
    return ",".join(d.isoformat() for d in dates)


@router.post("/{bid}/reschedule", response_model=BookingOut)
def reschedule_booking(bid: int, body: dict, request: Request,
                       db: Session = Depends(get_db),
                       user=Depends(RequireModule("Bookings", write=True))):
    """Move a paid, not-yet-started booking to a new date (and optionally a new
    slot / poojari) without cancel-refund-rebook churn. Validity window and quota
    are recomputed from the new start; festival windows are re-enforced.
    Administrator only (client, 2026-11-26)."""
    if user.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the Administrator can reschedule a booking.")
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    if b.status != "Confirmed" or b.payment_status != "Paid":
        raise HTTPException(409, "Only a paid, confirmed booking can be rescheduled")
    if (b.performances_done or 0) > 0:
        raise HTTPException(409, "This pooja is already in progress — cancel and rebook instead")
    if not body.get("scheduled_date"):
        raise HTTPException(422, "Provide the new scheduled date")
    try:
        nd = date.fromisoformat(str(body["scheduled_date"]).strip())
    except ValueError:
        raise HTTPException(422, "Invalid scheduled date")
    new_slot = (body.get("time_slot") or "").strip()
    plan = db.get(PoojaPlan, b.plan_id) if b.plan_id else None
    # A newly chosen slot must be one this plan offers; the booking's existing slot is kept as-is
    slot = _check_date_and_slot(db, nd, new_slot or b.time_slot, plan, strict=bool(new_slot))
    assert_txn_date_open(db, nd, allow_future=True, label="scheduled date")
    # Festival poojas: the new date must still fall in the festival window.
    fest_match = None
    if b.pooja_id:
        pj = db.get(Pooja, b.pooja_id)
        if pj and pj.category == "Festival":
            fests = (db.query(Festival)
                     .filter(Festival.status == "Active",
                             Festival.start_date.isnot(None), Festival.end_date.isnot(None)).all())
            linked = [f for f in fests
                      if str(pj.id) in [x.strip() for x in (f.pooja_ids or "").split(",")]]
            if linked:
                match = next((f for f in linked if f.start_date <= nd <= f.end_date), None)
                if match is None:
                    windows = _festival_windows(linked)
                    raise HTTPException(422, f"The new date must fall within the festival window ({windows}).")
                b.festival_id = match.id
                fest_match = match
    old = b.scheduled_date
    assert_pournami(db, plan, nd)
    allowed, valid_until = clip_to_festival(*plan_terms(plan, nd), nd, fest_match)
    b.perform_dates = _moved_dates(b, old, nd, allowed, valid_until, body.get("perform_dates"))
    b.scheduled_date = nd
    b.performances_allowed, b.valid_until = allowed, valid_until
    b.time_slot = slot
    b.batch_slot = None if (b.category or "") in NO_LIST_CATEGORIES else assign_batch(db, nd, slot, body.get("batch_slot"))
    if body.get("poojari_id") not in (None, ""):
        try:
            poojari_id = int(body["poojari_id"])
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid poojari_id - must be an integer")
        pr = db.get(Poojari, poojari_id)
        if pr:
            b.poojari_id, b.poojari_name = pr.id, pr.name
        else:
            raise HTTPException(404, f"Poojari with ID {poojari_id} not found")
    db.commit(); db.refresh(b)
    log_action(db, username=user.username, action="UPDATE", entity="Booking",
               detail=f"Rescheduled {b.booking_code} {old} → {nd}", ip=client_ip(request))
    _booking_notify(db, b, "booking_confirmed", user)
    return b


@router.post("/{bid}/cancel", response_model=BookingOut)
def cancel_booking(bid: int, body: dict | None = None, request: Request = None,
                   db: Session = Depends(get_db), user=Depends(require_admin)):
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    # Completed and Cancelled are terminal states — neither can transition further.
    if b.status == "Completed":
        raise HTTPException(409, "A completed pooja cannot be cancelled")
    if b.status == "Cancelled":
        raise HTTPException(409, "Booking is already cancelled")
    body = body or {}
    # The reason is required on the server too, like a refund's (QA 2026-12-13, 2-12)
    reason = body.get("reason") if isinstance(body.get("reason"), str) else ""
    reason = " ".join(reason.split())
    if len(reason) < 5:
        raise HTTPException(422, "Enter the reason for cancelling (at least 5 characters).")
    if len(reason) > 300:
        raise HTTPException(422, "The reason can be at most 300 letters.")
    # Money already collected must be paid back out via a Refund record — otherwise
    # the cash silently disappears from the day's collections.
    if b.payment_status == "Paid" and float(b.amount or 0) > 0:
        raw = body.get("refund_amount")
        # A real amount (not "abc" / "nan"), 0 or more, at most 2 decimals (QA 2026-12-13, 2-12)
        amt = to_number(raw, "Refund amount", places=2, allow_zero=True, required=False)
        amt = float(amt) if amt is not None else float(b.amount)
        # never refund more than was collected, less anything already paid back for it
        left = max(float(b.amount) - float(refunded_so_far(db, "Booking", b.id)), 0.0)
        amt = min(amt, left)
        if amt > 0:
            record_refund(db, entity_type="Booking", entity_id=b.id,
                          entity_code=b.receipt_no or b.booking_code, amount=amt,
                          mode=b.payment_method, reason=reason,
                          created_by=user.username)
    b.status = "Cancelled"
    db.commit()
    db.refresh(b)
    log_action(db, username=user.username, action="UPDATE", entity="Booking",
               detail=f"Cancelled {b.booking_code}", ip=client_ip(request))
    return b


@router.delete("/{bid}", status_code=204)
def delete_booking(bid: int, request: Request,
                   db: Session = Depends(get_db), user=Depends(require_admin)):
    """Soft-void: a booking is never hard-deleted (that would erase a money record).
    It is cancelled — issuing a refund if it was paid — so the ledger stays intact."""
    b = db.get(Booking, bid)
    if not b:
        raise HTTPException(404, "Booking not found")
    if b.status == "Completed":
        raise HTTPException(409, "A completed pooja cannot be voided")
    if b.status != "Cancelled":
        if b.payment_status == "Paid" and float(b.amount or 0) > 0:
            left = float(b.amount) - float(refunded_so_far(db, "Booking", b.id))   # less earlier refunds
            if left > 0:
                record_refund(db, entity_type="Booking", entity_id=b.id,
                              entity_code=b.receipt_no or b.booking_code, amount=left,
                              mode=b.payment_method, reason="Booking voided", created_by=user.username)
        b.status = "Cancelled"
    log_action(db, username=user.username, action="UPDATE", entity="Booking",
               detail=f"Voided {b.booking_code}", ip=client_ip(request))
    db.commit()


# ── Today's Eligible Devotees ─────────────────────────────────────────────────
# Find devotees who are due for their recurring poojas today based on their
# subscription schedule (Monthly, Yearly, Life Long).

@router.get("/eligible/today")
def eligible_today(q: str = "", pooja: str = "", status: str = "",
                   page: int = 1, size: int = 50,
                   db: Session = Depends(get_db), user=Depends(read)):
    """List devotees eligible for their recurring poojas today.

    Eligibility rules:
    - Monthly: same day of month as scheduled_date
    - Yearly: same day and month as scheduled_date
    - Life Long / Daily: always eligible (every day)
    - Not cancelled, not expired, not already performed today
    """
    # Validate pagination parameters (DoS prevention)
    page, size = validate_pagination(page, size)
    today = ist_today()
    today_day = today.day
    today_month = today.month

    # Get all active recurring bookings
    query = db.query(Booking).filter(
        Booking.status.in_(["Confirmed", "Pending"]),
        Booking.payment_status == "Paid",
        # Recurring plans only
        Booking.plan_name.in_(["Monthly", "Yearly", "Yearly Once", "Yearly Thrice",
                               "Life Long", "Daily", "Per Day"]),
        # Not expired
        or_(Booking.valid_until.is_(None), Booking.valid_until >= today),
        # Started
        or_(Booking.scheduled_date.is_(None), Booking.scheduled_date <= today),
    )

    bookings = query.all()

    # Filter by eligibility for today
    eligible = []
    for b in bookings:
        plan = (b.plan_name or "").lower()
        sched = b.scheduled_date

        # Determine if due today
        is_due = False
        if "daily" in plan or "per day" in plan:
            is_due = True
        elif "life long" in plan:
            # Life Long poojas: check frequency from plan details if available
            # Default to daily eligibility
            is_due = True
        elif "monthly" in plan:
            # Same day of month as scheduled_date
            if sched and sched.day == today_day:
                is_due = True
        elif "yearly" in plan:
            # Same day and month as scheduled_date
            if sched and sched.day == today_day and sched.month == today_month:
                is_due = True

        if not is_due:
            continue

        # Check quota
        allowed = b.performances_allowed
        done = b.performances_done or 0
        if allowed is not None and done >= allowed:
            continue  # Quota exhausted

        # Status: Done if performed today, Due otherwise
        done_today = (b.last_performed_on == today)

        eligible.append({
            "id": b.id,
            "booking_code": b.booking_code,
            "ticket_no": b.ticket_no,
            "devotee_id": b.devotee_id,
            "devotee_name": b.devotee_name,
            "mobile": b.mobile,
            "pooja": b.seva_name,
            "plan": b.plan_name,
            "category": b.category,
            "scheduled_date": str(sched) if sched else None,
            "due_date": str(today),
            "status": "Done" if done_today else "Due",
            "performances_done": done,
            "performances_allowed": allowed,
        })

    # Apply filters
    if q:
        q_lower = q.lower()
        eligible = [e for e in eligible if q_lower in e["devotee_name"].lower()
                    or q_lower in (e["mobile"] or "")]
    if pooja:
        eligible = [e for e in eligible if e["pooja"] == pooja]
    if status:
        eligible = [e for e in eligible if e["status"] == status]

    # Get unique poojas for filter dropdown
    poojas = sorted(set(e["pooja"] for e in eligible))

    # Pagination
    total = len(eligible)
    start = (page - 1) * size
    items = eligible[start:start + size]

    # Get Telugu names for devotees
    devotee_ids = {e["devotee_id"] for e in items if e["devotee_id"]}
    te_names = {d.id: d.name_te for d in db.query(Devotee)
                .filter(Devotee.id.in_(devotee_ids)).all()} if devotee_ids else {}
    for item in items:
        item["devotee_name_te"] = te_names.get(item["devotee_id"])

    return {
        "date": str(today),
        "total": total,
        "page": page,
        "size": size,
        "items": items,
        "poojas": poojas,
        "stats": {
            "due": sum(1 for e in eligible if e["status"] == "Due"),
            "done": sum(1 for e in eligible if e["status"] == "Done"),
        }
    }


# ── Quick Create (optimized for Counter billing) ──
# Combines booking + payment in single request for instant Counter transactions

@router.post("/quick-create")
def quick_create(body: QuickCreateBookingIn, request: Request, db: Session = Depends(get_db), user=Depends(bill)):
    """Create booking + immediate payment in single request (for Counter/Cash/UPI).

    This is an optimized endpoint for Counter billing that combines:
    1. Create booking
    2. Create payment order
    3. Verify payment (auto-confirm for Cash/UPI)
    4. Return complete booking with ticket_no

    Reduces 3 API calls to 1 for Counter transactions.
    """
    # Phase 1 Security (API-004): Rate limit booking creation (max 60 per minute per user)
    enforce_rate_limit(db, f"booking_create:{user.username}", limit=60, window_minutes=1,
                       ip=client_ip(request))
    from .. import payments as pay

    # Convert Pydantic model to dict for processing (Phase 1 Security: API-002)
    data = body.model_dump(exclude_unset=True)
    payment_method = data.pop("payment_method", "Cash")

    # Validate devotee_id if provided
    if data.get("devotee_id"):
        try:
            devotee_id = int(data["devotee_id"])
            data["devotee_id"] = devotee_id
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid devotee_id - must be an integer")
        if not db.get(Devotee, devotee_id):
            raise HTTPException(404, f"Devotee with ID {devotee_id} not found")

    plan = None
    if data.get("plan_id"):
        plan = db.get(PoojaPlan, data["plan_id"])
        if not plan:
            raise HTTPException(404, "Plan not found")
        if not data.get("plan_name"):
            data["plan_name"] = plan.plan_name

    if data.get("pooja_id"):
        pj = db.get(Pooja, data["pooja_id"])
        if not pj:
            raise HTTPException(404, f"Pooja with ID {data['pooja_id']} not found")
        if not data.get("seva_name"):
            data["seva_name"] = pj.name

    poojari_id = data.pop("poojari_id", None)
    if poojari_id:
        pr = db.get(Poojari, poojari_id)
        if not pr or pr.deleted or not pr.active:
            raise HTTPException(422, "The selected poojari is not available.")
        data["poojari_id"], data["poojari_name"] = pr.id, pr.name
    data["source"] = data.get("source") if data.get("source") in ("Counter", "Advance") else "Counter"
    if data["source"] == "Counter":
        _counter_today_only(db, plan, data)
    payment_method = _payment_mode(payment_method)
    txn_ref = _check_utr(db, data.pop("txn_ref", None), payment_method)

    _link_counter_devotee(db, data)
    _apply_booking_rules(db, data, plan, counter=data["source"] == "Counter")

    # Create booking with Pending payment (will be updated below)
    seq = next_code_seq(db, "booking", db.query(func.max(Booking.id)).scalar() or 0)
    code = booking_code(seq)
    data["payment_status"] = "Pending"
    data["status"] = "Confirmed"
    data["payment_method"] = payment_method

    b = Booking(booking_code=code, created_by=user.username, **data)
    db.add(b)

    if b.devotee_id:
        d = db.get(Devotee, b.devotee_id)
        if d:
            d.last_visit = ist_today()
            _sync_sankalpam(d, b)

    db.flush()

    # ── Create and immediately verify payment (single transaction) ──
    po, checkout = pay.create_order(
        db, purpose="SEVA_BOOKING", reference_id=b.id,
        method=payment_method, created_by=user.username,
    )

    # Auto-verify for Counter payments (Cash/UPI - no real gateway needed)
    po = pay.verify_and_confirm(db, po=po, method=payment_method)
    if txn_ref:
        b.payment_ref = txn_ref

    # Commit and refresh to get the final state (ticket_no set by _confirm_entity)
    db.commit()
    db.refresh(b)

    log_action(db, username=user.username, action="CREATE", entity="Booking",
               detail=f"{b.seva_name} ₹{b.amount} (Paid)", ip=client_ip(request))

    # Notify devotee
    _booking_notify(db, b, "booking_confirmed", user)

    return {
        "id": b.id,
        "booking_code": b.booking_code,
        "ticket_no": b.ticket_no,
        "receipt_no": b.receipt_no,
        "seva_name": b.seva_name,
        "plan_name": b.plan_name,
        "amount": float(b.amount) if b.amount else 0,
        "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
        "valid_until": str(b.valid_until) if b.valid_until else None,
        "devotee_name": b.devotee_name,
        "mobile": b.mobile,
        "status": b.status,
        "payment_status": b.payment_status,
        "payment_method": b.payment_method,
        "payment_ref": b.payment_ref,
        "time_slot": b.time_slot,
        "batch_slot": b.batch_slot,
        "poojari_name": b.poojari_name,
        "source": b.source,
        # Sankalpam details
        "gothram": b.gothram,
        "nakshatram": b.nakshatram,
        "rasi": b.rasi,
        "beneficiary_name": b.beneficiary_name,
        "participants": b.participants,
        "special_notes": b.special_notes,
    }


@router.post("/bulk-quick-create")
def bulk_quick_create(body: BulkQuickCreateBookingIn, request: Request, db: Session = Depends(get_db), user=Depends(bill)):
    """Create multiple bookings with immediate payment in single request.

    For Counter billing with multiple cart items - processes all items in one API call.
    Expects: {"items": [...booking data...], "payment_method": "Cash"}
    Returns: {"success": [...], "failed": [...]}
    """
    # Phase 1 Security (API-004): Rate limit bulk booking creation (max 10 bulk ops per minute per user)
    enforce_rate_limit(db, f"booking_bulk_create:{user.username}", limit=10, window_minutes=1,
                       ip=client_ip(request))
    from .. import payments as pay

    # Schema validation ensures items list is 1-20 items (Phase 1 Security: API-002)
    items = [item.model_dump(exclude_unset=True) for item in body.items]
    payment_method = _payment_mode(body.payment_method)
    # Advance Booking sends its cart as one payment: all lines are booked, or none (decision D1).
    atomic = bool(body.atomic)
    source = "Advance" if body.source == "Advance" else "Counter"
    txn_ref = _check_utr(db, body.txn_ref, payment_method)

    success = []
    failed = []
    made = []   # bookings saved in this request (atomic mode: notified only once all are committed)

    for idx, item in enumerate(items):
        try:
            data = dict(item)
            data.pop("txn_ref", None)
            poojari_id = data.pop("poojari_id", None)
            # A poojari picked per line (Advance Booking); Counter lines take the scheduled one
            if poojari_id and source == "Advance":
                pr = db.get(Poojari, poojari_id)
                if not pr or pr.deleted or not pr.active:
                    raise HTTPException(422, "The selected poojari is not available.")
                data["poojari_id"], data["poojari_name"] = pr.id, pr.name

            plan = None
            if data.get("plan_id"):
                plan = db.get(PoojaPlan, data["plan_id"])
                if not plan:
                    raise HTTPException(404, "Plan not found")
                if not data.get("plan_name"):
                    data["plan_name"] = plan.plan_name

            if data.get("pooja_id") and not data.get("seva_name"):
                pj = db.get(Pooja, data["pooja_id"])
                if pj:
                    data["seva_name"] = pj.name

            if source == "Counter":
                _counter_today_only(db, plan, data)
            _link_counter_devotee(db, data)
            _apply_booking_rules(db, data, plan, counter=source == "Counter")

            # Create booking
            seq = next_code_seq(db, "booking", db.query(func.max(Booking.id)).scalar() or 0)
            code = booking_code(seq)
            data["payment_status"] = "Pending"
            data["status"] = "Confirmed"
            data["payment_method"] = payment_method
            data["source"] = source

            b = Booking(booking_code=code, created_by=user.username, **data)
            db.add(b)

            if b.devotee_id:
                d = db.get(Devotee, b.devotee_id)
                if d:
                    d.last_visit = ist_today()
                    _sync_sankalpam(d, b)

            db.flush()

            # Create and verify payment
            po, checkout = pay.create_order(
                db, purpose="SEVA_BOOKING", reference_id=b.id,
                method=payment_method, created_by=user.username,
            )
            po = pay.verify_and_confirm(db, po=po, method=payment_method)
            if txn_ref:
                b.payment_ref = txn_ref

            if atomic:
                db.flush()          # committed together below
            else:
                # Counter: commit each item so a failed line does not undo the others
                db.commit()
                db.refresh(b)
                _booking_notify(db, b, "booking_confirmed", user)
            made.append((idx, b))

        except Exception as e:
            db.rollback()  # Reset session state before processing next item
            failed.append({
                "index": idx,
                "seva_name": item.get("seva_name", "Unknown"),
                "error": str(e.detail if isinstance(e, HTTPException) else e)[:200],
            })
            if atomic:      # one payment: nothing is booked when a line fails
                made = []
                break

    # Several poojas on one bill share a Bill No.: the slip's one QR verifies them all (client, 2026-11-26)
    bill_no = None
    if len(made) > 1:
        bill_no = f"BILL-{ist_today().year}-{next_code_seq(db, 'bill', 0):06d}"
        for _, b in made:
            b.bill_no = bill_no
        if not atomic:
            db.commit()

    if atomic and made:
        db.commit()
        for _, b in made:
            db.refresh(b)
            _booking_notify(db, b, "booking_confirmed", user)

    for idx, b in made:
        success.append({
            "index": idx,
            "id": b.id,
            "booking_code": b.booking_code,
            "ticket_no": b.ticket_no,
            "receipt_no": b.receipt_no,
            "seva_name": b.seva_name,
            "plan_name": b.plan_name,
            "amount": float(b.amount) if b.amount else 0,
            "valid_until": str(b.valid_until) if b.valid_until else None,
            "scheduled_date": str(b.scheduled_date) if b.scheduled_date else None,
            "perform_dates": b.perform_dates,
            "time_slot": b.time_slot,
            "batch_slot": b.batch_slot,
            "poojari_name": b.poojari_name,
            "payment_ref": b.payment_ref if txn_ref else None,
            # Sankalpam details
            "gothram": b.gothram,
            "nakshatram": b.nakshatram,
            "rasi": b.rasi,
            "beneficiary_name": b.beneficiary_name,
            "participants": b.participants,
            "special_notes": b.special_notes,
            "vehicle_no": b.vehicle_no,
            "festival_id": b.festival_id,
            "bill_no": b.bill_no,
        })

    # Log the bulk action
    if success:
        log_action(db, username=user.username, action="CREATE", entity="Booking",
                   detail=f"Bulk: {len(success)} bookings", ip=client_ip(request))
        db.commit()

    return {
        "success": success,
        "failed": failed,
        "total": len(items),
        "success_count": len(success),
        "failed_count": len(failed),
        "bill_no": bill_no,
    }
