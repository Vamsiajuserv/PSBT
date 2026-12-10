"""Devotee mobile numbers by role (client, 2026-12-07; widened 2026-12-10).

Every role that deals with devotees or buyers sees the full number on screen and in search /
suggestions: Administrator, Counter Staff, Committee, Stores Officer, Accountant (2026-12-10 — the client
wants masking only on downloads / prints, which the screens handle: only an Administrator's tick
"Include mobile numbers" puts them in a file or printout). The Poojari only needs names and gothram, so
gets the number masked — "••••••4321" — in every API answer, so the full number never reaches their browser (hiding it
only on screen would still leave it in the page data). The masking is done once, for all
endpoints, by MobilePrivacyMiddleware in main.py; get_current_user records the caller's role.

A masked number sent back on a save (a Committee member correcting an auction result) is turned
back into the real number it stands for with `unmask`, or refused — it is never stored masked.
"""
import json
import re

from fastapi import HTTPException

FULL_MOBILE_ROLES = {"Admin", "Administrator", "Counter Staff", "Committee", "Stores Officer", "Accountant"}
# Devotee / donor / buyer numbers. "phone" is left alone: the temple's own number and staff,
# poojari and vendor contacts.
MOBILE_KEYS = {"mobile", "donor_mobile", "buyer_mobile", "winner_mobile", "devotee_mobile"}
# Free text that can quote a number — an auction's "did not pay" note: "Ravi (9876543210) did not pay …"
TEXT_KEYS = {"notes", "detail"}
DOT = "•"
MASK = DOT * 6
_IN_TEXT = re.compile(r"(?<![\d" + DOT + r"])(?:\+?91[\s-]?)?[6-9]\d{5}(\d{4})(?!\d)")


def sees_full_mobile(role: str | None) -> bool:
    return role in FULL_MOBILE_ROLES


def mask_mobile(v):
    """"9876543210" → "••••••3210". Blank stays blank."""
    if v is None or v == "":
        return v
    digits = re.sub(r"\D", "", str(v))
    return MASK + digits[-4:] if len(digits) >= 4 else MASK


def is_masked(v) -> bool:
    return isinstance(v, str) and DOT in v


def mask_text(s: str) -> str:
    return _IN_TEXT.sub(lambda m: MASK + m.group(1), s)


def mask_payload(obj):
    """The API answer with every devotee mobile masked (nested dicts / lists included)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in MOBILE_KEYS and isinstance(v, (str, int)):
                out[k] = mask_mobile(v)
            elif k in TEXT_KEYS and isinstance(v, str):
                out[k] = mask_text(v)
            else:
                out[k] = mask_payload(v)
        return out
    if isinstance(obj, list):
        return [mask_payload(x) for x in obj]
    return obj


def mask_json_body(body: bytes) -> bytes:
    """mask_payload over a JSON response body; anything that is not JSON is returned unchanged."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return body
    return json.dumps(mask_payload(data), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def unmask(incoming, *known, who: str | None = None):
    """The real number behind a masked one sent back on a save: the known number (the one already
    saved, or the picked devotee's) whose mask it is. A full number passes through unchanged."""
    if not is_masked(incoming):
        return incoming
    for k in known:
        if k and mask_mobile(k) == incoming:
            return k
    if who:
        raise HTTPException(422, f"{who}: enter the full mobile number — only its last 4 digits are shown to your role.")
    raise HTTPException(422, "Enter the full mobile number — only its last 4 digits are shown to your role.")


# ── Middleware ───────────────────────────────────────────────────────────────
from starlette.middleware.base import BaseHTTPMiddleware   # noqa: E402
from starlette.responses import Response                    # noqa: E402

# Own login / profile answers are left alone (a staff member's own number).
_SKIP = ("/api/auth",)


class MobilePrivacyMiddleware(BaseHTTPMiddleware):
    """Masks devotee mobiles in JSON answers for a staff role that may not see them.

    The role comes from get_current_user (request.state.staff_role); public and devotee-portal
    calls never set it and are left unchanged. File downloads and the live alerts stream are not JSON."""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        role = getattr(request.state, "staff_role", None)
        if (role is None or sees_full_mobile(role) or not request.url.path.startswith("/api/")
                or request.url.path.startswith(_SKIP)
                or "application/json" not in response.headers.get("content-type", "")):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        new = mask_json_body(body)
        out = Response(content=new, status_code=response.status_code, background=response.background)
        out.raw_headers = [(k, v) for k, v in response.raw_headers if k.lower() != b"content-length"] + [
            (b"content-length", str(len(new)).encode())]
        return out
