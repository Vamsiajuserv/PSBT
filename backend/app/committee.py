"""The committee member who approves a request (client rule, 2026-12-10).

2026-12-11: a committee member IS a Committee login. The Committee Member Master screen was removed;
the Administrator adds committee people in User Management (role Committee, with a designation). The
committee_members table is kept as an internal record that `sync_member_for_user` keeps in step with
each Committee login (one row per login, created and updated automatically — nobody links anything by
hand), so the approval code and old records keep working unchanged.

Wherever something waits for the Committee, the person recording it picks ONE active member from the
list of Committee users (mandatory, never typed). Only that member's own login can approve or reject
it — never the person who recorded it. The Administrator may always act "on behalf of" the member
(the only way when the member has no login); the record and the audit log say so.

Used by Other Sales, the stores approvals (write-off, gold / silver change, consumable count shortage,
receive shortage, manual stock entry) and the Auction result. Requests saved before 2026-12-10 have no
member: any Committee member or the Administrator may still decide them (backward compatible) —
except the Auction result, whose old rows the Administrator approves (routers/misc.py).
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import CommitteeMember, User
from .security import ADMIN_ROLES

PICK_MSG = "Choose the committee member who will approve this."


def pick_member(db: Session, member_id, missing: str = PICK_MSG) -> CommitteeMember:
    """The chosen approver: required, from the master, and active (422 otherwise)."""
    try:
        member_id = int(member_id) if member_id not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        member_id = None
    if not member_id:
        raise HTTPException(422, missing)
    m = db.get(CommitteeMember, member_id)
    if not m:
        raise HTTPException(422, "Choose the committee member from the list.")
    if not m.active:
        raise HTTPException(422, "This committee member is not active — choose another member.")
    return m


def member_logins(db: Session, member_id: int | None) -> list[int]:
    """Active logins linked to this member (one at most today — Users allows one link per member)."""
    if not member_id:
        return []
    return [u for (u,) in db.query(User.id).filter(User.committee_member_id == member_id,
                                                   User.is_active.is_(True)).all()]


def active_members(db: Session) -> list[dict]:
    """Active members for the "approved by" picker, and whether each has a login
    (no login: only the Administrator can approve, on the member's behalf)."""
    linked = {m for (m,) in db.query(User.committee_member_id).filter(
        User.committee_member_id.isnot(None), User.is_active.is_(True))}
    rows = db.query(CommitteeMember).filter(CommitteeMember.active.is_(True)).order_by(CommitteeMember.name).all()
    return [{"id": m.id, "code": m.code, "name": m.name, "name_te": m.name_te,
             "designation": m.designation, "has_login": m.id in linked} for m in rows]


def member_name(db: Session, member_id: int | None) -> str | None:
    m = db.get(CommitteeMember, member_id) if member_id else None
    return m.name if m else None


def member_out(db: Session, member_id: int | None) -> dict:
    """The chosen member on a list row: id, names, and whether they have a login."""
    m = db.get(CommitteeMember, member_id) if member_id and db is not None else None
    return {"committee_member_id": member_id, "committee_member_name": m.name if m else None,
            "committee_member_name_te": m.name_te if m else None,
            "committee_member_has_login": bool(m and member_logins(db, m.id))}


def check_approver(db: Session, user, member_id: int | None, *, recorded_by: str | None = None,
                   self_msg: str = "The person who recorded this cannot approve or reject it.") -> str | None:
    """May this login approve / reject a request addressed to `member_id`? Returns the member's name
    when an Administrator acts in the member's place ("on behalf of"), else None. 403 otherwise.
    No member (a request saved before 2026-12-10): any Committee member or the Administrator."""
    if recorded_by and (user.username or "").lower() == recorded_by.lower():
        raise HTTPException(403, self_msg)
    is_admin = user.role in ADMIN_ROLES
    if not member_id:
        if is_admin or user.role == "Committee":
            return None
        raise HTTPException(403, "Only the Committee or the Administrator can approve or reject this.")
    mine = getattr(user, "committee_member_id", None) == member_id
    if mine and user.role == "Committee":
        return None
    name = member_name(db, member_id) or "the committee member"
    if is_admin:
        return None if mine else name
    raise HTTPException(403, f"Only {name} (the committee member chosen) or the Administrator can approve or reject this.")


def by_label(user, on_behalf: str | None, *, use_username: bool = False) -> str:
    """Who decided, for the record: "Admin (EO) on behalf of R. Rao" when the Administrator acted for the member."""
    who = user.username if use_username else (getattr(user, "name", None) or user.username)
    return f"{who} on behalf of {on_behalf}" if on_behalf else who


# ── Committee logins are the members (2026-12-11) ────────────────────────────

def _next_member_code(db: Session) -> str:
    from sqlalchemy import func
    seq = (db.query(func.count(CommitteeMember.id)).scalar() or 0) + 1
    while db.query(CommitteeMember.id).filter(CommitteeMember.code == f"CM-{seq:04d}").first():
        seq += 1
    return f"CM-{seq:04d}"


def _age(u: User):
    """Sort key: the older login first (created earlier; then the lower id)."""
    from datetime import datetime
    return (u.created_at is None, u.created_at or datetime.max, u.id or 0)


def _other_holders(db: Session, u: User, member_id: int) -> list[User]:
    """Other logins pointing at the same member row (should be none — QA 2026-12-13, 3-7 / 6-5)."""
    q = db.query(User).filter(User.committee_member_id == member_id)
    if u.id is not None:
        q = q.filter(User.id != u.id)
    return q.all()


def sync_member_for_user(db: Session, u: User) -> None:
    """Keep the internal member record in step with this login (no commit).

    A Committee login gets its own member row (created the first time) carrying the login's name,
    Telugu name, mobile, e-mail and designation; the row is active exactly while the login is.
    A login that leaves the Committee role keeps nothing: its old row is switched off (kept, so old
    records still show the name) and the login no longer points to it.

    One member row = one login (QA 2026-12-13, 3-7 / 6-5): two logins on one row would let either
    approve the other's requests and rename the row. If another login holds this login's row, the older
    login keeps it and this (newer) one gets a row of its own; a row another login still holds is never
    switched off here."""
    m = db.get(CommitteeMember, u.committee_member_id) if u.committee_member_id else None
    others = _other_holders(db, u, m.id) if m is not None else []
    if u.role != "Committee":
        if m is not None and not others:
            m.active = False
        u.committee_member_id = None
        return
    if m is not None and any(_age(o) < _age(u) for o in others):
        import logging
        logging.getLogger(__name__).warning("[committee] login %s shared member row %s with %s — given its own row",
                                            u.username, m.id, ", ".join(o.username for o in others))
        m = None
    if m is None:
        m = CommitteeMember(code=_next_member_code(db), name=u.name)
        db.add(m)
        db.flush()
        u.committee_member_id = m.id
    m.name = u.name
    m.name_te = u.name_te
    m.phone = u.mobile
    m.email = u.email
    m.designation = getattr(u, "designation", None)
    m.active = bool(u.is_active)


def retire_member_of_deleted_user(db: Session, u: User) -> None:
    """A deleted Committee login: its member row is switched off, never deleted (old records name it)."""
    m = db.get(CommitteeMember, u.committee_member_id) if u.committee_member_id else None
    if m is not None and not _other_holders(db, u, m.id):
        m.active = False


def unshare_members(db: Session) -> list[tuple[str, int, int | None]]:
    """Give every login that shares a member row with an older login its own row (no commit). The older
    login keeps the existing row (and so the requests already addressed to it). Returns
    [(username, old member id, new member id)] for the log."""
    from sqlalchemy import func
    shared = [mid for (mid,) in db.query(User.committee_member_id).filter(User.committee_member_id.isnot(None))
              .group_by(User.committee_member_id).having(func.count(User.id) > 1).all()]
    moved = []
    for mid in shared:
        holders = sorted(db.query(User).filter(User.committee_member_id == mid).all(), key=_age)
        keep, rest = holders[0], holders[1:]
        for u in rest:
            u.committee_member_id = None          # a fresh row for a Committee login; none for any other role
            db.flush()
            sync_member_for_user(db, u)
            db.flush()
            moved.append((u.username, mid, u.committee_member_id))
        sync_member_for_user(db, keep)            # the row carries the older login's name again
    db.flush()
    return moved


def sync_all_members(db: Session) -> None:
    """Startup, idempotent: every Committee login has its member row, and a member row is active only
    while an active Committee login holds it. Rows with no login (from the old master screen) are
    switched off — they stay only so old records keep their names."""
    unshare_members(db)                      # never two logins on one row (QA 2026-12-13, 3-7 / 6-5)
    users = db.query(User).filter(User.role == "Committee").all()
    held = set()
    for u in users:
        if not u.committee_member_id or db.get(CommitteeMember, u.committee_member_id) is None:
            u.committee_member_id = None
        else:
            # a login linked by hand before 2026-12-11 takes over its member's designation once
            m = db.get(CommitteeMember, u.committee_member_id)
            if not u.designation and m.designation:
                u.designation = m.designation
        # the login is the source: its name, mobile, e-mail, designation and status
        sync_member_for_user(db, u)
        m = db.get(CommitteeMember, u.committee_member_id)
        if u.is_active:
            held.add(m.id)
    for m in db.query(CommitteeMember).filter(CommitteeMember.active.is_(True)).all():
        if m.id not in held:
            m.active = False
    db.commit()


def sync_members_on_startup(engine) -> None:
    from sqlalchemy.orm import Session as _S
    with _S(bind=engine) as db:
        sync_all_members(db)
