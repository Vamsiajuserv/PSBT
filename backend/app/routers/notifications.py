"""Notifications — channel config, delivery log, templates and test send (admin)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import NotificationLog
from ..schemas import NotificationConfigUpdateIn, NotificationTestIn
from ..security import require_admin, log_action, client_ip
from ..helpers import sort_expr, validate_pagination
from .. import notifications as notif

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _channels(db):
    return [{"channel": c, "enabled": notif.channel_enabled(db, c),
             "provider": notif.provider_for(c), "configured": notif.channel_configured(c)}
            for c in notif.CHANNELS]


@router.get("/config")
def get_config(db: Session = Depends(get_db), admin=Depends(require_admin)):
    return {"channels": _channels(db), "language": notif.message_language(db), "languages": notif.LANGUAGES,
            "events": [{"key": k, "label": v} for k, v in notif.EVENTS.items() if k != "test"]}


@router.put("/config")
def update_config(body: NotificationConfigUpdateIn, request: Request, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Update notification channel enabled/disabled status.

    API-011: Uses typed NotificationConfigUpdateIn schema for input validation.
    Provider credentials are env-managed and never accepted/stored via the API.
    """
    changed = []
    body_dict = body.model_dump(exclude_none=True)
    for ch in notif.CHANNELS:
        if ch in body_dict:
            notif.set_channel_enabled(db, ch, bool(body_dict[ch]), by=admin.username)
            changed.append(f"{ch}={'on' if body_dict[ch] else 'off'}")
    if body.language:
        notif.set_message_language(db, body.language, by=admin.username)
        changed.append(f"language={body.language}")
    db.commit()
    log_action(db, username=admin.username, action="UPDATE", entity="NotificationConfig",
               detail=", ".join(changed) or "no change", ip=client_ip(request))
    return {"channels": _channels(db), "language": notif.message_language(db)}


@router.get("/stats")
def stats(db: Session = Depends(get_db), admin=Depends(require_admin)):
    out = {"SENT": 0, "FAILED": 0, "SKIPPED": 0, "DISABLED": 0, "total": 0}
    for status, cnt in db.query(NotificationLog.status, func.count()).group_by(NotificationLog.status).all():
        out[status] = cnt
        out["total"] += cnt
    return out


@router.get("/logs")
def logs(q: str = "", channel: str = "", status: str = "", event: str = "",
         sort_by: str = "", sort_dir: str = "desc",
         page: int = 1, size: int = 15, db: Session = Depends(get_db), admin=Depends(require_admin)):
    page, size = validate_pagination(page, size)   # page 0 / negative was a 500 (QA 2026-12-13, 1-1)
    query = db.query(NotificationLog)
    if q:
        like = f"%{q}%"
        query = query.filter((NotificationLog.recipient.ilike(like)) | (NotificationLog.body.ilike(like)))
    if channel:
        query = query.filter(NotificationLog.channel == channel)
    if status:
        query = query.filter(NotificationLog.status == status)
    if event:
        query = query.filter(NotificationLog.event == event)
    total = query.count()
    sort_cols = {"ts": NotificationLog.ts, "event_label": NotificationLog.event,
                 "status": NotificationLog.status, "channel": NotificationLog.channel}
    if sort_by in sort_cols:
        col = sort_expr(sort_cols[sort_by])
        query = query.order_by(col.asc(), NotificationLog.id) if sort_dir == "asc" else query.order_by(col.desc(), NotificationLog.id.desc())
    else:
        query = query.order_by(NotificationLog.id.desc())
    rows = query.offset((page - 1) * size).limit(size).all()
    return {"total": total, "page": page, "size": size, "items": [{
        "id": r.id, "ts": r.ts.isoformat() if r.ts else None, "event": r.event,
        "event_label": notif.EVENTS.get(r.event, r.event), "channel": r.channel,
        "recipient": r.recipient, "status": r.status, "provider": r.provider,
        "attempts": r.attempts, "error": r.error, "subject": r.subject, "body": r.body,
    } for r in rows]}


@router.get("/templates")
def templates(admin=Depends(require_admin)):
    return {"events": [{"key": k, "label": v,
                        "channels": {ch: notif.TEMPLATES.get(k, {}).get(ch) for ch in notif.CHANNELS},
                        "channels_te": {ch: notif.TEMPLATES_TE.get(k, {}).get(ch) for ch in notif.CHANNELS}}
                       for k, v in notif.EVENTS.items()]}


@router.post("/test")
def send_test(body: NotificationTestIn, request: Request, db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Send a test notification to verify channel configuration.

    API-012: Uses typed NotificationTestIn schema for input validation.
    Channel must be one of: SMS, Email, WhatsApp.
    """
    channel = body.channel
    to = body.to.strip()
    ctx = {"devotee": "Test User"}
    logs = notif.dispatch(db, "test", ctx,
                          mobile=(to if channel != "Email" else None),
                          email=(to if channel == "Email" else None),
                          entity="Test", created_by=admin.username, channels=[channel])
    log_action(db, username=admin.username, action="CREATE", entity="NotificationTest",
               detail=f"{channel} → {to}", ip=client_ip(request))
    r = logs[0] if logs else None
    return {"status": r.status if r else "SKIPPED", "provider": r.provider if r else "none",
            "error": r.error if r else "No template for channel"}
