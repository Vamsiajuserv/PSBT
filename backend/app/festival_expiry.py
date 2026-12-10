"""Festival poojas switch themselves off after the festival (client, 2026-12-10).

The day after a festival's last day (IST) the festival becomes Inactive and its Festival poojas
become inactive (Pooja.active = False), so they leave every pooja list — Counter Billing, Advance
Booking, the public site. Each change is written to the audit log by "auto". They stay off until
the Administrator types the new season dates (and price) in Pooja Master and switches the pooja on
(app/pooja_seasons.py — since 2026-12-10 a "festival" row here is a festival pooja's season; Festival
Master was removed).

A pooja linked to more than one festival (Vinayaka Chavithi 2026 and 2027) stays on while ANOTHER
Active festival that is running or still to come links it. Only Festival-category poojas are
switched — a Daily pooja linked to a festival for its price is never turned off.

`expire_festivals(db)` is what the tests call; a background loop (main.py, every 5 minutes,
`FESTIVAL_EXPIRY=off` disables it) runs it at startup and then every few minutes.
"""
import logging
import threading
import time as _time
from datetime import date

from sqlalchemy.orm import Session

from .helpers import ist_today
from .models import AuditLog, Festival, Pooja

logger = logging.getLogger(__name__)

AUTO_BY = "auto"
INTERVAL_SECONDS = 300


def pooja_ids_of(f: Festival) -> list[int]:
    return [int(i) for i in (f.pooja_ids or "").split(",") if i.strip().isdigit()]


def last_day(f: Festival) -> date | None:
    """A festival's last day: its end date, or its start date when it has no end date."""
    return f.end_date or f.start_date


def is_over(f: Festival, today: date | None = None) -> bool:
    end = last_day(f)
    return bool(end and end < (today or ist_today()))


def _kept_on_by_others(db: Session, f: Festival, today: date) -> set[int]:
    """Poojas another Active festival (running or still to come) links."""
    keep: set[int] = set()
    for o in db.query(Festival).filter(Festival.status == "Active", Festival.id != f.id).all():
        if not is_over(o, today):
            keep.update(pooja_ids_of(o))
    return keep


def _log(db: Session, username: str, detail: str, entity: str, ip: str | None = None) -> None:
    db.add(AuditLog(username=username, action="UPDATE", entity=entity, detail=detail, status="SUCCESS", ip=ip))


def switch_off_poojas(db: Session, f: Festival, by: str, ip: str | None = None, today: date | None = None) -> list[Pooja]:
    """Turn off the festival's Festival poojas no other running / coming Active festival links.
    Adds audit rows; the caller commits."""
    today = today or ist_today()
    ids = pooja_ids_of(f)
    if not ids:
        return []
    keep = _kept_on_by_others(db, f, today)
    off = []
    for p in db.query(Pooja).filter(Pooja.id.in_(ids)).all():
        if p.category == "Festival" and p.active and p.id not in keep:
            p.active = False
            off.append(p)
            _log(db, by, f"{p.name} → Inactive (festival {f.name} {'is over' if is_over(f, today) else 'set Inactive'})", "Pooja", ip)
    return off


def expire_festivals(db: Session, today: date | None = None) -> int:
    """Set every Active festival whose last day has passed Inactive and switch its poojas off.
    Returns how many festivals were closed."""
    today = today or ist_today()
    over = [f for f in db.query(Festival).filter(Festival.status == "Active").all() if is_over(f, today)]
    for f in over:
        f.status = "Inactive"
        _log(db, AUTO_BY, f"{f.name} → Inactive (ended {last_day(f)})", "Festival")
    # festivals first, then poojas — a pooja linked to two finished festivals is judged on both closed
    db.flush()
    for f in over:
        switch_off_poojas(db, f, AUTO_BY, today=today)
    if over:
        db.commit()
    return len(over)


def run_once() -> int:
    from .database import SessionLocal
    db = SessionLocal()
    try:
        return expire_festivals(db)
    finally:
        db.close()


def start_background_loop(interval: int = INTERVAL_SECONDS) -> threading.Thread:
    """Run expire_festivals now and then every `interval` seconds, for the life of the process."""
    def loop():
        while True:
            try:
                run_once()
            except Exception:
                logger.exception("festival expiry run failed")
            _time.sleep(interval)
    t = threading.Thread(target=loop, name="festival-expiry", daemon=True)
    t.start()
    return t
