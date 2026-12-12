"""Officers (client rule 2026-12-11; users of the Officer role since 2026-12-12).

The officer is the temple officer who is present at a hundi count and who receives the items and
conducts an auction. An officer is added in User Management like any user, with the role "Officer"
(user, 2026-12-12 — the separate Officers tab went), but has NO login: no username / password is asked,
the login screen and every API refuse the account, and the role has no modules (Role & Access shows it
for clarity). Each Officer user keeps a row in the `officers` table in step (name, Telugu name, mobile,
active) — the Hundi count's and the auction's "Officer" are picked from the active rows, required,
never typed, and only recorded for audit (by name; an auction also keeps the row's id). The officer
approves nothing and gets no alerts. A deleted or switched-off Officer user's row is switched off, never
deleted, so the records keep the name; a name already on records cannot be changed.
"""
from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import Officer, Auction, HundiCollection, User

OFFICER_ROLE = "Officer"


def active_officers(db: Session) -> list[dict]:
    """The active officers, for the "Officer" pickers."""
    rows = db.query(Officer).filter(Officer.active.is_(True)).order_by(Officer.name).all()
    return [{"id": o.id, "name": o.name, "name_te": o.name_te} for o in rows]


def pick_officer(db: Session, officer_id, name: str | None = None, *, missing: str) -> Officer:
    """The chosen officer: an active one from the Officers list. `name` is the fallback for older
    screens that sent the name only. 422 with `missing` when none is chosen."""
    o = None
    if officer_id:
        o = db.get(Officer, officer_id)
    elif (name or "").strip():
        o = (db.query(Officer).filter(func.lower(Officer.name) == name.strip().lower())
             .order_by(Officer.active.desc()).first())
    else:
        raise HTTPException(422, missing)
    if o is None:
        raise HTTPException(422, "Choose the officer from the list.")
    if not o.active:
        raise HTTPException(422, "This officer is switched off — choose another officer.")
    return o


def _times_used(db: Session, o: Officer) -> int:
    """Hundi counts and auctions that name this officer."""
    auctions = db.query(func.count(Auction.id)).filter(Auction.officer_id == o.id).scalar() or 0
    hundis = (db.query(func.count(HundiCollection.id))
              .filter(func.lower(HundiCollection.officer) == o.name.strip().lower()).scalar() or 0)
    return auctions + hundis


def check_officer_user(db: Session, name: str, active: bool, user: User | None = None) -> None:
    """For an Officer user being saved: two officers never share a name (the pickers show names only), and
    a name already on hundi counts or auctions cannot change (hundi counts keep the officer by name)."""
    o = db.get(Officer, user.officer_id) if user is not None and user.officer_id else None
    q = db.query(Officer).filter(func.lower(Officer.name) == name.strip().lower(), Officer.active.is_(True))
    if o is not None:
        q = q.filter(Officer.id != o.id)
    if active and q.first() is not None:
        raise HTTPException(409, f"An active officer named {name} already exists — add something to tell them "
                                 "apart (e.g. an initial).")
    if o is not None and name.strip().lower() != o.name.strip().lower() and _times_used(db, o):
        raise HTTPException(409, f"{o.name} is already named on hundi counts or auctions — the name cannot "
                                 "change. Switch this officer off and add the new name as a new user instead.")


def sync_officer_for_user(db: Session, u: User) -> None:
    """Keep the officers row in step with this Officer user (no commit): created the first time, then
    name, Telugu name, mobile and active follow the user. Another role keeps no row."""
    o = db.get(Officer, u.officer_id) if u.officer_id else None
    if u.role != OFFICER_ROLE:
        if o is not None:
            o.active = False
        u.officer_id = None
        return
    if o is None:
        o = Officer(name=u.name, created_by="system")
        db.add(o)
        db.flush()
        u.officer_id = o.id
    o.name, o.name_te, o.mobile, o.active = u.name, u.name_te, u.mobile, bool(u.is_active)
    o.updated_by = "system"


def retire_officer_of_deleted_user(db: Session, u: User) -> None:
    """A deleted Officer user: the row is switched off, never deleted (hundi counts and auctions name it)."""
    o = db.get(Officer, u.officer_id) if u.officer_id else None
    if o is not None:
        o.active = False


def sync_all_officers(db: Session) -> None:
    """Startup: ONCE, every officers row from the old Officers tab becomes an Officer user (no login) — once
    only, so a row switched off when its user was deleted never comes back as a user. Every startup: each
    Officer user has its row, in step. Commits."""
    from .models import Setting
    from .security import hash_password
    import secrets
    done = db.query(Setting).filter(Setting.skey == "officers_to_users").first() is not None
    held = {oid for (oid,) in db.query(User.officer_id).filter(User.officer_id.isnot(None)).all()}
    for o in ([] if done else db.query(Officer).order_by(Officer.id).all()):
        if o.id in held:
            continue
        base = "officer-" + ("".join(ch for ch in o.name.lower() if ch.isalnum()) or str(o.id))
        username, n = base, 1
        while db.query(User).filter(User.username == username).first():
            username, n = f"{base}{n}", n + 1
        seq = (db.query(func.count(User.id)).scalar() or 0) + 1
        while db.query(User).filter(User.employee_id == f"EMP{seq:03d}").first():
            seq += 1
        db.add(User(employee_id=f"EMP{seq:03d}", username=username, name=o.name, name_te=o.name_te, mobile=o.mobile,
                    password_hash=hash_password(secrets.token_urlsafe(24)), role=OFFICER_ROLE, modules="",
                    officer_id=o.id, is_active=bool(o.active), must_change_password=False))
        db.flush()
    if not done:
        db.add(Setting(skey="officers_to_users", svalue="done"))
    for u in db.query(User).filter(User.role == OFFICER_ROLE).all():
        sync_officer_for_user(db, u)
    db.commit()


def sync_officers_on_startup(engine) -> None:
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=engine)()
    try:
        sync_all_officers(db)
    finally:
        db.close()
