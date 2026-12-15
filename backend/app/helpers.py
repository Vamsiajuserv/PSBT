"""Small helpers shared across routers."""
import json
import re
from datetime import datetime, date as _date, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import String, func, or_, text
from sqlalchemy.orm import Session

# ── IST Timezone Conversion (UTC → Asia/Kolkata) ──────────────────────────────
# Database stores timestamps in UTC. These helpers convert to IST for display.
# Using fixed offset (+5:30) rather than pytz dependency for simplicity.

IST_OFFSET = timezone(timedelta(hours=5, minutes=30))


def to_ist(dt: datetime | None) -> datetime | None:
    """Convert a naive UTC datetime to IST (UTC+5:30).

    Assumes input is UTC (from database func.now()). Returns a timezone-aware
    datetime in IST, or None if input is None.
    """
    if dt is None:
        return None
    # Attach UTC timezone, then convert to IST
    utc_dt = dt.replace(tzinfo=timezone.utc)
    return utc_dt.astimezone(IST_OFFSET)


def fmt_ist_datetime(dt: datetime | None, fmt: str = "%d %b %Y %I:%M %p") -> str:
    """Format a UTC datetime as IST string.

    Args:
        dt: Naive datetime from database (assumed UTC)
        fmt: strftime format string (default: "26 Sep 2026 11:59 AM")

    Returns:
        Formatted IST string, or "-" if dt is None
    """
    if dt is None:
        return "-"
    ist_dt = to_ist(dt)
    return ist_dt.strftime(fmt)


# ── The temple's day in SQL (2026-11-15) ────────────────────────────────────
# The database runs on UTC: created_at / sold_at / audit ts (server_default now()) are UTC, so
# func.date(created_at) put anything entered between 00:00 and 05:30 IST on the day before — in Daily
# Closing, reports and the dashboard. ist_day(col) is the IST calendar day of such a UTC timestamp.
# A paid_at typed / set as IST clock time (annadanam, other sales) is already IST: ist_paid_day().
from sqlalchemy.ext.compiler import compiles as _compiles
from sqlalchemy.sql.expression import FunctionElement as _FunctionElement
from sqlalchemy.types import Date as _Date


class ist_day(_FunctionElement):
    """SQL: the IST calendar day of a UTC timestamp column."""
    type = _Date()
    name = "ist_day"
    inherit_cache = True


@_compiles(ist_day)
def _ist_day_pg(element, compiler, **kw):
    return "DATE(%s + INTERVAL '330 minutes')" % compiler.process(element.clauses, **kw)


@_compiles(ist_day, "sqlite")
def _ist_day_sqlite(element, compiler, **kw):
    return "DATE(%s, '+330 minutes')" % compiler.process(element.clauses, **kw)


class ist_time(_FunctionElement):
    """SQL: a UTC timestamp column as IST clock time (to sort it with an IST paid_at)."""
    name = "ist_time"
    inherit_cache = True


@_compiles(ist_time)
def _ist_time_pg(element, compiler, **kw):
    return "(%s + INTERVAL '330 minutes')" % compiler.process(element.clauses, **kw)


@_compiles(ist_time, "sqlite")
def _ist_time_sqlite(element, compiler, **kw):
    return "DATETIME(%s, '+330 minutes')" % compiler.process(element.clauses, **kw)


def ist_paid_time(paid_col, created_col):
    """SQL: when it was paid, as IST clock time — paid_at, else created_at (UTC) moved to IST. Sorting
    on paid_at alone put every row without one (counter entries) last (client, 2026-11-26)."""
    from sqlalchemy import func as _func
    return _func.coalesce(paid_col, ist_time(created_col))


def ist_paid_day(paid_col, created_col):
    """The IST day of a payment: paid_at is IST clock time already; else created_at (UTC)."""
    from sqlalchemy import func as _func
    return _func.coalesce(_func.date(paid_col), ist_day(created_col))


def ist_date_of(dt):
    """Python: a stored UTC timestamp → the IST calendar day."""
    return (dt + timedelta(hours=5, minutes=30)).date() if dt else None


def ist_now() -> datetime:
    """Current wall-clock time in India (naive), whatever timezone the server runs in."""
    return datetime.now(IST_OFFSET).replace(tzinfo=None)


def ist_today() -> _date:
    return ist_now().date()


# A few minutes' slack for a "not later than now" time typed at a counter PC whose clock runs slightly
# ahead of the server (the same slack Hundi "Counting Completed On" has always had).
CLOCK_SLACK = timedelta(minutes=5)


def assert_not_after_now(dt, msg: str = "The payment time cannot be later than now."):
    """Something that already happened (a payment, a count) cannot be timed later than now (IST).
    A timezone-aware value is moved to IST first; returns it as naive IST (2026-12-10)."""
    if dt is None:
        return None
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        dt = dt.astimezone(IST_OFFSET).replace(tzinfo=None)
    if isinstance(dt, datetime) and dt > ist_now() + CLOCK_SLACK:
        raise HTTPException(422, msg)
    return dt


_SLOT_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*-\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*$")
_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*$")


def _clock(h: str, m: str, ap: str):
    return datetime.strptime(f"{h}:{m} {ap.upper()}", "%I:%M %p").time()


def parse_slot_bounds(slot: str | None):
    """A pooja plan slot — a fixed time '08:15 AM' or a range '09:00 AM - 11:30 AM' —
    as (start_time, end_time); a fixed time gives start == end. None if malformed."""
    m = _TIME_RE.match(slot or "")
    if m:
        try:
            t = _clock(*m.groups())
        except ValueError:
            return None
        return (t, t)
    return parse_time_slot(slot)


def normalize_slot(slot: str | None) -> str | None:
    """Canonical spelling of a plan slot ('8:15 am' → '08:15 AM'); None if invalid."""
    bounds = parse_slot_bounds(slot)
    if not bounds:
        return None
    start, end = (t.strftime("%I:%M %p") for t in bounds)
    return start if start == end else f"{start} - {end}"


def slot_is_over(slot: str | None, now) -> bool:
    """True once today's slot has gone by: a fixed time after it starts, a range at its end."""
    bounds = parse_slot_bounds(slot)
    if not bounds:
        return False
    start, end = bounds
    # Whole minutes, like the screen (lib/slots.js): a 05:30 PM pooja is bookable all through 5:30 PM
    # and over from 5:31 (QA 2026-12-13, 2-24 — the server refused at 17:30:01, the screen at 17:31).
    now = now.replace(second=0, microsecond=0)
    return now > end if start == end else now >= end


def parse_time_slot(slot: str | None):
    """'06:00 AM - 07:00 AM' -> (start_time, end_time); None if malformed or end <= start."""
    m = _SLOT_RE.match(slot or "")
    if not m:
        return None
    try:
        start = datetime.strptime(f"{m.group(1)}:{m.group(2)} {m.group(3).upper()}", "%I:%M %p").time()
        end = datetime.strptime(f"{m.group(4)}:{m.group(5)} {m.group(6).upper()}", "%I:%M %p").time()
    except ValueError:
        return None
    return (start, end) if end > start else None


def fmt_ist_time(dt: datetime | None, fmt: str = "%I:%M %p") -> str:
    """Format just the time portion of a UTC datetime as IST.

    Args:
        dt: Naive datetime from database (assumed UTC)
        fmt: strftime format string (default: "11:59 AM")

    Returns:
        Formatted IST time string, or "" if dt is None
    """
    if dt is None:
        return ""
    ist_dt = to_ist(dt)
    return ist_dt.strftime(fmt)


TITHI_VALID_DAYS = 29     # a Pournami / Amavasya plan: its day + the 28 days before the next one


def plan_terms(plan, start):
    """Derive (performances_allowed, valid_until) for a pooja plan booked on `start`.

    Models real temple entitlements:
      • Life Long          → unlimited performances (allowed=None), never expires (valid_until=None)
      • Yearly Thrice      → 3 performances within a 1-year window
      • Yearly Once        → 1 performance within a 1-year window
      • Tithi (Pournami)   → 1 performance, on the booked tithi day; valid 29 days (until the next one)
      • Monthly            → one per day for the month (~30 days)
      • N-Day festival     → one per day for N days (duration_days)
      • Daily / One-Time   → a single performance on the day
    A performance is consumed at most once per calendar day (enforced at completion).
    """
    if plan is None:
        return 1, start
    name = (plan.plan_name or "").strip().lower()
    vtype = (plan.validity_type or "").strip().lower()
    vval = plan.validity_value or 1
    dur = plan.duration_days

    if "life" in name or "life" in vtype:
        return None, None
    # A plan tied to a tithi (Sai Vratam → Pournami) is ONE pooja, on the tithi day it is booked for
    # (QA 2026-12-13, 2-3 — it was given 30). Its validity ends before the next such day, which is 29 or
    # 30 days later, so the devotee can book that next Pournami as a new pooja without a "duplicate".
    if (getattr(plan, "tithi_type", None) or "").strip():
        return 1, start + timedelta(days=TITHI_VALID_DAYS - 1)
    if "year" in vtype or "yearly" in name:
        allowed = 3 if "thrice" in name else 1
        return allowed, start + timedelta(days=365 * vval)
    if "month" in vtype or "month" in name:
        days = dur or 30
        return days, start + timedelta(days=days - 1)
    if dur and dur > 1:
        return dur, start + timedelta(days=dur - 1)
    if "day" in vtype and vval > 1:
        return vval, start + timedelta(days=vval - 1)
    # One-Time / Daily / single-performance plans: 1 performance, valid on start date only
    # DEF-005: Explicitly handle "one" in name to ensure One-Time poojas work correctly
    if "one" in name or "daily" in name or "single" in name:
        return 1, start
    return 1, start


def day_is_closed(db: Session, d) -> bool:
    """True if the given calendar date has a finalised daily-closing — no further
    money may be recorded against a closed day."""
    if d is None:
        return False
    from .models import DailyClosing
    return db.query(DailyClosing.id).filter(DailyClosing.closing_date == d).first() is not None


def assert_txn_date_open(db: Session, d, *, allow_future=False, label="date") -> None:
    """Guard a client-supplied money date: not in the future (unless allowed) and
    not falling on an already-closed day. No-op when the date is None. Accepts a
    date or a datetime (normalised to its date)."""
    if d is None:
        return
    if isinstance(d, datetime):
        d = d.date()
    if not allow_future and d > ist_today():   # the temple's day (server clock is UTC on Azure)
        raise HTTPException(422, f"The {label} cannot be in the future.")
    if day_is_closed(db, d):
        raise HTTPException(409, f"{d} has been closed in Daily Closing — no further entries can be recorded for that day.")


# ── Mobile / email format (client, 2026-11-26) ──
# An Indian mobile is 10 digits starting 6–9. Screens with a country picker (Counter, Advance Booking,
# Donations, Contact) check +91 numbers on screen and may send a foreign one, so there `foreign_ok`
# also takes 7–15 digits; only a valid Indian number is ever auto-registered as a devotee.
_INDIAN_MOBILE = re.compile(r"[6-9]\d{9}")


def is_indian_mobile(v) -> bool:
    return bool(_INDIAN_MOBILE.fullmatch(str(v or "").strip()))


def clean_mobile(v, *, foreign_ok: bool = False, foreign_needs_code: bool = False) -> str | None:
    """The mobile cleaned (spaces / dashes dropped), None when blank; 422 when malformed.
    foreign_needs_code (pooja bookings, 2026-12-09): a number without a country code must be a valid
    Indian mobile; a foreign one is taken only with its "+code" (e.g. +14155550123); "+91…" must be
    an Indian mobile and is kept as its 10 digits. Without it any 7–15 digits passed as "foreign"."""
    s = re.sub(r"[\s\-]", "", str(v or ""))
    if not s:
        return None
    if _INDIAN_MOBILE.fullmatch(s):
        return s
    if foreign_needs_code:
        if s.startswith("+91"):
            if _INDIAN_MOBILE.fullmatch(s[3:]):
                return s[3:]
        elif re.fullmatch(r"\+[1-9]\d{6,14}", s):
            return s
        raise HTTPException(422, "Enter a valid 10-digit mobile number (starting with 6, 7, 8 or 9).")
    if foreign_ok:
        if re.fullmatch(r"\+?\d{7,15}", s):
            return s
        raise HTTPException(422, "Enter a valid mobile number (digits only).")
    raise HTTPException(422, "Enter a valid 10-digit mobile number (starting with 6, 7, 8 or 9).")


def clean_email(v) -> str | None:
    """The email trimmed, None when blank; 422 unless it looks like name@domain.tld."""
    s = str(v or "").strip()
    if not s:
        return None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", s):
        raise HTTPException(422, "Enter a valid email address (e.g. name@gmail.com).")
    return s


def assert_utr(db: Session, utr, *, required: bool) -> str | None:
    """One rule for a UPI transaction reference (UTR) on every bill — pooja bookings, donations,
    annadanam (2026-11-15): 6–40 letters and digits, and never recorded on two bills (a
    cancelled / voided bill frees it). Returns the cleaned UTR, or None when none was given."""
    utr = (utr or "").strip()
    if not utr:
        if required:
            raise HTTPException(422, "Enter the UPI transaction ID (UTR) for an online payment.")
        return None
    if not re.fullmatch(r"[A-Za-z0-9]{6,40}", utr):
        raise HTTPException(422, "The UTR must be 6–40 letters and digits.")
    from sqlalchemy import func
    from .models import Annadanam, Auction, AuctionSale, Booking, Donation, OpenSale, WasteSale
    key = utr.upper()
    hits = (
        db.query(func.coalesce(Booking.ticket_no, Booking.booking_code))
          .filter(func.upper(Booking.payment_ref) == key, Booking.status != "Cancelled").first(),
        db.query(Donation.receipt_no).filter(func.upper(Donation.txn_ref) == key, Donation.voided.isnot(True)).first(),
        db.query(Annadanam.code).filter(func.upper(Annadanam.txn_ref) == key, Annadanam.voided.isnot(True)).first(),
        db.query(func.coalesce(Auction.receipt_no, Auction.code))
          .filter(func.upper(Auction.payment_ref) == key, Auction.status != "Void").first(),
        db.query(AuctionSale.receipt_no).filter(func.upper(AuctionSale.payment_ref) == key, AuctionSale.payment_status == "Paid").first(),
        # Stores Open Sale and Other (scrap) sales — the same rule (Stores audit, 2026-11-15)
        db.query(OpenSale.receipt_no).filter(func.upper(OpenSale.payment_ref) == key).first(),
        db.query(WasteSale.code).filter(func.upper(WasteSale.payment_ref) == key, WasteSale.status != "Void").first(),
    )
    used = next((h[0] for h in hits if h), None)
    if used:
        raise HTTPException(409, f"This UTR is already recorded against {used} — one online payment cannot pay for two bills.")
    return utr


# The stored modes that all mean "paid online" — a register's "Online" filter matches each of them
ONLINE_MODES = ("UPI/QR Code", "Online", "UPI")

_REF_REQUIRED = {
    "Cheque": "Enter the cheque number for a cheque payment.",
    "Card": "Enter the card transaction reference for a card payment.",
    "Bank Transfer": "Enter the bank transfer reference (UTR) for a bank transfer.",
}


def assert_payment_ref(db: Session, mode, ref) -> str | None:
    """The payment reference every non-cash donation / annadanam bill must carry (QA 2026-12-13, 3-8):
    Cash → none (any typed one is dropped); Online ("UPI/QR Code" / "Online") and Bank Transfer → the
    one UTR rule (helpers.assert_utr: required, 6–40 letters / digits, never on two bills); Cheque /
    Card → the cheque number / card reference, required and kept (6–40 letters / digits)."""
    mode = getattr(mode, "value", mode)
    if mode in (None, "", "-", "Cash"):
        return None
    if mode in ("UPI/QR Code", "Online"):
        return assert_utr(db, ref, required=True)
    ref = (ref or "").strip()
    if not ref:
        raise HTTPException(422, _REF_REQUIRED.get(mode, "Enter the payment reference."))
    if mode == "Bank Transfer":
        return assert_utr(db, ref, required=True)
    if not re.fullmatch(r"[A-Za-z0-9]{6,40}", ref):
        raise HTTPException(422, "The payment reference must be 6–40 letters and digits.")
    return ref


def indian_number(v) -> str:
    """A whole rupee figure in Indian grouping, as the screens show it: 150000 → "1,50,000"
    (QA 2026-12-13, 3-27 — the 409 used to read "150,000")."""
    n = int(round(float(v or 0)))
    sign, s = ("-" if n < 0 else ""), str(abs(n))
    if len(s) <= 3:
        return sign + s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:]); head = head[:-2]
    if head:
        parts.insert(0, head)
    return sign + ",".join(parts) + "," + tail


def like_text(q) -> str:
    """A search box's text as a contains-pattern for .ilike(..., escape="\\"): a typed % or _ is
    matched as itself, not as a wildcard (QA 2026-12-13, 5-11)."""
    t = str(q or "").strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{t}%"


def inr_text(v) -> str:
    """Money in history / audit / movement text: "₹1,50,000" when whole, "₹633.33" with paise —
    never rounded to whole rupees (QA 2026-12-13, 4-15)."""
    from decimal import ROUND_HALF_UP, Decimal as _D
    try:
        d = _D(str(v if v is not None else 0)).quantize(_D("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return f"₹{v}"
    whole = int(abs(d))
    paise = int((abs(d) - whole) * 100)
    text = indian_number(whole)
    if paise:
        text += f".{paise:02d}"
    return ("-" if d < 0 else "") + "₹" + text


def assert_positive(amount, label="Amount") -> None:
    """Reject a missing, zero, negative or not-a-number (NaN / Infinity) money value."""
    import math
    try:
        v = float(amount)
    except (TypeError, ValueError):
        v = 0
    if not math.isfinite(v) or v <= 0:
        raise HTTPException(422, f"{label} must be greater than zero.")


# ── Input rules shared by the forms (QA 2026-12-13, group C) ──
# One place for: numbers that are real numbers (no NaN / Infinity), not too big for their column and
# without more decimals than are stored (no silent rounding); text that is trimmed, not spaces-only and
# not longer than its column. Every refusal is a 422 with a short, plain message.
MAX_MONEY = 99_999_999          # Numeric(12, 2) columns hold < 10^10; the screens cap at 99,999,999
MAX_QTY = 1_000_000


def to_number(v, label: str, *, places: int = 2, max_value=MAX_MONEY, positive: bool = True,
              allow_zero: bool = False, required: bool = True):
    """The value as a Decimal, or None when blank and not required. 422 when it is not a finite number,
    has more than `places` decimals, is above `max_value`, or is not > 0 (≥ 0 with allow_zero)."""
    from decimal import Decimal, InvalidOperation
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise HTTPException(422, f"{label} is required.")
        return None
    if isinstance(v, bool):
        raise HTTPException(422, f"{label} must be a number.")
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(422, f"{label} must be a number.")
    if not d.is_finite():
        raise HTTPException(422, f"{label} must be a number.")
    if positive and (d < 0 or (d == 0 and not allow_zero)):
        if allow_zero:
            raise HTTPException(422, f"{label} cannot be negative.")
        raise HTTPException(422, f"{label} must be greater than zero.")
    if max_value is not None and d > Decimal(str(max_value)):
        raise HTTPException(422, f"{label} is too large (at most {max_value:,}).")
    if abs(d) >= Decimal("1e20"):          # beyond any column; also keeps quantize() in range
        raise HTTPException(422, f"{label} is too large.")
    if d.as_tuple().exponent < -places and d != d.quantize(Decimal(1).scaleb(-places)):
        if places:
            raise HTTPException(422, f"{label} can have at most {places} decimal places.")
        raise HTTPException(422, f"{label} must be a whole number.")
    return d


def to_int(v, label: str, *, min_value: int | None = None, max_value: int | None = None, required: bool = True):
    """A whole number (accepts 5, "5", 5.0); 422 with a plain message otherwise or when out of range."""
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise HTTPException(422, f"{label} is required.")
        return None
    d = to_number(v, label, places=0, max_value=None, positive=False)
    n = int(d)
    if min_value is not None and n < min_value:
        raise HTTPException(422, f"{label} must be at least {min_value}.")
    if max_value is not None and n > max_value:
        raise HTTPException(422, f"{label} is too large (at most {max_value:,}).")
    return n


def clean_text(v, label: str, *, max_len: int, required: bool = True, min_len: int = 1) -> str | None:
    """The text trimmed; None when blank and not required. 422 when it is blank / spaces only but
    required, shorter than min_len, or longer than max_len (the column size)."""
    if v is not None and (isinstance(v, bool) or not isinstance(v, (str, int, float))):
        raise HTTPException(422, f"{label} must be text.")
    s = str(v if v is not None else "").strip()
    if not s:
        if required:
            raise HTTPException(422, f"{label} is required.")
        return None
    if len(s) < min_len:
        raise HTTPException(422, f"{label} must be at least {min_len} letters.")
    if len(s) > max_len:
        raise HTTPException(422, f"{label} can be at most {max_len} letters.")
    return s


def to_bool(v, label: str) -> bool:
    """A real true / false (JSON booleans only); 422 otherwise — a NOT NULL flag is never set to null."""
    if isinstance(v, bool):
        return v
    raise HTTPException(422, f"{label} must be Yes or No.")


def next_seq(db: Session, model, column) -> int:
    """Return the next integer sequence for a table (COUNT(*)+1).

    NOT collision-safe — it reuses numbers after deletes and races under
    concurrency. Kept only for non-receipt master codes. For anything that
    issues a receipt / financial record, use next_code_seq() instead.
    """
    current = db.query(func.count(model.id)).scalar() or 0
    return current + 1


def next_code_seq(db: Session, name: str, baseline: int = 0) -> int:
    """Atomically allocate the next number in a code series (concurrency- and
    delete-safe). Backed by a single-statement upsert on the `counters` table,
    so — unlike COUNT(*)+1 — a number is never reused once issued, even after a
    row is deleted. `baseline` seeds the series the first time it is used
    (typically the table's current MAX(id)), so freshly issued codes always sort
    above any previously issued ones. Postgres-specific (ON CONFLICT)."""
    val = db.execute(
        text(
            "INSERT INTO counters (name, value) VALUES (:n, :v) "
            "ON CONFLICT (name) DO UPDATE SET value = counters.value + 1 "
            "RETURNING value"
        ),
        {"n": name, "v": int(baseline) + 1},
    ).scalar()
    return int(val)


def gen_code(prefix: str, seq: int, width: int = 4) -> str:
    return f"{prefix}{str(seq).zfill(width)}"


def booking_code(seq: int) -> str:
    return f"BK{ist_now():%y%m%d}{str(seq).zfill(4)}"


def ticket_no(booking_id: int) -> str:
    """Auto ticket number: TKT-YYYY-NNNNNN (per doc §Pooja Management)."""
    return f"TKT-{ist_now():%Y}-{str(booking_id).zfill(6)}"


# ── PAN Masking (Phase 1 Security: PRIV-001) ─────────────────────────────────
# Protects sensitive PAN data by masking all but the last 4 characters.
# Full PAN is stored in database for 80G verification but masked in responses.

def mask_pan(pan: str | None) -> str | None:
    """Mask PAN number for display, showing only last 4 characters.

    Handles both encrypted (ENC:...) and plaintext PAN values.
    PAN format: ABCDE1234F (5 letters + 4 digits + 1 letter)
    Masked output: XXXXXX234F (first 6 chars replaced with X)

    Args:
        pan: Full PAN number (possibly encrypted) or None

    Returns:
        Masked PAN or None if input is None/empty
    """
    if not pan or len(pan) < 4:
        return pan
    # If encrypted, decrypt first then mask
    if pan.startswith("ENC:"):
        decrypted = decrypt_pan(pan)
        if decrypted and not decrypted.startswith("ENC:"):
            pan = decrypted
        else:
            # Can't decrypt - return masked version of what we have
            return "XXXXXX****"
    # Show only the last 4 characters
    return "X" * (len(pan) - 4) + pan[-4:]


def is_valid_pan(pan: str | None) -> bool:
    """Validate PAN format: 5 letters + 4 digits + 1 letter.

    Args:
        pan: PAN string to validate

    Returns:
        True if valid PAN format, False otherwise
    """
    if not pan:
        return False
    return bool(re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan.strip().upper()))


# ── Pagination Validation ─────────────────────────────────────────────────────
MAX_PAGE_SIZE = 200  # Maximum items per page (DoS prevention)
MAX_PAGE_NUMBER = 10000  # Maximum page number (prevents absurd offset values)
# A register's Excel / PDF export asks for every matching row in one call (size=10000): the register
# list endpoints allow up to this many so the file and its Total hold every row (QA 2026-12-13, 7-2).
EXPORT_MAX_SIZE = 10000


def sort_expr(col):
    """Order text columns case-insensitively so 'yash' sorts next to 'Yash'."""
    return func.lower(col) if isinstance(getattr(col, "type", None), String) else col


def apply_column_filters(query, raw: str, columns: dict, special: dict | None = None):
    """Apply a table's column-filter dropdowns on the server so they cover every page.

    `raw` is JSON such as {"mode": ["Cash"], "status": ["(Empty)", "Paid"]}. Keys map to
    columns through `columns`; `special` maps a key to a function(values) -> condition for
    columns whose displayed value differs from the stored one. Unknown keys are ignored.
    """
    if not raw:
        return query
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "Invalid column filters.")
    if not isinstance(data, dict):
        raise HTTPException(422, "Invalid column filters.")
    for key, values in data.items():
        if not isinstance(values, list) or not values:
            continue
        values = [str(v) for v in values[:50]]
        if special and key in special:
            query = query.filter(special[key](values))
            continue
        col = columns.get(key)
        if col is None:
            continue
        real = [v for v in values if v != "(Empty)"]
        conds = [col.in_(real)] if real else []
        if len(real) != len(values):   # "(Empty)" selected
            conds.append(col.is_(None))
            if isinstance(getattr(col, "type", None), String):
                conds.append(col == "")
        query = query.filter(or_(*conds))
    return query


def validate_pagination(page: int, size: int, max_size: int | None = None) -> tuple[int, int]:
    """Validate and clamp pagination parameters to safe bounds.

    Returns (page, size) after validation. Raises HTTPException for invalid input.
    Use this at the start of paginated endpoints to prevent DoS via extreme values.

    Args:
        page: Page number (1-indexed)
        size: Items per page
        max_size: Optional custom max page size (defaults to MAX_PAGE_SIZE)

    Returns:
        Tuple of (validated_page, validated_size)
    """
    max_sz = max_size if max_size is not None else MAX_PAGE_SIZE

    # Validate and clamp page
    if page < 1:
        page = 1
    elif page > MAX_PAGE_NUMBER:
        raise HTTPException(422, f"Page number cannot exceed {MAX_PAGE_NUMBER}")

    # Validate and clamp size
    if size < 1:
        size = 1
    elif size > max_sz:
        size = max_sz

    return page, size


def pagination_offset(page: int, size: int) -> int:
    """Calculate offset from page and size after validation."""
    return (page - 1) * size


# ── Rate Limiting (Phase 1 Security: API-004) ────────────────────────────────
# Database-backed rate limiting that works across multiple app instances.
# Uses AuditLog to track request counts (similar to brute-force protection).

class RateLimitExceeded(HTTPException):
    """Exception raised when rate limit is exceeded."""
    def __init__(self, retry_after: int = 60):
        super().__init__(
            status_code=429,
            detail=f"Rate limit exceeded. Please try again in {retry_after} seconds."
        )
        self.headers = {"Retry-After": str(retry_after)}


def check_rate_limit(db: Session, key: str, limit: int, window_minutes: int = 1) -> bool:
    """Check if rate limit is exceeded for a given key.

    Uses AuditLog to count recent requests. Returns True if limit exceeded.

    Args:
        db: Database session
        key: Unique key for the rate limit (e.g., IP address, username, or action)
        limit: Maximum number of requests allowed in the window
        window_minutes: Time window in minutes (default: 1)

    Returns:
        True if rate limit is exceeded, False otherwise
    """
    from .models import AuditLog
    # AuditLog.ts is stored in UTC — compare in UTC, whatever the server's local timezone
    since = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    count = (db.query(func.count(AuditLog.id))
             .filter(AuditLog.entity == f"RateLimit:{key}",
                     AuditLog.ts >= since)
             .scalar() or 0)
    return count >= limit


def record_rate_limit_hit(db: Session, key: str, ip: str | None = None) -> None:
    """Record a rate limit hit for tracking purposes.

    Args:
        db: Database session
        key: Unique key for the rate limit
        ip: Optional IP address
    """
    from .models import AuditLog
    db.add(AuditLog(
        action="RATE_LIMIT",
        entity=f"RateLimit:{key}",
        status="HIT",
        ip=ip
    ))
    db.commit()


def enforce_rate_limit(db: Session, key: str, limit: int, window_minutes: int = 1,
                       ip: str | None = None) -> None:
    """Check and enforce rate limit. Raises RateLimitExceeded if limit exceeded.

    Records a hit if under limit, raises exception if over limit.

    Args:
        db: Database session
        key: Unique key for the rate limit
        limit: Maximum number of requests allowed in the window
        window_minutes: Time window in minutes (default: 1)
        ip: Optional IP address for logging
    """
    if check_rate_limit(db, key, limit, window_minutes):
        raise RateLimitExceeded(retry_after=window_minutes * 60)
    record_rate_limit_hit(db, key, ip)


# ── Encryption (Phase 1 Security: PRIV-001, INF-001) ─────────────────────────
# Fernet symmetric encryption for PAN at rest and backup payloads.
# Keys are loaded from environment variables; if not configured, encryption
# is disabled (backwards compatible) but a warning is logged.

_pan_cipher = None
_backup_cipher = None
_encryption_warned = False


def _get_pan_cipher():
    """Get or create the PAN encryption cipher (lazy initialization)."""
    global _pan_cipher, _encryption_warned
    if _pan_cipher is not None:
        return _pan_cipher
    from .config import settings
    key = settings.PAN_ENCRYPTION_KEY
    if not key:
        if not _encryption_warned:
            import logging
            logging.getLogger(__name__).warning(
                "PAN_ENCRYPTION_KEY not configured - PAN stored unencrypted"
            )
            _encryption_warned = True
        return None
    try:
        from cryptography.fernet import Fernet
        _pan_cipher = Fernet(key.encode() if isinstance(key, str) else key)
        return _pan_cipher
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Invalid PAN_ENCRYPTION_KEY: {e}")
        return None


def _get_backup_cipher():
    """Get or create the backup encryption cipher (lazy initialization)."""
    global _backup_cipher
    if _backup_cipher is not None:
        return _backup_cipher
    from .config import settings
    key = settings.BACKUP_ENCRYPTION_KEY
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        _backup_cipher = Fernet(key.encode() if isinstance(key, str) else key)
        return _backup_cipher
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Invalid BACKUP_ENCRYPTION_KEY: {e}")
        return None


def encrypt_pan(pan: str | None) -> str | None:
    """Encrypt PAN for storage. Returns encrypted string or original if no key.

    The encrypted value is prefixed with 'ENC:' to identify encrypted values.
    """
    if not pan or len(pan) < 4:
        return pan
    cipher = _get_pan_cipher()
    if not cipher:
        return pan  # No encryption configured - store plaintext
    try:
        encrypted = cipher.encrypt(pan.encode()).decode()
        return f"ENC:{encrypted}"
    except Exception:
        return pan


def decrypt_pan(encrypted_pan: str | None) -> str | None:
    """Decrypt PAN from storage. Returns decrypted string or original if not encrypted."""
    if not encrypted_pan:
        return encrypted_pan
    if not encrypted_pan.startswith("ENC:"):
        return encrypted_pan  # Not encrypted (legacy data)
    cipher = _get_pan_cipher()
    if not cipher:
        return encrypted_pan  # Can't decrypt without key
    try:
        encrypted_data = encrypted_pan[4:]  # Remove 'ENC:' prefix
        return cipher.decrypt(encrypted_data.encode()).decode()
    except Exception:
        return encrypted_pan  # Return as-is on decryption failure


def backup_key_ready() -> bool:
    """True when BACKUP_ENCRYPTION_KEY is set and valid (AUD-1.02)."""
    return _get_backup_cipher() is not None


# AUD-1.02 follow-up (2026-12-15): the key the backups are encrypted with is recorded (as a token only that
# key opens — never the key itself) in settings. A different key set later — a dev machine on the shared
# database, a typo, a "new" key — must not encrypt more backups that the real key cannot open.
BACKUP_KEY_CHECK = "backup_key_check"
_KEY_CHECK_TEXT = b"psbt-backup-key-check-v1"
WRONG_BACKUP_KEY = ("The server's backup key (BACKUP_ENCRYPTION_KEY) is not the key the earlier backups were made with, "
                    "so no backup is made with it. Put back the original key — see DEPLOY.md, Encryption keys.")


def backup_key_check_token() -> str | None:
    """A token only the current backup key opens (stored in settings as BACKUP_KEY_CHECK)."""
    cipher = _get_backup_cipher()
    return cipher.encrypt(_KEY_CHECK_TEXT).decode() if cipher else None


def backup_key_opens(token: str | None, whole_payload: bool = False) -> bool:
    """True when the current backup key opens this token (the settings check, or a backup payload)."""
    cipher = _get_backup_cipher()
    if not cipher or not token:
        return False
    try:
        plain = cipher.decrypt(token.encode())
    except Exception:
        return False
    return True if whole_payload else plain == _KEY_CHECK_TEXT


def backup_key_matches_db(db) -> bool:
    """False when settings records a different backup key than the one set now (no record yet: True)."""
    from .models import Setting
    row = db.query(Setting).filter(Setting.skey == BACKUP_KEY_CHECK).first()
    return True if not row or not row.svalue else backup_key_opens(row.svalue)


def encrypt_backup_payload(payload: str) -> tuple[str, bool]:
    """Encrypt backup JSON payload. Returns (data, is_encrypted).

    If encryption key is not configured, returns original payload unencrypted.
    """
    cipher = _get_backup_cipher()
    if not cipher:
        return payload, False
    try:
        encrypted = cipher.encrypt(payload.encode()).decode()
        return encrypted, True
    except Exception:
        return payload, False


def decrypt_backup_payload(payload: str, is_encrypted: bool) -> str:
    """Decrypt backup JSON payload if it was encrypted."""
    if not is_encrypted:
        return payload
    cipher = _get_backup_cipher()
    if not cipher:
        raise ValueError("Backup is encrypted but BACKUP_ENCRYPTION_KEY not configured")
    try:
        return cipher.decrypt(payload.encode()).decode()
    except Exception as e:
        raise ValueError(f"Failed to decrypt backup: {e}")
