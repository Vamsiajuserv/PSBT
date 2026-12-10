"""Test helper: every approval names ONE committee member (client rule 2026-12-10, app/committee.py).

approver(db)            → id of an active member with no login (the Administrator approves for them)
approver(db, user)      → the same, linked to this Committee login (so that login may approve)
"""
from app.models import CommitteeMember

_BASE = 900


def approver(db, user=None, *, name: str | None = None) -> int:
    """An active Committee Member Master row; linked to `user` when given. Returns its id."""
    mid = (getattr(user, "committee_member_id", None) if user is not None else None) \
        or _BASE + (getattr(user, "id", 0) or 0)
    m = db.get(CommitteeMember, mid)
    if m is None:
        m = CommitteeMember(id=mid, code=f"CM-{mid}", name=name or (f"Member of {user.username}" if user is not None
                                                                     else "Approver Member"), active=True)
        db.add(m)
    if user is not None:
        user.committee_member_id = mid
    db.commit()
    return mid
