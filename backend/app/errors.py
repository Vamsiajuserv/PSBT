"""Bad input never ends in a 500 (AUD-2.03 / group X3, 2026-12-15).

A safety net under the per-field rules — each screen and schema still gives its own message:
- a value the database cannot hold (text longer than its column, a number too large for it) → 422;
- a request whose JSON holds a number like 1e400 (read as infinity) → 422 like any other bad field —
  FastAPI's own handler crashed turning `inf` back into JSON.
Nothing is saved in either case: the failed statement's transaction is rolled back when the request's
session closes (database.get_db).
"""
import logging
import math

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

log = logging.getLogger(__name__)

TOO_LONG = "A value entered is too long or too large to be saved. Shorten it and try again."


def _json_safe(v):
    """The validation error's echoed input, with values JSON cannot carry (inf, nan, bytes …) as text."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


async def validation_error(request: Request, exc: RequestValidationError):
    # same shape as FastAPI's own 422 ({"detail": [{loc, msg, type, input …}]}), but always JSON-safe
    return JSONResponse(status_code=422, content={"detail": _json_safe(list(exc.errors()))})


async def data_error(request: Request, exc: DataError):
    # e.g. StringDataRightTruncation / NumericValueOutOfRange; the statement, not the values, is logged
    log.warning("422 for %s %s: %s", request.method, request.url.path, type(getattr(exc, "orig", exc)).__name__)
    return JSONResponse(status_code=422, content={"detail": TOO_LONG})


def register(app) -> None:
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(DataError, data_error)
