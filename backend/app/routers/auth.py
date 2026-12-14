"""Staff authentication — login, optional TOTP 2FA, current user."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import pyotp
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User, AuditLog, Setting, RevokedToken
from ..schemas import LoginIn, TwoFAIn, PasswordChangeIn, TokenOut, UserOut
from ..security import (
    verify_password, hash_password, create_token, decode_token, log_action,
    get_current_user, client_ip, get_token_from_request, ADMIN_ROLES,
)

# Track used 2FA challenge tokens to prevent replay attacks.
# Tokens are short-lived (5 min), so we only need a small in-memory cache.
# Note: For 2FA tokens, in-memory is acceptable as they're very short-lived (5 min)
# and the security impact is limited to replay within that window.
_used_2fa_tokens: dict[str, datetime] = {}
_USED_TOKEN_CLEANUP_INTERVAL = 100  # Clean up every N verifications
_used_token_counter = 0

# Counter for periodic cleanup of revoked tokens table
_REVOKED_CLEANUP_INTERVAL = 50  # Clean up every N logout calls
_revoked_counter = 0


def _hash_token(token: str) -> str:
    """Hash token for storage (don't store raw tokens). Uses full SHA256 for uniqueness."""
    return sha256(token.encode()).hexdigest()


def _cleanup_expired_tokens() -> None:
    """Remove expired tokens from the 2FA cache."""
    global _used_2fa_tokens
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
    _used_2fa_tokens = {k: v for k, v in _used_2fa_tokens.items() if v > cutoff}


def _mark_token_used(token: str) -> None:
    """Mark a 2FA challenge token as used."""
    global _used_token_counter
    _used_token_counter += 1
    if _used_token_counter >= _USED_TOKEN_CLEANUP_INTERVAL:
        _cleanup_expired_tokens()
        _used_token_counter = 0
    _used_2fa_tokens[_hash_token(token)] = datetime.now(timezone.utc)


def _is_token_used(token: str) -> bool:
    """Check if a 2FA challenge token has already been used."""
    return _hash_token(token) in _used_2fa_tokens


def _cleanup_revoked_tokens_db(db: Session) -> None:
    """Remove expired revoked tokens from the database."""
    now = datetime.now(timezone.utc)
    db.query(RevokedToken).filter(RevokedToken.expires_at < now).delete()
    db.commit()


def _revoke_token_db(db: Session, token: str, expiry: datetime, username: str | None = None) -> None:
    """Add a token to the persistent revocation blacklist."""
    global _revoked_counter
    _revoked_counter += 1
    # Periodic cleanup of expired tokens
    if _revoked_counter >= _REVOKED_CLEANUP_INTERVAL:
        _cleanup_revoked_tokens_db(db)
        _revoked_counter = 0

    token_hash = _hash_token(token)
    # Upsert: update expiry if token already exists, otherwise insert
    existing = db.query(RevokedToken).filter(RevokedToken.token_hash == token_hash).first()
    if existing:
        existing.expires_at = expiry
    else:
        db.add(RevokedToken(token_hash=token_hash, expires_at=expiry, username=username))
    db.commit()


def is_token_revoked_db(db: Session, token: str) -> bool:
    """Check if a token has been revoked (logged out). Uses database for persistence."""
    token_hash = _hash_token(token)
    now = datetime.now(timezone.utc)
    revoked = db.query(RevokedToken).filter(
        RevokedToken.token_hash == token_hash,
        RevokedToken.expires_at >= now
    ).first()
    return revoked is not None


router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_auth_cookie(response: Response, token: str) -> None:
    """Set HttpOnly JWT cookie. Phase 1 Security (FE-001): XSS-resistant token storage."""
    response.set_cookie(
        key=settings.JWT_COOKIE_NAME,
        value=token,
        httponly=True,  # Prevents JavaScript access - XSS protection
        secure=settings.JWT_COOKIE_SECURE,  # HTTPS only in production
        samesite=settings.JWT_COOKIE_SAMESITE,  # CSRF protection
        max_age=settings.JWT_EXPIRE_MINUTES * 60,  # Cookie expiry matches token expiry
        path="/",  # Available to all paths
    )


def _clear_auth_cookie(response: Response) -> None:
    """Clear the auth cookie on logout."""
    response.delete_cookie(
        key=settings.JWT_COOKIE_NAME,
        path="/",
        secure=settings.JWT_COOKIE_SECURE,
        samesite=settings.JWT_COOKIE_SAMESITE,
    )


# Brute-force protection: lock a username out after N failed attempts within the window.
LOCKOUT_WINDOW_MIN = 15
DEFAULT_MAX_ATTEMPTS = 5
# Precomputed bcrypt hash so we always run a verify even for unknown users
# (removes the timing side-channel that would otherwise reveal valid usernames).
_DUMMY_HASH = hash_password("psbt-constant-time-dummy")


def _max_attempts(db: Session) -> int:
    row = db.query(Setting).filter(Setting.skey == "max_login_attempts").first()
    try:
        n = int(str(row.svalue).strip()) if row and row.svalue else DEFAULT_MAX_ATTEMPTS
    except (TypeError, ValueError):
        return DEFAULT_MAX_ATTEMPTS
    # A stored 0 / negative value would lock every account out — fall back to the default.
    return n if n >= 1 else DEFAULT_MAX_ATTEMPTS


# Who the lock counts against (QA 2026-12-13, 1-10). A wrong password from ONE computer (IP) locks that
# account on that computer only, after max_login_attempts in the window — so a stranger can no longer
# lock the Administrator (or anyone) out of the temple's own PCs by typing wrong passwords. Guessing from
# many computers is still capped: ACCOUNT_CAP_FACTOR × max_login_attempts failures from any IPs lock the
# account everywhere — EXCEPT an active Administrator, who is never locked everywhere (only per computer),
# so the temple can always sign in to unlock things. Only password failures count (entity "Auth"):
# wrong 2FA codes have their own limit below. A bcrypt hash per try keeps the remaining rate slow.
ACCOUNT_CAP_FACTOR = 4


def _failure_rows(db: Session, account: str, ip: str | None = None):
    """Password failures (oldest first) for this account in the window — from one IP when given."""
    since = datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_WINDOW_MIN)
    q = (db.query(AuditLog.ts)
         .filter(AuditLog.action == "LOGIN", AuditLog.entity == "Auth", AuditLog.status == "FAILURE",
                 AuditLog.username == account, AuditLog.ts >= since))
    if ip is not None:
        q = q.filter(AuditLog.ip == ip)
    return [r[0] for r in q.order_by(AuditLog.ts.asc()).all()]


def _recent_failures(db: Session, username: str, ip: str | None = None) -> int:
    return len(_failure_rows(db, username, ip))


def _wait_minutes(rows: list, limit: int) -> int:
    """Whole minutes until the lock lifts: when enough of the oldest failures leave the window."""
    if len(rows) < limit:
        return 0
    ts = rows[len(rows) - limit]
    if ts is None:
        return LOCKOUT_WINDOW_MIN
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    left = (ts + timedelta(minutes=LOCKOUT_WINDOW_MIN) - datetime.now(timezone.utc)).total_seconds()
    return max(1, min(LOCKOUT_WINDOW_MIN, -(-int(left) // 60)))


def find_login(db: Session, typed: str) -> User | None:
    """The account a typed login name means (QA 2026-12-13, 1-5 / 1-12), in this order:
      1. the username exactly as typed;
      2. the username in any letter case — only when exactly one login has it (two logins that differ only
         in letter case, an old leftover, must be typed exactly);
      3. the Employee ID in any letter case (unique per user).
    So a username always wins over another user's Employee ID."""
    t = (typed or "").strip()
    if not t:
        return None
    u = db.query(User).filter(User.username == t).first()
    if u:
        return u
    lk = t.lower()
    rows = db.query(User).filter(func.lower(User.username) == lk).limit(2).all()
    if rows:
        return rows[0] if len(rows) == 1 else None
    rows = db.query(User).filter(func.lower(User.employee_id) == lk).limit(2).all()
    return rows[0] if len(rows) == 1 else None


def _locked(db: Session, user: User | None, account: str, ip: str, max_attempts: int) -> int:
    """Minutes left when this sign-in is locked, else 0."""
    wait = _wait_minutes(_failure_rows(db, account, ip), max_attempts)
    if wait:
        return wait
    if user is not None and user.is_active and user.role in ADMIN_ROLES:
        return 0          # never locked everywhere — see ACCOUNT_CAP_FACTOR
    return _wait_minutes(_failure_rows(db, account), max_attempts * ACCOUNT_CAP_FACTOR)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    max_attempts = _max_attempts(db)
    user = find_login(db, body.username)
    # Failures are counted against the account, whichever way it was typed (username in any case or
    # Employee ID); an unknown name against the lower-case text typed.
    account = user.username if user else (body.username or "").strip().lower()[:60]
    wait = _locked(db, user, account, ip, max_attempts)
    if wait:
        log_action(db, username=account, action="DENIED", entity="Auth",
                   detail=f"Locked: >= {max_attempts} failed logins in {LOCKOUT_WINDOW_MIN}m",
                   status_="FAILURE", ip=ip)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many failed sign-in attempts. Please try again in {wait} minute(s).")

    # Always run a bcrypt verify (dummy hash when the user is unknown) so response
    # time does not reveal whether the username exists.
    pw_ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    # An Officer is a name on records, never a login (2026-12-12) — refused like a wrong password
    no_login = bool(user and user.role == "Officer")
    if not user or not pw_ok or not user.is_active or no_login:
        reason = ("Officer — no login" if no_login else
                  "Account disabled" if (user and pw_ok and not user.is_active) else "Invalid credentials")
        log_action(db, username=account, action="LOGIN", entity="Auth",
                   detail=reason, status_="FAILURE", ip=ip)
        # Uniform 401 for wrong-credential AND disabled account (no credential oracle).
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")

    # 2FA enabled → return a short-lived challenge token, not full access
    # Note: 2FA challenge tokens are NOT set as cookies (they're temporary)
    if user.twofa_enabled and user.totp_secret:
        challenge = create_token(user, kind="2fa")
        return TokenOut(access_token=challenge, twofa_required=True)

    user.last_login = datetime.now(timezone.utc)
    db.commit()
    log_action(db, username=user.username, action="LOGIN", entity="Auth",
               detail="Login success", ip=ip)
    token = create_token(user)
    # Phase 1 Security (FE-001): Set HttpOnly cookie for XSS protection
    _set_auth_cookie(response, token)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


MAX_2FA_ATTEMPTS = 5  # Max OTP attempts per challenge token
TWOFA_LOCKOUT_WINDOW_MIN = 15  # Lockout window for 2FA attempts


def _recent_2fa_failures(db: Session, username: str) -> int:
    """Count recent 2FA failures for a user."""
    since = datetime.now(timezone.utc) - timedelta(minutes=TWOFA_LOCKOUT_WINDOW_MIN)
    return (db.query(AuditLog)
            .filter(AuditLog.action == "LOGIN", AuditLog.entity == "2FA",
                    AuditLog.status == "FAILURE", AuditLog.username == username,
                    AuditLog.ts >= since)
            .count())


@router.post("/verify-2fa", response_model=TokenOut)
def verify_2fa(body: TwoFAIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)

    # Six digits only — a typo with letters or spaces does not use up one of the tries (QA 2026-12-13, 1-13)
    if not (len(body.code) == 6 and body.code.isascii() and body.code.isdigit()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the 6-digit code from your authenticator app.")

    # Check if this challenge token has already been used (replay attack prevention)
    if _is_token_used(body.challenge_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "This verification link has already been used. Please login again.")

    payload = decode_token(body.challenge_token)
    if payload.get("kind") != "2fa":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a 2FA challenge token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.totp_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid challenge")
    # Re-check the account at the 2FA step: switched off, turned Officer (no login) or 2FA turned off
    # since the password step → no token (QA 2026-12-13, 1-14). Same answer as a bad password.
    if not user.is_active or user.role == "Officer" or not user.twofa_enabled:
        log_action(db, username=user.username, action="DENIED", entity="2FA",
                   detail="Account disabled or changed after the password step", status_="FAILURE", ip=ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")

    # Check for 2FA lockout (too many failed attempts)
    if _recent_2fa_failures(db, user.username) >= MAX_2FA_ATTEMPTS:
        log_action(db, username=user.username, action="DENIED", entity="2FA",
                   detail=f"Locked: >= {MAX_2FA_ATTEMPTS} failed OTP attempts in {TWOFA_LOCKOUT_WINDOW_MIN}m",
                   status_="FAILURE", ip=ip)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed verification attempts. Please wait and try again.")

    # Verify OTP with valid_window=2 to allow for minor clock skew (±60 seconds)
    if not pyotp.TOTP(user.totp_secret).verify(body.code, valid_window=2):
        log_action(db, username=user.username, action="LOGIN", entity="2FA",
                   detail="Invalid OTP", status_="FAILURE", ip=ip)
        # The failure just logged is already counted (QA 2026-12-13, 1-13: it said one try fewer than allowed)
        remaining = MAX_2FA_ATTEMPTS - _recent_2fa_failures(db, user.username)
        if remaining <= 0:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "Too many failed verification attempts. Please wait and try again.")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            f"Invalid verification code. {remaining} attempt(s) remaining.")

    # Mark token as used BEFORE issuing new access token (prevent replay)
    _mark_token_used(body.challenge_token)

    user.last_login = datetime.now(timezone.utc)
    db.commit()
    log_action(db, username=user.username, action="LOGIN", entity="2FA",
               detail="2FA verified", ip=ip)
    token = create_token(user)
    # Phase 1 Security (FE-001): Set HttpOnly cookie for XSS protection
    _set_auth_cookie(response, token)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password", response_model=TokenOut)
def change_password(body: PasswordChangeIn, request: Request, response: Response,
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Change the current user's password. Used for first-login password change
    and voluntary password updates. Requires current password for security.

    Returns a new access token because the old token becomes invalid after
    password_changed_at is updated (session invalidation security feature)."""
    ip = client_ip(request)

    # Verify current password
    if not verify_password(body.current_password, user.password_hash):
        log_action(db, username=user.username, action="UPDATE", entity="Password",
                   detail="Failed: incorrect current password", status_="FAILURE", ip=ip)
        # 400, not 401: the session is fine, and the app signs out on any 401.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")

    # Prevent reusing the same password
    if verify_password(body.new_password, user.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "New password must be different from current password")

    # Update password, clear the must_change_password flag, and invalidate old sessions
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    # Whole seconds: a JWT's iat is whole seconds, so a token issued later in this same
    # second (the new one below) must not count as "before" the change.
    # naive UTC — see users.py (a database not on UTC shifted an aware value; QA 2026-12-13)
    user.password_changed_at = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    db.commit()
    db.refresh(user)

    log_action(db, username=user.username, action="UPDATE", entity="Password",
               detail="Password changed successfully", ip=ip)

    # Issue a new token since the old one is now invalid (iat < password_changed_at)
    token = create_token(user)
    # Phase 1 Security (FE-001): Set HttpOnly cookie for XSS protection
    _set_auth_cookie(response, token)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    """Logout the current user by revoking their token.

    The token is added to a persistent blacklist (database) until it expires.
    This ensures the token cannot be reused even if intercepted, and works
    across multiple app instances and restarts.
    """
    ip = client_ip(request)

    # Phase 1 Security (FE-001): Get token from cookie or header
    token = get_token_from_request(request)

    # Get the token expiry from the payload and revoke it persistently
    if token:
        try:
            payload = decode_token(token)
            # exp is a Unix timestamp - use timezone-aware datetime
            exp = datetime.fromtimestamp(payload.get("exp", 0), tz=timezone.utc)
            _revoke_token_db(db, token, exp, user.username)
        except Exception:
            # Even if decode fails, we still log the logout attempt
            pass

    # Phase 1 Security (FE-001): Clear the HttpOnly cookie
    _clear_auth_cookie(response)

    log_action(db, username=user.username, action="LOGOUT", entity="Auth",
               detail="User logged out", ip=ip)

    return {"detail": "Logged out successfully"}
