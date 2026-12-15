"""Pooja Master + Plans — configurable poojas, plans and rates."""
import decimal
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Pooja, PoojaPlan, Booking, Schedule
from ..security import RequireModule, require_admin, log_action, client_ip
from ..helpers import gen_code, next_code_seq, normalize_slot, parse_slot_bounds, ist_today
from ..helpers import clean_text, to_bool, to_int   # one input rule (QA 2026-12-13, group C)
from .. import pooja_seasons as ps

router = APIRouter(prefix="/api/poojas", tags=["poojas"])
read = RequireModule("Sevas")   # master edits are Administrator-only (require_admin)

CATEGORIES = ["Daily", "Monthly", "Long-Term", "Occasion", "Festival", "Vehicle"]


def plan_slots(p: PoojaPlan | None) -> list[str]:
    """A plan's fixed timings, in time order ([] = no fixed timing)."""
    if not p or not p.time_slots:
        return []
    return [s.strip() for s in p.time_slots.splitlines() if s.strip()]


def _clean_slots(value) -> str | None:
    """Plan slots from the Pooja Master (a list or one-per-line text) → stored text.
    Each must be a time ('08:15 AM') or a range ('09:00 AM - 11:30 AM')."""
    items = value if isinstance(value, list) else str(value or "").splitlines()
    out = []
    for raw in items:
        raw = str(raw or "").strip()
        if not raw:
            continue
        slot = normalize_slot(raw)
        if not slot:
            raise HTTPException(422, f"Invalid time slot: {raw}. Use 08:15 AM, or a range like 09:00 AM - 11:30 AM with the end after the start.")
        if slot not in out:
            out.append(slot)
    out.sort(key=lambda s: parse_slot_bounds(s))
    return "\n".join(out) or None


def _plan_dict(p: PoojaPlan) -> dict:
    return {"id": p.id, "plan_name": p.plan_name, "frequency": p.frequency,
            "fee": float(p.fee) if p.fee is not None else None,
            "rate_type": "Committee" if p.committee_decided else "Fixed",
            "committee_decided": p.committee_decided, "duration_days": p.duration_days,
            "validity_type": p.validity_type, "validity_value": p.validity_value,
            "validity_unit": p.validity_unit, "tithi_type": p.tithi_type,
            "time_slots": plan_slots(p), "active": p.active}


def _pooja_dict(pj: Pooja, all_plans: bool = False) -> dict:
    return {"id": pj.id, "code": pj.code, "name": pj.name, "name_te": pj.name_te,
            "category": pj.category, "description": pj.description,
            "docs_required": pj.docs_required,
            "materials": pj.materials, "materials_by": pj.materials_by or "temple",
            "active": pj.active,
            "plans": [_plan_dict(p) for p in pj.plans if all_plans or p.active]}


def _whole_rupees(value):
    """A pooja price: None for no price (committee-decided), otherwise 0 (a free
    pooja) or whole rupees from ₹1. Rejects paise (0.40 → billed as 40 paise),
    negatives and non-numbers. Every place that sets a plan fee uses this."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        amount = Decimal(str(value).strip())
    except (decimal.InvalidOperation, ValueError, TypeError):
        amount = None
    if amount is None or not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
        raise HTTPException(422, "Enter a valid amount in whole rupees (minimum ₹1), or 0 for a free pooja.")
    return amount.quantize(Decimal("1"))


# ── Server checks of the Pooja Master form (QA 2026-12-13, 2-8): 422 / 409 with a plain message, never a 500 ──
_PLAN_TEXT = {"frequency": ("Frequency", 80), "validity_type": ("Validity type", 40),
              "validity_unit": ("Validity unit", 20), "tithi_type": ("Tithi", 40)}


def _pooja_name(db: Session, value, skip_id: int | None = None) -> str:
    name = clean_text(value, "Pooja name", max_len=120, min_len=2)
    q = db.query(Pooja.id).filter(func.lower(Pooja.name) == name.lower())
    if skip_id is not None:
        q = q.filter(Pooja.id != skip_id)
    if q.first():
        raise HTTPException(409, "A pooja with this name already exists.")
    return name


def _category(value) -> str:
    if value not in CATEGORIES:
        raise HTTPException(422, "Choose the category from the list.")
    return value


# Description / documents / materials had no limit: 20 000 letters were saved (audit AUD-2.11, 2026-12-15)
LONG_TEXTS = {"description": "Description", "docs_required": "Documents required", "materials": "Materials"}
LONG_TEXT_MAX = 2000


def _long_text(value, field: str):
    return clean_text(value, LONG_TEXTS[field], max_len=LONG_TEXT_MAX, required=False)


def _materials_by(value) -> str:
    if value not in ("temple", "devotee"):
        raise HTTPException(422, "Materials are given by the temple or the devotee.")
    return value


def _plan_value(item: dict, key: str):
    """One plan field, checked: whole numbers for validity / days, text within its column."""
    v = item.get(key)
    if key == "validity_value":
        return to_int(v, "Validity", min_value=1, max_value=10000, required=False)
    if key == "duration_days":
        return to_int(v, "Duration (days)", min_value=1, max_value=10000, required=False)
    label, size = _PLAN_TEXT[key]
    return clean_text(v, label, max_len=size, required=False)


def _plan_names_unique(plans) -> None:
    seen = set()
    for item in plans or []:
        if not isinstance(item, dict):
            raise HTTPException(422, "Each plan must have a name.")
        n = str(item.get("plan_name") or "").strip().lower()
        if n and n in seen:
            raise HTTPException(422, "Two plans of a pooja cannot have the same name.")
        seen.add(n)


def _assert_rate(pl: PoojaPlan) -> None:
    """An offered plan has a rate, or is Committee Decided — a plan with neither billed whatever amount the
    screen sent (QA 2026-12-13, 2-7). (A festival pooja has its own rule: a price on every plan.)"""
    if pl.active is not False and not pl.committee_decided and pl.fee is None:
        raise HTTPException(422, f"Enter the rate of the {pl.plan_name} plan, or mark it Committee Decided.")


def _assert_rates(db: Session, p: Pooja) -> None:
    if p.category == "Festival":
        return
    try:
        for pl in p.plans:
            _assert_rate(pl)
    except HTTPException:
        db.rollback()            # nothing of the refused save is kept
        raise


def _add_plan(pl: dict) -> PoojaPlan:
    if not isinstance(pl, dict) or not isinstance(pl.get("plan_name") or "", str):
        raise HTTPException(422, "Plan name must be text.")          # a number was a 500 (AUD-2.11)
    plan_name = (pl.get("plan_name") or "").strip()
    if not plan_name:
        raise HTTPException(400, "Plan name is required")
    plan_name = clean_text(plan_name, "Plan name", max_len=60)
    # Safely convert fee and validity_value
    fee = _whole_rupees(pl.get("fee"))
    plan = PoojaPlan(
        plan_name=plan_name, frequency=_plan_value(pl, "frequency"),
        fee=fee,
        committee_decided=bool(pl.get("committee_decided")),
        duration_days=_plan_value(pl, "duration_days"),
        validity_type=_plan_value(pl, "validity_type"),
        validity_value=_plan_value(pl, "validity_value"),
        validity_unit=_plan_value(pl, "validity_unit"),
        tithi_type=_plan_value(pl, "tithi_type"),
        time_slots=_clean_slots(pl.get("time_slots")),
        active=to_bool(pl.get("active", True), "Plan active"))
    return plan


@router.get("")
def list_poojas(category: str = "", db: Session = Depends(get_db)):
    """Public — list active poojas (optionally by category) with their plans."""
    q = db.query(Pooja).filter(Pooja.active.is_(True))
    if category:
        q = q.filter(Pooja.category == category)
    poojas = q.order_by(Pooja.category, Pooja.id.desc()).all()
    return {"categories": CATEGORIES, "items": [_pooja_dict(p) for p in poojas]}


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    total_poojas = db.query(func.count(Pooja.id)).scalar() or 0
    total_plans = db.query(func.count(PoojaPlan.id)).scalar() or 0
    active_plans = db.query(func.count(PoojaPlan.id)).filter(PoojaPlan.active.is_(True)).scalar() or 0
    life_long = db.query(func.count(PoojaPlan.id)).filter(PoojaPlan.plan_name == "Life Long").scalar() or 0
    return {"total_poojas": total_poojas, "total_plans": total_plans,
            "active_plans": active_plans, "life_long_plans": life_long, "categories": len(CATEGORIES)}


@router.get("/admin")
def list_admin(db: Session = Depends(get_db), user=Depends(read)):
    """All poojas (incl. inactive) with all plans — for the Pooja Master screen. A Festival pooja also
    carries its current season (from / to, running, over) for the form (2026-12-10)."""
    today = ist_today()
    poojas = db.query(Pooja).order_by(Pooja.id.desc()).all()
    items = []
    for p in poojas:
        row = _pooja_dict(p, all_plans=True)
        if p.category == "Festival":
            row["season"] = ps.season_dict(ps.current_season(db, p.id, today), today)
        items.append(row)
    return {"categories": CATEGORIES, "items": items}


@router.put("/{pid}/active")
def set_active(pid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    """One-click Active / Inactive from the Pooja Master list (client, 2026-11-26). An inactive pooja
    leaves the Counter Billing and Advance Booking lists and cannot be booked. A Festival pooja is
    switched on only with season dates that are not over and a price on every plan (2026-12-10)."""
    p = db.get(Pooja, pid)
    if not p:
        raise HTTPException(404, "Pooja not found")
    if "active" not in body:
        raise HTTPException(422, "Say whether the pooja is active.")
    want = to_bool(body["active"], "Active")       # "false" switched it ON (AUD-2.11, 2026-12-15)
    if p.category == "Festival" and want:
        ps.assert_can_be_active(db, p)
    p.active = want
    if p.category == "Festival":
        ps.save_season(db, p, None, user.username, client_ip(request))
    db.commit(); db.refresh(p)
    log_action(db, username=user.username, action="UPDATE", entity="Pooja",
               detail=f"{p.name} → {'Active' if p.active else 'Inactive'}", ip=client_ip(request))
    return _admin_dict(db, p)


def _admin_dict(db: Session, p: Pooja) -> dict:
    row = _pooja_dict(p, all_plans=True)
    if p.category == "Festival":
        row["season"] = ps.season_dict(ps.current_season(db, p.id))
    return row


def _festival_rules(db: Session, p: Pooja, body: dict, request: Request, user) -> None:
    """A Festival pooja saved in Pooja Master: fixed prices, season dates, Active only in season."""
    try:
        season = ps.read_season(body)
        if p.category != "Festival":
            return
        if "plans" in body:
            ps.assert_priced(p)
        if p.active:
            ps.assert_can_be_active(db, p, season)
    except HTTPException:
        db.rollback()            # nothing of the refused save is kept
        raise
    ps.save_season(db, p, season, user.username, client_ip(request))


@router.get("/grouped")
def grouped(db: Session = Depends(get_db)):
    """Poojas grouped by category (for the booking wizard category cards)."""
    poojas = db.query(Pooja).filter(Pooja.active.is_(True)).order_by(Pooja.id.desc()).all()
    groups = {c: [] for c in CATEGORIES}
    for p in poojas:
        groups.setdefault(p.category, []).append(_pooja_dict(p))
    return {"groups": [{"category": c, "poojas": groups.get(c, [])} for c in CATEGORIES]}


@router.get("/{pid}")
def get_pooja(pid: int, db: Session = Depends(get_db)):
    p = db.get(Pooja, pid)
    if not p:
        raise HTTPException(404, "Pooja not found")
    return _pooja_dict(p)


# ── Admin: configure poojas & plans ──────────────────────────────────────────
@router.post("")
def create_pooja(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    # Validate everything before anything is written (QA 2026-12-13, 2-8)
    name = _pooja_name(db, body.get("name"))
    name_te = clean_text(body.get("name_te"), "Telugu name", max_len=160, required=False)
    category = _category(body.get("category", "Daily"))
    materials_by = _materials_by(body.get("materials_by") or "temple")
    code = clean_text(body.get("code"), "Pooja code", max_len=20, required=False)
    if code and db.query(Pooja.id).filter(func.lower(Pooja.code) == code.lower()).first():
        raise HTTPException(409, "This pooja code is already used — leave it empty for a new code.")
    _plan_names_unique(body.get("plans"))
    texts = {f: _long_text(body.get(f), f) for f in LONG_TEXTS}
    # Use atomic counter to avoid duplicate code issues after deletions
    max_id = db.query(func.max(Pooja.id)).scalar() or 0
    seq = next_code_seq(db, "pooja", max_id)
    code = code or gen_code("PJ", seq, 3)
    p = Pooja(code=code, name=name, name_te=name_te,
              category=category, description=texts["description"],
              docs_required=texts["docs_required"],
              materials=texts["materials"], materials_by=materials_by,
              active=to_bool(body.get("active", True), "Active"))
    for pl in body.get("plans") or []:
        p.plans.append(_add_plan(pl))
    _assert_rates(db, p)
    db.add(p); db.flush()
    _festival_rules(db, p, body, request, user)
    db.commit(); db.refresh(p)
    log_action(db, username=user.username, action="CREATE", entity="Pooja", detail=p.name, ip=client_ip(request))
    return _admin_dict(db, p)


@router.put("/{pid}")
def update_pooja(pid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    """Update a pooja's details, status and (optionally) replace its plans."""
    p = db.get(Pooja, pid)
    if not p:
        raise HTTPException(404, "Pooja not found")
    # Each field sent is checked like on create (QA 2026-12-13, 2-8)
    if "name" in body:
        body["name"] = _pooja_name(db, body["name"], skip_id=p.id)
    if "name_te" in body:
        body["name_te"] = clean_text(body["name_te"], "Telugu name", max_len=160, required=False)
    if "category" in body:
        body["category"] = _category(body["category"])
    if "materials_by" in body:
        body["materials_by"] = _materials_by(body["materials_by"] or "temple")
    if "plans" in body:
        _plan_names_unique(body["plans"])
    for f in LONG_TEXTS:
        if f in body:
            body[f] = _long_text(body[f], f)
    for f in ("name", "name_te", "category", "description", "docs_required", "materials", "materials_by"):
        if f in body:
            setattr(p, f, body[f] if body[f] is not None else None)
    if "active" in body:
        p.active = to_bool(body["active"], "Active")
    if "plans" in body:
        # Sync the plan set IN PLACE. A clear-and-recreate would delete plan rows
        # that bookings/schedules still reference (FK violation → 500 and the
        # whole edit, status included, silently failed — DEF-007).
        incoming = body["plans"] or []
        by_name = {pl.plan_name: pl for pl in list(p.plans)}
        seen = set()
        for item in incoming:
            name = (item.get("plan_name") or "").strip()
            if not name:
                continue
            seen.add(name)
            pl = by_name.get(name)
            if pl is None:
                p.plans.append(_add_plan(item))
                continue
            if "frequency" in item:
                pl.frequency = _plan_value(item, "frequency")
            if "committee_decided" in item:
                pl.committee_decided = bool(item["committee_decided"])
            if "fee" in item:
                pl.fee = _whole_rupees(item["fee"])
            for f in ("validity_type", "validity_unit", "tithi_type", "validity_value", "duration_days"):
                if f in item:
                    setattr(pl, f, _plan_value(item, f))
            if "time_slots" in item:
                pl.time_slots = _clean_slots(item["time_slots"])
            if "active" in item:
                pl.active = to_bool(item["active"], "Plan active")
        for name, pl in by_name.items():
            if name in seen:
                continue
            referenced = (db.query(Booking.id).filter(Booking.plan_id == pl.id).first() is not None
                          or db.query(Schedule.id).filter(Schedule.plan_id == pl.id).first() is not None)
            if referenced:
                pl.active = False   # keep booking history intact; hide from the catalogue
            else:
                p.plans.remove(pl)  # delete-orphan removes the row
        _assert_rates(db, p)
    db.flush()
    _festival_rules(db, p, body, request, user)
    db.commit(); db.refresh(p)
    log_action(db, username=user.username, action="UPDATE", entity="Pooja", detail=p.name, ip=client_ip(request))
    return _admin_dict(db, p)


@router.put("/plans/{plan_id}")
def update_plan(plan_id: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    """Update a plan's rate/validity (Configurable rates)."""
    pl = db.get(PoojaPlan, plan_id)
    if not pl:
        raise HTTPException(404, "Plan not found")
    if "fee" in body:
        pl.fee = _whole_rupees(body["fee"])
    if "committee_decided" in body:
        pl.committee_decided = bool(body["committee_decided"])
    if "frequency" in body:
        pl.frequency = _plan_value(body, "frequency")
    if "time_slots" in body:
        pl.time_slots = _clean_slots(body["time_slots"])
    if "active" in body:
        pl.active = to_bool(body["active"], "Active")
    # A festival pooja's price is its plan fee — never "Committee Decided" (2026-12-10)
    pj = db.get(Pooja, pl.pooja_id)
    if any(k in body for k in ("fee", "committee_decided", "active")) and pj is not None and pj.category != "Festival":
        try:
            _assert_rate(pl)
        except HTTPException:
            db.rollback()
            raise
    if (("fee" in body or "committee_decided" in body) and pj is not None and pj.category == "Festival"
            and pl.active is not False and (pl.committee_decided or pl.fee is None)):
        db.rollback()
        raise HTTPException(422, ps.NO_PRICE)
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="PoojaPlan",
               detail=f"{pl.plan_name} → ₹{pl.fee}", ip=client_ip(request))
    return _plan_dict(pl)


@router.delete("/{pid}", status_code=204)
def delete_pooja(pid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    p = db.get(Pooja, pid)
    if not p:
        raise HTTPException(404, "Pooja not found")
    # Bookings are financial history — a pooja they reference must never be
    # hard-deleted (the FK made this a silent 500 before — DEF-006). There is no "force": it erased
    # every booking (money records) of the pooja (QA 2026-12-13, 2-10) — mark the pooja Inactive instead.
    refs = db.query(func.count(Booking.id)).filter(Booking.pooja_id == pid).scalar() or 0
    if refs:
        raise HTTPException(409, f"Cannot delete — {refs} booking(s) reference this pooja. Mark it Inactive instead.")
    # Roster entries are pure planning — remove them with the pooja.
    db.query(Schedule).filter(Schedule.pooja_id == pid).delete(synchronize_session=False)
    log_action(db, username=user.username, action="DELETE", entity="Pooja", detail=p.name, ip=client_ip(request))
    db.delete(p); db.commit()


# ── Committee: Festival Pricing ───────────────────────────────────────────────
# List all pooja plans for the Festival Pricing tab. Committee role can update
# fees for plans where committee_decided=True.

committee_read = RequireModule("Hundi")  # Committee role has access to Hundi module


@router.get("/plans/all")
def list_all_plans(db: Session = Depends(get_db), user=Depends(committee_read)):
    """List all pooja plans with their fees for the Festival Pricing tab."""
    poojas = db.query(Pooja).filter(Pooja.active.is_(True)).order_by(Pooja.category, Pooja.id.desc()).all()
    plans = []
    for pj in poojas:
        for pl in pj.plans:
            if not pl.active:
                continue
            plans.append({
                "id": pl.id,
                "pooja_id": pj.id,
                "pooja_name": pj.name,
                "pooja_name_te": pj.name_te,
                "category": pj.category,
                "plan_name": pl.plan_name,
                "fee": float(pl.fee) if pl.fee is not None else 0,
                "committee_decided": pl.committee_decided,
            })
    return {"items": plans}


@router.put("/plans/{plan_id}/committee-fee")
def update_committee_fee(plan_id: int, body: dict, request: Request,
                         db: Session = Depends(get_db), user=Depends(committee_read)):
    """Update fee for a committee-decided plan. The Administrator enters the price the committee gives
    him (client, 2026-11-26 — the Committee role no longer has this screen)."""
    if user.role not in ("Admin", "Administrator"):
        raise HTTPException(403, "Only the Administrator can enter the festival price decided by the committee.")

    pl = db.get(PoojaPlan, plan_id)
    if not pl:
        raise HTTPException(404, "Plan not found")

    if not pl.committee_decided:
        raise HTTPException(400, "This plan is not committee-decided. Use Pooja Master to edit fixed prices.")

    fee = body.get("fee")
    if fee is None:
        raise HTTPException(400, "Fee is required.")
    amount = _whole_rupees(fee)
    if amount is None:                         # blank — a committee rate must be set
        raise HTTPException(422, "Enter a valid amount in whole rupees (minimum ₹1), or 0 for a free pooja.")
    pl.fee = amount
    db.commit()

    pooja = db.get(Pooja, pl.pooja_id)
    log_action(db, username=user.username, action="UPDATE", entity="CommitteeFee",
               detail=f"{pooja.name} / {pl.plan_name} → ₹{pl.fee}", ip=client_ip(request))

    return {
        "id": pl.id,
        "pooja_name": pooja.name if pooja else "",
        "plan_name": pl.plan_name,
        "fee": float(pl.fee) if pl.fee is not None else 0,
        "committee_decided": pl.committee_decided,
    }
