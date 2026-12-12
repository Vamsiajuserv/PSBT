"""Test helper: the hundi count's and the auction's "Officer" is an active officer from the Officers list
(2026-12-11, app/officers.py — not a login). add_officer(db) adds one (idempotent) and returns its id."""
from app.models import Officer

OFFICER_ID = 9001


def add_officer(db, oid: int = OFFICER_ID, *, name: str = "Officer Rao", active: bool = True) -> int:
    if db.get(Officer, oid) is None:
        db.add(Officer(id=oid, name=name, active=active, created_by="admin"))
        db.commit()
    return oid
