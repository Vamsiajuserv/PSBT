"""Role & Access management — roles + module-level permissions (doc §Role & Access)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Role, User
from ..schemas import RoleUpdateIn
from ..security import require_admin, RequireModule, log_action, client_ip, FIXED_ROLES, ADMIN_ROLES
from ..helpers import fmt_ist_datetime

router = APIRouter(prefix="/api/roles", tags=["roles"])
read = RequireModule("Users")

# Display module catalog for the Role & Access screen (key, label, description).
# IMPORTANT: keys MUST equal the enforcement names in security.MODULES so that what
# the UI stores in user.modules / role.modules actually satisfies RequireModule(...).
MODULE_CATALOG = [
    ("Devotees", "Devotee Management", "Manage devotee records and profiles"),
    ("Sevas", "Seva & Pooja Catalogue", "Manage sevas, poojas and plans"),
    ("Bookings", "Pooja Bookings & Schedule", "Manage bookings, tickets and poojari schedule"),
    ("Donations", "Donation Management", "Manage donations and donation master"),
    ("Hundi", "Hundi Management", "Manage hundi collections and verification"),
    ("Auction", "Auction Management", "Manage auctions and bidding"),
    ("Annadanam", "Annadanam Management", "Manage annadanam services"),
    ("Counter", "Counter & Other Sales", "Counter operations and other material sales"),
    ("Stores", "Stores & Inventory", "Tagged items, store locations and stock register"),
    ("Reports", "Reports & Daily Closing", "View reports and daily closing"),
    # (2026-12-08) Users / Roles / Settings and Backup are Administrator-only screens, so these
    # two ticks are labelled for what they really give. Keys unchanged — stored data still works.
    ("Users", "Users, Roles & Settings (Administrator only)",
     "Only the Administrator manages users, roles and settings — this tick opens no screen for other roles"),
    ("Audit", "Audit Trail", "View the audit trail"),
]
ALL_KEYS = [m[0] for m in MODULE_CATALOG]


def _mods(role: Role):
    return [m for m in (role.modules or "").split(",") if m]


# Role name → role code, for the canonical module sets in migrate._ROLE_CANON
ROLE_CODES = {"Administrator": "ADMINISTRATOR", "Counter Staff": "COUNTER_STAFF", "Poojari": "POOJARI",
              "Accountant": "ACCOUNTANT", "Committee": "COMMITTEE", "Store Manager": "STORES_OFFICER",
              "Officer": "OFFICER"}


def role_modules(db, role_name: str) -> str:
    """The modules a login of this role holds — the role's own list (2026-12-11: access comes from the
    role only, there are no per-user ticks). Falls back to the built-in defaults if the row is missing."""
    from ..migrate import _ROLE_CANON
    if role_name in ADMIN_ROLES:
        return ",".join(_ROLE_CANON["ADMINISTRATOR"])        # the Administrator always has everything
    r = db.query(Role).filter(Role.name == role_name).first()
    if r is not None:
        return ",".join(_mods(r))
    return ",".join(_ROLE_CANON.get(ROLE_CODES.get(role_name, ""), []))


def _fixed(q):
    return q.filter(Role.name.in_(FIXED_ROLES))


def _assigned_count(db, role: Role):
    return db.query(func.count(User.id)).filter(User.role == role.name).scalar() or 0


def _role_dict(db, r: Role, detail=False):
    d = {"id": r.id, "code": r.code, "name": r.name, "description": r.description,
         "modules": _mods(r), "active": r.active, "assigned_users": _assigned_count(db, r),
         "full_access": r.name in ADMIN_ROLES,
         "no_login": r.name == "Officer",      # shown for clarity: named on records, never signs in (2026-12-12)
         "created_by": r.created_by, "updated_by": r.updated_by,
         "created_at": fmt_ist_datetime(r.created_at) if r.created_at else None,
         "updated_at": fmt_ist_datetime(r.updated_at) if r.updated_at else None}
    if detail:
        users = db.query(User).filter(User.role == r.name).order_by(User.id.desc()).all()
        d["users"] = [{"id": u.id, "name": u.name, "name_te": u.name_te, "email": u.email, "mobile": u.mobile,
                       "status": "Active" if u.is_active else "Inactive"} for u in users]
    return d


@router.get("/catalog")
def catalog(user=Depends(read)):
    return {"modules": [{"key": k, "label": l, "description": desc} for k, l, desc in MODULE_CATALOG]}


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(read)):
    total = _fixed(db.query(func.count(Role.id))).scalar() or 0
    assigned = db.query(func.count(User.id)).filter(User.role.in_(FIXED_ROLES)).scalar() or 0
    return {"total": total, "active": total, "inactive": 0, "assigned_users": assigned}


@router.get("")
def list_roles(db: Session = Depends(get_db), user=Depends(read)):
    """The six fixed roles, in a set order (2026-12-11: no custom roles)."""
    rows = sorted(_fixed(db.query(Role)).all(), key=lambda r: FIXED_ROLES.index(r.name))
    return {"items": [_role_dict(db, r) for r in rows]}


@router.get("/{rid}")
def get_role(rid: int, db: Session = Depends(get_db), user=Depends(read)):
    r = db.get(Role, rid)
    if not r or r.name not in FIXED_ROLES:
        raise HTTPException(404, "Role not found")
    return _role_dict(db, r, detail=True)


# (2026-12-11) No "create role": what each role may CHANGE is fixed in code, so a role added on screen
# could only ever look. The six roles are fixed; their module ticks (what they SEE) are edited here.


@router.put("/{rid}")
def update_role(rid: int, body: RoleUpdateIn, request: Request, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Change what a role sees (its modules). The role itself is fixed: it cannot be renamed or
    switched off, and the Administrator always has full access (2026-12-11)."""
    r = db.get(Role, rid)
    if not r or r.name not in FIXED_ROLES:
        raise HTTPException(404, "Role not found")
    if body.name is not None and body.name.strip() != r.name:
        raise HTTPException(422, "The roles are fixed — a role cannot be renamed.")
    if body.active is False:
        raise HTTPException(422, "The roles are fixed — a role cannot be switched off.")
    if r.name in ADMIN_ROLES and body.modules is not None:
        raise HTTPException(422, "The Administrator always has full access — its modules cannot be changed.")
    if r.name == "Officer" and body.modules:
        raise HTTPException(422, "Officers have no login — the Officer role cannot be given modules.")
    if body.modules is not None:
        r.modules = ",".join([m for m in body.modules if m in ALL_KEYS])
        # Access is enforced from user.modules — propagate the role's new module set
        # to every user holding this role, or the matrix edit would change nothing.
        from ..models import User
        for u in db.query(User).filter(User.role == r.name).all():
            u.modules = r.modules
    if body.description is not None:
        r.description = body.description
    r.updated_by = admin.username
    db.commit(); db.refresh(r)
    log_action(db, username=admin.username, action="UPDATE", entity="Role", detail=r.name, ip=client_ip(request))
    return _role_dict(db, r, detail=True)
