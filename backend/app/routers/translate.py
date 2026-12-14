"""Translation API — English → Telugu (Azure Translator + verified glossary)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Translation
from ..security import require_admin, client_ip
from ..helpers import enforce_rate_limit
from .. import translation as tr

router = APIRouter(prefix="/api/translate", tags=["translate"])


# Public endpoint limits (QA 2026-12-13, 1-17): once a translator key is set, every uncached text costs
# translator credit and a cache row — so a short list of short texts, Telugu only, and a per-IP rate.
MAX_TEXTS = 100
MAX_TEXT_LEN = 500          # = the cache column's stored length, so a cached text is always found again
RATE_PER_MINUTE = 30


class TranslateIn(BaseModel):
    texts: list[str]
    target: Literal["te"] = "te"


@router.get("/provider")
def which_provider():
    return {"provider": tr.provider()}


@router.post("")
def translate(body: TranslateIn, request: Request, db: Session = Depends(get_db)):
    # Public: the devotee-facing website (unauthenticated) uses this for the
    # EN⇄TE toggle. Non-sensitive, cached, with offline glossary fallback.
    if len(body.texts) > MAX_TEXTS:
        raise HTTPException(422, f"At most {MAX_TEXTS} texts can be translated at a time.")
    if any(len(t) > MAX_TEXT_LEN for t in body.texts):
        raise HTTPException(422, f"Each text can be at most {MAX_TEXT_LEN} characters.")
    ip = client_ip(request)
    enforce_rate_limit(db, f"translate:{ip}", limit=RATE_PER_MINUTE, window_minutes=1, ip=ip)
    return {"provider": tr.provider(),
            "translations": tr.translate_many(db, body.texts, body.target)}


@router.get("/pending")
def pending(db: Session = Depends(get_db), admin=Depends(require_admin)):
    """Azure-translated entries awaiting temple-representative verification."""
    rows = (db.query(Translation)
            .filter(Translation.verified.is_(False), Translation.provider == "azure")
            .order_by(Translation.id.desc()).all())
    return [{"id": r.source_text, "source": r.source_text, "translated": r.translated_text} for r in rows]
