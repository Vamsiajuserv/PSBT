"""Staff user & role management — Admin only."""
from datetime import datetime, timezone
import re
import secrets
import unicodedata
import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Setting, Poojari, AuditLog
from ..schemas import UserCreate, UserUpdate, UserOut
from ..security import hash_password, require_admin, log_action, client_ip, MODULES, ADMIN_ROLES, FIXED_ROLES
from ..helpers import clean_mobile, clean_text  # mobile / email format (2026-11-26); text rule (QA 2026-12-13)
from ..committee import sync_member_for_user, retire_member_of_deleted_user
from ..officers import OFFICER_ROLE, check_officer_user, sync_officer_for_user, retire_officer_of_deleted_user
from .roles import role_modules
from sqlalchemy import func, or_, and_

router = APIRouter(prefix="/api/users", tags=["users"])
# Designations offered for a Committee login; any other title can be typed (2026-12-11)
DESIGNATIONS = ["Chairman", "Vice Chairman", "Secretary", "Joint Secretary", "Treasurer", "Trustee", "Member"]


@router.get("/meta")
def meta(db: Session = Depends(get_db), user=Depends(require_admin)):
    """The fixed roles (2026-12-11: no custom roles; Officer added 2026-12-12) and the designation suggestions."""
    return {"roles": list(FIXED_ROLES), "modules": MODULES, "designations": DESIGNATIONS}


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(require_admin)):
    total = db.query(func.count(User.id)).scalar() or 0
    active = db.query(func.count(User.id)).filter(User.is_active.is_(True)).scalar() or 0
    return {"total": total, "active": active, "inactive": total - active, "roles": len(FIXED_ROLES)}


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), user=Depends(require_admin)):
    return db.query(User).order_by(User.id.desc()).all()


@router.get("/{uid}/totp")
def totp_setup(uid: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """2FA enrollment info — the secret / otpauth URI the user must add to their
    authenticator app. Without surfacing this, enabling 2FA silently locks the
    user out (a secret existed server-side that nobody had ever seen)."""
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    if not u.twofa_enabled:
        raise HTTPException(409, "2FA is not enabled for this user")
    if not u.totp_secret:
        u.totp_secret = pyotp.random_base32()
        db.commit()
    uri = pyotp.totp.TOTP(u.totp_secret).provisioning_uri(name=u.username, issuer_name="PSBT Temple")
    return {"secret": u.totp_secret, "otpauth_uri": uri}


def _check_name(name: str | None) -> str:
    """The user form's name rule, kept on the server (FORM-RULES 2026-12-09): letters, 2–120."""
    name = " ".join((name or "").split())   # extra spaces dropped ("Venkata   Rao")
    if not name:
        raise HTTPException(422, "Name is required")
    if any(ch.isdigit() for ch in name):
        raise HTTPException(422, "Name cannot contain numbers")
    # Letters (English or Telugu), spaces and . ' ( ) - only — the screen's rule (QA 2026-12-13, 1-8)
    if any(not (unicodedata.category(ch)[0] in "LM" or ch in " .'()-") for ch in name):
        raise HTTPException(422, "The name can have only letters, spaces and . ' ( ) -")
    if len(name) < 2:
        raise HTTPException(422, "Name must be at least 2 characters")
    if len(name) > 120:
        raise HTTPException(422, "The name can be at most 120 letters.")
    return name


# The word a login ID starts with when the name has no English letters (QA 2026-12-13, 1-8)
_ROLE_WORD = {"Administrator": "admin", "Admin": "admin", "Counter Staff": "counter", "Poojari": "poojari",
              "Accountant": "accounts", "Committee": "committee", "Store Manager": "stores",
              OFFICER_ROLE: "officer"}


def _login_id_taken(db: Session, cand: str) -> bool:
    """True when this login ID is in use or EVER was (QA 2026-12-13, 1-8): a deleted user's ID handed to a new
    person made old records and audit rows name the wrong person. Checked in any letter case against
      - every user's username and Employee ID (a typed login name may be either — auth.find_login);
      - the audit trail: anyone who ever did something under that name, and every user ever created or
        deleted (their CREATE / DELETE rows name the ID). The audit trail is never purged."""
    lk = cand.lower()
    if db.query(User.id).filter(or_(func.lower(User.username) == lk, func.lower(User.employee_id) == lk)).first():
        return True
    return db.query(AuditLog.id).filter(or_(
        and_(func.lower(AuditLog.username) == lk, AuditLog.status == "SUCCESS"),
        and_(AuditLog.entity == "User", AuditLog.action.in_(("CREATE", "DELETE")),
             or_(func.lower(AuditLog.detail) == lk,
                 func.lower(AuditLog.detail).startswith(lk + " (", autoescape=True))),
    )).first() is not None


def login_id_base(name: str, role: str) -> str:
    """ASCII-only base of a login ID: lower-case English letters and digits, '.' '_' '-' kept between them.
    Empty when the name has no English letters (the caller then uses the role's word)."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9._-]", "", s)          # spaces and symbols dropped ("QA <b>x</b>" -> "qabxb")
    s = re.sub(r"[._-]{2,}", "-", s).strip("._-")
    return s if re.search(r"[a-z]", s) else ""


def _new_login_id(db: Session, name: str, role: str) -> str:
    officer = role == OFFICER_ROLE
    base = login_id_base(name, role)
    if base:
        base = (("officer-" if officer else "") + base)[:50]   # the column holds 60: room for the counter
        cand, n = base, 1
    else:
        base = _ROLE_WORD.get(role, "user")
        cand, n = f"{base}1", 2
    while _login_id_taken(db, cand):
        cand = f"{base}{n}"
        n += 1
    return cand


def _check_role(role: str | None) -> str:
    """A login holds one of the six fixed roles (2026-12-11) — never a typed or custom role."""
    role = (role or "").strip()
    if role not in FIXED_ROLES:
        raise HTTPException(422, "Choose one of the roles: " + ", ".join(FIXED_ROLES) + ".")
    return role


def _check_designation(role: str, designation: str | None) -> str | None:
    """Only a Committee login has a designation: picked from the list or typed, at most 60 letters."""
    if role != "Committee":
        return None
    d = " ".join((designation or "").split())
    if len(d) > 60:
        raise HTTPException(422, "The designation can be at most 60 letters.")
    if any(ch.isdigit() for ch in d):
        raise HTTPException(422, "The designation cannot contain numbers.")
    return d or None


def _committee_name_free(db: Session, role: str, name: str, active: bool, user_id: int | None = None) -> None:
    """Two active Committee logins never share a full name, so the "who approves" list is never
    ambiguous (2026-12-11). 409 otherwise."""
    if role != "Committee" or not active:
        return
    q = db.query(User).filter(User.role == "Committee", User.is_active.is_(True),
                              func.lower(User.name) == name.strip().lower())
    if user_id:
        q = q.filter(User.id != user_id)
    if q.first():
        raise HTTPException(409, f"An active committee member named {name} already exists — "
                                 "add something to tell them apart (e.g. an initial).")


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, request: Request,
                db: Session = Depends(get_db), admin=Depends(require_admin)):
    body.name = _check_name(body.name)
    # Fall back to the configured Default New-User Role when none is chosen.
    role = body.role
    if not role:
        dr = db.query(Setting).filter(Setting.skey == "default_role").first()
        role = dr.svalue if dr else "Counter Staff"
    role = _check_role(role)
    officer = role == OFFICER_ROLE      # no login (2026-12-12): no password, e-mail or 2FA; mobile optional
    if officer:
        body.email, body.twofa_enabled = None, False
        body.password = secrets.token_urlsafe(24)    # never told to anyone; the account cannot sign in anyway
    elif not body.password:
        raise HTTPException(422, "Enter a password (at least 6 characters, letters and numbers).")
    # The login ID is made from the name (QA 2026-12-13, 1-8): plain English letters and digits only
    # ("Ravi Kumar" -> "ravikumar"; accents dropped), never Telugu script or symbols; a name with no
    # English letters gets the role's word + a number ("counter1"). An officer's starts with "officer-" —
    # it is never used to sign in. An ID that ever existed is never handed out again (_login_id_taken).
    username = _new_login_id(db, body.name, role)
    # Check email uniqueness only if email is provided
    _check_email_free(db, body.email)
    mobile = clean_mobile(body.mobile)
    if not mobile and not officer:
        raise HTTPException(422, "Mobile number is required.")
    if officer:
        check_officer_user(db, body.name, body.is_active)
    designation = _check_designation(role, body.designation)
    _committee_name_free(db, role, body.name, body.is_active)
    emp = clean_text(body.employee_id, "Employee ID", max_len=40, required=False)
    if emp and db.query(User.id).filter(func.lower(User.employee_id) == emp.lower()).first():
        raise HTTPException(409, "This Employee ID is already used by another user.")
    # A login name may be typed as the username or the Employee ID (QA 2026-12-13, 1-5): never the same text
    if emp and db.query(User.id).filter(func.lower(User.username) == emp.lower()).first():
        raise HTTPException(409, "This Employee ID is another user's login ID — enter a different Employee ID.")
    body.name_te = clean_text(body.name_te, "Telugu name", max_len=160, required=False)
    if not emp:
        seq = (db.query(func.count(User.id)).scalar() or 0) + 1
        while db.query(User).filter(User.employee_id == f"EMP{seq:03d}").first():
            seq += 1
        emp = f"EMP{seq:03d}"
    poojari_id = _linked_poojari(db, role, body.poojari_id)
    # Access comes from the role only (2026-12-11: no per-user module ticks)
    u = User(
        poojari_id=poojari_id, designation=designation,
        name=body.name, name_te=body.name_te, username=username, email=body.email, mobile=mobile,
        employee_id=emp, role=role, is_active=body.is_active,
        modules=role_modules(db, role), password_hash=hash_password(body.password),
        twofa_enabled=body.twofa_enabled,
        totp_secret=pyotp.random_base32() if body.twofa_enabled else None,
        must_change_password=not officer,  # Force password change on first login (an officer never logs in)
    )
    db.add(u)
    db.flush()
    sync_member_for_user(db, u)   # a Committee login is its own committee member (2026-12-11)
    sync_officer_for_user(db, u)  # an Officer's row in the officers list (2026-12-12)
    db.commit()
    db.refresh(u)
    log_action(db, username=admin.username, action="CREATE", entity="User",
               detail=f"{u.username} ({u.role})", ip=client_ip(request))
    return u


def _email_holder(db: Session, email: str, user_id: int | None = None) -> User | None:
    """Another login with this address — in any letter case (the column is unique)."""
    q = db.query(User).filter(func.lower(User.email) == email.strip().lower())
    if user_id:
        q = q.filter(User.id != user_id)
    return q.first()


def _check_email_free(db: Session, email: str | None, user_id: int | None = None) -> None:
    """409 naming the login that already has this address, so the Administrator knows whom to fix."""
    if not email:
        return
    other = _email_holder(db, email, user_id)
    if other is not None:
        raise HTTPException(409, f"This email is already used by {other.name} ({other.username}) — enter another email or leave it empty.")


def _other_active_admins(db: Session, user_id: int) -> int:
    return (db.query(func.count(User.id))
            .filter(User.id != user_id, User.role.in_(ADMIN_ROLES), User.is_active.is_(True))
            .scalar() or 0)


def _linked_poojari(db: Session, role: str | None, poojari_id: int | None,
                    user_id: int | None = None, current: int | None = None) -> int | None:
    """Only a Poojari login is linked to a Poojari Master record (drives "My Poojas"),
    and it must be — an unlinked poojari has no queue of their own. A NEW link (2026-12-11) must be an
    active poojari that no other login holds; an existing link is kept as it is."""
    if role != "Poojari":
        return None
    if not poojari_id:
        raise HTTPException(422, "Select the Poojari Master record this login belongs to (Linked Poojari).")
    p = db.get(Poojari, poojari_id)
    if not p or p.deleted:
        raise HTTPException(404, "Linked poojari not found")
    if p.id != current:
        if not p.active:
            raise HTTPException(422, f"{p.name} is not active in the Poojari Master — choose an active poojari.")
        taken = db.query(User).filter(User.poojari_id == p.id)
        if user_id:
            taken = taken.filter(User.id != user_id)
        if taken.first():
            raise HTTPException(409, f"{p.name} already has a login.")
    return p.id


@router.put("/{uid}", response_model=UserOut)
def update_user(uid: int, body: UserUpdate, request: Request,
                db: Session = Depends(get_db), admin=Depends(require_admin)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_unset=True)
    # A NOT NULL switch sent as null means "no change" (QA 2026-12-13, 1-1: was a 500)
    for k in ("is_active", "twofa_enabled"):
        if k in data and data[k] is None:
            data.pop(k)
    if "name_te" in data:
        data["name_te"] = clean_text(data["name_te"], "Telugu name", max_len=160, required=False)
    data.pop("committee_member_id", None)   # automatic (2026-12-11)
    data.pop("modules", None)               # access comes from the role (2026-12-11)
    if "name" in data:
        data["name"] = _check_name(data["name"])
    if data.get("role") and data["role"] != u.role:
        data["role"] = _check_role(data["role"])
        if OFFICER_ROLE in (u.role, data["role"]):
            # an officer has no login and a login is not an officer — add a new user instead (2026-12-12)
            raise HTTPException(409, "An Officer has no login, so a user cannot be moved into or out of the "
                                     "Officer role — add a new user with the right role instead.")
    elif "role" in data:
        data.pop("role")
    if u.role == OFFICER_ROLE:            # no login: nothing to sign in with
        for k in ("password", "email", "twofa_enabled"):
            data.pop(k, None)
    # Never let an admin lock themselves (or everyone) out of user management.
    new_role = data.get("role") or u.role
    new_active = u.is_active if data.get("is_active") is None else data["is_active"]
    loses_admin = u.role in ADMIN_ROLES and u.is_active and (new_role not in ADMIN_ROLES or not new_active)
    if loses_admin:
        if u.id == getattr(admin, "id", None):
            raise HTTPException(409, "You cannot deactivate your own account or remove your own Administrator role.")
        if _other_active_admins(db, u.id) == 0:
            raise HTTPException(409, "At least one active Administrator must remain.")
    # Checked only when the address really changes (2026-12-11): an edit that only resets the password must
    # save even if an older login already shares this address in another letter case.
    if data.get("email") and data["email"].strip().lower() != (u.email or "").strip().lower():
        _check_email_free(db, data["email"], u.id)
    if "mobile" in data:
        data["mobile"] = clean_mobile(data["mobile"])
        if not data["mobile"] and u.role != OFFICER_ROLE:
            raise HTTPException(422, "Mobile number is required.")
    role_after = data.get("role") or u.role
    if role_after == OFFICER_ROLE:
        check_officer_user(db, data.get("name", u.name), new_active, u)
    if "designation" in data or "role" in data:
        data["designation"] = _check_designation(role_after, data.get("designation", u.designation))
    _committee_name_free(db, role_after, data.get("name", u.name), new_active, u.id)
    if "password" in data and data["password"]:
        u.password_hash = hash_password(data.pop("password"))
        u.must_change_password = True  # Force password change after admin reset
        # Naive UTC (the column has no time zone): an aware value would be shifted to the database's own zone
        # (an IST server stored it 5 h 30 m ahead and every new login looked older than the change — QA 2026-12-13)
        u.password_changed_at = datetime.now(timezone.utc).replace(tzinfo=None)  # Invalidates old sessions
    else:
        data.pop("password", None)
    if "role" in data:
        u.modules = role_modules(db, data["role"])   # a new role brings that role's access
    if "poojari_id" in data or "role" in data:
        u.poojari_id = _linked_poojari(db, role_after,
                                       data.pop("poojari_id") if "poojari_id" in data else u.poojari_id,
                                       u.id, u.poojari_id)
    if data.get("twofa_enabled") and not u.totp_secret:
        u.totp_secret = pyotp.random_base32()
    elif data.get("twofa_enabled") is False:
        # switched off (QA 2026-12-13, 1-7): the old secret goes, so switching it on again gives a new one
        # and a phone that still holds the old code can no longer sign in
        u.totp_secret = None
    for k, v in data.items():
        setattr(u, k, v)
    sync_member_for_user(db, u)   # name, mobile, designation, active → the committee record
    sync_officer_for_user(db, u)  # name, Telugu name, mobile, active → the officers record (2026-12-12)
    db.commit()
    db.refresh(u)
    log_action(db, username=admin.username, action="UPDATE", entity="User",
               detail=u.username, ip=client_ip(request))
    return u


@router.delete("/{uid}", status_code=204)
def delete_user(uid: int, request: Request,
                db: Session = Depends(get_db), admin=Depends(require_admin)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id:
        raise HTTPException(400, "You cannot delete your own account")
    if u.role in ADMIN_ROLES and u.is_active and _other_active_admins(db, u.id) == 0:
        raise HTTPException(409, "At least one active Administrator must remain.")
    log_action(db, username=admin.username, action="DELETE", entity="User",
               detail=u.username, ip=client_ip(request))
    retire_member_of_deleted_user(db, u)   # old records keep the member's name
    retire_officer_of_deleted_user(db, u)  # … and the officer's (2026-12-12)
    db.delete(u)
    db.commit()
