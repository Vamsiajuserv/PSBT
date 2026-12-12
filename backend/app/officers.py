"""The Officers list (client rule 2026-12-11).

The officer is the temple officer who is present at a hundi count and who receives the items and
conducts an auction. Officers are NOT logins: they are a plain list the Administrator keeps in
User Management → Officers (name, Telugu name, mobile, active). The Hundi count's "Officer" and the
auction's "Officer" are picked from the active officers — required, never typed. They are only
recorded for audit (by name; an auction also keeps the officer's id): the officer approves nothing
and gets no alerts. Older records keep the name they were saved with; older auctions have none ("—").
An officer already named on a record is switched off, never deleted, so the records keep the name.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from .database import get_db
from .helpers import clean_mobile, fmt_ist_datetime
from .models import Officer, Auction, HundiCollection
from .security import require_admin, log_action, client_ip

router = APIRouter(prefix="/api/officers", tags=["officers"])


class OfficerIn(BaseModel):
    name: str | None = None
    name_te: str | None = None
    mobile: str | None = None
    active: bool | None = None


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
        raise HTTPException(422, "Choose the officer from the Officers list.")
    if not o.active:
        raise HTTPException(422, "This officer is switched off — choose another officer.")
    return o


def _times_used(db: Session, o: Officer) -> int:
    """Hundi counts and auctions that name this officer."""
    auctions = db.query(func.count(Auction.id)).filter(Auction.officer_id == o.id).scalar() or 0
    hundis = (db.query(func.count(HundiCollection.id))
              .filter(func.lower(HundiCollection.officer) == o.name.strip().lower()).scalar() or 0)
    return auctions + hundis


def _out(db: Session, o: Officer) -> dict:
    return {"id": o.id, "name": o.name, "name_te": o.name_te, "mobile": o.mobile, "active": o.active,
            "used": _times_used(db, o), "created_by": o.created_by, "updated_by": o.updated_by,
            "created_at": fmt_ist_datetime(o.created_at) if o.created_at else None,
            "updated_at": fmt_ist_datetime(o.updated_at) if o.updated_at else None}


def _clean_name(v) -> str:
    name = " ".join(str(v or "").split())
    if not name:
        raise HTTPException(422, "Enter the officer's name.")
    if len(name) > 120:
        raise HTTPException(422, "The officer's name is too long (120 letters at most).")
    return name


def _name_free(db: Session, name: str, oid: int | None = None) -> None:
    q = db.query(Officer).filter(func.lower(Officer.name) == name.lower())
    if oid:
        q = q.filter(Officer.id != oid)
    other = q.first()
    if other:
        raise HTTPException(409, f"An officer named {other.name} is already in the list.")


@router.get("")
def list_officers(db: Session = Depends(get_db), admin=Depends(require_admin)):
    rows = db.query(Officer).order_by(Officer.active.desc(), Officer.name).all()
    return {"items": [_out(db, o) for o in rows]}


@router.post("", status_code=201)
def create_officer(body: OfficerIn, request: Request, db: Session = Depends(get_db),
                   admin=Depends(require_admin)):
    name = _clean_name(body.name)
    _name_free(db, name)
    o = Officer(name=name, name_te=(body.name_te or "").strip() or None, mobile=clean_mobile(body.mobile),
                active=True if body.active is None else body.active,
                created_by=admin.username, updated_by=admin.username)
    db.add(o); db.commit(); db.refresh(o)
    log_action(db, username=admin.username, action="CREATE", entity="Officer", detail=o.name, ip=client_ip(request))
    return _out(db, o)


@router.put("/{oid}")
def update_officer(oid: int, body: OfficerIn, request: Request, db: Session = Depends(get_db),
                   admin=Depends(require_admin)):
    o = db.get(Officer, oid)
    if not o:
        raise HTTPException(404, "Officer not found")
    data = body.model_dump(exclude_unset=True)
    if "name" in data:
        name = _clean_name(data["name"])
        if name.lower() != o.name.lower() and _times_used(db, o):
            # hundi counts keep the officer by name — renaming would cut them off from this officer
            raise HTTPException(409, f"{o.name} is already named on hundi counts or auctions — the name "
                                     "cannot change. Switch this officer off and add the new name instead.")
        _name_free(db, name, o.id)
        o.name = name
    if "name_te" in data:
        o.name_te = (data["name_te"] or "").strip() or None
    if "mobile" in data:
        o.mobile = clean_mobile(data["mobile"])
    if data.get("active") is not None:
        o.active = data["active"]
    o.updated_by = admin.username
    db.commit(); db.refresh(o)
    log_action(db, username=admin.username, action="UPDATE", entity="Officer", detail=o.name, ip=client_ip(request))
    return _out(db, o)


@router.delete("/{oid}")
def delete_officer(oid: int, request: Request, db: Session = Depends(get_db), admin=Depends(require_admin)):
    o = db.get(Officer, oid)
    if not o:
        raise HTTPException(404, "Officer not found")
    if _times_used(db, o):
        raise HTTPException(409, f"{o.name} is named on hundi counts or auctions — switch the officer off "
                                 "instead, so those records keep the name.")
    name = o.name
    db.delete(o); db.commit()
    log_action(db, username=admin.username, action="DELETE", entity="Officer", detail=name, ip=client_ip(request))
    return {"ok": True}
