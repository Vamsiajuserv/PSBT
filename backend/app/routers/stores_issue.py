"""Stores & Inventory — Issue & Return register, and Missing Items follow-up.

Issue & Return: tagged pieces lent out of the store for a while (a silver lamp for
abhishekam, an ornament for alankaram) on an issue slip — who took them, for what, and by
when they must come back. An Issued piece is still the temple's stock but not on a shelf;
on return it goes back to the shelf it left (or another), in Good or Damaged condition.
Only the Store Manager and the Administrator issue and take returns.

Missing Items: a stock check that does not find a piece makes it Missing and opens a case.
The case ends when the piece is found again (back In Store), or when a lost write-off —
asked for with a reason — is approved by the Committee (never by whoever asked).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..helpers import ist_today, next_code_seq, validate_pagination
from ..models import IssueLine, IssueSlip, MissingCase, Poojari, StockItem, StockMovement, StoreLocation
from ..security import RequireModule, RequireRole, log_action, client_ip, STORES_OFFICER
from ..committee import pick_member, check_approver, member_out   # one chosen member decides (2026-12-10)
from .stores import (ISSUED, KEPT, MISSING, WRITEOFF_REQ, ACT_ISSUED, ACT_KEPT, ACT_RETURNED, ACT_FOUND, _location, _loc_names, _move,
                     _who, mark_deity_used, take_pieces, merge_back, settle_bundle, is_bundle)

from ..helpers import like_text   # % and _ typed are not wildcards (QA 2026-12-13, 5-11)
router = APIRouter(prefix="/api/stores", tags=["stores-issue-missing"])
read = RequireModule("Stores")
custody = RequireRole(STORES_OFFICER)                      # issue / return: Store Manager + Administrator
finder = RequireRole(STORES_OFFICER)                      # mark found, report lost: Store Manager + Administrator
committee = RequireRole("Committee")                       # approve / reject a lost write-off (+ Administrator)

PURPOSES = ("Nithya pooja", "Abhishekam", "Alankaram", "Festival", "Procession", "Repair / Polish", "Other")
OPEN_CASE = ("Missing", "Write-off requested", "Change requested")
AWAITING_CASE = ("Write-off requested", "Change requested")      # the Committee has to decide these
IST = timedelta(hours=5, minutes=30)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _ist_day(dt: datetime | None) -> date | None:
    return (dt + IST).date() if dt else None


def _qty(v) -> str:
    d = Decimal(str(v)).normalize()
    return format(d.quantize(Decimal(1)) if d == d.to_integral() else d, "f")


# ── Issue & Return ───────────────────────────────────────────────────────────
RETURN_BY_MAX_DAYS = 365   # "Return by" at most a year ahead (the screen's DateField max too)


class IssueIn(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    issued_to: str = Field(..., min_length=2, max_length=120)
    poojari_id: int | None = None
    purpose: str = Field(..., min_length=2, max_length=80)
    return_by: date | None = None          # optional (2026-11-15): most things come back the same day
    notes: str | None = Field(default=None, max_length=500)
    # Bundles (2026-11-27): how many pieces of a bundle go out, by its id — left out = all of them
    pieces: dict[int, int] = Field(default_factory=dict)

    @field_validator("issued_to", "purpose")
    @classmethod
    def _strip(cls, v):
        v = (v or "").strip()
        if len(v) < 2:
            raise ValueError("This field is required.")
        return v


class ReturnLine(BaseModel):
    """How one piece ends its issue: back Good / Damaged, or Kept — the poojari / performer keeps it
    (a pancha after the pooja); then it leaves stock with the reason (never gold / silver)."""
    line_id: int
    condition: str = Field(default="Good", pattern="^(Good|Damaged|Kept)$")
    note: str | None = Field(default=None, max_length=200)
    weight_g: Decimal | None = Field(default=None, gt=0, le=1000000, decimal_places=3)   # gold / silver: weighed when it comes back
    # Bundles (2026-11-27): of the pieces out on this line, how many the poojari kept — the rest come back
    kept: int | None = Field(default=None, ge=0, le=500)


class ReturnIn(BaseModel):
    lines: list[ReturnLine] = Field(..., min_length=1, max_length=200)
    location_id: int | None = None     # blank = each piece back to the shelf it left
    committee_member_id: int | None = None   # gold / silver back at another weight: who approves it (2026-12-10)


def _slip_dict(db: Session, s: IssueSlip, names: dict | None = None) -> dict:
    names = names if names is not None else _loc_names(db)
    items = {i.id: i for i in db.query(StockItem).filter(StockItem.id.in_([l.stock_item_id for l in s.lines] or [0])).all()}
    lines = []
    for l in s.lines:
        it = items.get(l.stock_item_id)
        sent = (it.tagged_pieces or 1) if it and it.bundle_id else 1
        kept = sent if l.condition == "Kept" else (l.kept or 0)
        lines.append({"id": l.id, "stock_item_id": l.stock_item_id, "tag_id": l.tag_id,
                      "kept": kept, "back": (sent - kept) if l.returned_at else 0,     # QA 2026-12-13, 5-12
                      "item_name": it.item_name if it else None, "description": it.description if it else None,
                      "weight_g": float(it.weight_g) if it and it.weight_g is not None else None,
                      "pieces": (it.tagged_pieces or 1) if it and it.bundle_id else 1,   # a bundle's part: pieces sent out
                      "from_location": names.get(l.from_location_id), "from_location_id": l.from_location_id,
                      "returned_at": _iso(l.returned_at), "returned_by": l.returned_by, "condition": l.condition,
                      "return_note": l.return_note, "return_location": names.get(l.return_location_id)})
    out_n = sum(1 for l in s.lines if not l.returned_at)
    return {"id": s.id, "code": s.code, "issued_to": s.issued_to, "poojari_id": s.poojari_id, "purpose": s.purpose,
            "return_by": str(s.return_by) if s.return_by else None, "notes": s.notes, "status": s.status, "issued_by": s.issued_by,
            "issued_at": _iso(s.issued_at), "lines": lines, "out": out_n, "kit_id": s.kit_id, "kit_name": s.kit_name,
            "overdue": out_n > 0 and s.return_by is not None and s.return_by < ist_today()}


@router.get("/issue/meta")
def issue_meta(db: Session = Depends(get_db), user=Depends(read)):
    """Pick lists for the Issue drawer: purposes and active poojaris."""
    pj = (db.query(Poojari).filter(Poojari.active.is_(True), Poojari.deleted.isnot(True)).order_by(Poojari.name).all())
    return {"purposes": list(PURPOSES), "poojaris": [{"id": p.id, "name": p.name, "name_te": p.name_te} for p in pj]}


@router.get("/issue/summary")
def issue_summary(db: Session = Depends(get_db), user=Depends(read)):
    today = ist_today()
    # pieces, not lines: a bundle's part out on a slip counts all its pieces (2026-11-27)
    pcs = func.coalesce(func.sum(StockItem.tagged_pieces), 0)
    open_q = (db.query(pcs).select_from(IssueLine).join(StockItem, StockItem.id == IssueLine.stock_item_id)
              .filter(IssueLine.returned_at.is_(None)))
    out_now = int(open_q.scalar() or 0)
    overdue = int(open_q.join(IssueSlip, IssueSlip.id == IssueLine.slip_id).filter(IssueSlip.return_by < today).scalar() or 0)
    # returned = pieces that came back: the ones the poojari kept never did (QA 2026-12-13, 5-12)
    lines = (db.query(IssueLine, IssueSlip, StockItem.tagged_pieces).join(IssueSlip, IssueSlip.id == IssueLine.slip_id)
             .join(StockItem, StockItem.id == IssueLine.stock_item_id)
             .filter(or_(IssueSlip.issued_at >= datetime.combine(today, datetime.min.time()) - IST,
                         IssueLine.returned_at >= datetime.combine(today, datetime.min.time()) - IST)).all())
    issued_today = sum((n or 1) for l, s, n in lines if _ist_day(s.issued_at) == today)
    returned_today = sum(0 if l.condition == "Kept" else max(0, (n or 1) - (l.kept or 0))
                         for l, s, n in lines if _ist_day(l.returned_at) == today)
    return {"out_now": out_now, "overdue": overdue, "issued_today": issued_today, "returned_today": returned_today}


@router.get("/issue/count")
def issue_count(db: Session = Depends(get_db), user=Depends(read)):
    """Sidebar badge: pieces out, and how many of them are overdue."""
    s = issue_summary(db, user)
    return {"total": s["out_now"], "overdue": s["overdue"]}


@router.get("/issue")
def list_slips(tab: str = "out", q: str = "", db: Session = Depends(get_db), user=Depends(read),
               page: int = 1, size: int = 25):
    """Out now: every slip with a piece still out (overdue first). Overdue: those past their return date.
    History: all slips, newest first. Paged (2026-12-07) — History used to stop silently at 300."""
    page, size = validate_pagination(page, size)
    query = db.query(IssueSlip)
    if q.strip():
        like = like_text(q)
        query = query.filter(or_(IssueSlip.code.ilike(like, escape="\\"), IssueSlip.issued_to.ilike(like, escape="\\"), IssueSlip.purpose.ilike(like, escape="\\"),
                                 IssueSlip.id.in_(db.query(IssueLine.slip_id).filter(IssueLine.tag_id.ilike(like, escape="\\")))))
    if tab in ("out", "overdue"):
        query = query.filter(IssueSlip.status != "Returned")
        if tab == "overdue":
            query = query.filter(IssueSlip.return_by.isnot(None), IssueSlip.return_by < ist_today())
        query = query.order_by(IssueSlip.return_by, IssueSlip.id)
    else:
        query = query.order_by(IssueSlip.id.desc())
    total = query.count()
    names = _loc_names(db)
    return {"items": [_slip_dict(db, s, names) for s in query.offset((page - 1) * size).limit(size).all()], "total": total}


@router.get("/issue/{sid}")
def get_slip(sid: int, db: Session = Depends(get_db), user=Depends(read)):
    s = db.get(IssueSlip, sid)
    if not s:
        raise HTTPException(404, "Issue slip not found")
    return _slip_dict(db, s)


def create_slip(db: Session, user, body: IssueIn) -> IssueSlip:
    """Make the slip and mark its pieces Issued (flushed, not committed). Old slips made from a
    Festival Kit (removed 2026-11-15) still show its name."""
    if body.return_by and body.return_by < ist_today():
        raise HTTPException(422, "The return date cannot be in the past.")
    # …nor years ahead: a slip "due back 31 Dec 9999" never goes overdue (QA 2026-12-13, 5-9)
    if body.return_by and (body.return_by - ist_today()).days > RETURN_BY_MAX_DAYS:
        raise HTTPException(422, "The return date can be at most 1 year ahead.")
    if body.poojari_id and not db.get(Poojari, body.poojari_id):
        raise HTTPException(404, "Poojari not found")
    ids = sorted(set(body.ids))
    items = db.query(StockItem).filter(StockItem.id.in_(ids)).order_by(StockItem.tag_id).with_for_update().all()
    if len(items) != len(ids):
        raise HTTPException(404, "Some of the pieces were not found — reload and try again.")
    bad = [i.tag_id for i in items if i.status != "In Store"]
    if bad:
        raise HTTPException(409, f"Only pieces In Store can be issued: {', '.join(bad[:10])} — reload the list.")
    # A gold / silver piece whose weight change waits for the committee stays in the store until it is decided:
    # it could not be weighed back in at its real weight (QA 2026-12-13, 5-3)
    from .stores import open_change
    waiting = [i.tag_id for i in items if open_change(db, i.id)]
    if waiting:
        raise HTTPException(409, f"A weight change of {', '.join(waiting[:10])} is waiting for the committee — "
                                 "it can be issued once the change is decided.")
    seq = next_code_seq(db, "issue_slip", db.query(func.max(IssueSlip.id)).scalar() or 0)
    # a bundle sends out only the pieces asked for (a part, no new sticker) and stays on its shelf
    asked = getattr(body, "pieces", None) or {}
    items = [take_pieces(db, i, asked.get(i.id), user, f"issue ISS-{seq:04d}") for i in items]
    slip = IssueSlip(code=f"ISS-{seq:04d}", issued_to=body.issued_to, poojari_id=body.poojari_id, purpose=body.purpose,
                     return_by=body.return_by, notes=(body.notes or "").strip() or None, status="Open",
                     issued_by=_who(user), created_by=user.username)
    db.add(slip); db.flush()
    for i in items:
        db.add(IssueLine(slip_id=slip.id, stock_item_id=i.id, tag_id=i.tag_id, from_location_id=i.location_id))
        i.status = ISSUED
        weight = f" · {_qty(i.weight_g)} g" if i.weight_g is not None else (f" · {i.pieces} pieces" if i.bundle_id else "")
        _move(db, i, user, ACT_ISSUED, f"to {body.issued_to} for {body.purpose}{weight} — {slip.code}"
                                        + (f", return by {body.return_by}" if body.return_by else ""))
    db.flush()
    return slip


@router.post("/issue", status_code=201)
def issue_items(body: IssueIn, request: Request, db: Session = Depends(get_db), user=Depends(custody)):
    """Lend In Store pieces out on one slip. They become Issued until they come back."""
    slip = create_slip(db, user, body)
    db.commit(); db.refresh(slip)
    log_action(db, username=user.username, action="CREATE", entity="IssueSlip",
               detail=f"{slip.code}: {sum((db.get(StockItem, l.stock_item_id).tagged_pieces or 1) for l in slip.lines)} piece(s) to {body.issued_to} for {body.purpose}, return by {body.return_by}",
               ip=client_ip(request))
    return _slip_dict(db, slip)


@router.post("/issue/{sid}/return")
def return_items(sid: int, body: ReturnIn, request: Request, db: Session = Depends(get_db), user=Depends(custody)):
    """Close pieces on a slip (all or some): back to the shelf it left (or the chosen one) and
    marked Used — or Kept by the poojari / performer, which takes it out of stock (reason needed,
    never gold / silver)."""
    from .metal_rates import metal_of
    slip = db.query(IssueSlip).filter(IssueSlip.id == sid).with_for_update().first()
    if not slip:
        raise HTTPException(404, "Issue slip not found")
    open_lines = {l.id: l for l in slip.lines if not l.returned_at}
    weighed = []                      # gold / silver back at another weight: the committee is told
    want = [r.line_id for r in body.lines]
    if len(set(want)) != len(want) or any(lid not in open_lines for lid in want):
        raise HTTPException(409, "Some of these pieces are already back or not on this slip — reload the slip.")
    to = _location(db, body.location_id) if body.location_id else None
    names = _loc_names(db)
    now = _utcnow()
    for r in body.lines:
        line = open_lines[r.line_id]
        item = db.query(StockItem).filter(StockItem.id == line.stock_item_id).with_for_update().first()
        if not item or item.status != ISSUED:
            raise HTTPException(409, f"{line.tag_id} is not out on issue any more — reload the slip.")
        note = (r.note or "").strip() or None
        if r.condition == "Kept":
            if item.weight_g is not None or metal_of(item.item_name):
                raise HTTPException(422, f"{line.tag_id} is gold / silver — it must come back to the store (or be reported lost).")
            if not note or len(note) < 3:
                raise HTTPException(422, f"{line.tag_id}: write why the poojari kept it.")
            line.returned_at, line.returned_by, line.condition, line.return_note = now, _who(user), "Kept", note
            item.status = KEPT
            _move(db, item, user, ACT_KEPT, f"{slip.code} · {slip.issued_to} · {note}")
            settle_bundle(db, item, user)          # a bundle whose every piece is gone is Used Up
            continue
        if r.kept:                               # some of a bundle's pieces kept, the rest come back
            if not item.bundle_id or r.kept >= (item.pieces or 1):
                raise HTTPException(422, f"{line.tag_id}: choose Kept by poojari when every piece was kept.")
            if not note or len(note) < 3:
                raise HTTPException(422, f"{line.tag_id}: write why the poojari kept it.")
            k = take_pieces(db, item, r.kept, user, f"kept — {slip.code}")
            k.status = KEPT
            line.kept = r.kept                   # shown on the slip (QA 2026-12-13, 5-12)
            _move(db, k, user, ACT_KEPT, f"{slip.code} · {slip.issued_to} · {note}")
        # Gold / silver come back on the scale (2026-11-15): another weight than when it went out
        # (more than 0.01 g) goes to the committee as a weight change — the piece is back in store either way
        if item.weight_g is not None:
            if r.weight_g is None:
                raise HTTPException(422, f"{line.tag_id}: weigh it and enter the weight (g).")
            if abs(Decimal(str(r.weight_g)) - Decimal(str(item.weight_g))) > Decimal("0.01"):
                from .stores import open_change, request_change
                if open_change(db, item.id):
                    # issued before 5-3 while a change was already waiting: the piece still comes back; the
                    # weight found is kept in its history for the committee's decision (QA 2026-12-13, 5-3)
                    note = (f"weighed {_qty(r.weight_g)} g — a weight change is already waiting for the committee"
                            + (f" · {note}" if note else ""))[:200]
                else:
                    weighed.append((request_change(db, item, user, "Weight", {"weight_g": str(r.weight_g)},
                                                   f"Weighed on return of {slip.code}" + (f" · {note}" if note else ""),
                                                   body.committee_member_id), item))
        dest = to
        if item.bundle_id:                      # a bundle's pieces go back into the bundle, on its shelf
            root = db.get(StockItem, item.bundle_id)
            dest = db.get(StoreLocation, root.location_id) if root and root.location_id else dest
        if dest is None:
            prev = db.get(StoreLocation, line.from_location_id) if line.from_location_id else None
            if not prev or not prev.active:
                raise HTTPException(422, f"{line.tag_id}: its old location is not active — choose where to put it back.")
            dest = prev
        line.returned_at, line.returned_by, line.condition, line.return_note = now, _who(user), r.condition, note
        line.return_location_id = dest.id
        item.status, item.location_id = "In Store", dest.id
        cond = "Good" if r.condition == "Good" else "Damaged on return"
        _move(db, item, user, ACT_RETURNED, f"{slip.code} · {cond}" + (f" · {note}" if note else "") + f" — back to {dest.name}")
        # back from use: marked Used, with what it was used for (any purpose, 2026-11-15)
        mark_deity_used(db, item, user, f"{slip.purpose} — {slip.code}" + (f" ({slip.kit_name})" if slip.kit_name else ""))
        merge_back(db, item, user, f"{slip.code} · {cond}" + (f" · {note}" if note else ""))
    left = sum(1 for l in slip.lines if not l.returned_at)
    slip.status = "Returned" if left == 0 else "Partly returned"
    db.commit(); db.refresh(slip)
    if weighed:
        from .stores import change_alert
        for case, it in weighed:
            change_alert(db, case, it, user)
    damaged = [r for r in body.lines if r.condition == "Damaged"]
    kept = [r for r in body.lines if r.condition == "Kept"]
    log_action(db, username=user.username, action="UPDATE", entity="IssueSlip",
               detail=f"{slip.code}: {len(body.lines) - len(kept)} piece(s) returned" + (f", {len(damaged)} damaged" if damaged else "")
                      + (f", {len(kept)} kept by the poojari" if kept else "")
                      + (f", {left} still out" if left else ""), ip=client_ip(request))
    return _slip_dict(db, slip, names)


# ── Missing Items ────────────────────────────────────────────────────────────
class FoundIn(BaseModel):
    location_id: int
    note: str | None = Field(default=None, max_length=200)


class ReasonIn(BaseModel):
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v):
        v = (v or "").strip()
        if len(v) < 5:
            raise ValueError("Enter the reason (at least 5 characters).")
        return v


class LostIn(ReasonIn):
    committee_member_id: int | None = None   # required: the ONE member who decides the write-off (2026-12-10)


def _case_dict(c: MissingCase, item: StockItem | None, names: dict) -> dict:
    since = c.missing_since
    from sqlalchemy.orm import object_session
    return {**member_out(object_session(c), c.committee_member_id),    # who decides it (2026-12-10)
            "id": c.id, "stock_item_id": c.stock_item_id, "tag_id": c.tag_id, "check_code": c.check_code, "kind": c.kind or "Missing",
            "item_name": item.item_name if item else None, "description": item.description if item else None,
            "weight_g": float(item.weight_g) if item and item.weight_g is not None else None,
            "est_value": float(item.est_value) if item and item.est_value is not None else None,
            "pieces": (item.tagged_pieces or 1) if item and item.bundle_id else 1,   # a bundle's part (2026-11-27)
            "donor_name": item.donor_name if item else None,
            "location": names.get(c.location_id), "location_id": c.location_id, "status": c.status,
            "missing_since": _iso(since), "days": (ist_today() - _ist_day(since)).days if since else None,
            "reported_by": c.reported_by, "reported_by_user": c.reported_by_user, "reported_at": _iso(c.reported_at),
            "report_reason": c.report_reason, "decided_by": c.decided_by, "decided_at": _iso(c.decided_at),
            "decision_note": c.decision_note, "found_by": c.found_by, "found_at": _iso(c.found_at),
            "found_location": names.get(c.found_location_id), "found_note": c.found_note}


def _alert(db: Session, stage: str, c: MissingCase, item: StockItem | None, user, what: str | None = None,
           reason: str | None = None) -> None:
    """Stores approvals in the bell (2026-11-15): asked → Committee; decided → cleared for every member;
    rejected → Store Manager + Administrator."""
    from ..staff_alerts import stores_alert
    stores_alert(db, stage, entity="MissingCase", entity_id=c.id, actor=user,
                 params={"tag": c.tag_id, "item": (item.description or item.item_name) if item else None,
                         "kind": c.kind, "what": what, "reason": reason})


def _open_case(db: Session, cid: int) -> tuple[MissingCase, StockItem]:
    c = db.query(MissingCase).filter(MissingCase.id == cid).with_for_update().first()
    if not c:
        raise HTTPException(404, "Missing case not found")
    item = db.query(StockItem).filter(StockItem.id == c.stock_item_id).with_for_update().first()
    return c, item


def _day_bounds_utc(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    """IST calendar days → naive-UTC [start, end) for filtering stored timestamps. A From date after the
    To date is refused (422) rather than quietly listing nothing (2026-12-10)."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "The To date cannot be before the From date.")
    start = datetime.combine(date_from, datetime.min.time()) - IST if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), datetime.min.time()) - IST if date_to else None
    return start, end


@router.get("/missing")
def list_missing(status: str = "open", db: Session = Depends(get_db), user=Depends(read),
                 q: str = "", category_id: int | None = None, location_id: int | None = None,
                 date_from: date | None = None, date_to: date | None = None, page: int = 1, size: int = 50,
                 kind: str = ""):
    """open: Missing + Write-off requested + Change requested (oldest first). closed: Found + Lost + … (newest first).
    Part of open (2026-12-11, the "Awaiting committee" / "Missing now" chips): awaiting = only what the
    Committee has to decide; missing = only pieces still not found — the same as the summary's counts.
    q matches the piece ID, the item, or the donor; dates are when the case was opened (IST).
    kind (2026-12-07): Damaged | Missing | Change (a gold / silver correction or weight change)."""
    page, size = validate_pagination(page, size)
    query = db.query(MissingCase)
    shown = {"open": OPEN_CASE, "awaiting": AWAITING_CASE, "missing": ("Missing",)}.get(status)
    query = (query.filter(MissingCase.status.in_(shown)).order_by(MissingCase.missing_since, MissingCase.id) if shown
             else query.filter(MissingCase.status.in_(("Found", "Lost", "Rejected", "Approved"))).order_by(MissingCase.id.desc()))
    if q.strip():
        like = like_text(q)
        matching = db.query(StockItem.id).filter(or_(StockItem.tag_id.ilike(like, escape="\\"), StockItem.item_name.ilike(like, escape="\\"),
                                                     StockItem.description.ilike(like, escape="\\"), StockItem.donor_name.ilike(like, escape="\\")))
        query = query.filter(or_(MissingCase.tag_id.ilike(like, escape="\\"), MissingCase.check_code.ilike(like, escape="\\"),
                                 MissingCase.stock_item_id.in_(matching)))
    if kind == "Change":
        query = query.filter(MissingCase.kind.in_(("Correction", "Weight")))
    elif kind == "Damaged":
        query = query.filter(MissingCase.kind == "Damaged")
    elif kind == "Missing":
        query = query.filter(or_(MissingCase.kind.is_(None), MissingCase.kind == "Missing"))
    if category_id:
        query = query.filter(MissingCase.stock_item_id.in_(db.query(StockItem.id).filter(StockItem.category_id == category_id)))
    if location_id:
        query = query.filter(MissingCase.location_id == location_id)
    start, end = _day_bounds_utc(date_from, date_to)
    if start:
        query = query.filter(MissingCase.missing_since >= start)
    if end:
        query = query.filter(MissingCase.missing_since < end)
    total = query.count()
    cases = query.offset((page - 1) * size).limit(size).all()
    items = {i.id: i for i in db.query(StockItem).filter(StockItem.id.in_([c.stock_item_id for c in cases] or [0])).all()}
    names = _loc_names(db)
    return {"items": [_case_dict(c, items.get(c.stock_item_id), names) for c in cases], "total": total}


@router.get("/missing/summary")
def missing_summary(db: Session = Depends(get_db), user=Depends(read)):
    month_start = ist_today().replace(day=1)
    start_utc = datetime.combine(month_start, datetime.min.time()) - IST
    count = lambda *f: db.query(func.count(MissingCase.id)).filter(*f).scalar() or 0
    damaged = MissingCase.kind == "Damaged"
    # 2026-12-07: "Missing now" is only pieces not found; awaiting = every write-off and gold / silver change
    # the Committee has to decide; a damaged write-off is not counted as lost
    return {"missing_now": count(MissingCase.status == "Missing"),
            "awaiting_committee": count(MissingCase.status.in_(("Write-off requested", "Change requested"))),
            "found_month": count(MissingCase.status == "Found", MissingCase.found_at >= start_utc),
            "lost_month": count(MissingCase.status == "Lost", ~damaged | MissingCase.kind.is_(None), MissingCase.decided_at >= start_utc),
            "damaged_month": count(MissingCase.status == "Lost", damaged, MissingCase.decided_at >= start_utc),
            "shortages_waiting": _shortages_waiting(db)}


def _shortages_waiting(db: Session) -> int:
    """Consumable count shortages waiting for the Committee — decided on this screen too (2026-12-07)."""
    from ..models import ConsumableUse
    from .consumables import PENDING
    return db.query(func.count(ConsumableUse.id)).filter(ConsumableUse.status == PENDING).scalar() or 0


@router.get("/missing/count")
def missing_count(db: Session = Depends(get_db), user=Depends(read)):
    """Sidebar badge and Overview tile: everything open here — cases and consumable count shortages.
    awaiting: what the Committee has to decide; missing: pieces still being looked for (2026-12-07)."""
    count = lambda *f: db.query(func.count(MissingCase.id)).filter(*f).scalar() or 0
    open_cases, shortages = count(MissingCase.status.in_(OPEN_CASE)), _shortages_waiting(db)
    return {"total": open_cases + shortages,
            "awaiting": count(MissingCase.status.in_(("Write-off requested", "Change requested"))) + shortages,
            "missing": count(MissingCase.status == "Missing")}


@router.post("/missing/{cid}/found")
def mark_found(cid: int, body: FoundIn, request: Request, db: Session = Depends(get_db), user=Depends(finder)):
    """The piece turned up: back In Store at the chosen location; the case closes."""
    c, item = _open_case(db, cid)
    if c.status not in OPEN_CASE or not item or item.status != MISSING:
        raise HTTPException(409, "This case is already closed — reload the list.")
    asked = c.status == "Write-off requested"      # found while its write-off waited for the committee
    loc = _location(db, body.location_id)
    note = (body.note or "").strip() or None
    c.status, c.found_by, c.found_at, c.found_location_id, c.found_note = "Found", _who(user), _utcnow(), loc.id, note
    item.status, item.location_id = "In Store", loc.id
    _move(db, item, user, ACT_FOUND, f"in {loc.name}" + (f" · {note}" if note else ""))
    merge_back(db, item, user, f"found — {c.tag_id}")       # a bundle's missing pieces go back into it
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
               detail=f"{c.tag_id} found in {loc.name}", ip=client_ip(request))
    if asked:      # nothing is left for the member to decide: the "waiting" alert is settled (QA 2026-12-13, 7-10)
        _alert(db, "settled", c, item, user)
    return _case_dict(c, item, _loc_names(db))


@router.post("/missing/{cid}/report-lost")
def report_lost(cid: int, body: LostIn, request: Request, db: Session = Depends(get_db), user=Depends(finder)):
    """Ask the committee member chosen (2026-12-10) to write the piece off as lost."""
    c, item = _open_case(db, cid)
    if c.status != "Missing":
        raise HTTPException(409, "A write-off was already asked for, or the case is closed — reload the list.")
    member = pick_member(db, body.committee_member_id, "Choose the committee member who will approve the write-off.")
    c.status, c.reported_by, c.reported_by_user, c.reported_at, c.report_reason = (
        "Write-off requested", _who(user), user.username, _utcnow(), body.reason)
    c.committee_member_id = member.id
    c.decided_by = c.decided_at = c.decision_note = None
    _move(db, item, user, "Write-off requested", body.reason)
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
               detail=f"{c.tag_id}: lost write-off requested — {body.reason[:120]}", ip=client_ip(request))
    _alert(db, "write_off", c, item, user, what="Missing — reported lost", reason=body.reason)
    return _case_dict(c, item, _loc_names(db))


def _decider(db: Session, c: MissingCase, user, self_msg: str) -> tuple[str, str]:
    """Who decides (for the record) and the log's " on behalf of …" — only the member chosen on the case,
    or the Administrator on their behalf (2026-12-10); an older case with no member: any Committee
    member or the Administrator. Never the person who asked."""
    on_behalf = check_approver(db, user, c.committee_member_id, recorded_by=c.reported_by_user, self_msg=self_msg)
    who = f"{_who(user)} on behalf of {on_behalf}"[:120] if on_behalf else _who(user)
    return who, (f" — on behalf of {on_behalf}" if on_behalf else "")


@router.post("/missing/{cid}/approve")
def approve_lost(cid: int, request: Request, db: Session = Depends(get_db), user=Depends(committee)):
    """Committee approves: the piece is written off (lost / damaged) — or, for a gold / silver change, the
    asked weight is applied (no purity since 2026-11-20, client)."""
    c, item = _open_case(db, cid)
    change = c.kind in ("Correction", "Weight")
    if not change and c.status != "Write-off requested":
        raise HTTPException(409, "No write-off is waiting for approval on this case.")
    if change and c.status != "Change requested":
        raise HTTPException(409, "No change is waiting for approval on this case.")
    who, behalf = _decider(db, c, user, "The person who asked for the change cannot approve it." if change
                           else "The person who asked for the write-off cannot approve it.")
    if change:                                       # a gold / silver change: apply it
        from .stores import apply_change
        c.status, c.decided_by, c.decided_at = "Approved", who, _utcnow()
        apply_change(db, item, c, user)
        db.commit()
        log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
                   detail=f"{c.tag_id}: change approved (asked by {c.reported_by}){behalf}", ip=client_ip(request))
        _alert(db, "decided", c, item, user)
        return _case_dict(c, item, _loc_names(db))
    damaged = (c.kind or "Missing") == "Damaged"
    c.status, c.decided_by, c.decided_at = "Lost", who, _utcnow()
    item.status, item.open_sale_price = "Written Off", None
    _move(db, item, user, "Written off", f"{'Damaged' if damaged else 'Lost'} — {c.report_reason} (approved by {who})")
    settle_bundle(db, item, user)                             # a bundle whose every piece is gone is Used Up
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
               detail=f"{c.tag_id}: written off as {'damaged' if damaged else 'lost'} (asked by {c.reported_by}){behalf}",
               ip=client_ip(request))
    _alert(db, "decided", c, item, user)
    return _case_dict(c, item, _loc_names(db))


@router.post("/missing/{cid}/reject")
def reject_lost(cid: int, body: ReasonIn, request: Request, db: Session = Depends(get_db), user=Depends(committee)):
    """Committee rejects the write-off: the piece stays Missing and the search goes on."""
    c, item = _open_case(db, cid)
    if c.kind in ("Correction", "Weight") and c.status == "Change requested":
        who, behalf = _decider(db, c, user, "The person who asked for the change cannot decide on it.")
        c.status, c.decided_by, c.decided_at, c.decision_note = "Rejected", who, _utcnow(), body.reason
        _move(db, item, user, "Change rejected", f"{body.reason} ({who})")
        db.commit()
        log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
                   detail=f"{c.tag_id}: change rejected — {body.reason[:120]}{behalf}", ip=client_ip(request))
        _alert(db, "rejected", c, item, user, what="Gold / silver change", reason=body.reason)
        return _case_dict(c, item, _loc_names(db))
    if c.status != "Write-off requested":
        raise HTTPException(409, "No write-off is waiting for approval on this case.")
    who, behalf = _decider(db, c, user, "The person who asked for the write-off cannot decide on it.")
    if (c.kind or "Missing") == "Damaged":      # a damaged piece: the write-off is refused — it stays in store
        c.status, c.decided_by, c.decided_at, c.decision_note = "Rejected", who, _utcnow(), body.reason
        if item.status == WRITEOFF_REQ:
            item.status = "In Store" if item.location_id else "Awaiting Placement"
            merge_back(db, item, user, f"write-off rejected — {c.tag_id}")   # a bundle's pieces go back into it
    else:
        c.status, c.decided_by, c.decided_at, c.decision_note = "Missing", who, _utcnow(), body.reason
    _move(db, item, user, "Write-off rejected", f"{body.reason} ({who})")
    db.commit()
    log_action(db, username=user.username, action="UPDATE", entity="MissingCase",
               detail=f"{c.tag_id}: lost write-off rejected — {body.reason[:120]}{behalf}", ip=client_ip(request))
    _alert(db, "rejected", c, item, user, what="Write-off", reason=body.reason)
    return _case_dict(c, item, _loc_names(db))
