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


def _add_plan(pl: dict) -> PoojaPlan:
    plan_name = (pl.get("plan_name") or "").strip()
    if not plan_name:
        raise HTTPException(400, "Plan name is required")
    # Safely convert fee and validity_value
    fee = _whole_rupees(pl.get("fee"))
    validity_value = None
    if pl.get("validity_value") not in (None, ""):
        try:
            validity_value = int(pl["validity_value"])
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid validity_value - must be an integer")
    return PoojaPlan(
        plan_name=plan_name, frequency=pl.get("frequency"),
        fee=fee,
        committee_decided=bool(pl.get("committee_decided")),
        duration_days=pl.get("duration_days"),
        validity_type=pl.get("validity_type"),
        validity_value=validity_value,
        validity_unit=pl.get("validity_unit"),
        tithi_type=pl.get("tithi_type"),
        time_slots=_clean_slots(pl.get("time_slots")),
        active=pl.get("active", True))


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
    want = bool(body["active"])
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
    # Validate required name field
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Pooja name is required")
    # Use atomic counter to avoid duplicate code issues after deletions
    max_id = db.query(func.max(Pooja.id)).scalar() or 0
    seq = next_code_seq(db, "pooja", max_id)
    code = body.get("code") or gen_code("PJ", seq, 3)
    p = Pooja(code=code, name=name, name_te=body.get("name_te"),
              category=body.get("category", "Daily"), description=body.get("description"),
              docs_required=body.get("docs_required"),
              materials=body.get("materials"), materials_by=body.get("materials_by", "temple"),
              active=body.get("active", True))
    for pl in body.get("plans", []):
        p.plans.append(_add_plan(pl))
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
    for f in ("name", "name_te", "category", "description", "docs_required", "materials", "materials_by"):
        if f in body:
            setattr(p, f, body[f] if body[f] is not None else None)
    if "active" in body:
        p.active = bool(body["active"])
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
                pl.frequency = item["frequency"]
            if "committee_decided" in item:
                pl.committee_decided = bool(item["committee_decided"])
            if "fee" in item:
                pl.fee = _whole_rupees(item["fee"])
            for f in ("validity_type", "validity_unit", "tithi_type"):
                if f in item:
                    setattr(pl, f, item[f])
            if "time_slots" in item:
                pl.time_slots = _clean_slots(item["time_slots"])
            if "validity_value" in item:
                pl.validity_value = item["validity_value"] if item["validity_value"] not in ("", None) else None
            if "active" in item:
                pl.active = bool(item["active"])
        for name, pl in by_name.items():
            if name in seen:
                continue
            referenced = (db.query(Booking.id).filter(Booking.plan_id == pl.id).first() is not None
                          or db.query(Schedule.id).filter(Schedule.plan_id == pl.id).first() is not None)
            if referenced:
                pl.active = False   # keep booking history intact; hide from the catalogue
            else:
                p.plans.remove(pl)  # delete-orphan removes the row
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
        pl.frequency = body["frequency"]
    if "time_slots" in body:
        pl.time_slots = _clean_slots(body["time_slots"])
    if "active" in body:
        pl.active = bool(body["active"])
    # A festival pooja's price is its plan fee — never "Committee Decided" (2026-12-10)
    pj = db.get(Pooja, pl.pooja_id)
    if (("fee" in body or "committee_decided" in body) and pj is not None and pj.category == "Festival"
            and pl.active is not False and (pl.committee_decided or pl.fee is None)):
        db.rollback()
        raise HTTPException(422, ps.NO_PRICE)
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="PoojaPlan",
               detail=f"{pl.plan_name} → ₹{pl.fee}", ip=client_ip(request))
    return _plan_dict(pl)


@router.delete("/{pid}", status_code=204)
def delete_pooja(pid: int, request: Request, force: bool = False,
                 db: Session = Depends(get_db), user=Depends(require_admin)):
    p = db.get(Pooja, pid)
    if not p:
        raise HTTPException(404, "Pooja not found")
    # Bookings are financial history — a pooja they reference must never be
    # hard-deleted (the FK made this a silent 500 before — DEF-006).
    refs = db.query(func.count(Booking.id)).filter(Booking.pooja_id == pid).scalar() or 0
    if refs:
        if not force:
            raise HTTPException(409, f"Cannot delete — {refs} booking(s) reference this pooja. Mark it Inactive instead.")
        # Force delete: cascade delete all associated bookings (ADMIN ONLY - for test data cleanup)
        db.query(Booking).filter(Booking.pooja_id == pid).delete(synchronize_session=False)
        log_action(db, username=user.username, action="DELETE", entity="Booking",
                   detail=f"Force-deleted {refs} booking(s) for pooja {p.name}", ip=client_ip(request))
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
