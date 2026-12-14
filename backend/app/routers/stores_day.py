"""Stores Day Closing — the store's end-of-day summary and sign-off.

For one IST day: what came in (by source), what was placed / moved / sold / written off,
location-wise opening → closing, consumables in and out, and what still needs attention.
Tagged pieces are replayed from their movement history, so any past day can be shown.

The Store Manager (or Administrator) closes the day: the report is frozen as a snapshot
with who closed it and when. Unlike cash Daily Closing almost nothing is blocked afterwards —
Counter Staff may still tag a late donation — the screen then shows "changed after
closing" against the signed-off figures. The one lock (client, 2026-12-10; widened QA 2026-12-13, 6-3):
consumable stock dated on a closed day cannot change — a use, write-off, count shortage, its approval, a
cancelled use or a move is refused (consumables._check_use_day / _check_closed) until the Administrator reopens it.
"""
import json
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..helpers import ist_date_of, ist_today
from ..models import AuditLog, DonationCategory, ManualStockEntry, StockItem, StoreLocation, StoresDayClosing
from ..security import RequireModule, RequireRole, get_current_user, require_admin, log_action, client_ip, STORES_OFFICER
from .stock_report import _piece_histories, _quantity_rows
from .stores import (PLACED, TAGGED_UNPLACED, ACT_ISSUED, ACT_KEPT, ACT_RETURNED, ACT_MISSING, ACT_FOUND, _who, pending_count,
                     receive_counts, donation_codes, ACT_TAKEN, ACT_PART, ACT_BACK, ACT_INTO, RENAMED)

BUNDLE_MOVES = (ACT_TAKEN, ACT_PART, ACT_BACK, ACT_INTO)   # pieces between a bundle and its parts: not in / out

router = APIRouter(prefix="/api/stores/day-closing", tags=["stores-day-closing"])
read = RequireModule("Stores")
closer = RequireRole(STORES_OFFICER)          # Store Manager + Administrator
# Viewing a day / the history: the roles the screen is open to (access.js 'stores/day-closing') — Store
# Manager, Committee, Accountant + Administrator; Counter Staff are refused (QA 2026-12-13, 6-8)
_viewer_roles = RequireRole(STORES_OFFICER, "Committee", "Accountant")


def day_read(user=Depends(get_current_user)):
    """Stores module (as before) and one of the viewer roles."""
    return _viewer_roles(read(user))

# Reopen: Administrator only — the Store Manager never reopens their own sign-off

SHELF = ("store", "open")                     # physically on a store shelf (as Stock Check counts)
SOLD_ACTIONS = ("Sold", "Sold (Open Sale)")


def location_after(action: str, detail: str | None) -> str | None:
    """The location a movement put the piece in, or None when it does not change it.
    Only tagging into a location, placing and moving change where a piece is kept."""
    d = detail or ""
    if action == "Tagged" and " — placed in " in d:
        return d.rsplit(" — placed in ", 1)[1].strip() or None
    if action in (PLACED, ACT_FOUND) and d.startswith("in "):
        return d[3:].split(" · ", 1)[0].strip() or None
    if action == ACT_RETURNED and " — back to " in d:
        return d.rsplit(" — back to ", 1)[1].strip() or None
    if action == "Moved" and " → " in d:
        return d.rsplit(" → ", 1)[1].strip() or None
    return None


def location_names(db: Session, items: dict, events: dict) -> Callable[[str | None], str | None]:
    """Piece histories name locations as they were called then. Returns name → today's name, so a renamed
    location's older history is grouped under its current name (2026-12-09). Old names come from the
    rename audit ("<code>: renamed Old → New"), and — for renames made before that was logged — from
    pieces whose history last names a location that no longer exists while they sit in a known one."""
    locs = db.query(StoreLocation).all()
    current = {l.name.lower(): l.name for l in locs if l.name}
    by_code = {l.code: l.name for l in locs}
    by_id = {l.id: l.name for l in locs}
    alias: dict[str, str] = {}
    for (detail,) in (db.query(AuditLog.detail).filter(AuditLog.entity == "StoreLocation", AuditLog.action == "UPDATE",
                                                       AuditLog.detail.like(f"%: {RENAMED} %")).order_by(AuditLog.id)):
        code, _, rest = detail.partition(f": {RENAMED} ")
        old, arrow, _new = rest.rpartition(" → ")
        if arrow and code in by_code and old.strip().lower() not in current:
            alias[old.strip().lower()] = by_code[code]
    guess: dict[str, set] = defaultdict(set)
    for iid, item in items.items():
        last = None
        for _d, action, detail, *_ in events.get(iid, []):
            last = location_after(action, detail) or last
        if last and last.lower() not in current and last.lower() not in alias and item.location_id in by_id:
            guess[last.lower()].add(by_id[item.location_id])
    alias.update({k: next(iter(v)) for k, v in guess.items() if len(v) == 1})

    def resolve(name: str | None) -> str | None:
        if not name:
            return name
        key = name.lower()
        return current.get(key) or alias.get(key) or name
    return resolve


def _blank_loc() -> dict:
    return {"opening": 0, "placed_in": 0, "moved_in": 0, "returned": 0, "back_from_issue": 0,
            "moved_out": 0, "issued_out": 0, "left": 0, "closing": 0}


def build_day(db: Session, day: date, user=None) -> dict:
    """The Stores Day Closing report for one IST day."""
    items, events = _piece_histories(db)
    codes = donation_codes(db, items.values())
    # where a manual piece came from, in the register's Source words (QA 2026-12-13, 5-6 / 5-13)
    from .stores import BOUGHT_SOURCE
    msrc = dict(db.query(ManualStockEntry.id, ManualStockEntry.source).filter(
        ManualStockEntry.id.in_({i.manual_entry_id for i in items.values() if i.manual_entry_id} or {0})).all())

    def source_word(item) -> str:
        if item.source_type == "Manual":
            return "Purchased" if msrc.get(item.manual_entry_id) == BOUGHT_SOURCE else "Opening stock"
        return "Hundi" if item.source_type == "Hundi" else "Donated"
    current = {l.id: l.name for l in db.query(StoreLocation).all()}
    named = location_names(db, items, events)          # names in old history → today's names
    kpis = {"received": 0, "placed": 0, "moved": 0, "issued": 0, "returned": 0, "sold": 0, "written_off": 0,
            "missing": 0, "unplaced": 0, "out_on_issue": 0}
    received: dict[str, dict] = {}
    locs = defaultdict(_blank_loc)
    unplaced_open = 0

    for iid, item in items.items():
        state = where = None
        n = 0                                          # pieces this record holds (a bundle of 8 → 8)
        fallback = current.get(item.location_id)      # for a history that never names its location
        start = None
        tagged_today = sold_today = False
        for ev_day, action, detail, _by, _at, k, new in events.get(iid, []):
            if ev_day is None or ev_day > day:
                break
            if ev_day == day and start is None:
                start = (state, where, n)
            new_where = named(location_after(action, detail)) or where or (fallback if new in SHELF else None)
            if ev_day == day and action not in BUNDLE_MOVES:
                on_before, on_after = state in SHELF, new in SHELF
                if on_before and on_after and new_where != where:
                    locs[where]["moved_out"] += k
                    locs[new_where]["moved_in"] += k
                elif not on_before and on_after:
                    col = ("placed_in" if action in ("Tagged", PLACED) else
                           "back_from_issue" if action == ACT_RETURNED else "returned")
                    locs[new_where][col] += k
                elif on_before and not on_after:
                    locs[where]["issued_out" if action == ACT_ISSUED else "left"] += k
                if action in ("Tagged", TAGGED_UNPLACED):
                    kpis["received"] += k
                    tagged_today = True
                    g = received.setdefault(item.source_ref or "—", {
                        "source_type": item.source_type, "source_ref": item.source_ref,
                        "donation_code": codes.get(item.donation_id),
                        "donor_name": None if (item.donor_name or "").startswith("Manual — ") else item.donor_name,
                        "source_word": source_word(item), "item_name": item.item_name, "tagged": 0, "placed": 0})
                    g["tagged"] += k
                if action in ("Tagged", PLACED) and new in SHELF:
                    kpis["placed"] += k
                if action == "Moved" and new_where != where:
                    kpis["moved"] += k
                if new == "sold" and state != "sold" and action in SOLD_ACTIONS:
                    kpis["sold"] += k
                    sold_today = True
                elif state == "sold" and new != "sold" and sold_today:   # result corrected / sale voided today
                    kpis["sold"] -= k
                    sold_today = False
                if new == "out" and state != "out":
                    if action == ACT_KEPT:      # kept by the poojari after use — its own figure (2026-11-15);
                        kpis["kept"] = kpis.get("kept", 0) + k   # only on days that had one, so older
                    else:                                        # signed closings stay unchanged
                        kpis["written_off"] += k
                if action == ACT_ISSUED and new == "issued" and state != "issued":
                    kpis["issued"] += k
                if action == ACT_RETURNED and state == "issued":
                    kpis["returned"] += k
            state, where, n = new, new_where, k
        s0, w0, n0 = start if start is not None else (state, where, n)   # nothing today: the day starts as it ends
        if s0 in SHELF:
            locs[w0]["opening"] += n0
        if state in SHELF:
            locs[where]["closing"] += n
        unplaced_open += n0 * (s0 == "awaiting")
        kpis["unplaced"] += n * (state == "awaiting")
        kpis["out_on_issue"] += n * (state == "issued")
        kpis["missing"] += n * (state == "missing")
        if tagged_today:
            received[item.source_ref or "—"]["placed"] += (item.tagged_pieces or 1) * (state not in (None, "awaiting"))

    active = {l.name for l in db.query(StoreLocation).filter(StoreLocation.active.is_(True)).all()}
    rows = [{"location": name or "—", **locs.get(name, _blank_loc())}
            for name in sorted(active | {k for k in locs}, key=lambda n: (n is None, (n or "").lower()))]
    rows.append({"location": None, "opening": unplaced_open, "closing": kpis["unplaced"]})   # "Not placed"

    lows = {c.id: c.low_stock_level for c in db.query(DonationCategory).filter(DonationCategory.tracking == "Quantity").all()}
    consumables = []
    qrows = _quantity_rows(db, day, day)
    for r in qrows:
        level = lows.get(r["category_id"])
        consumables.append({"category_id": r["category_id"], "name": r["name"], "unit": r["unit"],
                            "opening": r["opening"], "received": r["received"], "used": r["out"], "closing": r["closing"],
                            "low_stock_level": float(level) if level is not None else None,
                            "low": level is not None and r["closing"] <= float(level)})
        # "used" stays everything that went out (so closings signed before this split still match);
        # the written-off part (expired / count shortage) is given apart when there is one — the screen
        # shows Used = used − written_off and Written off (QA 2026-12-13, 6-15)
        if r["written_off"]:
            consumables[-1]["written_off"] = r["written_off"]
    # Received by source (Donated / Purchased / Opening & other). Kept apart from the signed
    # "consumables" rows, so a closing signed before this split does not look changed.
    consumables_sources = {r["category_id"]: {"donated": r["received_donated"], "purchased": r["received_purchased"],
                                              "other": r["received_other"]}
                           for r in qrows if r["received"]}

    from ..models import IssueLine, IssueSlip, MissingCase
    from .stores_receive import day_receipts
    from .stores_issue import _shortages_waiting
    from .consumables import expiry_counts
    store_receipts = day_receipts(db, day)
    kpis["received_at_store"] = len({r["receipt_no"] for r in store_receipts})     # a hundi lists one row per line
    kpis["short_at_store"] = len({r["receipt_no"] for r in store_receipts if r["short"] > 0})
    rcv = receive_counts(db)
    # Needs attention counts pieces (a bundle part of 5 out on one slip line is 5), like the rest of the
    # report; "missing" is only pieces not found — a Damaged write-off request is not missing (2026-12-09)
    pcs = func.coalesce(func.sum(func.coalesce(StockItem.pieces, 1)), 0)
    out_lines = (db.query(pcs).select_from(IssueLine).join(StockItem, StockItem.id == IssueLine.stock_item_id)
                 .filter(IssueLine.returned_at.is_(None)))
    overdue = int(out_lines.join(IssueSlip, IssueSlip.id == IssueLine.slip_id).filter(IssueSlip.return_by < ist_today()).scalar() or 0)
    missing = int(db.query(pcs).select_from(MissingCase).join(StockItem, StockItem.id == MissingCase.stock_item_id)
                  .filter(MissingCase.status.in_(("Missing", "Write-off requested")),
                          or_(MissingCase.kind.is_(None), MissingCase.kind != "Damaged")).scalar() or 0)
    return {
        "date": str(day), "kpis": kpis,
        "received": sorted(received.values(), key=lambda g: (g["source_type"] or "", g["source_ref"] or "")),
        "store_receipts": store_receipts, "locations": rows, "consumables": consumables,
        "consumables_sources": consumables_sources,
        "attention": {"unplaced": kpis["unplaced"], "to_receive": rcv["to_receive"], "shortages": rcv["shortages"],
                      "out_on_issue": int(out_lines.scalar() or 0),
                      "overdue": overdue,
                      "missing": missing,
                      "pending_tagging": pending_count(db=db, user=user)["total"],
                      "manual_pending": db.query(func.count(ManualStockEntry.id))
                      .filter(ManualStockEntry.status == "Pending Verification").scalar() or 0,
                      # consumables too (QA 2026-12-13, 6-15): count shortages waiting for the committee,
                      # and batches past their best-before date with stock left
                      "count_shortages": _shortages_waiting(db),
                      "expired_consumables": expiry_counts(db)["expired"]},
    }


SIGNED = ("kpis", "received", "store_receipts", "locations", "consumables")


EMPTY = (None, 0, 0.0, "", [], {})


def _like(live, signed):
    """The live figures in the shape a closing signed off. A figure added to the report later
    (a new tile or column) is left out while it is zero, so an old closing does not look
    changed — but it counts once it holds something that happened after the closing."""
    if isinstance(signed, dict) and isinstance(live, dict):
        out = {k: _like(live.get(k), v) for k, v in signed.items()}
        out.update({k: v for k, v in live.items() if k not in signed and v not in EMPTY})
        return out
    if isinstance(signed, list) and isinstance(live, list) and len(signed) == len(live):
        return [_like(a, b) for a, b in zip(live, signed)]
    return live


def _changed(closing: dict, live: dict) -> bool:
    """The parts of a report a closing signs off (attention counts are live reminders)."""
    keys = [k for k in SIGNED if k in closing or live.get(k) not in EMPTY]
    return (json.dumps({k: closing.get(k) for k in keys}, sort_keys=True)
            != json.dumps({k: _like(live.get(k), closing.get(k)) for k in keys}, sort_keys=True))


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _closing_dict(c: StoresDayClosing) -> dict:
    return {**json.loads(c.snapshot), "notes": c.notes, "closed_by": c.closed_by, "closed_at": _iso(c.closed_at)}


def _history(c: StoresDayClosing | None) -> list[dict]:
    """Every earlier closing of the day and its reopen, oldest first (snapshots left out)."""
    if not c or not c.history:
        return []
    return [{k: v for k, v in h.items() if k != "snapshot"} for h in json.loads(c.history)]


def _check_day(day: date) -> None:
    if day > ist_today():
        raise HTTPException(422, "The date cannot be in the future.")


def store_start(db: Session) -> date:
    """The first day the store has anything on record: the consumables counting start, or the first
    piece movement / store receipt / manual entry if earlier. Today when nothing is recorded yet."""
    from ..models import StoreReceipt, StockMovement
    from .consumables import _start as consumables_start
    days = [consumables_start(db)]
    for col in (StockMovement.at, StoreReceipt.received_at, ManualStockEntry.created_at):
        first = db.query(func.min(col)).scalar()
        if first is not None:
            days.append(ist_date_of(first) if isinstance(first, datetime) else first)
    return min(d for d in days if d is not None)


def _check_close_day(db: Session, day: date) -> None:
    """A day can be closed only from the store's first day to today (QA 2026-12-13, 6-16)."""
    _check_day(day)
    start = store_start(db)
    if day < start:
        raise HTTPException(422, f"The store's records start on {start:%d %b %Y} — a day before that cannot be closed.")


@router.get("")
def get_day(day: date | None = Query(default=None, alias="date"), db: Session = Depends(get_db), user=Depends(day_read)):
    """The live report for a day, and its signed-off closing if there is one."""
    day = day or ist_today()
    _check_day(day)
    live = build_day(db, day, user)
    c = db.query(StoresDayClosing).filter(StoresDayClosing.closing_date == day).first()
    closing = _closing_dict(c) if c and c.status == "Closed" else None
    reopened = ({"reopened_by": c.reopened_by, "reopened_at": _iso(c.reopened_at), "reason": c.reopen_reason}
                if c and c.status == "Reopened" else None)
    return {"date": str(day), "is_today": day == ist_today(), "live": live, "closing": closing, "reopened": reopened,
            "history": _history(c),
            "changed_after_close": bool(closing) and _changed(closing, live)}


class CloseIn(BaseModel):
    date: date
    notes: str | None = Field(default=None, max_length=1000)


@router.post("/close", status_code=201)
def close_day(body: CloseIn, request: Request, db: Session = Depends(get_db), user=Depends(closer)):
    """Sign off the store for a day: freeze the report with who closed it and when. A day
    the Administrator reopened is closed again here with fresh figures."""
    _check_close_day(db, body.date)
    c = (db.query(StoresDayClosing).filter(StoresDayClosing.closing_date == body.date).with_for_update().first())
    if c and c.status == "Closed":
        raise HTTPException(409, "This day is already closed.")
    report = build_day(db, body.date, user)
    notes = (body.notes or "").strip() or None
    if c:                               # reopened earlier: close it again
        c.snapshot, c.notes, c.closed_by, c.closed_by_user = json.dumps(report), notes, _who(user), user.username
        c.closed_at, c.status = datetime.now(timezone.utc).replace(tzinfo=None), "Closed"
        c.reopened_by = c.reopened_at = c.reopen_reason = None
    else:
        db.add(StoresDayClosing(closing_date=body.date, snapshot=json.dumps(report), notes=notes, status="Closed",
                                closed_by=_who(user), closed_by_user=user.username))
    try:
        db.commit()
    except IntegrityError:          # closed by someone else a moment ago
        db.rollback()
        raise HTTPException(409, "This day is already closed.")
    k = report["kpis"]
    log_action(db, username=user.username, action="CREATE", entity="StoresDayClosing",
               detail=f"Closed {body.date}: received {k['received']}, placed {k['placed']}, unplaced {k['unplaced']}",
               ip=client_ip(request))
    return get_day(body.date, db, user)


class ReopenIn(BaseModel):
    date: date
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason (at least 5 characters).")
        return v


@router.post("/reopen")
def reopen_day(body: ReopenIn, request: Request, db: Session = Depends(get_db), user=Depends(require_admin)):
    """Administrator reopens a closed store day (e.g. it was closed early and more items
    came in). The closing is kept in the day's history with who reopened it, when and why;
    the Store Manager then closes the day again."""
    c = (db.query(StoresDayClosing).filter(StoresDayClosing.closing_date == body.date).with_for_update().first())
    if not c or c.status != "Closed":
        raise HTTPException(409, "This day is not closed.")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    past = json.loads(c.history) if c.history else []
    past.append({"closed_by": c.closed_by, "closed_at": _iso(c.closed_at), "notes": c.notes,
                 "kpis": json.loads(c.snapshot).get("kpis"), "snapshot": json.loads(c.snapshot),
                 "reopened_by": _who(user), "reopened_at": _iso(now), "reason": body.reason})
    c.history = json.dumps(past)
    c.status, c.reopened_by, c.reopened_at, c.reopen_reason = "Reopened", _who(user), now, body.reason
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="StoresDayClosing",
               detail=f"Reopened {body.date}: {body.reason[:120]}", ip=client_ip(request))
    return get_day(body.date, db, user)


@router.get("/history")
def history(limit: int = 30, db: Session = Depends(get_db), user=Depends(day_read)):
    """Recent closings, newest first."""
    rows = (db.query(StoresDayClosing).order_by(StoresDayClosing.closing_date.desc())
            .limit(max(1, min(limit, 366))).all())
    return {"items": [{"date": str(c.closing_date), "status": c.status, "closed_by": c.closed_by,
                       "closed_at": _iso(c.closed_at), "reopened_by": c.reopened_by, "reopened_at": _iso(c.reopened_at),
                       "times_reopened": len(json.loads(c.history)) if c.history else 0,
                       "kpis": json.loads(c.snapshot).get("kpis")} for c in rows]}
