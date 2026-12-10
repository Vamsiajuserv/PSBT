"""The committee member who approves a request (client rule, 2026-12-10).

Wherever something waits for the Committee, the person recording it picks ONE active member from the
Committee Member Master (mandatory, never typed). Only that member's own login can approve or reject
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
        raise HTTPException(422, "Choose the committee member from the Committee Member Master.")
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
