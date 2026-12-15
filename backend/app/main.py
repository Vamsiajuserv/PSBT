"""PSBT-Portal FastAPI application entry point."""
import logging
import os
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add production security headers to all responses (SEC-001).

    Headers added:
    - X-Content-Type-Options: Prevents MIME-sniffing attacks
    - X-Frame-Options: Prevents clickjacking (legacy, CSP frame-ancestors preferred)
    - Strict-Transport-Security: Enforces HTTPS connections
    - Content-Security-Policy: Controls resource loading
    - Referrer-Policy: Controls referrer information
    - Permissions-Policy: Restricts browser features
    - X-XSS-Protection: Legacy XSS filter (for older browsers)
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)

        # X-Content-Type-Options: Prevent MIME-sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # X-Frame-Options: Prevent clickjacking (DENY = no framing allowed)
        response.headers["X-Frame-Options"] = "DENY"

        # Strict-Transport-Security: Enforce HTTPS (1 year, include subdomains)
        # Only set in production (when JWT_COOKIE_SECURE is true)
        if settings.JWT_COOKIE_SECURE:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        # Content-Security-Policy: Restrict resource loading
        # - default-src 'self': Only allow resources from same origin
        # - script-src 'self' 'unsafe-inline': Allow inline scripts (React needs this)
        # - style-src 'self' 'unsafe-inline': Allow inline styles (Tailwind needs this)
        # - img-src 'self' data: blob:: Allow images from self, data URIs, and blob URIs
        # - font-src 'self': Allow fonts from self
        # - connect-src 'self': Allow API calls to self
        # - frame-ancestors 'none': Prevent framing (modern replacement for X-Frame-Options)
        # - form-action 'self': Restrict form submissions
        # - base-uri 'self': Restrict base tag
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "form-action 'self'; "
            "base-uri 'self'"
        )
        response.headers["Content-Security-Policy"] = csp

        # Referrer-Policy: Control referrer information
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions-Policy: Disable unnecessary browser features
        response.headers["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=(), "
            "payment=(), usb=(), magnetometer=(), gyroscope=(), accelerometer=()"
        )

        # X-XSS-Protection: Legacy XSS filter for older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        return response


from .database import Base, engine
from .routers import (auth, devotees, sevas, bookings, donations, misc, users,
                      dashboard, poojas, poojaris, waste, translate, schedules,
                      donation_master, pooja_history, reports, settings as settings_router, roles, masters,
                      daily_closing, backup, notifications, public, refunds, analytics, panchangam,
                      prokerala, almanac, stores, consumables, auction_lots, stock_report, open_sale, stores_day, stores_issue,
                      stores_receive, alerts)
from .migrate import (run_migrations, repair_permissions, retry_on_lock, sync_role_access, fix_tithi_quotas,
                      unshare_committee_members, backfill_tagged_weight, run_held_back_data_changes,
                      encrypt_old_backups)
from .mock_refresh import run as refresh_mock_dates
from .site_content import ensure_site_content
from .routers.almanac import ensure_upcoming_years, link_festival_master_on_startup

app = FastAPI(title=settings.APP_NAME, version="1.0.0")

# Bad input never ends in a 500: too long / too large for the database, or 1e400 in the JSON → 422 (AUD-2.03)
from . import errors as _errors   # noqa: E402
_errors.register(app)

# Devotee mobiles masked for roles that may not see them (2026-12-07) — see app/privacy.py
from .privacy import MobilePrivacyMiddleware   # noqa: E402
app.add_middleware(MobilePrivacyMiddleware)

# SEC-001: Add security headers middleware (must be added before CORS)
app.add_middleware(SecurityHeadersMiddleware)

# SEC-002: CORS with explicit methods and headers (no wildcards)
# Methods: Only the HTTP methods actually used by PSBT-Portal
# Headers: Only the headers required for authenticated API requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "Origin",
        "X-Requested-With",
    ],
    expose_headers=["Content-Disposition"],  # For file downloads
)


@app.on_event("startup")
def on_startup():
    # Create tables if they don't exist (idempotent) + add any new columns.
    Base.metadata.create_all(bind=engine)
    # Retried on deadlock / lock timeout: the database is shared with other instances.
    retry_on_lock(lambda: run_migrations(engine))
    repair_permissions(engine)
    # Once: Pournami (Sai Vratam) bookings given 30 poojas instead of 1 are corrected (QA 2026-12-13, 2-3)
    retry_on_lock(lambda: fix_tithi_quotas(engine))
    # Once: gold / silver pieces lowered after tagging keep their tagging weight (QA 2026-12-13, 5-2)
    retry_on_lock(lambda: backfill_tagged_weight(engine))
    # Held back (user, 2026-12-15): removing the unused settings rows (QA 1-7) and moving goods donations'
    # old amounts to their estimated value (QA D) run only when HELD_BACK_DATA_CHANGES names them.
    run_held_back_data_changes(engine)
    retry_on_lock(lambda: encrypt_old_backups(engine))   # AUD-1.02: old plain backups → encrypted in place
    # Six fixed roles; a login's access is its role's (2026-12-11). Committee logins are the committee
    # members: each has its internal member record, created automatically (app/committee.py).
    retry_on_lock(lambda: sync_role_access(engine))
    from .committee import sync_members_on_startup
    # Once: two Committee logins on one member row get a row each; then a unique index (QA 2026-12-13, 3-7)
    retry_on_lock(lambda: unshare_committee_members(engine))
    retry_on_lock(lambda: sync_members_on_startup(engine))
    # Officers are users of the Officer role with no login (2026-12-12): the old Officers list becomes users
    from .officers import sync_officers_on_startup
    retry_on_lock(lambda: sync_officers_on_startup(engine))
    ensure_site_content(engine)
    # Temple renamed (2026-12-10): a saved name still holding the old default gets the new one.
    settings_router.ensure_temple_name(engine)
    # Keep this year + the next two Pournami years computed (no-op once they exist).
    # Every computed day is published — close calls too (2026-12-10: the almanac review screen was
    # removed); link_festival_master_on_startup also publishes days left as drafts (one-time, idempotent).
    try:
        ensure_upcoming_years()
        link_festival_master_on_startup()
    except Exception as exc:  # the calendar can still generate on demand
        logger.warning("almanac generation skipped: %s", exc)
    # Festival Master removed (2026-12-10): a festival pooja's price is its plan fee in Pooja Master.
    # One-time, idempotent: a "Committee Decided" festival plan takes the committee's last known fee.
    try:
        from .pooja_seasons import copy_committee_fees_on_startup
        copy_committee_fees_on_startup()
    except Exception as exc:
        logger.warning("festival plan fee copy skipped: %s", exc)
    # Every booked pooja is recorded as performed once its time window ends — devotee present or
    # not, ticket scanned or not (client, 2026-11-26). Checks every 5 minutes; catches up missed days.
    if os.environ.get("AUTO_PERFORM", "on").lower() != "off":
        from .auto_perform import start_background_loop
        start_background_loop()
    # The day after a festival ends it goes Inactive and its Festival poojas leave every pooja list
    # (client, 2026-12-10). Checks every 5 minutes; FESTIVAL_EXPIRY=off disables it.
    if os.environ.get("FESTIVAL_EXPIRY", "on").lower() != "off":
        from .festival_expiry import start_background_loop as start_festival_expiry
        start_festival_expiry()
    # DEMO ONLY: roll the mock dataset's transaction dates forward so the demo's
    # "today"/"this-week" KPIs always have data. This bulk-rewrites Date/DateTime
    # columns across every transactional table (incl. the audit log), so it MUST
    # NOT run against real data. Gated to ENVIRONMENT=development; in production it
    # is skipped entirely. Run it by hand for demos: `python -m app.mock_refresh`.
    if settings.is_development:
        try:
            refresh_mock_dates(quiet=True)
        except Exception as exc:  # never let a data refresh block API startup
            logger.warning("mock date refresh skipped: %s", exc)
    else:
        logger.info("ENVIRONMENT=%s: mock date refresh disabled (production-safe).", settings.ENVIRONMENT)
        # Devotee PANs and backup files hold personal data: say so loudly in the App Service
        # log stream when they would be stored in plain text (names only, never values).
        for key in missing_encryption_keys():
            effect = ("no backup can be made (backups are only stored encrypted)" if key == "BACKUP_ENCRYPTION_KEY"
                      else "data it protects is stored UNENCRYPTED")
            logger.warning("SECURITY: %s is not set — %s. "
                           "Add it in App Service → Configuration (see DEPLOY.md).", key, effect)


def missing_encryption_keys() -> list[str]:
    """Names of the at-rest encryption keys that are not configured."""
    return [k for k in ("PAN_ENCRYPTION_KEY", "BACKUP_ENCRYPTION_KEY") if not getattr(settings, k, "")]


@app.get("/api/health")
def health():
    # The almanac engine needs PyEphem; report it so a deploy missing the
    # library is visible instead of silently computing nothing.
    try:
        import ephem  # noqa: F401
        engine = "ok"
    except ImportError:
        engine = "missing (pip install -r requirements.txt)"
    return {"status": "ok", "app": settings.APP_NAME, "almanac_engine": engine}


app.include_router(auth.router)
app.include_router(devotees.router)
app.include_router(poojas.router)
app.include_router(sevas.router)
app.include_router(bookings.router)
# /api/payments removed (QA 2026-12-13, 2-1/2-2/3-1): no screen used it and its sandbox verify let staff turn a
# saved cash donation into UPI or mark a booking Paid with no money. app/payments.py stays (counter billing uses it).
app.include_router(donations.router)
app.include_router(misc.hundi_router)
app.include_router(misc.auction_router)
app.include_router(misc.annadanam_router)
app.include_router(users.router)
app.include_router(dashboard.router)
app.include_router(poojaris.router)
app.include_router(waste.router)
app.include_router(translate.router)
app.include_router(schedules.router)
app.include_router(donation_master.router)
app.include_router(pooja_history.router)
app.include_router(reports.router)
app.include_router(settings_router.router)
app.include_router(roles.router)
app.include_router(masters.auction_items_router)
app.include_router(masters.hundi_items_router)
app.include_router(masters.waste_materials_router)
app.include_router(masters.committee_router)
app.include_router(masters.festivals_router)
app.include_router(daily_closing.router)
app.include_router(refunds.router)
app.include_router(backup.router)
app.include_router(notifications.router)
app.include_router(public.router)
app.include_router(analytics.router)
app.include_router(panchangam.router)
app.include_router(prokerala.router)
app.include_router(almanac.router)
app.include_router(stores.router)
app.include_router(consumables.router)
app.include_router(auction_lots.router)
app.include_router(stock_report.router)
app.include_router(open_sale.router)
app.include_router(stores_day.router)
app.include_router(stores_issue.router)
app.include_router(stores_receive.router)
app.include_router(alerts.router)
