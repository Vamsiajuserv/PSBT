"""Pydantic v2 schemas for request/response bodies."""
from datetime import date, datetime
from datetime import date as _date
from decimal import Decimal
from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, field_serializer, model_validator
import re


# ── Enums for status field validation ─────────────────────────────────────────
class BookingStatus(str, Enum):
    PENDING = "Pending"
    CONFIRMED = "Confirmed"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class PaymentStatus(str, Enum):
    PENDING = "Pending"
    PAID = "Paid"
    REFUNDED = "Refunded"
    FAILED = "Failed"


class BookingSource(str, Enum):
    COUNTER = "Counter"
    ONLINE = "Online"
    KIOSK = "Kiosk"


class PaymentMode(str, Enum):
    CASH = "Cash"
    UPI_QR = "UPI/QR Code"
    CARD = "Card"
    BANK_TRANSFER = "Bank Transfer"
    CHEQUE = "Cheque"
    ONLINE = "Online"


class DonationType(str, Enum):
    CASH = "Cash"
    MATERIAL = "Material"
    SPONSORSHIP = "Sponsorship"


class HundiVerificationStatus(str, Enum):
    PENDING = "Pending Verification"
    VERIFIED = "Verified"
    REJECTED = "Rejected"


class HundiDepositStatus(str, Enum):
    PENDING = "Pending Deposit"
    DEPOSITED = "Deposited"
    PARTIAL = "Partial"


class AuctionStatus(str, Enum):
    SCHEDULED = "Scheduled"
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"   # sold — winner recorded
    UNSOLD = "Unsold"         # no valid bid; may be re-auctioned once the committee approves
    VOID = "Void"


# ── Pagination ────────────────────────────────────────────────────────────────
# Centralized pagination parameters with validation
MAX_PAGE_SIZE = 200  # Maximum items per page
MAX_PAGE_NUMBER = 10000  # Maximum page number (prevents absurd skip values)


class PaginationParams(BaseModel):
    """Validated pagination parameters to prevent DoS via extreme skip/limit values."""
    page: int = Field(default=1, ge=1, le=MAX_PAGE_NUMBER)
    size: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)

    @property
    def skip(self) -> int:
        return (self.page - 1) * self.size


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Auth ─────────────────────────────────────────────────────────────────────
class LoginIn(BaseModel):
    """Login credentials with length limits to prevent DoS attacks."""
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=200)


class TwoFAIn(BaseModel):
    """2FA verification with length limits."""
    challenge_token: str = Field(..., max_length=500)  # JWT tokens are typically ~200-400 chars
    code: str = Field(..., min_length=6, max_length=6)  # TOTP codes are exactly 6 digits


class PasswordChangeIn(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6)

    @field_validator('new_password')
    @classmethod
    def validate_new_password(cls, v):
        """DEF-011: Password must have letters and numbers, not just special characters."""
        import re
        if len(v) < 6:
            raise ValueError('Password must be at least 6 characters long')
        if not re.search(r'[A-Za-z]', v):
            raise ValueError('Password must contain at least one letter')
        if not re.search(r'[0-9]', v):
            raise ValueError('Password must contain at least one number')
        return v


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    twofa_required: bool = False
    user: Optional["UserOut"] = None


class UserOut(ORM):
    id: int
    employee_id: str
    username: str
    name: str
    name_te: Optional[str] = None
    email: Optional[str] = None
    mobile: Optional[str] = None
    role: str
    modules: str
    poojari_id: Optional[int] = None
    committee_member_id: Optional[int] = None
    designation: Optional[str] = None
    is_active: bool
    twofa_enabled: bool
    last_login: Optional[datetime] = None
    must_change_password: bool = False


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1)
    name_te: Optional[str] = None
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    mobile: Optional[str] = None
    employee_id: Optional[str] = None
    role: str
    modules: list[str] = []
    password: Optional[str] = None   # required for every role but Officer (no login, 2026-12-12) — checked in create_user
    is_active: bool = True
    twofa_enabled: bool = False
    poojari_id: Optional[int] = None   # Poojari role: link to the Poojari Master ("My Poojas")
    committee_member_id: Optional[int] = None   # ignored (2026-12-11): a Committee login's member record is automatic
    designation: Optional[str] = Field(default=None, max_length=60)   # Committee role: Chairman, Treasurer… or typed

    @field_validator('password')
    @classmethod
    def validate_password(cls, v):
        """DEF-011: Password must have letters and numbers, not just special characters."""
        import re
        if v is None or v == "":
            return None                  # an Officer has none; other roles are refused in create_user
        if len(v) < 6:
            raise ValueError('Password must be at least 6 characters long')
        if not re.search(r'[A-Za-z]', v):
            raise ValueError('Password must contain at least one letter')
        if not re.search(r'[0-9]', v):
            raise ValueError('Password must contain at least one number')
        return v


class UserUpdate(BaseModel):
    poojari_id: Optional[int] = None
    committee_member_id: Optional[int] = None   # ignored (2026-12-11): the member record is automatic
    designation: Optional[str] = Field(default=None, max_length=60)
    name: Optional[str] = None
    name_te: Optional[str] = None
    email: Optional[EmailStr] = None
    mobile: Optional[str] = None
    role: Optional[str] = None
    modules: Optional[list[str]] = None
    is_active: Optional[bool] = None
    twofa_enabled: Optional[bool] = None
    password: Optional[str] = None

    @field_validator('password')
    @classmethod
    def validate_password(cls, v):
        """DEF-011: Password must have letters and numbers, not just special characters."""
        if v is None:
            return v
        import re
        if len(v) < 6:
            raise ValueError('Password must be at least 6 characters long')
        if not re.search(r'[A-Za-z]', v):
            raise ValueError('Password must contain at least one letter')
        if not re.search(r'[0-9]', v):
            raise ValueError('Password must contain at least one number')
        return v


# ── Devotees ─────────────────────────────────────────────────────────────────
class FamilyMemberIn(BaseModel):
    name: str
    relation: Optional[str] = None
    age_dob: Optional[str] = None
    mobile: Optional[str] = None


class FamilyMemberOut(ORM):
    id: int
    name: str
    relation: Optional[str] = None
    age_dob: Optional[str] = None
    mobile: Optional[str] = None


# A PAN as the API returns it, masked (see helpers.mask_pan): "XXXXXX234F", or "XXXXXX****"
# when it cannot be decrypted. Sent back unchanged from an edit form it means "keep the PAN".
PAN_UNCHANGED = "__pan_unchanged__"
_MASKED_PAN = re.compile(r"^X{6}([0-9]{3}[A-Z]|\*{4})$")


def is_masked_pan(v: str | None) -> bool:
    return bool(v) and bool(_MASKED_PAN.match(v))


class DevoteeBase(BaseModel):
    name: str = Field(..., min_length=1)
    name_te: Optional[str] = None
    mobile: str = Field(..., min_length=10, max_length=10)
    email: Optional[EmailStr] = None
    address: Optional[str] = None
    city: Optional[str] = None
    gothram: Optional[str] = None
    nakshatram: Optional[str] = None
    rasi: Optional[str] = None  # Zodiac sign for Sankalpam
    pan_number: Optional[str] = None  # PAN for 80G receipts
    dob: Optional[date] = None
    preferred_language: str = "English"
    status: str = "Active"
    notes: Optional[str] = None

    @field_validator('mobile')
    @classmethod
    def validate_mobile(cls, v: str) -> str:
        """Validate Indian mobile number: exactly 10 digits starting with 6-9."""
        if not v:
            raise ValueError('Mobile number is required')
        # Remove any whitespace
        v = v.strip()
        # Check if it's exactly 10 digits
        if not re.match(r'^[6-9]\d{9}$', v):
            raise ValueError('Invalid mobile number. Must be 10 digits starting with 6-9')
        return v

    @field_validator('pan_number')
    @classmethod
    def validate_pan(cls, v: Optional[str]) -> Optional[str]:
        """Validate Indian PAN number format: ABCDE1234F (5 letters, 4 digits, 1 letter)."""
        if v is None or not v.strip():
            return None
        v = v.strip().upper()
        if not re.match(r'^[A-Z]{5}[0-9]{4}[A-Z]$', v):
            raise ValueError('Invalid PAN format. Must be 5 letters + 4 digits + 1 letter (e.g., ABCDE1234F)')
        return v


class DevoteeCreate(DevoteeBase):
    family: list[FamilyMemberIn] = []


class DevoteeUpdate(BaseModel):
    name: Optional[str] = None
    name_te: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    gothram: Optional[str] = None
    nakshatram: Optional[str] = None
    rasi: Optional[str] = None  # Zodiac sign for Sankalpam
    pan_number: Optional[str] = None
    dob: Optional[date] = None
    preferred_language: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None

    @field_validator('mobile')
    @classmethod
    def validate_mobile(cls, v: Optional[str]) -> Optional[str]:
        """Validate Indian mobile number if provided: exactly 10 digits starting with 6-9."""
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if not re.match(r'^[6-9]\d{9}$', v):
            raise ValueError('Invalid mobile number. Must be 10 digits starting with 6-9')
        return v

    @field_validator('pan_number')
    @classmethod
    def validate_pan(cls, v: Optional[str]) -> Optional[str]:
        """Validate Indian PAN number format if provided: ABCDE1234F.

        The edit form is loaded with the masked PAN the API returns (XXXXXX234F); sending
        that back means "unchanged", so it is passed through as PAN_UNCHANGED and the
        stored PAN is kept (update_devotee skips it)."""
        if v is None or not v.strip():
            return None
        v = v.strip().upper()
        if is_masked_pan(v):
            return PAN_UNCHANGED
        if not re.match(r'^[A-Z]{5}[0-9]{4}[A-Z]$', v):
            raise ValueError('Invalid PAN format. Must be 5 letters + 4 digits + 1 letter (e.g., ABCDE1234F)')
        return v


class DevoteeOut(ORM):
    id: int
    code: str
    name: str
    name_te: Optional[str] = None
    mobile: str
    email: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    gothram: Optional[str] = None
    nakshatram: Optional[str] = None
    rasi: Optional[str] = None  # Zodiac sign for Sankalpam
    pan_number: Optional[str] = None
    dob: Optional[date] = None
    preferred_language: Optional[str] = "English"
    status: str
    notes: Optional[str] = None
    registered_on: Optional[date] = None
    last_visit: Optional[date] = None
    family: list[FamilyMemberOut] = []

    # Phase 1 Security (PRIV-001): Mask PAN in API responses
    # Uses mask_pan from helpers which handles both encrypted and plaintext PANs
    @field_serializer('pan_number')
    @classmethod
    def mask_pan_number(cls, v: str | None) -> str | None:
        """Mask PAN showing only last 4 characters (decrypts if encrypted)."""
        from .helpers import mask_pan
        return mask_pan(v)


# ── Sevas ────────────────────────────────────────────────────────────────────
class SevaIn(BaseModel):
    # limits = the sevas columns; a name is required and the fee is never negative (AUD-2.10, 2026-12-15)
    name: str = Field(..., max_length=120)
    name_te: Optional[str] = Field(default=None, max_length=160)
    amount: Decimal = Field(..., ge=0, le=9999999999, decimal_places=2)
    slot: Optional[str] = Field(default=None, max_length=40)
    category: Optional[str] = Field(default=None, max_length=40)
    description: Optional[str] = Field(default=None, max_length=2000)
    active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = (v or "").strip()
        if not v:
            raise ValueError("Enter the seva name.")
        return v


class SevaOut(ORM):
    id: int
    code: str
    name: str
    name_te: Optional[str] = None
    amount: Decimal
    slot: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    active: bool


# ── Bookings ─────────────────────────────────────────────────────────────────
class BookingCreate(BaseModel):
    # text limits = the bookings columns (AUD-2.03, 2026-12-15): too long is a 422, never a 500
    devotee_id: Optional[int] = None
    devotee_name: str = Field(..., max_length=120)
    mobile: Optional[str] = Field(default=None, max_length=20)
    pooja_id: Optional[int] = None
    plan_id: Optional[int] = None
    category: Optional[str] = Field(default=None, max_length=40)
    plan_name: Optional[str] = Field(default=None, max_length=60)
    seva_id: Optional[int] = None
    seva_name: str = Field(..., max_length=120)
    amount: Decimal
    scheduled_date: Optional[date] = None
    valid_until: Optional[date] = None
    time_slot: Optional[str] = Field(default=None, max_length=40)
    batch_slot: Optional[str] = Field(default=None, max_length=5)   # half-hour list ("06:30"); the counter may pick it
    gothram: Optional[str] = Field(default=None, max_length=80)
    nakshatram: Optional[str] = Field(default=None, max_length=80)
    rasi: Optional[str] = Field(default=None, max_length=80)
    beneficiary_name: Optional[str] = Field(default=None, max_length=120)
    participants: Optional[str] = None      # JSON array of {name, relation}
    special_notes: Optional[str] = None
    vehicle_no: Optional[str] = Field(default=None, max_length=20)
    status: BookingStatus = BookingStatus.PENDING
    payment_status: PaymentStatus = PaymentStatus.PENDING
    source: BookingSource = BookingSource.COUNTER


class BookingOut(ORM):
    id: int
    booking_code: str
    devotee_name: str
    mobile: Optional[str] = None
    category: Optional[str] = None
    plan_name: Optional[str] = None
    seva_name: str
    amount: Decimal
    scheduled_date: Optional[date] = None
    valid_until: Optional[date] = None
    perform_dates: Optional[str] = None
    performances_allowed: Optional[int] = None
    performances_done: Optional[int] = None
    last_performed_on: Optional[date] = None
    festival_id: Optional[int] = None
    bill_no: Optional[str] = None          # one bill of several poojas — its QR verifies them all
    gothram: Optional[str] = None
    nakshatram: Optional[str] = None
    rasi: Optional[str] = None
    beneficiary_name: Optional[str] = None
    participants: Optional[str] = None
    special_notes: Optional[str] = None
    vehicle_no: Optional[str] = None
    time_slot: Optional[str] = None
    batch_slot: Optional[str] = None      # half-hour pooja list, "06:30" = 6:30–7:00 AM
    poojari_id: Optional[int] = None      # assigned poojari (Calendar's poojari filter)
    poojari_name: Optional[str] = None
    status: str
    payment_status: str
    payment_method: Optional[str] = None
    source: str
    receipt_no: Optional[str] = None
    ticket_no: Optional[str] = None
    created_at: Optional[datetime] = None


# ── Donations ────────────────────────────────────────────────────────────────
class DonationCreate(BaseModel):
    devotee_id: Optional[int] = None
    donor_name: str
    mobile: Optional[str] = Field(default=None, max_length=20)   # walk-in donor's mobile (links / registers the devotee)
    confirmed: bool = False   # the counter confirmed an amount above Settings › "confirm donations above"
    donation_type: DonationType = DonationType.CASH
    fund: str
    amount: Decimal = Decimal(0)
    unit: Optional[str] = None
    quantity: Optional[Decimal] = None
    mode: Optional[PaymentMode] = PaymentMode.CASH   # None for Material (goods, no payment)
    txn_ref: Optional[str] = None
    pan: Optional[str] = None
    g80: bool = False
    # the donor's address — required on an 80G receipt (Form 10BD / 10BE; QA 2026-12-13, 3-10)
    address: Optional[str] = None
    notes: Optional[str] = None
    donated_on: Optional[date] = None
    # Goods: what it is (e.g. "gold chain"). No purity for gold / silver (client, 2026-11-20).
    item_desc: Optional[str] = Field(default=None, max_length=120)
    # Goods (cloth, utensils, gold / silver…): the value the devotee states, optional — never cash
    # (gold / silver too since 2026-11-20, client).
    est_value: Optional[Decimal] = Field(default=None, ge=0, le=Decimal("100000000"))
    # Consumables (ghee, oil…): best-before date, optional
    expiry_date: Optional[date] = None

    @model_validator(mode='before')
    @classmethod
    def material_has_no_payment(cls, data):
        """Material donations are goods, not money: the form sends mode "-", which is
        not a PaymentMode. Clear it (and any UTR) before validation; the router stores "-"."""
        if isinstance(data, dict) and data.get("donation_type") == DonationType.MATERIAL.value:
            data = {**data, "mode": None, "txn_ref": None}
        return data

    # UTR: required for online and checked on the server (helpers.assert_utr — one rule on every bill)


class DonationOut(ORM):
    id: int
    donation_code: Optional[str] = None
    receipt_no: str
    devotee_id: Optional[int] = None
    donor_name: str
    donation_type: str = "Cash"
    fund: str
    amount: Decimal
    unit: Optional[str] = None
    quantity: Optional[Decimal] = None
    mode: str
    txn_ref: Optional[str] = None
    pan: Optional[str] = None
    g80: bool
    address: Optional[str] = None
    notes: Optional[str] = None
    donated_on: Optional[date] = None
    created_at: Optional[datetime] = None
    item_desc: Optional[str] = None
    rate_per_g: Optional[Decimal] = None
    est_value: Optional[Decimal] = None
    voided: Optional[bool] = False        # listed with ?status=voided / all (QA 2026-12-13, 3-17)
    void_reason: Optional[str] = None
    expiry_date: Optional[date] = None

    # Phase 1 Security (PRIV-001): Mask PAN in API responses
    # Uses mask_pan from helpers which handles both encrypted and plaintext PANs
    @field_serializer('pan')
    @classmethod
    def mask_pan_number(cls, v: str | None) -> str | None:
        """Mask PAN showing only last 4 characters (decrypts if encrypted)."""
        from .helpers import mask_pan
        return mask_pan(v)


# ── Hundi / Auction / Annadanam ──────────────────────────────────────────────
class HundiItemLine(BaseModel):
    hundi_item_id: Optional[int] = None
    item_name: str
    item_type: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    value: Decimal = Decimal(0)
    remarks: Optional[str] = None


class HundiItemLineOut(ORM):
    id: int
    hundi_item_id: Optional[int] = None
    item_name: str
    item_type: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit: Optional[str] = None
    value: Decimal = Decimal(0)
    remarks: Optional[str] = None
    rate_per_g: Optional[Decimal] = None


class HundiCreate(BaseModel):
    collected_on: Optional[date] = None                    # collection date
    # Total counted. Optional: when item lines are supplied it is derived from
    # their sum on the server. Required only when no item breakdown is given.
    counted_amount: Optional[Decimal] = None
    items: list[HundiItemLine] = []                        # item-wise counting register
    counting_completed_on: Optional[datetime] = None
    denomination: str = Field(default="Mixed", max_length=40)      # the column's size (AUD-3.03)
    officer: Optional[str] = None                          # older screens: the name (2026-12-11: from the Officers list)
    officer_id: Optional[int] = None                       # required: the active officer present (Officers list, 2026-12-11)
    committee_members: list[str] = []                      # names present at counting
    committee_member_ids: list[int] = []                   # Committee Member Master ids (≥2) who must approve
    notes: Optional[str] = None
    verification_status: HundiVerificationStatus = HundiVerificationStatus.PENDING
    verified_by: Optional[str] = None
    verified_on: Optional[datetime] = None
    deposit_status: HundiDepositStatus = HundiDepositStatus.PENDING
    bank_name: Optional[str] = None
    bank_ref: Optional[str] = None                         # deposit reference / challan no.
    deposited_on: Optional[date] = None                    # deposit date
    attachment: Optional[str] = None


class HundiOut(ORM):
    id: int
    code: str
    collected_on: Optional[date] = None
    counted_amount: Decimal
    counting_completed_on: Optional[datetime] = None
    denomination: str
    officer: Optional[str] = None
    committee_members: Optional[str] = None
    committee_member_ids: list[int] = []
    approvals: list[dict] = []        # [{member_id, name, username, at}] — 2 approvals verify the count
    notes: Optional[str] = None
    verification_status: str = "Pending Verification"
    verified_by: Optional[str] = None
    verified_on: Optional[datetime] = None

    @field_validator("committee_member_ids", mode="before")
    @classmethod
    def _ids_csv(cls, v):
        if isinstance(v, str):
            return [int(x) for x in v.split(",") if x.strip().isdigit()]
        return v or []

    @field_validator("approvals", mode="before")
    @classmethod
    def _approvals_json(cls, v):
        if isinstance(v, str):
            import json
            try:
                v = json.loads(v)
            except ValueError:
                return []
        return v if isinstance(v, list) else []
    # Cash deposit (bank)
    deposit_status: str = "Pending Deposit"
    bank_name: Optional[str] = None
    bank_ref: Optional[str] = None
    deposit_account: Optional[str] = None                  # temple account, masked
    deposited_on: Optional[date] = None
    attachment: Optional[str] = None
    # Valuables custody (store)
    valuables_status: Optional[str] = None
    store_location: Optional[str] = None
    valuables_custodian: Optional[str] = None
    valuables_stored_on: Optional[date] = None
    custody_receipt: Optional[str] = None
    # Items and status
    items: list[HundiItemLineOut] = []
    status: str
    created_by: Optional[str] = None


class AuctionCreate(BaseModel):
    devotee_id: Optional[int] = None
    item: str
    description: Optional[str] = None
    base_amount: Decimal = Decimal(0)
    current_amount: Optional[Decimal] = None
    bids: int = 0
    winner: Optional[str] = None
    status: AuctionStatus = AuctionStatus.SCHEDULED
    auction_date: Optional[date] = None
    start_time: Optional[str] = None
    notes: Optional[str] = None
    closes_on: Optional[date] = None


class AuctionPieceOut(ORM):
    id: int
    stock_item_id: int
    tag_id: str
    pieces: int = 1                     # a bundle's part: several pieces on one line (2026-11-27)
    base_price: Decimal
    result: str
    sale_id: Optional[int] = None
    sold_amount: Optional[Decimal] = None


class AuctionSaleOut(ORM):
    id: int
    buyer_name: str
    buyer_mobile: Optional[str] = None
    devotee_id: Optional[int] = None          # the buyer is a devotee (None = outsider)
    devotee_code: Optional[str] = None
    amount: Decimal
    payment_status: str
    payment_mode: Optional[str] = None
    payment_ref: Optional[str] = None
    receipt_no: Optional[str] = None
    paid_at: Optional[datetime] = None
    paid_by: Optional[str] = None


class LotItemIn(BaseModel):
    """One picked piece (a Stock Register item id) and its own base price (2026-12-10). For a
    bundle line the price is for all the pieces taken from it."""
    piece_id: int
    base_price: Decimal = Field(..., le=100000000)

    @field_validator("base_price")
    @classmethod
    def _above_zero(cls, v):
        if v is None or v <= 0:
            raise ValueError("Enter a base price above ₹0 for every item.")
        if v != v.quantize(Decimal("0.01")):           # 100.555 was stored as 100.56 (QA 2026-12-13, 4-16)
            raise ValueError("A base price can have at most 2 digits after the point (paise).")
        return v


class AuctionStockCreate(BaseModel):
    """A lot auction of tagged pieces from the Stock Register — each piece with its own base price;
    the committee member who will be present approves the result (2026-12-10)."""
    category_id: int
    items: list[LotItemIn] = Field(..., min_length=1, max_length=500)
    pieces: dict[int, int] = Field(default_factory=dict)      # bundles: how many of each (by id); left out = all
    committee_member_id: Optional[int] = None                # required — checked in the router (plain 422)
    officer_id: Optional[int] = None                         # required (2026-12-11): the Officer conducting it
    auction_date: date
    start_time: str = Field(..., min_length=1, max_length=20)
    description: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = Field(default=None, max_length=500)

    @property
    def piece_ids(self) -> list[int]:
        return [i.piece_id for i in self.items]


class LotLineIn(BaseModel):
    buyer_name: str = Field(..., min_length=1, max_length=120)
    buyer_mobile: Optional[str] = Field(default=None, max_length=20)
    devotee_id: Optional[int] = None                           # picked from the devotee search (None = outsider)
    piece_ids: list[int] = Field(..., min_length=1)            # AuctionPiece ids
    amount: Decimal = Field(..., gt=0, le=100000000)

    @field_validator("amount")
    @classmethod
    def _paise(cls, v):
        if v is not None and v != v.quantize(Decimal("0.01")):   # QA 2026-12-13, 4-16
            raise ValueError("An amount can have at most 2 digits after the point (paise).")
        return v

    @field_validator("buyer_name")
    @classmethod
    def _name(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Enter the buyer's name.")
        if not re.search(r"[^\W\d_]", v):              # digits only = a mobile typed into the name box
            raise ValueError("Enter the buyer's name in letters — it goes on the receipt.")
        return v


class LotResultIn(BaseModel):
    """Result of a lot auction: one line per buyer; pieces on no line are unsold."""
    lines: list[LotLineIn] = Field(default_factory=list, max_length=500)
    bids: Optional[int] = Field(default=None, ge=0, le=10000)


class AuctionOut(ORM):
    id: int
    code: str
    item: str
    description: Optional[str] = None
    base_amount: Decimal
    current_amount: Decimal
    bids: int
    winner: Optional[str] = None
    winner_mobile: Optional[str] = None
    status: str
    auction_date: Optional[date] = None
    start_time: Optional[str] = None
    notes: Optional[str] = None
    closes_on: Optional[date] = None
    # Committee verification fields
    verification_status: str = "Pending"
    verified_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    # Committee approval before the auction
    approval_status: str = "Approved"
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    approval_note: Optional[str] = None
    requested_base: Optional[Decimal] = None
    # The committee member present, who approves the result (2026-12-10)
    committee_member_id: Optional[int] = None
    committee_member_name: Optional[str] = None
    committee_member_name_te: Optional[str] = None
    member_has_login: bool = False
    result_by_member: bool = False      # the member present recorded it — the Administrator approves (AUD-4.03)
    # The officer who receives the items and conducts the auction (2026-12-11). Old rows: None.
    officer_id: Optional[int] = None
    officer: Optional[str] = None
    # Payment fields
    payment_status: str = "Pending"
    payment_mode: Optional[str] = None
    payment_ref: Optional[str] = None
    receipt_no: Optional[str] = None
    paid_at: Optional[datetime] = None
    paid_by: Optional[str] = None
    created_by: Optional[str] = None
    result_by: Optional[str] = None
    reauction_of: Optional[str] = None
    reauctioned_to: Optional[str] = None
    history: list[dict] = []
    from_stock: bool = False
    stock_category_id: Optional[int] = None
    pieces: list[AuctionPieceOut] = []
    sales: list[AuctionSaleOut] = []
    created_at: Optional[datetime] = None

    @field_validator("history", mode="before")
    @classmethod
    def _history_json(cls, v):
        if isinstance(v, str):
            import json
            try:
                v = json.loads(v)
            except ValueError:
                return []
        return v if isinstance(v, list) else []


class AnnadanamCreate(BaseModel):
    devotee_id: Optional[int] = None
    donor: str
    mobile: Optional[str] = None
    plates: int
    rate: Decimal = Decimal(50)
    amount: Decimal
    mode: PaymentMode = PaymentMode.CASH
    txn_ref: Optional[str] = None
    paid_at: Optional[datetime] = None
    scheduled_on: Optional[date] = None
    occasion: Optional[str] = None


class AnnadanamOut(ORM):
    id: int
    code: str
    devotee_id: Optional[int] = None
    donor: str
    mobile: Optional[str] = None
    plates: int
    rate: Optional[Decimal] = None
    amount: Decimal
    mode: str = "Cash"
    txn_ref: Optional[str] = None
    paid_at: Optional[datetime] = None
    scheduled_on: Optional[date] = None
    occasion: Optional[str] = None
    created_at: Optional[datetime] = None
    voided: Optional[bool] = False        # listed with ?status=voided / all (QA 2026-12-13, 3-17)
    void_reason: Optional[str] = None


# ── Poojari ──────────────────────────────────────────────────────────────────
class PoojariCreate(BaseModel):
    name: str = Field(..., min_length=1)
    name_te: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    specialization: Optional[str] = None
    active: bool = True


class PoojariUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1)
    name_te: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    specialization: Optional[str] = None
    active: Optional[bool] = None


# ── Audit ────────────────────────────────────────────────────────────────────
class AuditOut(ORM):
    id: int
    ts: Optional[datetime] = None
    username: Optional[str] = None
    action: str
    entity: Optional[str] = None
    detail: Optional[str] = None
    status: str
    ip: Optional[str] = None


# ── Counter Quick-Create Booking (Phase 1 Security: API-002) ─────────────────
# Strongly typed schemas for high-risk financial endpoints

class QuickCreateBookingIn(BaseModel):
    """Single booking with immediate payment for Counter billing."""
    # Devotee info
    devotee_id: Optional[int] = None
    devotee_name: str = Field(..., min_length=1, max_length=120)   # the column's size (AUD-2.03)
    mobile: Optional[str] = Field(default=None, max_length=15)

    @field_validator("devotee_name")
    @classmethod
    def _devotee_name(cls, v: str) -> str:
        """The billing screen's name rule, kept on the server (FORM-RULES 2026-12-09): a name in letters."""
        v = (v or "").strip()
        if not v:
            raise ValueError("Please enter the devotee name.")
        if any(ch.isdigit() for ch in v):
            raise ValueError("Name cannot contain numbers")
        return v

    # Pooja/Plan info
    pooja_id: Optional[int] = None
    plan_id: Optional[int] = None
    category: Optional[str] = Field(default=None, max_length=40)
    plan_name: Optional[str] = Field(default=None, max_length=60)
    seva_name: Optional[str] = Field(default=None, max_length=100)

    # Booking details
    amount: Decimal = Field(..., ge=0, le=10000000)  # Max 1 crore
    scheduled_date: Optional[date] = None
    valid_until: Optional[date] = None
    perform_dates: Optional[list[date]] = Field(default=None, max_length=12)   # Yearly Thrice: the dates picked
    time_slot: Optional[str] = Field(default=None, max_length=40)
    batch_slot: Optional[str] = Field(default=None, max_length=5)   # half-hour list ("06:30"); the counter may pick it
    festival_id: Optional[int] = None

    # Devotee details for pooja
    gothram: Optional[str] = Field(default=None, max_length=80)
    nakshatram: Optional[str] = Field(default=None, max_length=80)   # as on the devotee (AUD-2.03)
    rasi: Optional[str] = Field(default=None, max_length=80)
    beneficiary_name: Optional[str] = Field(default=None, max_length=120)
    participants: Optional[str] = None  # JSON array
    special_notes: Optional[str] = Field(default=None, max_length=500)
    vehicle_no: Optional[str] = Field(default=None, max_length=20)
    poojari_id: Optional[int] = None
    source: Optional[str] = Field(default=None, max_length=20)   # Counter | Advance

    # Payment
    payment_method: str = Field(default="Cash", max_length=30)
    txn_ref: Optional[str] = Field(default=None, max_length=60)


class BulkQuickCreateBookingIn(BaseModel):
    """Several bookings paid together — Counter Billing's cart and Advance Booking's cart."""
    items: list[QuickCreateBookingIn] = Field(..., min_length=1, max_length=20)
    payment_method: str = Field(default="Cash", max_length=30)
    source: Optional[str] = Field(default=None, max_length=20)   # Counter (default) | Advance
    txn_ref: Optional[str] = Field(default=None, max_length=60)   # UTR of the one online payment
    atomic: bool = False   # Advance Booking: book every line or none (one payment)


# ── Daily Closing (Phase 1 Security: API-002) ────────────────────────────────

# Notes and coins in circulation (₹2000 withdrawn — not counted). Keys: notes "500",
# coins "c20". Value = face value in rupees.
CASH_DENOMINATIONS = {"500": 500, "200": 200, "100": 100, "50": 50, "20": 20, "10": 10,
                      "c20": 20, "c10": 10, "c5": 5, "c2": 2, "c1": 1}


class DailyClosingCloseIn(BaseModel):
    """Close a day's transactions."""
    date: Optional[_date] = None   # field named "date" shadows the type, so use the alias
    actual_cash: Optional[Decimal] = Field(default=None, ge=0, le=100000000)  # Max 10 crore
    # Drawer count by note/coin; when given, actual_cash is derived from it server-side.
    denominations: Optional[dict[str, int]] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("denominations")
    @classmethod
    def valid_denominations(cls, v):
        if v is None:
            return v
        bad = [k for k in v if k not in CASH_DENOMINATIONS]
        if bad:
            raise ValueError(f"Unknown denomination(s): {', '.join(bad)}")
        if any(c is None or c < 0 or c > 1000000 for c in v.values()):
            raise ValueError("Each note/coin count must be between 0 and 10,00,000.")
        return {k: int(c) for k, c in v.items() if c}


class DailyClosingReopenIn(BaseModel):
    """Reopen a previously closed day (Admin only)."""
    date: Optional[_date] = None   # field named "date" shadows the type, so use the alias


# ── Backup & Restore (Phase 1 Security: API-002) ─────────────────────────────

class BackupRestoreIn(BaseModel):
    """Backup restore request with confirmation requirement."""
    snapshot: Optional[dict] = None  # The backup data itself
    confirm: bool = Field(default=False)

    # Allow pass-through of tables directly (legacy format)
    class Config:
        extra = "allow"


class BackupValidateIn(BaseModel):
    """Backup validation request."""
    snapshot: Optional[dict] = None

    class Config:
        extra = "allow"


# ── Role Management (Phase 1 Security: API-002) ──────────────────────────────

class RoleCreateIn(BaseModel):
    """Create a new role (API-009)."""
    code: Optional[str] = Field(default=None, max_length=40)  # Auto-generated from name if not provided
    name: str = Field(..., min_length=1, max_length=60)
    description: Optional[str] = Field(default=None, max_length=300)
    modules: list[str] = Field(default_factory=list)
    active: bool = True


class RoleUpdateIn(BaseModel):
    """Update an existing role (API-010)."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    description: Optional[str] = Field(default=None, max_length=300)
    modules: Optional[list[str]] = None
    active: Optional[bool] = None


# ── Booking Operations (Phase 1 Security: API-002) ───────────────────────────

class BookingRescheduleIn(BaseModel):
    """Reschedule a booking to a new date."""
    new_date: date
    reason: Optional[str] = Field(default=None, max_length=300)


class BookingCancelIn(BaseModel):
    """Cancel a booking with optional reason."""
    reason: Optional[str] = Field(default=None, max_length=300)


# ── Hundi Operations (API-002-REG: API-003 to API-005) ────────────────────────

class HundiRejectIn(BaseModel):
    """Reject a hundi collection with a reason — at least 5 letters after trimming, like void and
    resubmit (QA 2026-12-13, 3-12: spaces only was accepted)."""
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason for the rejection (at least 5 characters).")
        return v


class HundiResubmitIn(BaseModel):
    """Counter Staff (or an Administrator) corrects a rejected hundi count and sends it back for approval."""
    items: list[HundiItemLine] = Field(..., min_length=1)
    counting_completed_on: Optional[datetime] = None
    denomination: Optional[str] = None
    note: str = Field(..., max_length=500)   # mandatory: why the count was corrected

    @field_validator("note")
    @classmethod
    def _reason_required(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason for the correction (at least 5 characters).")
        return v


class HundiDepositIn(BaseModel):
    """Record bank deposit of cash from a hundi collection. Bank name and reference are required
    (checked in deposit_hundi with clear messages); the date defaults to today."""
    deposited_on: Optional[date] = None
    bank_name: Optional[str] = Field(default=None, max_length=100)
    bank_ref: Optional[str] = Field(default=None, max_length=60)    # the column's size — 61+ was a 500 (AUD-3.03)


class HundiStoreIn(BaseModel):
    """Record valuables custody from a hundi collection."""
    stored_on: Optional[date] = None
    store_location: Optional[str] = Field(default=None, max_length=200)
    custodian: Optional[str] = Field(default=None, max_length=100)
    custody_receipt: Optional[str] = Field(default=None, max_length=100)


# ── Auction Operations (API-002-REG: API-006 to API-008) ──────────────────────

class AuctionResultIn(BaseModel):
    """Record an auction's result: bids so far (In Progress), Sold (Completed) or Unsold."""
    status: Literal["In Progress", "Completed", "Unsold"]
    current_amount: Optional[Decimal] = Field(default=None, ge=0, le=100000000)
    bids: Optional[int] = Field(default=None, ge=0, le=10000)
    winner: Optional[str] = Field(default=None, max_length=120)   # the column's size — 121+ was a 500 (AUD-4.05)
    winner_mobile: Optional[str] = Field(default=None, max_length=15)   # required for a sale (2026-11-15)
    devotee_id: Optional[int] = None
    notes: Optional[str] = Field(default=None, max_length=500)


def _reason_text(v):
    v = (v or "").strip()
    if len(v) < 5:
        raise ValueError("Enter the reason for the change (at least 5 characters).")
    return v


class DonationVoidIn(BaseModel):
    """Administrator voids a donation receipt — the reason is mandatory and kept on the record."""
    reason: str = Field(..., max_length=300)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        return _reason_text(v)


class AuctionEditIn(BaseModel):
    """Administrator corrects an auction's details (before payment) — reason mandatory."""
    item: Optional[str] = Field(default=None, min_length=1, max_length=160)   # the column's size (AUD-4.05)
    description: Optional[str] = Field(default=None, max_length=500)
    base_amount: Optional[Decimal] = Field(default=None, ge=0, le=100000000)
    auction_date: Optional[date] = None
    start_time: Optional[str] = Field(default=None, max_length=20)
    notes: Optional[str] = Field(default=None, max_length=500)
    winner: Optional[str] = Field(default=None, max_length=120)   # the column's size (AUD-4.05)
    current_amount: Optional[Decimal] = Field(default=None, ge=0, le=100000000)
    bids: Optional[int] = Field(default=None, ge=0, le=10000)
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_required(cls, v):
        return _reason_text(v)


class AuctionReauctionIn(BaseModel):
    """Schedule a new auction for an Unsold item, with the committee member who will be present.
    A lot keeps each piece's earlier base price unless `base_amount` (per piece) is given."""
    auction_date: date
    start_time: str = Field(..., min_length=1, max_length=20)
    base_amount: Optional[Decimal] = Field(default=None, gt=0, le=100000000)
    committee_member_id: Optional[int] = None                # required — checked in the router (plain 422)
    officer_id: Optional[int] = None                         # required (2026-12-11): the Officer conducting it
    notes: Optional[str] = Field(default=None, max_length=500)


class AuctionRejectIn(BaseModel):
    """The committee member present (or the Administrator) rejects a result — reason of 5+ characters."""
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason for rejecting (at least 5 characters).")
        return v


class AuctionPaymentIn(BaseModel):
    """Record payment collection from auction winner."""
    mode: Literal["Cash", "UPI/QR Code"] = "Cash"
    txn_ref: Optional[str] = Field(default=None, max_length=100)

    @model_validator(mode='after')
    def validate_txn_ref_for_upi(self):
        """Transaction reference is required for UPI payments."""
        if self.mode == "UPI/QR Code" and not (self.txn_ref and self.txn_ref.strip()):
            raise ValueError("Transaction reference is required for UPI payments")
        return self


# ── Role Operations (API-002-REG: API-009 to API-010) ─────────────────────────
# Note: RoleCreateIn and RoleUpdateIn already exist above - ensuring usage in router


# ── Notifications (API-002-REG: API-012) ──────────────────────────────────────

class NotificationConfigUpdateIn(BaseModel):
    """Update notification channel enable/disable status."""
    SMS: Optional[bool] = None
    Email: Optional[bool] = None
    WhatsApp: Optional[bool] = None
    language: Optional[Literal["Telugu", "English", "Both"]] = None


class NotificationTestIn(BaseModel):
    """Send a test notification."""
    channel: Literal["SMS", "Email", "WhatsApp"]
    to: str = Field(..., min_length=1, max_length=200)


# ── Settings (API-002-REG: API-011) ─────────────────────────────────────────

# Keys that can hold large content (HTML, JSON, etc.) - up to 100KB
_LARGE_CONTENT_KEYS = {'site_content', 'about', 'description', 'receipt_footer_note'}


def setting_too_long(key: str, value) -> str | None:
    """The error for an over-long setting value, or None. Checked in the router
    only on values that actually change, so an unchanged internal record (a sync
    state, the site content) sent back with the form never blocks a save."""
    max_len = 100000 if key in _LARGE_CONTENT_KEYS else 2000
    if isinstance(value, str) and len(value) > max_len:
        return f"Setting value too long (max {max_len} chars): {key}"
    return None

class SettingsUpdateIn(BaseModel):
    """Update temple settings - dynamic key-value pairs."""
    model_config = ConfigDict(extra="allow")

    @model_validator(mode='before')
    @classmethod
    def validate_settings(cls, values):
        if not isinstance(values, dict):
            raise ValueError("Settings must be a dictionary")
        for key, value in values.items():
            if not isinstance(key, str) or len(key) > 100:
                raise ValueError(f"Setting key must be string <= 100 chars: {key}")
            if not re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', key):
                raise ValueError(f"Setting key must be alphanumeric with underscores: {key}")
            if value is not None:
                if not isinstance(value, (str, int, float, bool)):
                    raise ValueError(f"Setting value must be string, number, bool, or null: {key}")
        return values


TokenOut.model_rebuild()
