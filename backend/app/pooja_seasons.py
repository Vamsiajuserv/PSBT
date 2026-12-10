"""A festival pooja's season, set in Pooja Master (client, 2026-12-10).

Festival Master was removed: staff take festival dates from outside calendars, and the Administrator
types a Festival-category pooja's "Season from" / "Season to" and its plan prices in Pooja Master.

Behind the scenes each season is still a `Festival` row (name = the pooja, pooja_ids = that pooja,
start / end = the season, status follows the pooja), so bookings.festival_id, the Festival Collection
report, the booking window check and festival_expiry keep working on the same data:

* A pooja's *current* season is its running or coming season (the earliest one), else its latest one.
* Changing the dates of a running / coming season updates that row; dates typed after the old season
  ended make a new row (the old one stays for the reports).
* An old row that links several poojas is shown as the season of each; editing one pooja's season splits
  that pooja off into a row of its own — the other poojas' dates never move.
* A Festival pooja is Active only with season dates that are not over and a fixed price on every active
  plan (422 otherwise). The day after "Season to" festival_expiry switches it off.
"""
import json
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import festival_expiry as fx
from .helpers import ist_today
from .models import AuditLog, Festival, Pooja

FESTIVAL = "Festival"

NO_DATES = "Set the season dates (Season from and Season to) and the price before making this festival pooja Active."
OVER = "This pooja's season is over. Set the new season dates and price before making it Active."
NO_PRICE = "Enter the price of every plan of a festival pooja (Committee Decided is not used for festival poojas)."
BOTH_DATES = "Enter both season dates: Season from and Season to."
ORDER = "Season to cannot be before Season from."


def parse_day(v, bad: str) -> date | None:
    """A date from a request body ('' / None = no date); `bad` is the message for a wrong one."""
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        raise HTTPException(422, bad)


def season_rows(db: Session, pooja_id: int) -> list[Festival]:
    return [f for f in db.query(Festival).filter(Festival.start_date.isnot(None)).all()
            if pooja_id in fx.pooja_ids_of(f)]


def current_season(db: Session, pooja_id: int, today: date | None = None) -> Festival | None:
    """The running or next season (earliest first), else the latest one that ended."""
    today = today or ist_today()
    rows = season_rows(db, pooja_id)
    live = [f for f in rows if not fx.is_over(f, today)]
    if live:
        return min(live, key=lambda f: (f.start_date, f.id))
    return max(rows, key=lambda f: (fx.last_day(f), f.id)) if rows else None


def season_dict(f: Festival | None, today: date | None = None) -> dict | None:
    if f is None:
        return None
    today = today or ist_today()
    end = fx.last_day(f)
    return {"id": f.id, "from": str(f.start_date), "to": str(end),
            "running": f.start_date <= today <= end, "over": fx.is_over(f, today)}


def read_season(body: dict) -> tuple[date | None, date | None] | None:
    """The season dates in a Pooja Master save: None when the body has none (no change); refuses one
    date without the other and an end before the start."""
    if "season_from" not in body and "season_to" not in body:
        return None
    start = parse_day(body.get("season_from"), "Invalid Season from date. Use YYYY-MM-DD.")
    end = parse_day(body.get("season_to"), "Invalid Season to date. Use YYYY-MM-DD.")
    if not start and not end:
        return None
    if not start or not end:
        raise HTTPException(422, BOTH_DATES)
    if end < start:
        raise HTTPException(422, ORDER)
    return start, end


def assert_priced(p: Pooja) -> None:
    """Every active plan of a festival pooja has a fixed price (0 = free is a price)."""
    if any(pl.active is not False and (pl.committee_decided or pl.fee is None) for pl in p.plans):
        raise HTTPException(422, NO_PRICE)


def assert_can_be_active(db: Session, p: Pooja, season: tuple[date, date] | None = None,
                         today: date | None = None) -> None:
    """A Festival pooja is Active only inside / before a season with dates, and with prices."""
    today = today or ist_today()
    if season is None:
        cur = current_season(db, p.id, today)
        season = (cur.start_date, fx.last_day(cur)) if cur is not None and cur.end_date else None
    if season is None:
        raise HTTPException(422, NO_DATES)
    if season[1] < today:
        raise HTTPException(422, OVER)
    assert_priced(p)


def _next_code(db: Session) -> str:
    from sqlalchemy import func
    seq = (db.query(func.count(Festival.id)).scalar() or 0) + 1
    while db.query(Festival.id).filter(Festival.code == f"FEST-{seq:04d}").first():
        seq += 1
    return f"FEST-{seq:04d}"


def _log(db: Session, by: str, detail: str, ip: str | None) -> None:
    db.add(AuditLog(username=by, action="UPDATE", entity="Festival", detail=detail, status="SUCCESS", ip=ip))


def _own(f: Festival, pooja_id: int) -> bool:
    return fx.pooja_ids_of(f) == [pooja_id]


def _sync_status(f: Festival, p: Pooja, today: date) -> None:
    """The season row follows its pooja: Active while the pooja is on and the season not over. A row
    still shared with other poojas is never switched off for one of them."""
    if p.active and not fx.is_over(f, today):
        f.status = "Active"
    elif _own(f, p.id):
        f.status = "Inactive"


def save_season(db: Session, p: Pooja, season: tuple[date, date] | None, by: str,
                ip: str | None = None, today: date | None = None) -> Festival | None:
    """Store the season typed in Pooja Master (see the module notes) and keep the row's status in step
    with the pooja. `season` None = dates unchanged. The caller commits."""
    today = today or ist_today()
    cur = current_season(db, p.id, today)
    if season is not None:
        start, end = season
        same = cur is not None and cur.start_date == start and fx.last_day(cur) == end
        if not same:
            if cur is not None and not fx.is_over(cur, today) and _own(cur, p.id):
                cur.start_date, cur.end_date = start, end
                _log(db, by, f"{p.name}: season {start} to {end}", ip)
            else:
                if cur is not None and not fx.is_over(cur, today):     # shared with other poojas: split off
                    cur.pooja_ids = ",".join(str(i) for i in fx.pooja_ids_of(cur) if i != p.id)
                cur = Festival(code=_next_code(db), name=p.name, start_date=start, end_date=end,
                               pooja_ids=str(p.id), status="Inactive")
                db.add(cur)
                _log(db, by, f"{p.name}: new season {start} to {end}", ip)
    if cur is not None:
        _sync_status(cur, p, today)
    db.flush()
    return cur


# ── one-time data fix (startup) ─────────────────────────────────────────────
def _fee(v) -> Decimal | None:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not d.is_finite() or d <= 0:
        return None
    return d.quantize(Decimal("1"))


def copy_committee_fees(db: Session) -> int:
    """Festival poojas take their price from the plan fee (2026-12-10). A Festival-category plan still
    "Committee Decided" gets the fee the committee last gave for it (the newest Festival row with a fee
    for that plan) and becomes a fixed-price plan. A plan with no known fee is left as it is — booking
    it still says the committee has not decided the price, until the Administrator types one in Pooja
    Master. Idempotent: converted plans are not committee-decided any more. Commits."""
    rows = sorted(db.query(Festival).filter(Festival.plan_fees.isnot(None)).all(),
                  key=lambda f: (f.start_date or date.min, f.id), reverse=True)
    fees: list[tuple[set[int], dict]] = []
    for f in rows:
        try:
            fees.append((set(fx.pooja_ids_of(f)), json.loads(f.plan_fees) or {}))
        except (TypeError, ValueError):
            continue
    changed = 0
    for p in db.query(Pooja).filter(Pooja.category == FESTIVAL).all():
        for pl in p.plans:
            if not pl.committee_decided:
                continue
            fee = next((_fee(m.get(str(pl.id))) for ids, m in fees
                        if p.id in ids and _fee(m.get(str(pl.id))) is not None), None)
            if fee is None:
                continue
            pl.fee, pl.committee_decided = fee, False
            db.add(AuditLog(username="auto", action="UPDATE", entity="PoojaPlan", status="SUCCESS",
                            detail=f"{p.name} / {pl.plan_name} → ₹{fee}"))
            changed += 1
    if changed:
        db.commit()
    return changed


def copy_committee_fees_on_startup() -> None:
    from .database import SessionLocal
    db = SessionLocal()
    try:
        copy_committee_fees(db)
    finally:
        db.close()
