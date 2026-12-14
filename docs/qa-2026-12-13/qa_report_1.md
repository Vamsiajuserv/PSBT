# QA report — Tester 1: Access, users and the admin shell

Environment: the copy at http://127.0.0.1:5199 / :8199. Screenshots are in `.../scratchpad/pw/qa1_*.png`. Scripts and raw sweeps are in `.../scratchpad/qa1/` (`sweep.py`, `write.json`, `read.txt`, `roles_[abc].txt`).
(`...` = `/tmp/claude-1023/-home-chaitanya-t-PSBT-Portal/f58ec9f5-fb84-449d-882d-508b583cbe9d`)

**Copy DB clock note (from the lead):** the copy's Postgres runs in Asia/Kolkata and the code assumes UTC. I saw three effects of this: audit and notification times shown 5h30m ahead, a lockout window that runs longer, and logins refused after a password change. All three are **test-setup artefacts**, not app bugs. Details are in "Not bugs / artefacts" at the end. No finding below depends on the server timezone.

## 1. Checklist

### Login page (/staff-login) and auth API
| Check | Result |
|---|---|
| Wrong password → 401 "Invalid username or password" (same message for every cause) | PASS |
| Unknown user → same 401, bcrypt still runs (no timing oracle) | PASS |
| Inactive user → same 401 | PASS (code + API) |
| Officer user → login refused; `get_current_user` also refuses an Officer token | PASS |
| Lockout after 5 failures in 15 min → 429; uses the Settings value; bad stored value falls back to 5 | PASS. Lockout is keyed by username only, so anyone can lock out an account: 1-10 |
| Label says "Username / Employee ID" | FAIL → 1-5 |
| Username is case-sensitive ("QA-ONECOUNTER" refused) | FAIL (Low) → 1-12 |
| Leading/trailing spaces in the username are trimmed by the screen | PASS |
| Forced password change at first login (modal, rules, mismatch, strength meter, "why greyed out" line) | PASS on screen; server does not enforce it → 1-2 |
| Forced-change modal has no way to sign out | FAIL → 1-11 |
| change-password: wrong current → 400, same password → 422, weak → 422, new token returned, old token rejected | PASS |
| Voluntary "Change password" from the header / profile | FAIL (missing) → 1-6 |
| 2FA: challenge token refused as an access token; wrong code; replay of the challenge → 401 "already used"; correct code → token | PASS |
| 2FA: "attempts remaining" count | FAIL → 1-13 |
| 2FA: verify-2fa gives a token to a user deactivated after the password step | FAIL (Low) → 1-14 |
| 2FA can be switched on from User Management | FAIL (no control on screen) → 1-7 |
| Logout revokes the token (reuse → 401) and clears the cookie | PASS |
| Garbage token / no token → 401 | PASS |
| Expired/revoked session on screen → sent back to login | PASS, but no message is shown → 1-15 |
| Two tabs: sign in as another user in tab B → tab A keeps the old menu but acts as the new user | FAIL → 1-4 |
| /staff-login opened while already signed in → login form shown again (no redirect) | FAIL (Low, part of 1-4) |

### Sidebar / header / routes per role (1366 + 390; Telugu spot checks)
| Check | Result |
|---|---|
| Landing: Counter → /admin/counter, Poojari → /admin/my-poojas, Store Manager → /admin/stores/overview, Accountant/Committee/Admin → Dashboard | PASS |
| Sidebar per role matches access.js and the CLAUDE.md role rules (lists in `qa1/roles_*.txt`) | PASS |
| All 47 admin routes opened by URL for each of the 6 roles: no crash, no blank page, no console errors (Admin opens all) | PASS |
| Route the role may not open → silent redirect to the landing page, no "no access" message | FAIL (Low) → 1-16 |
| Unknown /admin/xyz → public home "/" | FAIL (Low) → 1-16 |
| Header: date (opens Calendar only for roles that may), live IST clock, EN/తెలుగు, alert bell with count, A−/A/A+ (works, remembered), avatar/name/role, sign out | PASS |
| Sidebar collapse / expand (icons, tooltips) | PASS (state not remembered after reload — by design?) |
| Phone menu (390) opens; overlay closes it; header fits (no sideways scroll) | PASS |
| Telugu header + sidebar at 1366 / 390, no overflow | PASS |
| Accountant pages showed 500s once (Other Sales, Analytics, dashboard) during the parallel run | NOT REPRODUCED on retry — probably load from the other testers |

### API role-enforcement sweep (all 309 endpoints; each non-GET called by the 5 non-admin roles with an empty body and id 999999)
| Check | Result |
|---|---|
| Masters, users, roles, settings, notifications, backups, almanac, refunds, schedules, donation categories: all 403 for non-admins | PASS |
| Stores writes: Store Manager only; Committee approvals; Counter only Open Sale sell + auction payments | PASS (matches the RequireRole guards; the WRITE_MATRIX comment for Counter "Stores" is stale but harmless) |
| Poojari can call `/api/poojaris/assign` and `/assign-bulk` (screen hides it) | FAIL → 1-3 |
| `/api/audit/export` open to every signed-in role | Accepted: it only records the caller's own download (entity text is free text — Low note in 1-3) |
| Old `bookings/{id}/complete` and `undo-performed` reachable by Counter/Poojari | Known, CLAUDE.md item 5 — not reported |
| Unauthenticated GET/POST: only health, poojas, public, panchangam, payments provider, prokerala status, translate (public) | PASS; `/api/translate` has no limits → 1-17 (Low, latent) |
| Read sweep (GETs, 5 roles): module checks consistent | PASS |

### User Management (/admin/users)
| Check | Result |
|---|---|
| Create Counter / Accountant / Committee / Store Manager / Officer → receipt shows Login ID + Employee ID (Officer: "Officer added", no login) | PASS |
| Officer: no email / password / 2FA fields, mobile optional; e-mail/password sent by API are ignored | PASS |
| Officer: password validator runs before the officer rule (API: a short "password" on an Officer → 422) | Low, API only (screen never sends it) |
| Can't move a user into or out of Officer (screen hides the option; API 409) | PASS |
| Committee designation: picked or typed, spaces collapsed, digits refused, max 60 | PASS |
| Two active Committee users / Officers with the same name → 409 (case- and space-insensitive) | PASS |
| Poojari without a linked poojari → 422 | PASS |
| Name: required, no digits, min 2, spaces-only refused | PASS |
| Name 61–120 characters → 500 | FAIL → 1-1 |
| Employee ID too long / duplicate (API) → 500 | FAIL → 1-1 |
| Telugu name > 160 (API) → 500 | FAIL → 1-1 |
| `is_active: null` / `twofa_enabled: null` on update → 500 | FAIL → 1-1 |
| Name in Telugu script or with symbols → Telugu / HTML login ID | FAIL → 1-8 |
| Mobile: 10 digits starting 6–9; required except Officer | PASS |
| Country-code picker offers foreign codes the server always refuses; the code is never saved | FAIL → 1-9 |
| Email format, duplicate in any letter case → 409 naming the holder | PASS |
| Password ≥6 with letters + numbers; confirm must match | PASS. Spaces-only + 2 characters ("      a1") accepted — Low, not filed |
| Role required (hidden input blocks the save) | PASS (browser's English message, not the app's) → 1-19 |
| Double-click Save → one user | PASS |
| Can't deactivate yourself / remove the last Admin → 409; delete yourself → 400 | PASS (400 vs 409 inconsistent, trivial) |
| Delete user → committee / officer rows switched off, not deleted | PASS |
| Delete then re-add the same name → login ID reused; old records and audit rows show the new person | FAIL → 1-8b |
| Default sort "Last Login ↓" puts never-logged-in users first | FAIL (UI) → 1-18 |
| Search matches the text "null" for users with no email | FAIL (Low) → 1-18 |
| Status chips + role filter + Status column filter + paging | PASS |
| Exports on the Users list | None exist (not in spec) — NOT TESTED |
| Telugu mode: login IDs in the list shown transliterated into Telugu script | FAIL (Low) → 1-20 |
| Phone 390: table scrolls inside its box, no page sideways scroll | PASS (Status/Actions off-screen until scrolled) |

### Role & Access (/admin/roles) — view only
| Check | Result |
|---|---|
| Seven fixed roles in order; no Add/rename/switch-off; Administrator switches on and locked; Officer locked off with an explanation | PASS (code + screen; nothing saved) |
| Non-admin: route redirects; API GET/PUT → 403 | PASS |

### Settings / Notifications / Audit / Backup
| Check | Result |
|---|---|
| Settings: admin only on screen; `PUT` 403 for others; GET for Reports roles hides bank + login-policy keys | PASS |
| Settings phone 390: section header squeezed (title wraps beside Reset / Save) | UI → 1-21 |
| Settings rows with no screen and no effect: `session_timeout_minutes` (30; real session 480 min), `enforce_2fa`, `default_role`, `retention_days`, `auto_backup` | Noted (Low) in 1-7 |
| Notifications: logs, chips, test buttons; all endpoints admin-only | PASS (no test sent) |
| Audit: search / action / entity / dates / sort / paging; admin-only | PASS |
| Audit: `page=0` or negative → 500 | FAIL → 1-1 |
| Audit: From after To → empty list, no message; no PDF/Excel export of the audit trail | FAIL (Low) → 1-22 |
| Backup: list, create/validate/restore all admin-only (403 for others); not run | PASS |

### Public website (10 pages × 1366/390 × EN/TE)
| Check | Result |
|---|---|
| No sideways scroll, no broken images, no console errors, no 4xx/5xx, internal links valid | PASS (all 40 runs) |
| Map iframe blank on the copy | No internet in the sandbox — NOT TESTED |

## 2. Bugs

### 1-1 [Medium] Server 500 instead of 422 on several User / Audit inputs
- Where: `backend/app/routers/users.py` create_user / update_user; `backend/app/routers/dashboard.py:304` audit_search
- Role(s): Administrator
- Steps (curl as qa_admin):
  - `POST /api/users {"name":"QA-ONE aaaa…(80 a)","role":"Counter Staff","mobile":"9876500002","password":"Qaone123"}` → **500**. The login ID is made from the name (up to 120 characters) but `users.username` is `String(60)`. The screen allows `maxLength=120`, so an Administrator can hit this from the form.
  - `employee_id` of 60 characters → 500 (column 40). `employee_id:"EMP001"` (already used) → 500 (unique violation).
  - `name_te` of 200 characters → 500 (column 160; schema has no max).
  - `PUT /api/users/{id} {"is_active":null}` or `{"twofa_enabled":null}` → 500 (NOT NULL columns).
  - `GET /api/audit/search?page=0` (or −1) → 500 (negative OFFSET).
- Expected: 422 with a plain message. Actual: "Internal Server Error".
- Fix:
  - users.py: cut the login ID: `username = (prefix + base)[:50]` before the uniqueness loop, leaving room for the counter suffix.
  - schemas.py: `employee_id: Optional[str] = Field(None, max_length=40)`, `name_te: Field(None, max_length=160)`; in create_user, check `db.query(User).filter(User.employee_id == emp).first()` → 409 "Employee ID already used".
  - update_user: drop `None` for `is_active` and `twofa_enabled` (`if data.get(k) is None: data.pop(k, None)`).
  - audit_search: `page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=500)`. The same `page: int = 1` pattern appears in about 19 routers — apply `ge=1` everywhere.
  - Add tests in `tests/test_users.py` and `tests/test_audit.py`.

### 1-2 [Medium] Forced first-login password change is checked only by the screen
- Where: `backend/app/security.py:get_current_user` (no `must_change_password` check); `frontend/src/components/admin/ChangePasswordModal.jsx`
- Role(s): any newly created or admin-reset user
- Steps: admin creates `qa-onecounter`, password Qaone123 → login → `must_change_password: true`. With that token, `GET /api/donations?limit=1` → 200 with data, and `POST /api/devotees {}` → 422 (the request passed the auth check).
- Expected: until the password is changed, only `/auth/me`, `/auth/change-password` and `/auth/logout` work (403 "Change your password first"). Actual: full API access with the password the Administrator typed (the Administrator knows it).
- Fix: in `get_current_user`, after the user loads: `if user.must_change_password and request.url.path not in {"/api/auth/me","/api/auth/change-password","/api/auth/logout"}: raise HTTPException(403, "Change your password first.")`. Make sure the screen's interceptor does not treat that 403 as an error toast loop (the modal already blocks the UI). Add a test in `tests/test_auth_rules.py`.

### 1-3 [Medium] A Poojari can reassign any booking to any poojari through the API
- Where: `backend/app/routers/poojaris.py:472` (`/assign-bulk`) and `:538` (`/assign`), both `Depends(write)` = `RequireModule("Bookings", write=True)`. WRITE_MATRIX gives Poojari "Bookings" "to mark bookings complete only".
- Role(s): Poojari (Counter Staff is intended; the screens show assign only to Admin in the Queue and Admin/Counter in Bookings)
- Steps: `POST /api/poojaris/assign {"booking_id":999999,"poojari_id":null}` with qa_poojari's token → 404 "Booking not found" (the auth check passed). Accountant gets 403. The same works on real ids: it moves or unassigns any booking. There is also no booking-status check and no active/deleted check on the target poojari.
- Expected: 403 for Poojari.
- Fix: `assign_guard = RequireRole("Counter Staff")` (the Administrator is always added) on both endpoints. Also refuse Cancelled bookings (409) and inactive or deleted poojaris (422). Tests in `tests/test_poojaris.py` covering Poojari 403 and Counter allowed.
- Low note in the same area: `/api/audit/export` lets any signed-in user write an EXPORT audit row with any `screen`/`summary` text (it is under their own name). Consider limiting `screen` to a known list.

### 1-4 [Medium] Two tabs: tab A keeps showing the old user while acting as the new one
- Where: `frontend/src/auth/AuthContext.jsx` (no `storage` listener); `pages/admin/StaffLogin.jsx` (no redirect when already signed in)
- Role(s): all (a shared counter PC)
- Steps: tab A signs in as qa_admin. Tab B opens /staff-login — the form is shown although a session exists — and signs in as qa_counter. In tab A, click User Management.
- Actual: tab A still shows the "QA Admin · Administrator" header and the full admin sidebar. Every call goes out with the counter's token, so the screen shows "Role 'Counter Staff' is not permitted for this action" (`pw/qa1_tabs_A.png`). Anything saved in tab A is recorded under the counter's name.
- Expected: tab A follows the session change (reload or go to login).
- Fix: in AuthProvider add `window.addEventListener('storage', e => { if (e.key === 'psbt_token' || e.key === 'psbt_user') window.location.reload() })`. In StaffLogin: `if (user) return <Navigate to={dest} replace />`, or show "You are signed in as X — Sign out first".

### 1-5 [Medium] Login label says "Username / Employee ID" but an Employee ID never works
- Where: `frontend/src/pages/admin/StaffLogin.jsx:107-110`; `backend/app/routers/auth.py` login matches `User.username` only
- Steps: login with `EMP058` + the right password → 401 "Invalid username or password".
- Fix: either drop "/ Employee ID" from the label and placeholder (both languages), or support it on the server: `db.query(User).filter(or_(func.lower(User.username)==u.lower(), User.employee_id==u))`. If you support it, key the lockout by the user id, not the typed text.

### 1-6 [Medium] Staff cannot change their own password (no header / profile option)
- Where: `frontend/src/components/admin/AdminLayout.jsx` header — only the avatar (a tooltip) and Sign out. `ChangePasswordModal` renders only when `must_change_password`.
- Expected: a "Change password" item (the backend `/api/auth/change-password` already exists).
- Fix: turn the avatar into a small menu (name, role, "Change password", "Sign out"). Let `ChangePasswordModal` take an `open`/`onClose` prop for the voluntary case, with a Close (X) — FORM-RULES: no Cancel beside the X.

### 1-7 [Medium] 2FA cannot be switched on from the screen; Settings rows that do nothing
- Where: `frontend/src/pages/admin/Users.jsx` — the form never sends `twofa_enabled`; the "2FA" button shows only for users who already have it. The login page advertises "Two-Factor Authentication".
- Fix: add a "Two-factor sign-in" switch to the user drawer (not for Officer). After saving with it on, open the existing TOTP-secret dialog straight away so the user is never locked out.
- Same area, Low: `settings` table rows `session_timeout_minutes` (30), `enforce_2fa`, `retention_days`, `auto_backup`, `backup_frequency`, `default_role` are read by no code (default_role only as a fallback for an empty role) and appear on no screen. Sessions actually last `JWT_EXPIRE_MINUTES` = 480 min. Delete them or wire them up, so nobody believes the session is 30 minutes.

### 1-8 [Medium] Login IDs made from the name can be Telugu or contain symbols; deleted IDs are reused
- Where: `backend/app/routers/users.py` create_user (`username = "".join(name.split()).lower()`); `_check_name` only blocks digits
- Steps:
  - (a) `POST /api/users {"name":"క్యూఏ ఒకటి",...}` → `username: "క్యూఏఒకటి"`. The login works only if that Telugu text is typed. The screen's `sanitizeName` allows Telugu in the English Name field.
  - `{"name":"QA-ONE <b>x</b>"}` → `username "qa-one<b>x</b>"` (API; the screen strips `<>`).
- (8b) Delete `qa-onecounter` (a Counter user who had logged in), then add "QA-ONE Counter" again as a Store Manager. The new user gets the same `qa-onecounter`, and `audit/search?username=qa-onecounter` shows the old Counter's LOGIN rows as the new user. Every record keyed by username (created_by, `_staff_names`, `stores.py:304/655`, `consumables.py:785`, dashboard audit names) now names the wrong person.
- Fix:
  - Make the login ID from ASCII only: `re.sub(r'[^a-z0-9._-]', '', name.lower())`, falling back to `user` + employee number when empty. Server-side `_check_name` should allow only letters, spaces and `.'()-` (the same set as `sanitizeName`) and refuse Telugu in `name` (it belongs in `name_te`).
  - Never reuse a login ID: in the uniqueness loop also check `AuditLog.username == candidate`, or stop hard-deleting users with history (409 "This user has records — set Inactive instead").
  - Tests needed.

### 1-9 [Low] User form offers foreign country codes the server always refuses
- Where: `Users.jsx` mobile field (`CountryCodeSelect`); server `clean_mobile` (Indian only); `country_code` is never sent
- Steps: pick +1 and type 10 digits → server 422 "Enter a valid 10-digit mobile number (starting with 6, 7, 8 or 9)".
- Fix: remove the code picker from the staff user form (show a fixed "+91"), or send it and use `clean_mobile(..., foreign_needs_code=True)`.

### 1-10 [Low] Anyone can lock any account (including the Administrator) for 15 minutes
- Where: `auth.py:_recent_failures` counts failures per typed username, from any IP. 2FA failures (`entity="2FA"`) also count toward the password lockout.
- Steps: 5 wrong passwords for a username → the 6th attempt, even with the right password → 429 (reproduced on my own user).
- Fix: count per (username, IP) for the lock, plus a higher per-username cap. Add `AuditLog.entity == "Auth"` to the password-failure count. Show the remaining wait time in the 429 message.

### 1-11 [Low] Forced password-change modal has no Sign out
- Where: `ChangePasswordModal.jsx` (z-100 overlay covers the header sign-out). Screenshot `pw/qa1_mustchange.png`.
- Steps: a new user who doesn't remember the temporary password is stuck; only clearing site data helps. Its main button is gold `btn-primary` while FORM-RULES says maroon.
- Fix: add a small "Sign out" text link under the button (calls `logout()`); use `btn-maroon`.

### 1-12 [Low] Username is case-sensitive at login
- Where: `auth.py` login `User.username == body.username`
- Fix: compare `func.lower(User.username) == body.username.strip().lower()` (logins are always made lowercase).

### 1-13 [Low] 2FA "attempt(s) remaining" is off by one; only 4 tries are really allowed
- Where: `auth.py:verify_2fa` — `remaining = MAX - _recent_2fa_failures() - 1`, but the failure just logged is already counted
- Steps: the first wrong code says "3 attempt(s) remaining" (should be 4); the 4th wrong code → 429.
- Fix: `remaining = MAX_2FA_ATTEMPTS - _recent_2fa_failures(db, user.username)`; `if remaining <= 0: 429`. Also refuse non-digit codes with 422 (`Field(pattern=r"^\d{6}$")`) so they don't use up attempts.

### 1-14 [Low] verify-2fa issues a token to a user deactivated (or turned Officer) after the password step
- Where: `auth.py:verify_2fa` (no `is_active` / Officer check; also sets `last_login` and logs "2FA verified")
- Steps: login (challenge) → admin sets Inactive → verify with a correct code → 200 with an access token. The token is then refused by `get_current_user`, so the impact is limited.
- Fix: `if not user or not user.is_active or user.role == "Officer" or not user.twofa_enabled: 401`.

### 1-15 [Low] Being signed out (expired / revoked) shows no reason on the login page
- Where: `frontend/src/api/client.js:172` — on 401 it does `window.location.replace('/staff-login')` with no message
- Fix: `sessionStorage.setItem('psbt_logout_reason', detail)` before the redirect; StaffLogin reads it once and shows it in the red box ("Your session has expired. Please log in again.").

### 1-16 [Low] Opening a screen the role may not use redirects silently; unknown /admin URLs go to the public home
- Where: `App.jsx` `Guard` → `<Navigate to="/admin">`; catch-all `*` → "/"
- Steps: Poojari opens /admin/users → lands on My Poojas with no explanation. Any role opens /admin/xyz → the public website.
- Fix: in Guard, `toast(tr('You do not have access to that screen.'))` (once) before the Navigate, or render a small "No access" card with a "Go to my home" button. Add `<Route path="*" element={<Navigate to="/admin" replace />} />` inside the `/admin` route.

### 1-17 [Low, latent] Public `/api/translate` has no limits
- Where: `backend/app/routers/translate.py:24` (no auth, no rate limit, unbounded `texts`, `target` put into the Azure URL unescaped). The cache stores `src[:500]` but looks up the full text, so long strings never hit the cache.
- Impact today: none on live (AZURE_TRANSLATOR_KEY is empty → glossary only). Once a key is set, anyone can spend the translator credit and fill the `translations` table.
- Fix: `texts: list[constr(max_length=500)] = Field(max_length=200)`, `target: Literal["te"]`, `helpers.enforce_rate_limit` per IP, and look up the cache with `src[:500]`.

### 1-18 [UI] Users list: never-logged-in users sorted first; search matches "null"
- Where: `Users.jsx` default sort `last_login desc` (nulls first); the search string `${u.email}` becomes "null"
- Fix: sort nulls last in `useFilterableSortableTable` for date columns (or default-sort by name). Use `${u.email || ''}` in the search.

### 1-19 [UI] Required fields show the browser's English "Please fill out this field." bubble
- Where: `Users.jsx` (Full Name `required`, the role hidden input) — also in Telugu mode; FORM-RULES says the message goes next to the field in plain words
- Fix: add `noValidate` on the `<form>` and set `fieldErrors.name` / `fieldErrors.role` in `save()` (role: "Choose a role.").

### 1-20 [Low] Telugu mode shows login IDs transliterated into Telugu script
- Where: `Users.jsx` uses `loginId(u.username)` → `i18n/LanguageContext.jsx:7530` `teScript`. "qa-onecommittee" shows as "క్యూఏ - ఒనేకొమ్మిట్టీ"; the creation receipt shows the real ASCII ID.
- Fix: show login IDs as typed (they are typed on an English keyboard); `loginId` should return `id` unchanged. The receipt's "పేరు:" line could also use `personName(u,'te')`.

### 1-21 [UI] Settings on a phone: section header squeezed
- Where: `Settings.jsx` section card header at 390 — "Basic Information" wraps over 2–3 lines beside Reset / Save Changes (`pw/qa1_settings_390.png`)
- Fix: `flex-col sm:flex-row` on the header row, with the buttons on their own full-width line on phones.

### 1-22 [Low] Audit Trail: no export; From-after-To gives a silent empty list
- Where: `AuditTrail.jsx` (the code comment mentions "export data" but there are no PDF/Excel buttons); `dashboard.py:audit_search`
- Fix: add the shared export bar (PDF/Excel of the filtered result, recorded through `/audit/export`). Screen check plus server 422 "To date must be on or after From date".

## Not bugs / artefacts (for the lead)
- **Password change → logins refused on the copy for about 5h30m.** `password_changed_at = datetime.now(utc)` is written into a `timestamp without time zone` column. With the copy's session TimeZone=Asia/Kolkata, Postgres stores IST wall time; read back as UTC it is 5.5 h in the future, so every new token is "issued before the password change" (reproduced: `pw/qa1_after_relogin.png`). On a UTC server (Azure default) the code is correct. **Before go-live, confirm `SHOW timezone` = UTC on live.** Hardening (optional): store naive UTC (`datetime.now(timezone.utc).replace(tzinfo=None)`) or use timestamptz.
- Audit and notification times 5h30m ahead, and the lockout window counted from `server_default=now()`: the same artefact.
- "Accountant 500s" during the parallel run did not reproduce.

## 3. Test data created (all deleted at the end)
Users (all deleted with DELETE /api/users; 0 `qa-one%` users remain):
- Counter / Accountant: QA-ONE Counter (deleted and re-created once as Store Manager for 1-8b), క్యూఏ ఒకటి, QA-ONE <b>x</b>, QA-ONE Nopw, QA-ONE Twofa (2FA on, then deactivated)
- Committee / Store Manager: QA-ONE Committee (designation "Temple Advisor"), QA-ONE Comm Ui (Telugu name, typed designation), QA-ONE Stores
- Officer: qa-one officer, QA-ONE Officer Ui

The system switched off (did not delete) the matching internal rows: `officers` ids 3, 4 and `committee_members` ids 22, 23, 24.

Audit-log rows: logins, failed logins (lockout test on my own Telugu user), CREATE/UPDATE/DELETE User, one harmless Poojari `/poojaris/assign` 404 call.

No qa_* user, setting, role switch, backup or day-closing was changed.
