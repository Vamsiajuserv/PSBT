"""Configurable masters — Auction Item, Hundi Item, Waste Material, Committee Member, Festival."""
import json
from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuctionItem, HundiItem, CommitteeMember, Festival, Pooja, WasteMaterial, WasteSale, WasteVendor
from ..security import RequireModule, RequireModuleOrRole, require_admin, log_action, client_ip
from ..helpers import ist_today
from ..almanac import DEFAULT_FESTIVALS
from .almanac import festival_almanac_day
from ..helpers import clean_mobile, clean_email  # mobile / email format (2026-11-26)


def _require_field(body: dict, field: str, max_len: int = 200) -> str:
    """Validate and return a required string field."""
    val = body.get(field)
    if val is None:
        raise HTTPException(422, "Name is required" if field == "name" else f"'{field}' is required")
    val = str(val).strip()
    if not val:
        raise HTTPException(422, "Name is required" if field == "name" else f"'{field}' cannot be empty")
    if len(val) > max_len:
        raise HTTPException(422, f"'{field}' cannot exceed {max_len} characters")
    return val


def _optional_field(body: dict, field: str, max_len: int = 500) -> str | None:
    """Validate and return an optional string field."""
    val = body.get(field)
    if val is None:
        return None
    val = str(val).strip()
    if len(val) > max_len:
        raise HTTPException(422, f"'{field}' cannot exceed {max_len} characters")
    return val if val else None


def _active(body: dict) -> bool:
    v = body.get("active", True)
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "0", "no", "inactive", "")
    return bool(v)


def _price(body: dict, field: str = "base_price") -> Decimal:
    """A money amount from a create/update body: blank = 0; text, negative or
    absurd values are refused (422) instead of failing in the database (500)."""
    v = body.get(field)
    if v in (None, ""):
        return Decimal("0")
    try:
        amt = Decimal(str(v).replace(",", "").strip())
    except Exception:
        raise HTTPException(422, "Base price must be a valid amount.")
    if not amt.is_finite():
        raise HTTPException(422, "Base price must be a valid amount.")
    if amt < 0:
        raise HTTPException(422, "Base price cannot be negative.")
    if amt >= Decimal("10000000000"):   # Numeric(12, 2) limit
        raise HTTPException(422, "Base price is too large.")
    return amt


def _unique_name(db, model, name: str, exclude_id: int | None = None):
    """Two catalogue items with the same name (any letter case) can't be told apart."""
    q = db.query(model).filter(func.lower(func.trim(model.name)) == name.strip().lower())
    if exclude_id:
        q = q.filter(model.id != exclude_id)
    if q.first():
        raise HTTPException(409, f"An item named '{name}' already exists.")


def _base_stats(db, model):
    total = db.query(func.count(model.id)).scalar() or 0
    active = db.query(func.count(model.id)).filter(model.active.is_(True)).scalar() or 0
    return {"total": total, "active": active, "inactive": total - active}


def _next_code(db, model, prefix, width=4):
    seq = (db.query(func.count(model.id)).scalar() or 0) + 1
    while db.query(model).filter(model.code == f"{prefix}{str(seq).zfill(width)}").first():
        seq += 1
    return f"{prefix}{str(seq).zfill(width)}"


# ── Auction Item Master ──────────────────────────────────────────────────────
auction_items_router = APIRouter(prefix="/api/auction-items", tags=["auction-items"])
ai_read = RequireModule("Auction")   # item-master edits are Administrator-only (require_admin)


def _ai(x: AuctionItem):
    return {"id": x.id, "code": x.code, "name": x.name, "category": x.category,
            "base_price": float(x.base_price or 0), "unit": x.unit, "description": x.description, "active": x.active}


@auction_items_router.get("/stats")
def ai_stats(db: Session = Depends(get_db), user=Depends(ai_read)):
    return _base_stats(db, AuctionItem)


@auction_items_router.get("")
def ai_list(q: str = "", status: str = "", db: Session = Depends(get_db), user=Depends(ai_read)):
    query = db.query(AuctionItem)
    if q:
        query = query.filter(or_(AuctionItem.name.ilike(f"%{q}%"), AuctionItem.code.ilike(f"%{q}%")))
    if status == "Active":
        query = query.filter(AuctionItem.active.is_(True))
    elif status == "Inactive":
        query = query.filter(AuctionItem.active.is_(False))
    return {"items": [_ai(x) for x in query.order_by(AuctionItem.id.desc()).all()]}


@auction_items_router.post("")
def ai_create(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    name = _require_field(body, "name", 160)
    _unique_name(db, AuctionItem, name)
    x = AuctionItem(code=_next_code(db, AuctionItem, "AITM-"), name=name, category=_optional_field(body, "category", 60),
                    base_price=_price(body), unit=_optional_field(body, "unit", 20),
                    description=_optional_field(body, "description"), active=_active(body))
    db.add(x); db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="CREATE", entity="AuctionItem", detail=x.name, ip=client_ip(request))
    return _ai(x)


@auction_items_router.put("/{iid}")
def ai_update(iid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(AuctionItem, iid)
    if not x:
        raise HTTPException(404, "Item not found")
    # Same checks as create — a raw setattr let an empty name or "abc" price through (500).
    if "name" in body:
        name = _require_field(body, "name", 160)
        if name.lower() != (x.name or "").strip().lower():   # existing duplicates stay editable
            _unique_name(db, AuctionItem, name, exclude_id=x.id)
        x.name = name
    if "category" in body:
        x.category = _optional_field(body, "category", 60)
    if "unit" in body:
        x.unit = _optional_field(body, "unit", 20)
    if "description" in body:
        x.description = _optional_field(body, "description")
    if "active" in body:
        x.active = _active(body)
    if "base_price" in body:
        x.base_price = _price(body)
    db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="UPDATE", entity="AuctionItem", detail=x.name, ip=client_ip(request))
    return _ai(x)


@auction_items_router.delete("/{iid}", status_code=204)
def ai_delete(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(AuctionItem, iid)
    if not x:
        raise HTTPException(404, "Item not found")
    log_action(db, username=user.username, action="DELETE", entity="AuctionItem", detail=x.name, ip=client_ip(request))
    db.delete(x); db.commit()


# ── Hundi Item Master ────────────────────────────────────────────────────────
hundi_items_router = APIRouter(prefix="/api/hundi-items", tags=["hundi-items"])
hi_read = RequireModule("Hundi")   # item-master edits are Administrator-only (require_admin)


def _hi(x: HundiItem):
    return {"id": x.id, "code": x.code, "name": x.name, "item_type": x.item_type,
            "unit": x.unit, "description": x.description, "active": x.active}


@hundi_items_router.get("/stats")
def hi_stats(db: Session = Depends(get_db), user=Depends(hi_read)):
    return _base_stats(db, HundiItem)


@hundi_items_router.get("")
def hi_list(q: str = "", status: str = "", db: Session = Depends(get_db), user=Depends(hi_read)):
    query = db.query(HundiItem)
    if q:
        query = query.filter(or_(HundiItem.name.ilike(f"%{q}%"), HundiItem.code.ilike(f"%{q}%")))
    if status == "Active":
        query = query.filter(HundiItem.active.is_(True))
    elif status == "Inactive":
        query = query.filter(HundiItem.active.is_(False))
    return {"items": [_hi(x) for x in query.order_by(HundiItem.id.desc()).all()]}


@hundi_items_router.post("")
def hi_create(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    name = _require_field(body, "name", 160)
    _unique_name(db, HundiItem, name)
    x = HundiItem(code=_next_code(db, HundiItem, "HITM-"), name=name, item_type=_optional_field(body, "item_type", 40),
                  unit=_optional_field(body, "unit", 20), description=_optional_field(body, "description"), active=_active(body))
    db.add(x); db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="CREATE", entity="HundiItem", detail=x.name, ip=client_ip(request))
    return _hi(x)


@hundi_items_router.put("/{iid}")
def hi_update(iid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(HundiItem, iid)
    if not x:
        raise HTTPException(404, "Item not found")
    if "name" in body:
        name = _require_field(body, "name", 160)
        if name.lower() != (x.name or "").strip().lower():
            _unique_name(db, HundiItem, name, exclude_id=x.id)
        x.name = name
    if "item_type" in body:
        x.item_type = _optional_field(body, "item_type", 40)
    if "unit" in body:
        x.unit = _optional_field(body, "unit", 20)
    if "description" in body:
        x.description = _optional_field(body, "description")
    if "active" in body:
        x.active = _active(body)
    db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="UPDATE", entity="HundiItem", detail=x.name, ip=client_ip(request))
    return _hi(x)


@hundi_items_router.delete("/{iid}", status_code=204)
def hi_delete(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(HundiItem, iid)
    if not x:
        raise HTTPException(404, "Item not found")
    log_action(db, username=user.username, action="DELETE", entity="HundiItem", detail=x.name, ip=client_ip(request))
    db.delete(x); db.commit()


# ── Committee Member Master ──────────────────────────────────────────────────
committee_router = APIRouter(prefix="/api/committee", tags=["committee"])
cm_read = RequireModule("Hundi")   # committee-master edits are Administrator-only (require_admin)


def _cm(x: CommitteeMember):
    return {"id": x.id, "code": x.code, "name": x.name, "name_te": x.name_te, "designation": x.designation,
            "phone": x.phone, "email": x.email, "active": x.active}


@committee_router.get("/stats")
def cm_stats(db: Session = Depends(get_db), user=Depends(cm_read)):
    return _base_stats(db, CommitteeMember)


@committee_router.get("")
def cm_list(q: str = "", status: str = "", db: Session = Depends(get_db), user=Depends(cm_read)):
    query = db.query(CommitteeMember)
    if q:
        query = query.filter(or_(CommitteeMember.name.ilike(f"%{q}%"), CommitteeMember.code.ilike(f"%{q}%"),
                                 CommitteeMember.phone.ilike(f"%{q}%")))
    if status == "Active":
        query = query.filter(CommitteeMember.active.is_(True))
    elif status == "Inactive":
        query = query.filter(CommitteeMember.active.is_(False))
    return {"items": [_cm(x) for x in query.order_by(CommitteeMember.id.desc()).all()]}


def _cm_name(body: dict) -> str:
    """A member's name: required, letters only (the screen's rule, FORM-RULES 2026-12-09)."""
    name = _require_field(body, "name", 120)
    if any(ch.isdigit() for ch in name):
        raise HTTPException(422, "Name cannot contain numbers")
    if len(name) < 2:
        raise HTTPException(422, "Name must be at least 2 characters")
    return name


@committee_router.post("")
def cm_create(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    name = _cm_name(body)
    x = CommitteeMember(code=_next_code(db, CommitteeMember, "CM-"), name=name,
                        name_te=_optional_field(body, "name_te", 160),   # the form's Telugu name was dropped (2026-12-09)
                        designation=_optional_field(body, "designation", 60), phone=clean_mobile(_optional_field(body, "phone", 20)),
                        email=clean_email(_optional_field(body, "email", 100)), active=_active(body))
    db.add(x); db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="CREATE", entity="CommitteeMember", detail=x.name, ip=client_ip(request))
    return _cm(x)


@committee_router.put("/{iid}")
def cm_update(iid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(CommitteeMember, iid)
    if not x:
        raise HTTPException(404, "Member not found")
    if "name" in body:
        x.name = _cm_name(body)
    if "name_te" in body:
        x.name_te = _optional_field(body, "name_te", 160)
    if "designation" in body:
        x.designation = _optional_field(body, "designation", 60)
    if "phone" in body:
        x.phone = clean_mobile(_optional_field(body, "phone", 20))
    if "email" in body:
        x.email = clean_email(_optional_field(body, "email", 100))
    if "active" in body:
        x.active = _active(body)
    db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="UPDATE", entity="CommitteeMember", detail=x.name, ip=client_ip(request))
    return _cm(x)


@committee_router.delete("/{iid}", status_code=204)
def cm_delete(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(CommitteeMember, iid)
    if not x:
        raise HTTPException(404, "Member not found")
    log_action(db, username=user.username, action="DELETE", entity="CommitteeMember", detail=x.name, ip=client_ip(request))
    db.delete(x); db.commit()


# ── Waste Material Master ────────────────────────────────────────────────────
waste_materials_router = APIRouter(prefix="/api/waste-materials", tags=["waste-materials"])
wm_read = RequireModuleOrRole("Counter", roles=("Committee",))   # same gate as Other Sales; edits are Administrator-only


def _wm(x: WasteMaterial):
    return {"id": x.id, "code": x.code, "name": x.name, "name_te": x.name_te, "unit": x.unit,
            "default_rate": float(x.default_rate) if x.default_rate is not None else None,
            "description": x.description, "active": x.active}


def _wm_rate(body: dict):
    v = body.get("default_rate")
    if v in (None, ""):
        return None
    try:
        rate = Decimal(str(v))
    except Exception:
        raise HTTPException(422, "Invalid default rate")
    if not rate.is_finite():
        raise HTTPException(422, "Invalid default rate")
    if rate < 0:
        raise HTTPException(422, "Default rate cannot be negative")
    if rate >= Decimal("10000000000"):   # Numeric(12, 2) limit
        raise HTTPException(422, "Default rate is too large")
    return rate


def _wm_unique(db, name: str, exclude_id: int | None = None):
    q = db.query(WasteMaterial).filter(func.lower(WasteMaterial.name) == name.lower())
    if exclude_id:
        q = q.filter(WasteMaterial.id != exclude_id)
    if q.first():
        raise HTTPException(409, f"Material '{name}' already exists")


def _wm_has_sales(db, name: str) -> bool:
    return db.query(WasteSale.id).filter(func.lower(func.trim(WasteSale.material)) == name.strip().lower()).first() is not None


def _wm_sync_vendors(db, old: str, new: str | None):
    """Keep vendor material lists in step with the master: rename (new) or drop (None)."""
    for v in db.query(WasteVendor).filter(WasteVendor.material_types.ilike(f"%{old}%")):
        names = [n.strip() for n in (v.material_types or "").split(",") if n.strip()]
        if not any(n.lower() == old.lower() for n in names):
            continue
        out = []
        for n in names:
            n = (new if n.lower() == old.lower() else n)
            if n and n.lower() not in {x.lower() for x in out}:
                out.append(n)
        v.material_types = ", ".join(out) or None


@waste_materials_router.get("/stats")
def wm_stats(db: Session = Depends(get_db), user=Depends(wm_read)):
    return _base_stats(db, WasteMaterial)


@waste_materials_router.get("")
def wm_list(q: str = "", status: str = "", db: Session = Depends(get_db), user=Depends(wm_read)):
    query = db.query(WasteMaterial)
    if q:
        query = query.filter(or_(WasteMaterial.name.ilike(f"%{q}%"), WasteMaterial.code.ilike(f"%{q}%"),
                                 WasteMaterial.name_te.ilike(f"%{q}%")))
    if status == "Active":
        query = query.filter(WasteMaterial.active.is_(True))
    elif status == "Inactive":
        query = query.filter(WasteMaterial.active.is_(False))
    return {"items": [_wm(x) for x in query.order_by(WasteMaterial.id.desc()).all()]}


@waste_materials_router.post("")
def wm_create(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    name = _require_field(body, "name", 120)
    _wm_unique(db, name)
    x = WasteMaterial(code=_next_code(db, WasteMaterial, "WMAT-"), name=name,
                      name_te=_optional_field(body, "name_te", 160),
                      unit=_optional_field(body, "unit", 20) or "Kilogram (kg)",
                      default_rate=_wm_rate(body), description=_optional_field(body, "description"),
                      active=body.get("active", True))
    db.add(x); db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="CREATE", entity="WasteMaterial", detail=x.name, ip=client_ip(request))
    return _wm(x)


@waste_materials_router.put("/{iid}")
def wm_update(iid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(WasteMaterial, iid)
    if not x:
        raise HTTPException(404, "Material not found")
    if "name" in body:
        name = _require_field(body, "name", 120)
        _wm_unique(db, name, exclude_id=x.id)
        # Sales store the material name, so renaming one with sales would detach that
        # history (filter + delete guard). Case-only fixes are still allowed.
        if name.lower() != x.name.lower() and _wm_has_sales(db, x.name):
            raise HTTPException(409, "This material has recorded sales and cannot be renamed. "
                                     "Add a new material and mark this one Inactive instead.")
        if name != x.name:
            _wm_sync_vendors(db, x.name, name)
        x.name = name
    if "name_te" in body:
        x.name_te = _optional_field(body, "name_te", 160)
    if "unit" in body:
        x.unit = _optional_field(body, "unit", 20) or "Kilogram (kg)"
    if "default_rate" in body:
        x.default_rate = _wm_rate(body)
    if "description" in body:
        x.description = _optional_field(body, "description")
    if "active" in body:
        x.active = bool(body["active"])
    db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="UPDATE", entity="WasteMaterial", detail=x.name, ip=client_ip(request))
    return _wm(x)


@waste_materials_router.delete("/{iid}", status_code=204)
def wm_delete(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(WasteMaterial, iid)
    if not x:
        raise HTTPException(404, "Material not found")
    # Sales store the material name; deleting a material that has sales would orphan
    # them from the filter. Deactivate it instead so history stays consistent.
    if _wm_has_sales(db, x.name):
        raise HTTPException(409, "This material has recorded sales and cannot be deleted. Mark it Inactive instead.")
    log_action(db, username=user.username, action="DELETE", entity="WasteMaterial", detail=x.name, ip=client_ip(request))
    _wm_sync_vendors(db, x.name, None)
    db.delete(x); db.commit()


# ── Festival Master ──────────────────────────────────────────────────────────
festivals_router = APIRouter(prefix="/api/festivals", tags=["festivals"])
# Allow Counter module for read (needed for Counter billing page - festival pricing)
fe_read = RequireModule("Bookings", "Counter")


def _pooja_names(db, ids_csv):
    ids = [int(i) for i in (ids_csv or "").split(",") if i.strip().isdigit()]
    if not ids:
        return []
    rows = db.query(Pooja).filter(Pooja.id.in_(ids)).all()
    return [{"id": p.id, "name": p.name} for p in rows]


def _almanac_code(body: dict):
    """Validated festival link from a create/update body ('' / None clears it)."""
    code = (body.get("almanac_code") or "").strip() or None
    if code and code not in {r.code for r in DEFAULT_FESTIVALS}:
        raise HTTPException(400, "Unknown almanac festival")
    return code


def _fe_date(v):
    """A festival date from the body ('' / None = no date)."""
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        raise HTTPException(422, "Invalid date format. Use YYYY-MM-DD")


def _fe_check_dates(start, end):
    if start and end and end < start:
        raise HTTPException(422, "Start date cannot be after end date.")


def _fe(db, x: Festival):
    # Linked festivals carry their almanac day; almanac_ok is False when the
    # entry's dates do not contain it (e.g. dates copied from last year).
    day = festival_almanac_day(db, x.almanac_code, x.start_date or ist_today())
    in_window = bool(day and x.start_date and x.start_date <= day.event_date <= (x.end_date or x.start_date))
    return {"id": x.id, "code": x.code, "name": x.name,
            "start_date": str(x.start_date) if x.start_date else None,
            "end_date": str(x.end_date) if x.end_date else None,
            "pooja_ids": [int(i) for i in (x.pooja_ids or "").split(",") if i.strip().isdigit()],
            "poojas": _pooja_names(db, x.pooja_ids),
            "status": x.status, "description": x.description,
            "plan_fees": (json.loads(x.plan_fees) if x.plan_fees else {}),
            "almanac_code": x.almanac_code,
            "almanac_date": str(day.event_date) if day else None,
            "almanac_name": day.name if day else None,
            "almanac_provisional": bool(day and day.status != "PUBLISHED"),
            "almanac_ok": (in_window if x.almanac_code else None)}


@festivals_router.get("/stats")
def fe_stats(db: Session = Depends(get_db), user=Depends(fe_read)):
    today = date.today()
    total = db.query(func.count(Festival.id)).scalar() or 0
    active = db.query(func.count(Festival.id)).filter(Festival.status == "Active").scalar() or 0
    upcoming = db.query(func.count(Festival.id)).filter(Festival.start_date >= today).scalar() or 0
    return {"total": total, "active": active, "inactive": total - active, "upcoming": upcoming}


@festivals_router.get("")
def fe_list(q: str = "", status: str = "", db: Session = Depends(get_db), user=Depends(fe_read)):
    query = db.query(Festival)
    if q:
        query = query.filter(or_(Festival.name.ilike(f"%{q}%"), Festival.code.ilike(f"%{q}%")))
    if status:
        query = query.filter(Festival.status == status)
    return {"items": [_fe(db, x) for x in query.order_by(Festival.start_date.desc(), Festival.id.desc()).all()]}


@festivals_router.post("")
def fe_create(body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    # Validate required name field
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(422, "Festival name is required")
    if len(name) > 160:
        raise HTTPException(422, "'name' cannot exceed 160 characters")
    start_date, end_date = _fe_date(body.get("start_date")), _fe_date(body.get("end_date"))
    if not start_date:
        raise HTTPException(422, "Select the start date.")   # required on the form too (FORM-RULES 2026-12-09)
    _fe_check_dates(start_date, end_date)
    # Safely convert pooja_ids to integers
    try:
        ids = ",".join(str(int(i)) for i in body.get("pooja_ids", []))
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid pooja_ids - must be integers")
    x = Festival(code=_next_code(db, Festival, "FEST-"), name=name, almanac_code=_almanac_code(body),
                 start_date=start_date, end_date=end_date,
                 pooja_ids=ids, status=body.get("status", "Active"), description=body.get("description"),
                 plan_fees=(json.dumps(body["plan_fees"]) if body.get("plan_fees") else None))
    db.add(x); db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="CREATE", entity="Festival", detail=x.name, ip=client_ip(request))
    return _fe(db, x)


@festivals_router.put("/{iid}")
def fe_update(iid: int, body: dict, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(Festival, iid)
    if not x:
        raise HTTPException(404, "Festival not found")
    if "name" in body:
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(422, "Festival name is required")
        if len(name) > 160:
            raise HTTPException(422, "'name' cannot exceed 160 characters")
        x.name = name
    for k in ("status", "description"):
        if k in body:
            setattr(x, k, body[k])
    start_date = _fe_date(body["start_date"]) if "start_date" in body else x.start_date
    end_date = _fe_date(body["end_date"]) if "end_date" in body else x.end_date
    _fe_check_dates(start_date, end_date)
    x.start_date, x.end_date = start_date, end_date
    if "pooja_ids" in body:
        try:
            x.pooja_ids = ",".join(str(int(i)) for i in body["pooja_ids"])
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid pooja_ids - must be integers")
    if "plan_fees" in body:
        x.plan_fees = json.dumps(body["plan_fees"]) if body["plan_fees"] else None
    if "almanac_code" in body:
        x.almanac_code = _almanac_code(body)
    db.commit(); db.refresh(x)
    log_action(db, username=user.username, action="UPDATE", entity="Festival", detail=x.name, ip=client_ip(request))
    return _fe(db, x)


@festivals_router.delete("/{iid}", status_code=204)
def fe_delete(iid: int, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    x = db.get(Festival, iid)
    if not x:
        raise HTTPException(404, "Festival not found")
    log_action(db, username=user.username, action="DELETE", entity="Festival", detail=x.name, ip=client_ip(request))
    db.delete(x); db.commit()
