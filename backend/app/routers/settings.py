"""Temple / system settings — key-value configuration (doc §Settings)."""
import re
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Setting
from ..schemas import SettingsUpdateIn, setting_too_long
from ..security import RequireModule, require_admin, log_action, client_ip, ADMIN_ROLES, get_current_user
from ..helpers import parse_time_slot, ist_now, BACKUP_KEY_CHECK
from ..almanac import Location, TTD_TIRUMALA
from ..panchangam import TEMPLE_PUNJAGUTTA

router = APIRouter(prefix="/api/settings", tags=["settings"])
read = RequireModule("Reports")   # any staff with a back-office module can view

# Bank + security config are Administrator-only; redacted for other staff who can
# read the (mostly display) settings via the Reports module.
SENSITIVE_KEYS = {"account_number", "ifsc", "account_name", "bank_name", "gst_number",
                  "max_login_attempts"}

# The temple's name (client, 2026-12-10): "Shri Shirdi Sai Prem Samaj", with the place line
# "Dwarakapuri Colony, Punjagutta" printed under it. It replaced "Shri Shirdi Sai Baba Temple".
TEMPLE_NAME = "Shri Shirdi Sai Prem Samaj"
TEMPLE_NAME_TE = "శ్రీ షిర్డీ సాయి ప్రేమ్ సమాజ్"
TEMPLE_PLACE = "Dwarakapuri Colony, Punjagutta"
TEMPLE_PLACE_TE = "ద్వారకాపురి కాలనీ, పంజాగుట్ట"
ABOUT = f"{TEMPLE_NAME} is dedicated to the worship of Shirdi Sai Baba and provides various services to devotees."
# Saved values that are only the OLD default text — replaced once at startup (rename_old_temple_name).
OLD_DEFAULTS = {
    "temple_name": {"Shri Shirdi Sai Baba Temple", "Punjagutta Shri Shirdi Sai Baba Temple",
                    "SHRI SHIRDI SAI BABA TEMPLE"},
    "about": {"Shri Shirdi Sai Baba Temple is dedicated to the worship of Shirdi Sai Baba and provides "
              "various services to devotees."},
}

# Default temple configuration (seeded on first read).
DEFAULTS = {
    # Basic Information
    "temple_name": TEMPLE_NAME,
    # Telugu name + the small place line printed under the name (client, 2026-12-10)
    "temple_name_te": TEMPLE_NAME_TE,
    "temple_place": TEMPLE_PLACE,
    "temple_place_te": TEMPLE_PLACE_TE,
    "short_name": "SSST",
    "established_year": "1987",
    "registration_number": "TEMP/SSST/2005/01",
    "trust_name": "Shri Shirdi Sai Premsamaj",
    "gst_number": "36AAAAA0000A1Z5",
    "about": ABOUT,
    # Address Details
    "address_line": "Dwarkapuri Colony, Punjagutta",
    "city": "Hyderabad",
    "state": "Telangana",
    "pincode": "500082",
    # Telugu address, written by temple staff. Place names are proper nouns that
    # no engine renders reliably, so when this is filled it is authoritative for
    # the Telugu site; blank falls back to translating the English address.
    "address_te": "ద్వారకాపురి కాలనీ, పంజాగుట్ట, హైదరాబాద్, తెలంగాణ 500082",
    # Contact Details
    "phone": "+91 040 2335 3589",
    "email": "saibabatemple.punjagutta@gmail.com",
    "website": "www.saibabatemple.org",
    # Social links (blank = icon hidden on the public site until configured)
    "social_facebook": "",
    "social_instagram": "",
    "social_youtube": "",
    # Bank Details
    "bank_name": "State Bank of India (Main Branch)",
    "account_number": "00000000000",
    "ifsc": "SBIN0000456",
    "account_name": "Sri Shirdi Sai Premsamaj",
    # Temple Timings
    "timings_morning": "6:00 AM - 12:00 PM",
    "timings_evening": "4:00 PM - 8:30 PM",
    # Operational rates & banks (used by counter/annadanam/hundi forms)
    "annadanam_rate": "50",
    # Cash donations of this amount or more alert the Administrator (bell); 0 = no alert.
    "alert_big_donation_amount": "10000",
    # Donations (2026-11-15): how many days back the Administrator may date a donation (Counter Staff:
    # today only), and the amount above which a donation asks "Are you sure?" (0 = never asks).
    "donation_backdate_days": "7",
    "donation_confirm_amount": "100000",
    "bank_list": "State Bank of India,HDFC Bank,ICICI Bank,Axis Bank,Union Bank of India,Kotak Mahindra Bank,Bank of Baroda",
    # General Settings
    "currency": "₹ INR",
    "default_language": "English",
    # User & Role Settings
    "default_role": "Counter Staff",
    # Receipt Settings
    "receipt_footer_note": "Thank you for your contribution. || Om Sai Ram ||",
    # Security Settings
    "max_login_attempts": "5",
    # UPI Payment Settings
    "upi_id": "ssst@sbi",
    "upi_payee_name": "Sri Shirdi Sai Premsamaj",
    # Pooja Booking Settings — one slot per line; blank max days = no limit
    "pooja_time_slots": "06:00 AM - 07:00 AM\n07:30 AM - 08:30 AM\n09:00 AM - 10:00 AM\n10:30 AM - 11:30 AM\n12:00 PM - 01:00 PM\n04:00 PM - 05:00 PM",
    "advance_booking_max_days": "",
    # Panchangam — the reference location the almanac computes sunrise for. The
    # temple follows the TTD panchangam, so this is Tirumala, not the temple address.
    "panchang_location_name": "Tirumala (TTD)",
    "panchang_latitude": "13.6833",
    "panchang_longitude": "79.3474",
    # The temple itself — the daily Panchangam panel's sunrise, Rahukalam and other
    # local times. Temporarily the centre of Punjagutta until the exact pin is set.
    "temple_location_name": "Punjagutta, Hyderabad",
    "temple_latitude": "17.436793",
    "temple_longitude": "78.443906",
    # Backup Settings
    # Audit
    "created_by": "Administrator",
    "created_on": "15 Jan 2024 10:30 AM",
    "updated_by": "Administrator",
    "updated_at": "",
}


def _setting_value(db: Session, key: str) -> str:
    row = db.query(Setting).filter(Setting.skey == key).first()
    return row.svalue if row and row.svalue is not None else DEFAULTS.get(key, "")


def rename_old_temple_name(db: Session) -> int:
    """One-time data fix (startup): a saved temple name / about text that is still exactly the OLD
    default ("Shri Shirdi Sai Baba Temple") becomes the new default. A name the admin typed
    themselves is kept. Safe to run on every start — once fixed there is nothing left to change.
    Returns how many rows changed."""
    changed = 0
    for key, old_values in OLD_DEFAULTS.items():
        row = db.query(Setting).filter(Setting.skey == key).first()
        if row is not None and (row.svalue or "").strip() in old_values:
            row.svalue = DEFAULTS[key]
            row.updated_by = "system"
            changed += 1
    if changed:
        db.commit()
    return changed


def ensure_temple_name(engine=None) -> None:
    """Startup wrapper for rename_old_temple_name (own session; never blocks the API start)."""
    from ..database import SessionLocal
    db = SessionLocal()
    try:
        n = rename_old_temple_name(db)
        if n:
            print(f"[startup] temple name: {n} old setting(s) updated to '{TEMPLE_NAME}'")
    except Exception as exc:   # a failed rename must not stop the API
        db.rollback()
        print(f"[startup] temple name update skipped: {exc}")
    finally:
        db.close()


def time_slots(db: Session) -> list[str]:
    """Bookable pooja time slots configured by the admin, in their saved order."""
    return [s.strip() for s in _setting_value(db, "pooja_time_slots").splitlines() if s.strip()]


def _int_setting(db: Session, key: str) -> int:
    raw = str(_setting_value(db, key) or "").replace(",", "").strip()
    return int(raw) if raw.isdigit() else int(DEFAULTS[key])


def donation_backdate_days(db: Session) -> int:
    """How many days back the Administrator may date a donation (Settings › Donations & Payments)."""
    return _int_setting(db, "donation_backdate_days")


def donation_confirm_amount(db: Session) -> int:
    """A donation of more than this asks "Are you sure?" first (0 = never)."""
    return _int_setting(db, "donation_confirm_amount")


def annadanam_rate(db: Session) -> float:
    """Annadanam rate per person (Settings › Donations & Payments) — applied by the server."""
    try:
        return float(str(_setting_value(db, "annadanam_rate") or "").replace(",", "").strip())
    except ValueError:
        return float(DEFAULTS["annadanam_rate"])


DEFAULT_ADVANCE_DAYS = 90   # Advance Booking decision D2 (2026-11-15): 90 days unless Settings says otherwise


def max_advance_days(db: Session) -> int:
    """How many days ahead a pooja may be booked (Settings; blank = the 90-day default)."""
    raw = str(_setting_value(db, "advance_booking_max_days") or "").strip()
    return int(raw) if raw.isdigit() else DEFAULT_ADVANCE_DAYS


def panchang_location(db: Session) -> Location:
    """The reference location the almanac engine computes sunrise for."""
    try:
        return Location(name=_setting_value(db, "panchang_location_name") or TTD_TIRUMALA.name,
                        lat=float(_setting_value(db, "panchang_latitude")),
                        lon=float(_setting_value(db, "panchang_longitude")))
    except (TypeError, ValueError):
        return TTD_TIRUMALA


def temple_location(db: Session) -> Location:
    """Where the temple is — the daily Panchangam panel's local times."""
    try:
        return Location(name=_setting_value(db, "temple_location_name") or TEMPLE_PUNJAGUTTA.name,
                        lat=float(_setting_value(db, "temple_latitude")),
                        lon=float(_setting_value(db, "temple_longitude")))
    except (TypeError, ValueError):
        return TEMPLE_PUNJAGUTTA


# Temple Information formats (client, 2026-11-26) — a blank value is allowed; a typed one must be real.
# The phone / email / website are shown on the public site, the bank details go on hundi deposits.
_TEMPLE_FORMATS = {
    "phone": (r"\+?[\d\s\-()]{10,20}", "The temple phone number looks wrong — like +91 040 2335 3589 or 9876543210."),
    "email": (r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", "The temple email looks wrong — like name@gmail.com."),
    "website": (r"(https?://)?[\w\-]+(\.[\w\-]+)+(/\S*)?", "The website looks wrong — like www.saibabatemple.org."),
    "pincode": (r"[1-9]\d{5}", "The pincode must be 6 digits."),
    "ifsc": (r"[A-Z]{4}0[A-Z0-9]{6}", "The IFSC code looks wrong — 11 characters like SBIN0001234."),
    "gst_number": (r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", "The GST number looks wrong — 15 characters like 36AAAAA0000A1Z5."),
    "account_number": (r"\d{9,18}", "The bank account number must be 9 to 18 digits."),
}


def _validate_temple_settings(body_dict: dict) -> None:
    # Required on the Temple Information form (*) — never saved blank (FORM-RULES 2026-12-09)
    for key, msg in (("temple_name", "Enter the temple name."), ("short_name", "Enter the temple's short name.")):
        if key in body_dict and not str(body_dict[key] or "").strip():
            raise HTTPException(422, msg)
    for key, (pattern, msg) in _TEMPLE_FORMATS.items():
        if key not in body_dict:
            continue
        raw = str(body_dict[key] or "").strip()
        if key in ("ifsc", "gst_number"):
            raw = raw.upper()
        if key == "phone" and raw and len(re.sub(r"\D", "", raw)) < 10:
            raise HTTPException(422, msg)
        if raw and not re.fullmatch(pattern, raw):
            raise HTTPException(422, msg)
        body_dict[key] = raw


def _validate_panchang_settings(body_dict: dict) -> None:
    for key, lo, hi in (("panchang_latitude", -90, 90), ("panchang_longitude", -180, 180),
                        ("temple_latitude", -90, 90), ("temple_longitude", -180, 180)):
        if key in body_dict:
            try:
                v = float(str(body_dict[key]).strip())
            except ValueError:
                raise HTTPException(422, f"{key.replace('_', ' ').capitalize()} must be a number.")
            if not lo <= v <= hi:
                raise HTTPException(422, f"{key.replace('_', ' ').capitalize()} must be between {lo} and {hi}.")
            body_dict[key] = str(v)


def _validate_booking_settings(body_dict: dict) -> None:
    if "pooja_time_slots" in body_dict:
        lines = [s.strip() for s in str(body_dict["pooja_time_slots"] or "").splitlines() if s.strip()]
        if not lines:
            raise HTTPException(422, "Add at least one pooja time slot.")
        bad = [s for s in lines if not parse_time_slot(s)]
        if bad:
            raise HTTPException(422, f"Invalid time slot: {bad[0]}. Use the format 06:00 AM - 07:00 AM, with the end after the start.")
        if len(set(lines)) != len(lines):
            raise HTTPException(422, "Each time slot must be listed only once.")
        body_dict["pooja_time_slots"] = "\n".join(lines)
    if "advance_booking_max_days" in body_dict:
        raw = str(body_dict["advance_booking_max_days"] or "").strip()
        if raw and not raw.isdigit():
            raise HTTPException(422, "Maximum days ahead must be a whole number, or blank for the 90-day default.")
        body_dict["advance_booking_max_days"] = raw
    for key, label in (("donation_backdate_days", "Days back for donations"),
                       ("donation_confirm_amount", "Confirm donations above")):
        if key in body_dict:
            raw = str(body_dict[key] or "").replace(",", "").strip() or "0"
            if not raw.isdigit():
                raise HTTPException(422, f"{label} must be a whole number.")
            body_dict[key] = raw
    if "annadanam_rate" in body_dict:
        raw = str(body_dict["annadanam_rate"] or "").replace(",", "").strip()
        try:
            ok = float(raw) > 0
        except ValueError:
            ok = False
        if not ok:
            raise HTTPException(422, "The annadanam rate per person must be more than zero.")
        body_dict["annadanam_rate"] = raw
    if "upi_id" in body_dict:
        raw = str(body_dict["upi_id"] or "").strip()
        if raw and not re.fullmatch(r"[A-Za-z0-9.\-_]{2,256}@[A-Za-z]{2,64}", raw):
            raise HTTPException(422, "The UPI ID looks wrong — it is like templename@sbi.")
        body_dict["upi_id"] = raw
    if "bank_list" in body_dict:
        body_dict["bank_list"] = ",".join(b.strip() for b in str(body_dict["bank_list"] or "").replace("\n", ",").split(",") if b.strip())
    if "alert_big_donation_amount" in body_dict:
        raw = str(body_dict["alert_big_donation_amount"] or "").replace(",", "").strip() or "0"
        if not raw.isdigit():
            raise HTTPException(422, "Big donation alert amount must be a whole number of rupees (0 = no alert).")
        body_dict["alert_big_donation_amount"] = raw
    if "max_login_attempts" in body_dict:
        # 0 or a negative number would lock every account out (login checks failures >= this).
        raw = str(body_dict["max_login_attempts"] or "").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= 100:
            raise HTTPException(422, "Max login attempts must be a whole number from 1 to 100.")
        body_dict["max_login_attempts"] = str(int(raw))


@router.get("/config")
def operational_config(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """Non-sensitive operational config any authenticated staff can read (rates,
    bank list, currency) — used to populate counter/annadanam/hundi form defaults."""
    cfg = {**DEFAULTS, **{s.skey: s.svalue for s in db.query(Setting).all()}}
    try:
        rate = float(cfg.get("annadanam_rate") or 50)
    except (TypeError, ValueError):
        rate = 50.0
    banks = [b.strip() for b in (cfg.get("bank_list") or "").split(",") if b.strip()]
    return {
        "annadanam_rate": rate,
        "banks": banks,
        "currency": cfg.get("currency", "₹ INR"),
        "upi_id": cfg.get("upi_id", ""),
        "upi_payee_name": cfg.get("upi_payee_name", cfg.get("trust_name", "Temple")),
        "time_slots": time_slots(db),
        "advance_booking_max_days": max_advance_days(db),
        "donation_backdate_days": donation_backdate_days(db),
        "donation_confirm_amount": donation_confirm_amount(db),
    }


@router.get("")
def get_settings(db: Session = Depends(get_db), user=Depends(read)):
    stored = {s.skey: s.svalue for s in db.query(Setting).all()}
    data = {**DEFAULTS, **stored}
    data.pop(BACKUP_KEY_CHECK, None)      # the server's own backup-key record: not a setting anyone edits
    if user.role not in ADMIN_ROLES:
        for k in SENSITIVE_KEYS:
            data.pop(k, None)
    return data


@router.put("")
def update_settings(body: SettingsUpdateIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(require_admin)):
    """Update temple settings.

    API-011: Uses typed SettingsUpdateIn schema for input validation.
    Validates key format and value constraints.
    """
    now = ist_now().strftime("%d %b %Y %I:%M %p")
    # Convert Pydantic model to dict, excluding unset fields
    body_dict = body.model_dump(exclude_unset=True)
    # Keep only what changed. The page sends the whole settings object back,
    # including records other modules keep here; an unchanged one must neither
    # fail validation nor be rewritten under this user's name.
    stored = {s.skey: s.svalue for s in db.query(Setting).all()}
    current = {**DEFAULTS, **stored}
    def _text(v):
        return None if v is None else str(v)
    body_dict = {k: v for k, v in body_dict.items()
                 if k not in ("updated_by", "updated_at", BACKUP_KEY_CHECK) and _text(v) != _text(current.get(k))}
    for k, v in body_dict.items():
        err = setting_too_long(k, v)
        if err:
            raise HTTPException(422, err)
    _validate_booking_settings(body_dict)
    _validate_panchang_settings(body_dict)
    _validate_temple_settings(body_dict)
    body_dict["updated_by"] = getattr(user, "name", None) or user.username
    body_dict["updated_at"] = now
    for k, v in body_dict.items():
        row = db.query(Setting).filter(Setting.skey == k).first()
        if row:
            row.svalue = str(v) if v is not None else None
            row.updated_by = user.username
        else:
            db.add(Setting(skey=k, svalue=(str(v) if v is not None else None), updated_by=user.username))
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="Settings",
               detail="Temple settings updated", ip=client_ip(request))
    stored = {s.skey: s.svalue for s in db.query(Setting).all() if s.skey != BACKUP_KEY_CHECK}
    return {**DEFAULTS, **stored}
