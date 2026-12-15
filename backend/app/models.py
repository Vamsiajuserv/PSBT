"""SQLAlchemy models — Phase-1 schema for PSBT-Portal.

Roles are internal-only (Admin / Counter Staff / Accountant). Devotees are
master records managed by staff — they do NOT have login accounts.
"""
from datetime import datetime, date
from sqlalchemy import (
    Column, Integer, String, Boolean, Text, Date, DateTime, Numeric, ForeignKey, func,
    UniqueConstraint, LargeBinary,
)
from sqlalchemy.orm import relationship

from .database import Base


# ── Staff users & RBAC ───────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    employee_id = Column(String(40), unique=True, nullable=False)
    username = Column(String(60), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    # Telugu spelling of the name, entered by staff. Never machine-generated —
    # only the person concerned knows how their name is written in Telugu.
    name_te = Column(String(160), nullable=True)
    email = Column(String(160), unique=True, nullable=True)  # optional; username falls back to mobile/name
    mobile = Column(String(20), nullable=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(40), nullable=False)              # role name (matches Role.name)
    modules = Column(Text, nullable=False, default="")     # CSV of allowed module keys
    # For Poojari logins: the master Poojari record this user acts as, so their
    # queue can be filtered to their own assigned poojas. Null for other roles.
    poojari_id = Column(Integer, ForeignKey("poojaris.id"), nullable=True)
    # For Committee logins: their internal committee member record, created and kept in step
    # automatically (app/committee.sync_member_for_user, 2026-12-11). Null for other roles.
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)
    # A Committee login's post — Chairman, Treasurer… or any typed title (2026-12-11)
    designation = Column(String(60), nullable=True)
    # For an Officer (2026-12-12): the record in the officers list that hundi counts and auctions name —
    # kept in step automatically (app/officers.sync_officer_for_user). An Officer has no login.
    officer_id = Column(Integer, ForeignKey("officers.id"), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    twofa_enabled = Column(Boolean, default=False, nullable=False)
    totp_secret = Column(String(64), nullable=True)
    last_login = Column(DateTime, nullable=True)
    # Force password change on first login (set True when admin creates user)
    must_change_password = Column(Boolean, default=True, nullable=False)
    # Session invalidation: all tokens issued before this timestamp are rejected
    password_changed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Roles & module access (doc §Role & Access Management) ────────────────────
class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True)
    code = Column(String(40), unique=True, nullable=False)   # SUPER_ADMIN
    name = Column(String(60), nullable=False)                # Super Administrator
    description = Column(Text, nullable=True)
    modules = Column(Text, nullable=True, default="")        # CSV of allowed module keys
    active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(60), nullable=True)
    updated_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


# ── Devotee master records ───────────────────────────────────────────────────
class Devotee(Base):
    __tablename__ = "devotees"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), unique=True, nullable=False, index=True)   # DEV-00012458
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)   # Telugu spelling, staff-entered
    mobile = Column(String(20), nullable=False, index=True)
    email = Column(String(160), nullable=True)
    address = Column(Text, nullable=True)
    city = Column(String(80), nullable=True)
    gothram = Column(String(80), nullable=True)
    nakshatram = Column(String(80), nullable=True)
    rasi = Column(String(80), nullable=True)  # Zodiac sign for Sankalpam
    pan_number = Column(String(255), nullable=True)  # PAN for 80G receipts (optional); encrypted at rest when PAN_ENCRYPTION_KEY is set
    dob = Column(Date, nullable=True)
    preferred_language = Column(String(20), default="English", nullable=False)  # English | Telugu
    status = Column(String(20), default="Active", nullable=False)
    notes = Column(Text, nullable=True)
    registered_on = Column(Date, server_default=func.current_date())
    last_visit = Column(Date, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    family = relationship("FamilyMember", back_populates="devotee", cascade="all, delete-orphan")


class FamilyMember(Base):
    __tablename__ = "family_members"

    id = Column(Integer, primary_key=True)
    devotee_id = Column(Integer, ForeignKey("devotees.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(120), nullable=False)
    relation = Column(String(40), nullable=True)
    age_dob = Column(String(40), nullable=True)
    mobile = Column(String(20), nullable=True)

    devotee = relationship("Devotee", back_populates="family")


# ── Pooja Master + Plans (single master; each pooja has multiple plans) ───────
class Pooja(Base):
    __tablename__ = "poojas"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)
    category = Column(String(40), nullable=False)   # Daily | Monthly | Long-Term | Occasion | Vehicle
    description = Column(Text, nullable=True)
    docs_required = Column(Text, nullable=True)      # free text, comma-separated
    materials = Column(Text, nullable=True)          # pooja materials (samagri), comma-separated
    materials_by = Column(String(20), default="temple", nullable=True)  # temple | devotee
    active = Column(Boolean, default=True, nullable=False)

    plans = relationship("PoojaPlan", back_populates="pooja", cascade="all, delete-orphan",
                         order_by="PoojaPlan.id")


class PoojaPlan(Base):
    __tablename__ = "pooja_plans"

    id = Column(Integer, primary_key=True)
    pooja_id = Column(Integer, ForeignKey("poojas.id", ondelete="CASCADE"), nullable=False)
    plan_name = Column(String(60), nullable=False)          # Daily | Monthly | One-Time | Life Long | 9-Day …
    frequency = Column(String(80), nullable=True)           # "Per Day", "30 Days", "Yearly Once" …
    fee = Column(Numeric(12, 2), nullable=True)             # null when committee-decided
    committee_decided = Column(Boolean, default=False, nullable=False)  # rate_type: Fixed vs Committee
    duration_days = Column(Integer, nullable=True)          # validity window (e.g. 30 for Monthly)
    validity_type = Column(String(40), nullable=True)       # Days | Months | One-Time | Life Long | Years
    validity_value = Column(Integer, nullable=True)         # e.g. 30
    validity_unit = Column(String(20), nullable=True)       # Days | Months | Years
    tithi_type = Column(String(40), nullable=True)          # Pournami | Amavasya | null (for tithi-specific poojas)
    # Fixed pooja timings, one per line: "08:15 AM" or "09:00 AM - 11:30 AM".
    # Empty = no fixed timing; bookings then offer the Settings slot list.
    time_slots = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)   # booking availability

    pooja = relationship("Pooja", back_populates="plans")


# ── Seva / service catalogue (legacy public-site catalogue) ──────────────────
class Seva(Base):
    __tablename__ = "sevas"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)
    amount = Column(Numeric(12, 2), nullable=False)
    slot = Column(String(40), nullable=True)
    category = Column(String(40), nullable=True)
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)


# ── Pooja bookings ───────────────────────────────────────────────────────────
class Booking(Base):
    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True)
    booking_code = Column(String(30), unique=True, nullable=False, index=True)
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True)
    devotee_name = Column(String(120), nullable=False)
    mobile = Column(String(20), nullable=True)
    # Pooja Master linkage
    pooja_id = Column(Integer, ForeignKey("poojas.id"), nullable=True)
    plan_id = Column(Integer, ForeignKey("pooja_plans.id"), nullable=True)
    category = Column(String(40), nullable=True)
    plan_name = Column(String(60), nullable=True)
    poojari_id = Column(Integer, ForeignKey("poojaris.id"), nullable=True)
    poojari_name = Column(String(120), nullable=True)
    # legacy seva linkage (kept for compatibility)
    seva_id = Column(Integer, ForeignKey("sevas.id"), nullable=True)
    seva_name = Column(String(120), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    scheduled_date = Column(Date, nullable=True)     # first day the pooja is due
    valid_until = Column(Date, nullable=True)        # last valid day; NULL = never expires (Life Long)
    # Yearly plans: the dates the poojas are performed, fixed at booking ("2026-11-16,2027-03-10,…");
    # the booking is due only on these days (Advance Booking decision D5). NULL = older bookings.
    perform_dates = Column(String(120), nullable=True)
    # Multi-performance entitlement (Yearly Thrice = 3, Monthly = ~30/day, N-Day = N,
    # Life Long = unlimited/NULL, One-Time/Daily = 1). A performance is consumed at
    # most once per calendar day; the booking Completes only when the quota is used.
    performances_allowed = Column(Integer, nullable=True)   # NULL = unlimited
    performances_done = Column(Integer, default=0, nullable=False)
    last_performed_on = Column(Date, nullable=True)
    # Festival link (festival-category poojas) — enables exact festival-wise
    # collection reporting and festival-wide date shifts.
    festival_id = Column(Integer, ForeignKey("festivals.id"), nullable=True)
    # Sankalpam details printed on the ticket (copied from the devotee at booking;
    # beneficiary = the person the pooja is for, e.g. the child in a Namakaranam).
    gothram = Column(String(80), nullable=True)
    nakshatram = Column(String(80), nullable=True)   # as on the devotee (AUD-2.03, 2026-12-15)
    rasi = Column(String(80), nullable=True)         # zodiac sign
    beneficiary_name = Column(String(120), nullable=True)
    participants = Column(Text, nullable=True)       # JSON array of {name, relation}
    special_notes = Column(Text, nullable=True)      # special instructions for poojari
    vehicle_no = Column(String(20), nullable=True)   # vehicle poojas
    time_slot = Column(String(40), nullable=True)
    # The half-hour pooja list this booking is on ("06:30" = 6:30–7:00 AM, 24-hour start).
    # Set at billing: the current half-hour, or the next one once its list was sent to the
    # poojari (see app/pooja_batches.py). A fixed-time pooja keeps its own half-hour.
    batch_slot = Column(String(5), nullable=True)
    # One bill of several poojas shares a Bill No. — its QR verifies them all (client, 2026-11-26)
    bill_no = Column(String(30), nullable=True, index=True)
    status = Column(String(20), default="Confirmed", nullable=False)   # Confirmed | Pending | Cancelled | Completed
    payment_status = Column(String(20), default="Paid", nullable=False)  # Paid | Pending | Failed
    payment_method = Column(String(20), nullable=True)                 # Cash | UPI | Card | Online
    payment_ref = Column(String(60), nullable=True)
    source = Column(String(20), default="Counter", nullable=False)     # Counter | Online
    receipt_no = Column(String(30), nullable=True)
    ticket_no = Column(String(30), nullable=True, index=True)          # TKT-YYYY-NNNNNN
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class SlotDispatch(Base):
    """NO LONGER USED (client, 2026-11-20): "Print & Send" was removed — lists are only printed and
    only the clock closes a time (app/pooja_batches.py). Kept so the table and its past records stay
    readable; nothing writes or reads it any more."""
    __tablename__ = "pooja_slot_dispatches"
    __table_args__ = (UniqueConstraint("day", "slot_start", name="uq_slot_dispatch_day_slot"),)

    id = Column(Integer, primary_key=True)
    day = Column(Date, nullable=False, index=True)
    slot_start = Column(String(5), nullable=False)          # "06:30"
    devotee_count = Column(Integer, default=0, nullable=False)
    booking_ids = Column(Text, nullable=True)                # comma-separated
    sent_by = Column(String(60), nullable=True)
    sent_by_name = Column(String(120), nullable=True)
    sent_at = Column(DateTime, nullable=True)                # IST wall clock


class StaffAlert(Base):
    """An in-app alert for staff (the header bell), pushed live over SSE (app/staff_alerts.py).
    `roles` = who sees it, as ",Administrator,Store Manager," (leading / trailing comma so one
    LIKE '%,Role,%' matches a role). `params` = JSON values the screen builds the text from (so
    it shows in English or Telugu); `title` / `body` keep an English copy."""
    __tablename__ = "staff_alerts"

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, nullable=False, index=True)   # IST wall clock
    event = Column(String(40), nullable=False)                  # donation_big | sponsorship | annadanam | material | valuable | medical | hundi
    roles = Column(String(200), nullable=False)
    users = Column(String(200), nullable=True)                  # ",3,7," user ids also addressed (e.g. Hundi approvers)
    title = Column(String(160), nullable=False)
    body = Column(Text, nullable=True)
    params = Column(Text, nullable=True)
    link = Column(String(200), nullable=True)                   # screen to open, e.g. /admin/stores/pending
    entity = Column(String(40), nullable=True)
    entity_id = Column(Integer, nullable=True)
    created_by = Column(String(60), nullable=True)


class StaffAlertRead(Base):
    """One user has read one alert."""
    __tablename__ = "staff_alert_reads"
    __table_args__ = (UniqueConstraint("alert_id", "user_id", name="uq_staff_alert_read"),)

    id = Column(Integer, primary_key=True)
    alert_id = Column(Integer, ForeignKey("staff_alerts.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    read_at = Column(DateTime, nullable=False)


class BookingPerformance(Base):
    """One row per performance of a booking (at most one per day) — who performed it
    and when. Booking.performances_done / last_performed_on are the running totals;
    this is the history behind them (queue history, reports, same-day undo)."""
    __tablename__ = "booking_performances"
    __table_args__ = (UniqueConstraint("booking_id", "performed_on", name="uq_booking_performance_day"),)

    id = Column(Integer, primary_key=True)
    booking_id = Column(Integer, ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    performed_on = Column(Date, nullable=False, index=True)
    poojari_id = Column(Integer, ForeignKey("poojaris.id"), nullable=True)   # who performed it
    poojari_name = Column(String(120), nullable=True)
    performed_by = Column(String(60), nullable=True)   # login that recorded it (NULL = backfilled history)
    performed_at = Column(DateTime, server_default=func.now())


# ── Donations ────────────────────────────────────────────────────────────────
class Donation(Base):
    __tablename__ = "donations"
    # (voided/void_reason declared with the rest of the columns below)

    id = Column(Integer, primary_key=True)
    donation_code = Column(String(30), unique=True, nullable=True, index=True)  # DON-0001258
    receipt_no = Column(String(30), unique=True, nullable=False, index=True)    # RCPT-1258
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True)
    donor_name = Column(String(120), nullable=False)
    mobile = Column(String(20), nullable=True)                         # donor mobile for contact
    address = Column(Text, nullable=True)                              # donor address for 80G certificate
    donation_type = Column(String(20), default="Cash", nullable=False)  # Cash | Material | Sponsorship
    fund = Column(String(120), nullable=False)                          # category
    amount = Column(Numeric(12, 2), nullable=False)
    unit = Column(String(20), nullable=True)                            # Grams | Bags/Kg | Litres …
    quantity = Column(Numeric(12, 2), nullable=True)                    # for material donations
    mode = Column(String(20), default="Cash", nullable=False)           # Cash | UPI/QR Code
    txn_ref = Column(String(60), nullable=True)                         # UTR / transaction id (UPI)
    pan = Column(String(255), nullable=True)   # encrypted at rest when PAN_ENCRYPTION_KEY is set
    g80 = Column(Boolean, default=False, nullable=False)
    notes = Column(Text, nullable=True)
    donated_on = Column(Date, server_default=func.current_date())
    # Goods given at the counter: what it is, and the value the devotee states (optional — gold /
    # silver too, client 2026-11-20). Not cash — `amount` stays 0 for material. `purity` and
    # `rate_per_g` are legacy (no purity / daily rate any more): kept for old rows, never written.
    purity = Column(String(10), nullable=True)
    item_desc = Column(String(120), nullable=True)             # chain, ring, coin…
    rate_per_g = Column(Numeric(12, 2), nullable=True)         # legacy, never written
    est_value = Column(Numeric(14, 2), nullable=True)
    expiry_date = Column(Date, nullable=True)                 # consumables: best before (optional)
    voided = Column(Boolean, default=False, nullable=False)   # soft-void instead of hard delete
    void_reason = Column(Text, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Donation Master (configurable categories per the doc) ────────────────────
class DonationCategory(Base):
    __tablename__ = "donation_categories"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # CAT-0001
    name = Column(String(120), nullable=False)
    type = Column(String(20), nullable=False)                # Cash | Material | Sponsorship
    unit = Column(String(30), nullable=True)                 # Amount | Grams | Bags/Kg | Liters …
    quantity_required = Column(Boolean, default=False, nullable=False)
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    # Stores & Inventory (Material categories only): how received goods are tracked.
    # "Tagged" — one ID per piece (PAN-00001…), stickered, auctioned piece by piece;
    # "Quantity" — a running balance (received, used, remaining). NULL for cash/sponsorship.
    tracking = Column(String(20), nullable=True)
    id_prefix = Column(String(10), nullable=True)            # PAN, GLD, SLV… (IDs run per prefix)
    default_value = Column(Numeric(12, 2), nullable=True)    # suggested ₹ value per piece
    low_stock_level = Column(Numeric(12, 3), nullable=True)  # Quantity items: warn at or below this balance
    auctionable = Column(Boolean, nullable=True)             # Tagged items: False = tracked only, never auctioned / sold (gold, silver)
    track_expiry = Column(Boolean, nullable=True)            # Quantity items: ask a best-before date (ghee, oil…)


# ── Hundi collections ────────────────────────────────────────────────────────
class HundiCollection(Base):
    __tablename__ = "hundi_collections"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), unique=True, nullable=False)   # HUN-2026-00008 (reference no.)
    collected_on = Column(Date, server_default=func.current_date())  # collection date
    counted_amount = Column(Numeric(14, 2), nullable=False)  # total amount counted
    counting_completed_on = Column(DateTime, nullable=True)
    denomination = Column(String(40), default="Mixed")
    officer = Column(String(120), nullable=True)
    committee_member = Column(String(160), nullable=True)   # committee witness(es) — legacy
    committee_members = Column(Text, nullable=True)          # comma-separated names present at counting
    committee_member_ids = Column(Text, nullable=True)       # CSV of Committee Member ids assigned to approve
    approvals = Column(Text, nullable=True)                  # JSON list of {member_id, name, username, at}
    notes = Column(Text, nullable=True)                     # item breakdown: coins/foreign/jewellery
    # Verification
    verification_status = Column(String(30), default="Pending Verification", nullable=False)  # Verified | Pending Verification
    verified_by = Column(String(120), nullable=True)
    verified_on = Column(DateTime, nullable=True)
    # Cash Deposit (bank)
    deposit_status = Column(String(30), default="Pending Deposit", nullable=False)  # Deposited | Pending Deposit
    bank_name = Column(String(160), nullable=True)
    bank_ref = Column(String(60), nullable=True)            # deposit reference / challan no.
    deposit_account = Column(String(120), nullable=True)    # temple account it went into, masked: "A/c ****4321 · IFSC SBIN0000456"
    deposited_on = Column(Date, nullable=True)              # deposit date
    attachment = Column(String(200), nullable=True)         # deposit slip / receipt filename
    # Valuables Custody (store)
    valuables_status = Column(String(30), nullable=True)    # "In Store" | "Pending Custody" | None (no valuables)
    store_location = Column(String(160), nullable=True)     # e.g. "Main Vault", "Locker A"
    valuables_custodian = Column(String(120), nullable=True)  # committee member holding custody
    valuables_stored_on = Column(Date, nullable=True)       # custody date
    custody_receipt = Column(String(200), nullable=True)    # custody receipt attachment
    # Receive at store: custody recorded from now on is counted in by the Store Manager
    # before tagging (NULL = recorded before that step existed)
    store_receive_required = Column(Boolean, nullable=True)
    status = Column(String(20), default="Verified", nullable=False)  # legacy combined status
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    # Item-wise counting register: one row per counted item type (currency notes,
    # coins, foreign currency, jewellery, valuables…). counted_amount is derived
    # from the sum of these lines' values when they are supplied.
    items = relationship("HundiCollectionItem", back_populates="collection",
                         cascade="all, delete-orphan", order_by="HundiCollectionItem.id")


class HundiCollectionItem(Base):
    """One counted line within a hundi collection (see HundiCollection.items)."""
    __tablename__ = "hundi_collection_items"

    id = Column(Integer, primary_key=True)
    collection_id = Column(Integer, ForeignKey("hundi_collections.id", ondelete="CASCADE"), nullable=False)
    hundi_item_id = Column(Integer, ForeignKey("hundi_items.id"), nullable=True)  # link to the item master
    item_name = Column(String(160), nullable=False)          # snapshot of the item name at counting time
    item_type = Column(String(40), nullable=True)            # Cash | Coins | Foreign Currency | Jewellery | …
    quantity = Column(Numeric(14, 3), nullable=True)         # count / grams (non-cash items)
    unit = Column(String(20), nullable=True)                 # Amount | Count | Grams
    value = Column(Numeric(14, 2), nullable=False, default=0)  # rupee value counted for this line
    remarks = Column(Text, nullable=True)
    # Legacy (no purity / daily rate any more — client, 2026-11-20): kept for old rows, never written
    purity = Column(String(10), nullable=True)
    rate_per_g = Column(Numeric(12, 2), nullable=True)

    collection = relationship("HundiCollection", back_populates="items")


# ── Auctions ─────────────────────────────────────────────────────────────────
class Auction(Base):
    __tablename__ = "auctions"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), unique=True, nullable=False)   # AUC-2026-0012
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True)
    item = Column(String(160), nullable=False)               # auction item name
    description = Column(Text, nullable=True)
    base_amount = Column(Numeric(12, 2), default=0, nullable=False)
    current_amount = Column(Numeric(12, 2), default=0, nullable=False)  # highest bid
    bids = Column(Integer, default=0)                        # no. of bidders
    winner = Column(String(120), nullable=True)              # highest bidder
    winner_mobile = Column(String(20), nullable=True)        # winner mobile for contact
    status = Column(String(20), default="Scheduled", nullable=False)   # Scheduled | In Progress | Completed
    auction_date = Column(Date, nullable=True)
    start_time = Column(String(20), nullable=True)
    notes = Column(Text, nullable=True)
    closes_on = Column(Date, nullable=True)
    # Committee verification fields
    verification_status = Column(String(30), default="Pending", nullable=False)  # Pending | Verified | Rejected
    verified_by = Column(String(120), nullable=True)           # committee member who verified
    verified_at = Column(DateTime, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    # Committee approval BEFORE the auction (client 2026-11-13) — replaced on 2026-12-10: no approval
    # before the auction any more (new auctions are Approved at once; old Pending ones were migrated to
    # Approved). The columns stay for history.
    approval_status = Column(String(20), default="Approved", server_default="Approved", nullable=False)  # Pending | Approved | Rejected
    approved_by = Column(String(120), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    approval_note = Column(Text, nullable=True)                # committee note, or the rejection reason
    requested_base = Column(Numeric(12, 2), nullable=True)     # base asked for, when the committee changed it
    # The committee member present at the auction (2026-12-10): the result (Sold / Unsold) waits for
    # their approval (verification_status Pending → Verified / Rejected) — or the Administrator's. Old rows: NULL.
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)
    committee_member = relationship("CommitteeMember", lazy="joined")
    # The officer who receives the items and conducts the auction — from the Officers list (not a login),
    # recorded by id and name (2026-12-11). Only recorded: the result is approved by the committee member
    # present. Old rows: NULL.
    officer_id = Column(Integer, ForeignKey("officers.id"), nullable=True)
    officer = Column(String(120), nullable=True)
    # Payment collection fields
    payment_status = Column(String(20), default="Pending", nullable=False)  # Pending | Paid
    payment_mode = Column(String(30), nullable=True)           # Cash | UPI/QR Code
    payment_ref = Column(String(60), nullable=True)            # UPI transaction ref
    receipt_no = Column(String(30), nullable=True)             # AUCR-2026-0001
    paid_at = Column(DateTime, nullable=True)
    paid_by = Column(String(60), nullable=True)                # staff who collected payment
    result_by = Column(String(60), nullable=True)              # login that recorded the Sold / Unsold result
    reauction_of = Column(String(30), nullable=True)           # code of the Unsold auction this one re-auctions
    reauctioned_to = Column(String(30), nullable=True)         # Unsold auction: code of its re-auction
    history = Column(Text, nullable=True)                      # JSON list of {at, by, action, detail}
    # Lot auctions from Stores & Inventory: a set of tagged pieces sold to one or more buyers.
    from_stock = Column(Boolean, default=False, nullable=False)
    stock_category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=True)
    pieces = relationship("AuctionPiece", back_populates="auction", cascade="all, delete-orphan",
                          order_by="AuctionPiece.id")
    sales = relationship("AuctionSale", back_populates="auction", cascade="all, delete-orphan",
                         order_by="AuctionSale.id")
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    @property
    def committee_member_name(self):
        return self.committee_member.name if self.committee_member else None

    @property
    def committee_member_name_te(self):
        return self.committee_member.name_te if self.committee_member else None

    @property
    def member_has_login(self) -> bool:
        """The chosen member has an active login (else only the Administrator approves the result)."""
        cached = self.__dict__.get("_member_login")
        if cached is not None:
            return cached
        if not self.committee_member_id:
            return False
        from sqlalchemy.orm import object_session
        sess = object_session(self)
        ok = bool(sess and sess.query(User.id).filter(User.committee_member_id == self.committee_member_id,
                                                       User.is_active.is_(True)).first())
        self.__dict__["_member_login"] = ok
        return ok

    @property
    def result_by_member(self) -> bool:
        """The chosen member's own login recorded the result: they may not approve it (maker-checker), so
        only the Administrator does — the screen and the alert say so (AUD-4.03, 2026-12-15)."""
        if not (self.result_by and self.committee_member_id):
            return False
        from sqlalchemy.orm import object_session
        sess = object_session(self)
        return bool(sess and sess.query(User.id).filter(User.committee_member_id == self.committee_member_id,
                                                         User.username == self.result_by).first())


# ── Annadanam ────────────────────────────────────────────────────────────────
class Annadanam(Base):
    __tablename__ = "annadanam"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), unique=True, nullable=False)   # ANND-2026-0128 (receipt no.)
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True)
    donor = Column(String(120), nullable=False)              # devotee name
    mobile = Column(String(20), nullable=True)
    plates = Column(Integer, nullable=False)                 # number of persons
    rate = Column(Numeric(12, 2), default=50, nullable=True)  # rate per person at time of donation
    amount = Column(Numeric(12, 2), nullable=False)          # donation amount
    mode = Column(String(20), default="Cash", nullable=False)  # Cash | UPI/QR Code
    txn_ref = Column(String(60), nullable=True)              # UPI transaction id / UTR
    paid_at = Column(DateTime, nullable=True)                # payment date & time
    scheduled_on = Column(Date, nullable=True)
    occasion = Column(String(120), nullable=True)
    voided = Column(Boolean, default=False, nullable=False)   # soft-void by the Administrator (2026-11-15)
    void_reason = Column(Text, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Poojari master + schedule ────────────────────────────────────────────────
class Poojari(Base):
    __tablename__ = "poojaris"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)   # Telugu spelling, staff-entered
    phone = Column(String(20), nullable=True)
    email = Column(String(160), nullable=True)
    specialization = Column(String(160), nullable=True)   # e.g. Abhishekam, Homam
    active = Column(Boolean, default=True, nullable=False)   # operational availability
    deleted = Column(Boolean, default=False, nullable=False)  # soft-delete (distinct from inactive)
    created_at = Column(DateTime, server_default=func.now())


# ── Poojari schedule (which poojari covers which pooja) ──────────────────────
# Recurring: a standing assignment, active from schedule_date until stopped
# (status Active → Stopped, ended_on set). One-Time: a single date, optional
# time slot (status Scheduled | Completed | Cancelled). New bookings take their
# poojari from here — see routers/schedules.py::scheduled_poojari.
class Schedule(Base):
    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False, index=True)   # SCH-0001
    pooja_id = Column(Integer, ForeignKey("poojas.id"), nullable=True)
    pooja_name = Column(String(120), nullable=False)
    plan_id = Column(Integer, ForeignKey("pooja_plans.id"), nullable=True)   # legacy; assignments are per pooja
    plan_name = Column(String(60), nullable=True)
    poojari_id = Column(Integer, ForeignKey("poojaris.id"), nullable=True)
    poojari_name = Column(String(120), nullable=True)
    schedule_date = Column(Date, nullable=True, index=True)  # One-Time: the date · Recurring: active from
    ended_on = Column(Date, nullable=True)                   # Recurring: the day it was stopped
    start_time = Column(String(20), nullable=True)         # "07:30 AM" (optional)
    end_time = Column(String(20), nullable=True)
    execution_frequency = Column(String(20), nullable=True)   # legacy display field
    schedule_type = Column(String(20), default="One-Time", nullable=False)  # One-Time | Recurring
    status = Column(String(20), default="Scheduled", nullable=False)  # Recurring: Active | Stopped · One-Time: Scheduled | Completed | Cancelled
    notes = Column(Text, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Waste material sales (vendor register, weighing, sale, payment) ───────────
class WasteVendor(Base):
    __tablename__ = "waste_vendors"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)   # Telugu spelling, staff-entered
    phone = Column(String(20), nullable=True)
    material_types = Column(Text, nullable=True)   # comma-separated names from the Waste Material Master
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class WasteMaterial(Base):
    __tablename__ = "waste_materials"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # WMAT-0001
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)             # Telugu spelling, staff-entered
    unit = Column(String(20), default="Kilogram (kg)", nullable=True)  # default unit on a sale
    default_rate = Column(Numeric(12, 2), nullable=True)     # suggested ₹ per unit (editable on sale)
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class WasteSale(Base):
    __tablename__ = "waste_sales"

    id = Column(Integer, primary_key=True)
    code = Column(String(30), unique=True, nullable=False)   # WMS-2026-0056
    vendor_id = Column(Integer, ForeignKey("waste_vendors.id"), nullable=True)
    vendor_name = Column(String(120), nullable=False)        # buyer name
    mobile = Column(String(20), nullable=True)
    material = Column(String(120), nullable=False)           # material type
    unit = Column(String(20), default="Kilogram (kg)", nullable=True)
    weight_kg = Column(Numeric(12, 2), nullable=False)       # quantity
    rate = Column(Numeric(12, 2), nullable=False)            # ₹ per unit
    amount = Column(Numeric(12, 2), nullable=False)
    mode = Column(String(20), default="Cash", nullable=False)  # Cash | UPI/QR Code
    txn_ref = Column(String(60), nullable=True)
    paid_at = Column(DateTime, nullable=True)
    verified_by = Column(String(160), nullable=True)         # committee member who verified
    verification_status = Column(String(20), default="Pending")  # Pending | Verified | Rejected
    verified_at = Column(DateTime, nullable=True)
    rejection_reason = Column(String(300), nullable=True)
    payment_ref = Column(String(60), nullable=True)
    status = Column(String(20), default="Recorded", nullable=False)  # Recorded | Paid | Void
    void_reason = Column(String(300), nullable=True)          # the Administrator's reason (2026-11-15)
    # The committee member who verifies it (2026-12-10, app/committee.py); older sales: NULL
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)
    committee_member = relationship("CommitteeMember")
    sold_on = Column(Date, server_default=func.current_date())
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── App / temple settings (key-value) ───────────────────────────────────────
class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True)
    skey = Column(String(80), unique=True, nullable=False, index=True)
    svalue = Column(Text, nullable=True)
    updated_by = Column(String(60), nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


# ── Configurable masters (doc §Masters) ──────────────────────────────────────
class AuctionItem(Base):
    __tablename__ = "auction_items"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # AITM-0001
    name = Column(String(160), nullable=False)
    category = Column(String(60), nullable=True)             # Jewellery | Vessels | Idols | Cloth | Other
    base_price = Column(Numeric(12, 2), default=0, nullable=True)
    unit = Column(String(20), nullable=True)                 # Piece | Set | Kg | Gram
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class HundiItem(Base):
    __tablename__ = "hundi_items"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # HITM-0001
    name = Column(String(160), nullable=False)
    item_type = Column(String(40), nullable=True)            # Cash | Coins | Foreign Currency | Gold | Silver | Jewellery | Valuables
    unit = Column(String(20), nullable=True)                 # Amount | Count | Grams
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class CommitteeMember(Base):
    __tablename__ = "committee_members"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # CM-0001
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)             # Telugu spelling, staff-entered
    designation = Column(String(60), nullable=True)          # Chairman | Secretary | Treasurer | Member
    phone = Column(String(20), nullable=True)
    email = Column(String(160), nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class Officer(Base):
    """A temple officer (2026-12-11): present at hundi counts, receives the items and conducts the
    auctions, recorded on each for the audit. Since 2026-12-12 an officer is a user of the Officer role
    (User Management, no login); this row is kept in step with that user automatically and is switched
    off, never deleted, so old records keep the name."""
    __tablename__ = "officers"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=True)             # Telugu spelling, staff-entered
    mobile = Column(String(20), nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(60), nullable=True)
    updated_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class Festival(Base):
    __tablename__ = "festivals"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)   # FEST-0001
    name = Column(String(160), nullable=False)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    pooja_ids = Column(Text, nullable=True)                  # CSV of Pooja Master ids
    # Committee-decided fees for this occurrence, set once by the committee:
    # JSON {"<plan_id>": amount}. Bookings pull the price from here (authoritative).
    plan_fees = Column(Text, nullable=True)
    # The Hindu festival this occurrence celebrates (almanac.DEFAULT_FESTIVALS code);
    # its date then comes from the almanac and a mismatching window is flagged.
    almanac_code = Column(String(40), nullable=True)
    status = Column(String(20), default="Active", nullable=False)  # Active | Inactive
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Daily closing (end-of-day reconciliation) ────────────────────────────────
class DailyClosing(Base):
    __tablename__ = "daily_closings"

    id = Column(Integer, primary_key=True)
    closing_date = Column(Date, unique=True, nullable=False, index=True)
    total_amount = Column(Numeric(14, 2), default=0, nullable=False)
    cash_amount = Column(Numeric(14, 2), default=0, nullable=False)
    upi_amount = Column(Numeric(14, 2), default=0, nullable=False)
    txn_count = Column(Integer, default=0)
    opening_cash = Column(Numeric(14, 2), default=0)
    refunds = Column(Numeric(14, 2), default=0)
    expected_cash = Column(Numeric(14, 2), default=0)
    actual_cash = Column(Numeric(14, 2), default=0)
    difference = Column(Numeric(14, 2), default=0)
    breakdown = Column(Text, nullable=True)          # JSON per-head summary
    denominations = Column(Text, nullable=True)      # JSON {"500": 40, "c5": 1, …} — the drawer count
    status = Column(String(20), default="Closed", nullable=False)
    notes = Column(Text, nullable=True)
    closed_by = Column(String(60), nullable=True)
    closed_at = Column(DateTime, server_default=func.now())


# ── Refunds (money paid back out) ────────────────────────────────────────────
class Refund(Base):
    __tablename__ = "refunds"

    id = Column(Integer, primary_key=True)
    refund_code = Column(String(30), unique=True, nullable=False, index=True)
    entity_type = Column(String(20), nullable=False)    # Booking | Donation | Waste | Auction | Other
    entity_id = Column(Integer, nullable=True)
    entity_code = Column(String(40), nullable=True)     # booking_code / receipt_no of the original
    amount = Column(Numeric(12, 2), nullable=False)
    mode = Column(String(20), nullable=True)            # Cash | UPI | Online
    reason = Column(Text, nullable=True)
    refund_date = Column(Date, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Backup / restore records ─────────────────────────────────────────────────
class Backup(Base):
    __tablename__ = "backups"

    id = Column(Integer, primary_key=True)
    filename = Column(String(160), nullable=False)
    kind = Column(String(20), default="Backup", nullable=False)   # Backup | Restore
    schema_version = Column(String(20), default="1.0")
    payload = Column(Text, nullable=True)            # JSON snapshot (Backup only), may be encrypted
    encrypted = Column(Boolean, default=False)       # Phase 1 Security (INF-001): True if payload is encrypted
    record_counts = Column(Text, nullable=True)      # JSON {table: count}
    size_kb = Column(Integer, default=0)
    note = Column(Text, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# ── Unified payment orders (TAIMS-style create → verify → confirm) ───────────
class PaymentOrder(Base):
    __tablename__ = "payment_orders"

    id = Column(Integer, primary_key=True)
    order_ref = Column(String(48), unique=True, nullable=False, index=True)   # public id (uuid hex)
    purpose = Column(String(20), nullable=False)          # SEVA_BOOKING | DONATION
    reference_id = Column(Integer, nullable=False)        # id of the payable entity
    amount = Column(Numeric(12, 2), nullable=False)
    currency = Column(String(3), default="INR", nullable=False)
    provider = Column(String(20), nullable=False)         # razorpay | sandbox
    provider_order_id = Column(String(100), nullable=True, index=True)
    provider_payment_id = Column(String(100), nullable=True)
    method = Column(String(20), nullable=True)            # Cash | UPI | Card | Online
    status = Column(String(12), default="CREATED", nullable=False)  # CREATED | PAID | FAILED | REFUNDED
    signature = Column(String(255), nullable=True)
    error = Column(Text, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    paid_at = Column(DateTime, nullable=True)


# ── Translation cache (English → Telugu) ─────────────────────────────────────
class Translation(Base):
    """Cached translations. Glossary entries are pre-verified; Azure results are
    stored unverified for temple-representative review (workflow step 2)."""
    __tablename__ = "translations"

    id = Column(Integer, primary_key=True)
    source_text = Column(String(500), nullable=False)
    target_lang = Column(String(8), default="te", nullable=False)
    translated_text = Column(Text, nullable=False)
    provider = Column(String(20), default="glossary")   # glossary | azure
    verified = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("source_text", "target_lang", name="uq_translation_src_lang"),)


# ── Public contact-us messages (devotee inquiries from the website) ──────────
class ContactMessage(Base):
    __tablename__ = "contact_messages"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    mobile = Column(String(20), nullable=True)
    email = Column(String(160), nullable=True)
    subject = Column(String(60), nullable=True)      # General | Pooja | Donation | Annadanam | Festival
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now(), index=True)


# ── Notification delivery log ────────────────────────────────────────────────
class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, server_default=func.now(), index=True)
    event = Column(String(40), nullable=False)      # booking_confirmed | pooja_completed | donation_received | annadanam_received | test
    channel = Column(String(20), nullable=False)    # SMS | Email | WhatsApp
    recipient = Column(String(160), nullable=True)
    template_key = Column(String(60), nullable=True)
    subject = Column(String(200), nullable=True)
    body = Column(Text, nullable=True)
    status = Column(String(20), default="QUEUED", nullable=False)  # SENT | FAILED | SKIPPED | DISABLED
    provider = Column(String(40), nullable=True)
    error = Column(Text, nullable=True)
    attempts = Column(Integer, default=0)
    entity = Column(String(40), nullable=True)
    entity_id = Column(Integer, nullable=True)
    created_by = Column(String(60), nullable=True)


# ── Audit log ────────────────────────────────────────────────────────────────
class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, server_default=func.now(), index=True)
    username = Column(String(60), nullable=True)
    action = Column(String(30), nullable=False)     # LOGIN | CREATE | UPDATE | DELETE | DENIED
    entity = Column(String(60), nullable=True)
    detail = Column(Text, nullable=True)
    status = Column(String(20), default="SUCCESS")  # SUCCESS | FAILURE
    ip = Column(String(50), nullable=True)


# ── Revoked JWT Tokens (persistent blacklist for logout/invalidation) ────────
# Stores hashed tokens with expiry for distributed token revocation across
# multiple app instances/restarts. Tokens are cleaned up when expired.
class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    revoked_at = Column(DateTime, server_default=func.now())
    username = Column(String(60), nullable=True)  # for audit purposes


# ── Tithi Master — RETIRED (see docs/adr/0006) ───────────────────────────────
# Pournami / Amavasya days now come from the almanac engine (AlmanacEvent). The
# table is kept, unread, so its historical rows are not lost; nothing writes to it.
class Tithi(Base):
    __tablename__ = "tithis"

    id = Column(Integer, primary_key=True)
    tithi_date = Column(Date, nullable=False, index=True)
    tithi_type = Column(String(40), nullable=False)   # Pournami | Amavasya | Ekadashi | Chaturthi | Pradosham
    name = Column(String(120), nullable=True)         # e.g. "Guru Pournami", "Maha Shivaratri"
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("tithi_date", "tithi_type", name="uq_tithi_date_type"),)


# ── Almanac (engine-computed Pournami / festival days, reviewed then published) ─
class AlmanacEvent(Base):
    """One calendar day of significance (Pournami now; festivals later), produced
    by the almanac engine as DRAFT and shown to staff/devotees only once PUBLISHED.
    VERIFIED/PUBLISHED rows are never overwritten by a re-generate."""
    __tablename__ = "almanac_events"

    id = Column(Integer, primary_key=True)
    event_type = Column(String(30), nullable=False)          # Pournami | Festival …
    event_date = Column(Date, nullable=False, index=True)    # the day it is observed (may be overridden)
    computed_date = Column(Date, nullable=True)              # the engine's answer, kept when overridden
    name = Column(String(160), nullable=False)               # Kartika Pournami
    name_te = Column(String(200), nullable=True)
    lunar_month = Column(String(40), nullable=True)          # Kartika
    lunar_month_te = Column(String(60), nullable=True)
    adhika = Column(Boolean, default=False, nullable=False)  # falls in an Adhika (leap) month
    tithi_start = Column(DateTime, nullable=True)            # IST
    tithi_end = Column(DateTime, nullable=True)              # IST
    sunrise = Column(DateTime, nullable=True)                # IST, sunrise of event_date at `location`
    tithi_case = Column(String(10), nullable=True)           # normal | vridhi | kshaya
    detail = Column(String(160), nullable=True)              # how the day was decided, e.g. "Tithi at sunrise"
    margin_minutes = Column(Integer, nullable=True)          # nearest sunrise to a tithi boundary
    needs_review = Column(Boolean, default=False, nullable=False)
    review_notes = Column(Text, nullable=True)               # why the engine flagged it
    rule = Column(String(20), nullable=True)                 # udaya | madhyahna | … (the kala used)
    rule_code = Column(String(40), nullable=True)            # festival rule (almanac.DEFAULT_FESTIVALS)
    location = Column(String(80), nullable=True)             # Tirumala (TTD)
    source = Column(String(20), default="engine", nullable=False)   # engine | manual
    status = Column(String(12), default="DRAFT", nullable=False)    # DRAFT | VERIFIED | PUBLISHED
    override_reason = Column(Text, nullable=True)
    verified_by = Column(String(60), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    published_by = Column(String(60), nullable=True)
    published_at = Column(DateTime, nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # Two festivals may share a day (e.g. Vijayadashami and a Pournami), never the same one twice.
    __table_args__ = (UniqueConstraint("event_type", "event_date", "name", name="uq_almanac_type_date_name"),)



# ── Stores & Inventory ───────────────────────────────────────────────────────
class StoreLocation(Base):
    """Where tagged pieces and consumables are kept (Main Vault, Locker 1, Rack 2…)."""
    __tablename__ = "store_locations"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)    # LOC-0001
    name = Column(String(120), nullable=False)
    loc_type = Column(String(30), nullable=True)              # Valuables | Cloth | Consumables | General
    custodian = Column(String(120), nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())


class ManualStockEntry(Base):
    """Stock that arrives without a donation receipt (old stock, temple purchase…).
    It counts only after a Committee member verifies it; its pieces are then tagged."""
    __tablename__ = "manual_stock_entries"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)    # MSE-0001
    category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=False)
    item_name = Column(String(120), nullable=False)           # category name snapshot
    quantity = Column(Numeric(12, 3), nullable=False)         # pieces, or grams for gold/silver
    unit = Column(String(30), nullable=True)
    source = Column(String(60), nullable=False)               # Old stock in store | Temple purchase | …
    donor_name = Column(String(120), nullable=True)
    donor_mobile = Column(String(20), nullable=True)
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)
    reason = Column(Text, nullable=False)
    status = Column(String(30), default="Pending Verification", nullable=False)  # | Verified | Rejected
    verified_by = Column(String(120), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    expiry_date = Column(Date, nullable=True)                 # consumables: best before (optional)
    # Bought for the temple (source "Temple purchase", 2026-11-15): the shop's bill is the proof —
    # it counts at once, no Committee verification. The amount is optional and never counter cash.
    shop_name = Column(String(120), nullable=True)
    bill_no = Column(String(60), nullable=True)
    bill_date = Column(Date, nullable=True)
    bill_amount = Column(Numeric(12, 2), nullable=True)
    # The committee member who verifies it (2026-12-10, app/committee.py); older entries: NULL
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class StockItem(Base):
    """One tagged piece (a pancha, a silver lamp…) from the day it arrives until it leaves."""
    __tablename__ = "stock_items"

    id = Column(Integer, primary_key=True)
    tag_id = Column(String(20), unique=True, nullable=False, index=True)   # PAN-00001 (never reused)
    category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=False)
    item_name = Column(String(120), nullable=False)           # category name snapshot
    description = Column(String(200), nullable=True)          # "Pancha, silk border"
    details = Column(String(120), nullable=True)              # size / colour
    weight_g = Column(Numeric(12, 3), nullable=True)          # gold / silver
    # gold / silver: the weight this piece used up of its receipt / hundi line when tagged (QA 2026-12-13, 5-2).
    # A lower weight the Committee approves later (a loss) changes weight_g only, so the source stays fully
    # tagged; an upward correction raises both. NULL on older rows = weight_g (stores.tagged_weight).
    tagged_weight_g = Column(Numeric(12, 3), nullable=True)
    purity = Column(String(20), nullable=True)                # legacy: not written since 2026-11-20 (client)
    est_value = Column(Numeric(12, 2), nullable=True)
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)
    status = Column(String(20), default="In Store", nullable=False, index=True)  # In Store | In Auction | In Open Sale | Sold | Written Off
    source_type = Column(String(20), nullable=False)          # Donation | Hundi | Manual
    source_ref = Column(String(30), nullable=True, index=True)  # RCPT-… / HUN-… / MSE-…
    donation_id = Column(Integer, ForeignKey("donations.id"), nullable=True)
    hundi_id = Column(Integer, ForeignKey("hundi_collections.id"), nullable=True)
    hundi_line_id = Column(Integer, ForeignKey("hundi_collection_items.id"), nullable=True)
    manual_entry_id = Column(Integer, ForeignKey("manual_stock_entries.id"), nullable=True)
    donor_name = Column(String(120), nullable=True)
    donor_mobile = Column(String(20), nullable=True)
    received_on = Column(Date, nullable=True)
    sold_amount = Column(Numeric(12, 2), nullable=True)
    last_auction_code = Column(String(30), nullable=True)     # AUC-… the piece was last put in
    unsold_count = Column(Integer, default=0, nullable=False)  # auctions it came back unsold from
    # Open Sale: the Committee fixes the price; Counter Staff / Administrator sell at it
    open_sale_price = Column(Numeric(12, 2), nullable=True)
    open_sale_by = Column(String(120), nullable=True)         # committee member who set the price
    open_sale_at = Column(DateTime, nullable=True)
    # Deity-Used: worn / used by the deity (alankaram, festival) — offered first at auction.
    # Set on return from an Alankaram / Festival issue slip, or marked by the Store Manager.
    deity_used = Column(Boolean, default=False, nullable=False)
    deity_used_note = Column(String(200), nullable=True)     # "Alankaram — ISS-0012" / the officer's reason
    # Bundles (client, 2026-11-27): one tag for several pieces (8 panchas = PAN-00041). `pieces` is what
    # this record holds now, `tagged_pieces` what it was tagged with. A *part* (bundle_id set) is pieces
    # taken out of a bundle — no sticker of its own; back in store it merges into its bundle.
    pieces = Column(Integer, default=1, nullable=False)
    tagged_pieces = Column(Integer, default=1, nullable=False)
    bundle_id = Column(Integer, ForeignKey("stock_items.id"), nullable=True, index=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class StockMovement(Base):
    """Every change to a tagged piece — the piece's full history."""
    __tablename__ = "stock_movements"

    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("stock_items.id", ondelete="CASCADE"), nullable=False, index=True)
    action = Column(String(30), nullable=False)               # Tagged | Moved | Written off | …
    detail = Column(Text, nullable=True)
    by = Column(String(120), nullable=True)
    at = Column(DateTime, server_default=func.now())


class ConsumableUse(Base):
    """Quantity items (oil, ghee, rice…) taken out of stock for temple use. The balance is
    received (donations from the start date + verified manual entries) minus these."""
    __tablename__ = "consumable_uses"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)    # USE-0001
    category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    purpose = Column(String(80), nullable=False)              # Nithya Pooja, Annadanam…
    issued_to = Column(String(120), nullable=True)
    used_on = Column(Date, nullable=False)
    notes = Column(Text, nullable=True)
    status = Column(String(20), default="Active", nullable=False)   # Active | Cancelled
    cancel_reason = Column(Text, nullable=True)
    cancelled_by = Column(String(120), nullable=True)
    batch_note = Column(Text, nullable=True)                  # which batch(es) it was taken from, oldest expiry first
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)   # taken from (NULL = any)
    # A count shortage: the committee member who approves it (2026-12-10); older: NULL
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)
    # Made after 2026-12-11: takes only stock still within its best-before date (expired batches last).
    # Older entries: False — they replay exactly as before, so past balances never shift.
    fresh_only = Column(Boolean, default=False, server_default="0", nullable=False)
    # Taken from stock with no location yet ("Location not set", AUD-6.01, 2026-12-15). location_id NULL alone
    # still means "any location" (older entries), so past balances never shift.
    from_unplaced = Column(Boolean, default=False, server_default="0", nullable=False)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class ConsumableMove(Base):
    """Consumable stock moved between store locations (Oil Room → Kitchen). The best-before
    dates go with it; the balance does not change (2026-11-27)."""
    __tablename__ = "consumable_moves"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)    # MOV-0001
    category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    from_location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)   # NULL = no location yet
    to_location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=False)
    moved_on = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    fresh_only = Column(Boolean, default=False, server_default="0", nullable=False)   # as on ConsumableUse
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

class AuctionSale(Base):
    """One buyer's purchase in a lot auction: which pieces, for how much, and their payment."""
    __tablename__ = "auction_sales"

    id = Column(Integer, primary_key=True)
    auction_id = Column(Integer, ForeignKey("auctions.id", ondelete="CASCADE"), nullable=False, index=True)
    buyer_name = Column(String(120), nullable=False)
    buyer_mobile = Column(String(20), nullable=True)
    # The buyer, when they are a devotee (picked from the search or found by mobile — 2026-11-27);
    # NULL = an outsider (name + mobile only)
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True, index=True)
    devotee = relationship("Devotee")

    @property
    def devotee_code(self):
        return self.devotee.code if self.devotee else None
    amount = Column(Numeric(12, 2), nullable=False)
    payment_status = Column(String(20), default="Pending", nullable=False)   # Pending | Paid
    payment_mode = Column(String(30), nullable=True)
    payment_ref = Column(String(60), nullable=True)
    receipt_no = Column(String(30), nullable=True)
    paid_at = Column(DateTime, nullable=True)
    paid_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    auction = relationship("Auction", back_populates="sales")


class AuctionPiece(Base):
    """A tagged piece put in a lot auction, its reserve price and its outcome."""
    __tablename__ = "auction_pieces"

    id = Column(Integer, primary_key=True)
    auction_id = Column(Integer, ForeignKey("auctions.id", ondelete="CASCADE"), nullable=False, index=True)
    stock_item_id = Column(Integer, ForeignKey("stock_items.id"), nullable=False, index=True)
    tag_id = Column(String(20), nullable=False)               # snapshot for display
    base_price = Column(Numeric(12, 2), nullable=False)
    result = Column(String(20), default="Pending", nullable=False)   # Pending | Sold | Unsold
    sale_id = Column(Integer, ForeignKey("auction_sales.id", ondelete="SET NULL"), nullable=True)
    sold_amount = Column(Numeric(12, 2), nullable=True)
    pieces = Column(Integer, default=1, nullable=False)       # a bundle's part: how many pieces (2026-11-27)

    auction = relationship("Auction", back_populates="pieces")


class StockCheck(Base):
    """A physical count of one store location: which expected pieces were found."""
    __tablename__ = "stock_checks"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)    # CHK-0001
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=False)
    location_name = Column(String(120), nullable=False)
    expected = Column(Integer, nullable=False)
    found = Column(Integer, nullable=False)
    missing_tags = Column(Text, nullable=True)                # comma-separated IDs not found
    notes = Column(Text, nullable=True)
    checked_by = Column(String(120), nullable=True)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class OpenSale(Base):
    """A piece sold at the counter in Open Sale, at the price the Committee fixed."""
    __tablename__ = "open_sales"

    id = Column(Integer, primary_key=True)
    receipt_no = Column(String(30), unique=True, nullable=False)   # OSR-2026-0001
    stock_item_id = Column(Integer, ForeignKey("stock_items.id"), nullable=False, index=True)
    tag_id = Column(String(20), nullable=False)
    item_name = Column(String(200), nullable=False)
    buyer_name = Column(String(120), nullable=False)
    buyer_mobile = Column(String(20), nullable=True)
    # The buyer, when they are a devotee (picked from the search or found by mobile — 2026-11-27);
    # NULL = an outsider (name + mobile only)
    devotee_id = Column(Integer, ForeignKey("devotees.id"), nullable=True, index=True)
    devotee = relationship("Devotee")

    @property
    def devotee_code(self):
        return self.devotee.code if self.devotee else None
    amount = Column(Numeric(12, 2), nullable=False)
    payment_mode = Column(String(30), nullable=False)          # Cash | UPI/QR Code
    payment_ref = Column(String(60), nullable=True)
    price_set_by = Column(String(120), nullable=True)
    sold_by = Column(String(60), nullable=True)
    sold_at = Column(DateTime, server_default=func.now())


class StoresDayClosing(Base):
    """The Store Manager's end-of-day sign-off for the store: a frozen copy of that day's
    Stores Day Closing report. Entries for the day are never blocked; a later change shows
    as "changed after closing" against this snapshot."""
    __tablename__ = "stores_day_closings"

    id = Column(Integer, primary_key=True)
    closing_date = Column(Date, unique=True, nullable=False, index=True)
    snapshot = Column(Text, nullable=False)                   # JSON of the report at closing time
    notes = Column(Text, nullable=True)
    closed_by = Column(String(120), nullable=True)            # display name
    closed_by_user = Column(String(60), nullable=True)        # login
    closed_at = Column(DateTime, server_default=func.now())
    # Reopen (Administrator only, reason mandatory). A reopened day is closed again by the
    # Store Manager; every earlier closing and its reopen stays in `history`.
    status = Column(String(12), default="Closed", nullable=False)   # Closed | Reopened
    reopened_by = Column(String(120), nullable=True)
    reopened_at = Column(DateTime, nullable=True)
    reopen_reason = Column(Text, nullable=True)
    history = Column(Text, nullable=True)                     # JSON list of earlier closings + reopens


class IssueSlip(Base):
    """Tagged pieces lent out of the store for a while (a silver lamp for abhishekam, an
    ornament for alankaram) — who took them, why and by when they must come back."""
    __tablename__ = "issue_slips"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False, index=True)   # ISS-0001
    issued_to = Column(String(120), nullable=False)
    poojari_id = Column(Integer, ForeignKey("poojaris.id"), nullable=True)
    purpose = Column(String(80), nullable=False)
    return_by = Column(Date, nullable=True)        # optional since 2026-11-15 (no date = never overdue)
    notes = Column(Text, nullable=True)
    status = Column(String(20), default="Open", nullable=False)          # Open | Partly returned | Returned
    issued_by = Column(String(120), nullable=True)                       # display name
    created_by = Column(String(60), nullable=True)
    issued_at = Column(DateTime, server_default=func.now())
    kit_id = Column(Integer, ForeignKey("festival_kits.id"), nullable=True, index=True)   # issued as a Festival Kit
    kit_name = Column(String(120), nullable=True)

    lines = relationship("IssueLine", back_populates="slip", cascade="all, delete-orphan", order_by="IssueLine.id")


class IssueLine(Base):
    """One piece on an issue slip and its return."""
    __tablename__ = "issue_lines"

    id = Column(Integer, primary_key=True)
    slip_id = Column(Integer, ForeignKey("issue_slips.id", ondelete="CASCADE"), nullable=False, index=True)
    stock_item_id = Column(Integer, ForeignKey("stock_items.id"), nullable=False, index=True)
    tag_id = Column(String(20), nullable=False)
    from_location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)   # the shelf it left
    returned_at = Column(DateTime, nullable=True)
    returned_by = Column(String(120), nullable=True)
    condition = Column(String(20), nullable=True)                        # Good | Damaged
    return_note = Column(String(200), nullable=True)
    return_location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)
    # a bundle line partly kept by the poojari: how many of its pieces were kept (the rest came back) —
    # shown on the slip, left out of "Returned today" (QA 2026-12-13, 5-12)
    kept = Column(Integer, nullable=True)

    slip = relationship("IssueSlip", back_populates="lines")


class MissingCase(Base):
    """A piece a stock check did not find, until it is found again or written off as lost
    (the Committee approves a lost write-off; never the person who reported it)."""
    __tablename__ = "missing_cases"

    id = Column(Integer, primary_key=True)
    stock_item_id = Column(Integer, ForeignKey("stock_items.id"), nullable=False, index=True)
    tag_id = Column(String(20), nullable=False)
    check_code = Column(String(20), nullable=True)                       # CHK-0003 that found it missing
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)   # where it should have been
    status = Column(String(30), default="Missing", nullable=False, index=True)  # Missing | Write-off requested | Found | Lost | Rejected
    # Missing: not found at a stock check. Damaged (2026-11-15): a write-off asked for a damaged piece —
    # the Committee approves (Written Off) or rejects (back In Store, case Rejected).
    kind = Column(String(12), default="Missing", nullable=True)
    # Correction / Weight (2026-11-15): a change to a gold / silver piece (lower weight, or the weight
    # found on return; no purity since 2026-11-20, client) waits here as "Change requested"; `changes` = JSON {field: new value}
    changes = Column(Text, nullable=True)
    missing_since = Column(DateTime, server_default=func.now())
    reported_by = Column(String(120), nullable=True)                     # who asked for the lost write-off
    reported_by_user = Column(String(60), nullable=True)
    reported_at = Column(DateTime, nullable=True)
    report_reason = Column(Text, nullable=True)
    decided_by = Column(String(120), nullable=True)                      # committee decision
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
    found_by = Column(String(120), nullable=True)
    found_at = Column(DateTime, nullable=True)
    found_location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)
    found_note = Column(String(200), nullable=True)
    # The committee member who decides the write-off / change (2026-12-10); older cases: NULL
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)


class StoreReceipt(Base):
    """The store's count of a counter receipt (material donation) or of hundi valuables in
    custody: what actually reached the store. Pieces are tagged only up to what was received;
    less than billed / counted opens a shortage (SHT-0001) that the Committee closes — never
    the person who counted it. A hundi keeps one entry per counted line in `lines`."""
    __tablename__ = "store_receipts"

    id = Column(Integer, primary_key=True)
    donation_id = Column(Integer, ForeignKey("donations.id"), unique=True, nullable=True, index=True)
    hundi_id = Column(Integer, ForeignKey("hundi_collections.id"), unique=True, nullable=True, index=True)
    receipt_no = Column(String(30), nullable=False)
    item_name = Column(String(120), nullable=False)
    unit = Column(String(30), nullable=True)
    mode = Column(String(10), default="count", nullable=False)            # count | weight (grams) | lines (hundi)
    billed = Column(Numeric(12, 3), nullable=False)                       # receipt quantity (hundi: number of lines)
    received = Column(Numeric(12, 3), nullable=False)                     # counted in so far (hundi: lines complete)
    location_id = Column(Integer, ForeignKey("store_locations.id"), nullable=True)   # consumables: kept here
    lines = Column(Text, nullable=True)                                   # hundi JSON: [{line_id, item_name, mode, counted, received}]
    status = Column(String(20), default="Received", nullable=False, index=True)  # Received | Short | Short closed
    received_by = Column(String(120), nullable=True)
    received_by_user = Column(String(60), nullable=True)
    received_at = Column(DateTime, server_default=func.now())
    short_code = Column(String(20), unique=True, nullable=True)           # SHT-0001 when fewer arrived
    short_reason = Column(String(60), nullable=True)
    short_note = Column(Text, nullable=True)
    closed_by = Column(String(120), nullable=True)                        # shortage closed (Committee / Admin)
    closed_by_user = Column(String(60), nullable=True)
    closed_at = Column(DateTime, nullable=True)
    close_note = Column(Text, nullable=True)
    events = Column(Text, nullable=True)                                  # JSON: [{action, qty, by, user, at, note}]
    # A shortage: the committee member who closes it (2026-12-10); older receipts: NULL
    committee_member_id = Column(Integer, ForeignKey("committee_members.id"), nullable=True)


class MetalRate(Base):
    """The day's gold (24K) / silver (999) rate per gram, entered by the Administrator.
    Legacy: nothing reads it since 2026-11-15 (no daily rate) — no purity either (client, 2026-11-20)."""
    __tablename__ = "metal_rates"
    __table_args__ = (UniqueConstraint("rate_date", "metal", name="uq_metal_rate_day"),)

    id = Column(Integer, primary_key=True)
    rate_date = Column(Date, nullable=False, index=True)
    metal = Column(String(10), nullable=False)                  # Gold | Silver
    rate_per_g = Column(Numeric(12, 2), nullable=False)
    entered_by = Column(String(120), nullable=True)
    entered_by_user = Column(String(60), nullable=True)
    entered_at = Column(DateTime, server_default=func.now())
    note = Column(String(200), nullable=True)


class PurchaseRequest(Base):
    """A consumable running low: the Store Manager asks to buy it, the Committee (or the
    Administrator) approves — never whoever asked — and "Mark received" adds what was bought
    to the Consumables balance as a verified Temple purchase entry (with the bill)."""
    __tablename__ = "purchase_requests"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False, index=True)    # PR-0001
    category_id = Column(Integer, ForeignKey("donation_categories.id"), nullable=False, index=True)
    item_name = Column(String(120), nullable=False)
    unit = Column(String(30), nullable=True)
    balance_at = Column(Numeric(12, 3), nullable=True)                    # balance when asked
    low_level = Column(Numeric(12, 3), nullable=True)
    quantity = Column(Numeric(12, 3), nullable=False)                     # asked for
    approx_cost = Column(Numeric(12, 2), nullable=True)
    reason = Column(Text, nullable=False)
    status = Column(String(20), default="Waiting", nullable=False, index=True)  # Waiting | Approved | Rejected | Received | Cancelled
    raised_by = Column(String(120), nullable=True)
    raised_by_user = Column(String(60), nullable=True)
    raised_at = Column(DateTime, server_default=func.now())
    decided_by = Column(String(120), nullable=True)                       # approved / rejected by
    decided_by_user = Column(String(60), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)
    received_qty = Column(Numeric(12, 3), nullable=True)
    bill_no = Column(String(60), nullable=True)
    bill_amount = Column(Numeric(12, 2), nullable=True)
    expiry_date = Column(Date, nullable=True)
    received_by = Column(String(120), nullable=True)
    received_at = Column(DateTime, nullable=True)
    receive_note = Column(Text, nullable=True)
    manual_entry_id = Column(Integer, ForeignKey("manual_stock_entries.id"), nullable=True)   # the stock it added
    cancel_reason = Column(Text, nullable=True)
    received_by_user = Column(String(60), nullable=True)
    # Bill more than OVER_BUDGET_PCT over the approved approx. cost: the Store Manager gives a
    # reason and the Committee reviews it (never whoever marked it received).
    over_budget = Column(Boolean, nullable=True)
    over_reason = Column(Text, nullable=True)
    review_status = Column(String(20), nullable=True)                     # Pending | Reviewed | NULL (not needed)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_by_user = Column(String(60), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_note = Column(Text, nullable=True)


class PurchaseBill(Base):
    """The photo / scan of a purchase bill. One per request; once kept it is never replaced."""
    __tablename__ = "purchase_bills"

    id = Column(Integer, primary_key=True)
    purchase_id = Column(Integer, ForeignKey("purchase_requests.id", ondelete="CASCADE"), unique=True, nullable=False)
    filename = Column(String(120), nullable=False)
    content_type = Column(String(40), nullable=False)        # image/jpeg | image/png | image/webp | application/pdf
    size = Column(Integer, nullable=False)
    data = Column(LargeBinary, nullable=False)
    uploaded_by = Column(String(120), nullable=True)
    uploaded_at = Column(DateTime, server_default=func.now())


class FestivalKit(Base):
    """A saved set of tagged pieces (and consumables used up) issued together for an event —
    Dasara alankaram, Karthika deepam. Issuing makes one ordinary issue slip."""
    __tablename__ = "festival_kits"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)                # KIT-0001
    name = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    pieces = Column(Text, nullable=True)                                  # JSON [stock item id, …]
    consumables = Column(Text, nullable=True)                             # JSON [{category_id, quantity}]
    active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String(60), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_by = Column(String(60), nullable=True)
    updated_at = Column(DateTime, nullable=True)


class StoreHandover(Base):
    """Handover was REMOVED on 2026-11-11 (client decision: not used by a small temple).
    No screen or API uses this table any more; the model is kept only so the existing
    records stay intact and backups / restores still carry them."""
    __tablename__ = "store_handovers"

    id = Column(Integer, primary_key=True)
    code = Column(String(20), unique=True, nullable=False)                # HOV-0001
    status = Column(String(20), default="Open", nullable=False, index=True)   # Open | Completed | Cancelled
    from_user = Column(String(60), nullable=False)
    from_name = Column(String(120), nullable=True)
    to_user = Column(String(60), nullable=False)
    to_name = Column(String(120), nullable=True)
    witness_user = Column(String(60), nullable=False)
    witness_name = Column(String(120), nullable=True)
    lines = Column(Text, nullable=False)                                  # JSON snapshot + the incoming count
    notes = Column(Text, nullable=True)
    started_by = Column(String(120), nullable=True)
    started_at = Column(DateTime, server_default=func.now())
    counted_at = Column(DateTime, nullable=True)
    from_signed_at = Column(DateTime, nullable=True)
    to_signed_at = Column(DateTime, nullable=True)
    witness_signed_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    cancelled_by = Column(String(120), nullable=True)
    cancel_reason = Column(Text, nullable=True)
