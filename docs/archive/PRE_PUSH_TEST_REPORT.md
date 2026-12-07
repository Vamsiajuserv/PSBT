# PSBT Portal — Pre-Push Test Report (smoke + role testing)

Date: 16 Oct 2026. Environment: local API (:8099) + Vite (:5199) against the shared Azure database.
Test data was named "(Claude test)", deleted afterwards, and the 7 affected receipt counters were reset.
Real master data was opened and saved **without changes** only.

## 1. Smoke test — PASSED

| Check | Result |
|---|---|
| Backend health (`/api/health`, almanac engine) | OK |
| Backend unit tests | **166 / 166 pass** |
| Frontend production build | Pass (only the usual chunk-size warning) |
| Logins: admin, counter1, poojari1, accounts, committee1 | All 5 OK |
| 44 admin pages × 5 logins in the browser | **0 crashes, 0 page errors, 0 failed API calls on allowed pages** |
| Pages each role can open | Admin 44 · Counter 20 · Accountant 19 · Committee 18 · Poojari 4 |
| Landing page | Admin / Accountant / Committee → Dashboard · Counter → Counter · Poojari → My Poojas |

## 2. Edit / Save buttons — PASSED

Opened the first record's Edit form and pressed Save (no changes) — all returned **200 OK**:
Pooja Master, Poojari Master, Poojari Schedule, Donation Master, Hundi Items, Auction Items, Vendors,
Waste Materials, Festivals, Users, Devotees, Store Locations, Settings (Admin); Festival Pricing (Committee).

Roles screen **not** saved on purpose — saving a role copies its module list onto every user of that role
(see finding F7).

## 3. Role workflow tests (API + browser) — 37 PASS, 2 findings

| Role | Verified working |
|---|---|
| Counter Staff | Bill pooja (server sets price: typed ₹1 → ₹20), multi-service bill with UPI + UTR, past date / wrong slot refused, cash and UPI donations (UPI without UTR refused), Annadanam, waste sale, hundi with 2 members, auction create, devotee create / edit; cancel booking, void donation, reports, close day all refused |
| Poojari | Verify ticket, mark performed, same ticket twice refused; billing and donations refused |
| Committee | Hundi approval 1/2 → 2/2 with second member, double approval refused, waste sale verify, committee fee save; auction payment refused |
| Accountant | Daily Closing summary, reports; donations and reopen refused |
| Administrator | Cancel paid booking → refund recorded (same mode), completed booking cannot be cancelled, void donation, delete devotee |
| Browser end-to-end | Counter billed Archana → ticket TKT printed → Poojari scanned it → "Valid" → marked performed |

## 4. Integrations

| Item | Result |
|---|---|
| Login / wrong password / logout / old token after logout | 401 / 200 / 401 "Session has been logged out" — correct |
| Notifications | Engine works, but **no SMS / Email / WhatsApp provider configured** — 3,580 messages SKIPPED, nothing sent |
| Calendar / Pournami (built-in almanac) | Works (sunrise, next Pournami 26 Oct) |
| Prokerala calendar | Not configured |
| Payments | Sandbox mode (counter only) |
| Translation | Local glossary provider |
| Reports export | Excel and PDF download correctly |
| Telugu toggle | Works on all screens tested (remaining Latin text = codes / IDs) |
| Backup | List works; **last backup 21 Sep (25 days ago)**; backups not encrypted |

## 5. Findings (F1, F2, F3 fixed — see section 8; others waiting for your decision)

| # | Finding | Where | Severity |
|---|---|---|---|
| F1 | **Notifications page has no access guard.** The bell icon shows for every role; non-admins open the page and get 3 × "403 Forbidden" errors | `App.jsx` route `notifications` (no `Guard`), bell in `AdminLayout.jsx` | Medium (visible error) |
| F2 | **Counter Staff can record any refund of any amount** via `POST /api/refunds` (confirmed: ₹1 refund created, type "Other", no link to a payment). No screen uses it | `routers/refunds.py` | High (control) |
| F3 | **Rate limiter never triggers on an IST server and floods the Audit Trail.** It compares server-local `datetime.now()` with UTC timestamps, and writes a "RATE_LIMIT HIT" audit row on every booking, donation and report | `helpers.py` `is_rate_limited` / `record_rate_limit_hit` | Medium |
| F4 | **Devotee codes are reused after a delete** (deleted DEV-00012819 then next devotee got DEV-00012819 again) | devotee code generation | Low |
| F5 | **Devotees screen is view-only for Counter Staff**, while the server allows them to add / edit | `Devotees.jsx` (`canWrite = isAdmin`) | Low (decision — may be intended) |
| F6 | **Same devotee can book the same Daily pooja twice for the same day** (duplicate check covers only multi-day plans) | `bookings._find_overlapping_plan` | Low (decision — may be intended, e.g. family) |
| F7 | **Saving a role overwrites every user's own module list** for that role (silently fixes or removes per-user access) | `routers/roles.py` `update_role` | Low (by design — confirm) |
| F8 | PDF export file name uses today's date; Excel uses the date range | `lib/pdf.js` | Low (cosmetic) |
| F9 | No notification provider configured; Prokerala not configured | environment settings | Operational |
| F10 | Last backup 21 Sep; backups unencrypted | Backup | Operational |
| F11 | Known finance defects (hundi valuables as cash, unpaid auctions in income, UTC dates…) — see `REVIEW_PHASE2F_FINAL_APPROVAL_GATE.md` | Daily Closing / reports | High (awaiting decisions) |

## 6. Cleanup

- **Removed:** `frontend/src/__crash.jsx`, `frontend/src/__fittest.jsx`, `frontend/src/__tk.jsx` (unused scratch files). Build re-checked — passes.
- **Test data removed:** 5 bookings, 5 payment orders, 2 performances, 2 refunds, 30 notification logs, 1 devotee, 2 donations, 1 Annadanam, 1 waste sale, 1 hundi (+ line), 1 auction, test audit rows; counters reset (annadanam, auction, booking, donation, hundi, refund, waste_sale). Pre-existing devotee "Test Devotee" (not created by testing) was left untouched.
- **Kept:** audit rows for logins and the unchanged master saves (true record of the testing).
- **Not touched:** broken `.git/refs/stash` (not approved), review documents in `docs/`.

## 7. Push readiness

- Smoke, unit tests, build, role access and edit/save: **pass**.
- Before pushing, decide on **F1, F2, F3** (small, safe fixes) — or push as-is and track them.
- `backend/.env` is git-ignored (not pushed).

## 8. Fixes applied and re-tested (F1, F2, F3)

| # | Fix | Files | Re-test result |
|---|---|---|---|
| F1 | Notifications route now has the access guard; the bell icon shows only to roles that may open the page (Administrator) | `frontend/src/App.jsx`, `frontend/src/components/admin/AdminLayout.jsx` | Browser, 5 logins: Admin sees bell and page; Counter / Poojari / Accountant / Committee — no bell, direct URL sends them to their home page, **0 errors** |
| F2 | `POST /api/refunds` is now **Administrator-only**, needs a reason (≥ 5 chars), must point at a real **paid booking or cash donation**, can never exceed the amount paid minus earlier refunds (row-locked), and defaults to the original payment mode | `backend/app/routers/refunds.py` | Live: Counter Staff → 403; type "Other" → 422; missing booking → 404; over-refund → 422 "Only ₹2,500.00 … can still be refunded"; no reason → 422; Accountant can still view refunds. No refund rows created |
| F3 | Rate limiter now counts in UTC (works on any server timezone); its counter rows are hidden from the Audit Trail list, search and stats | `backend/app/helpers.py`, `backend/app/routers/dashboard.py` | Live: report requests 1–20 → 200, 21–22 → **429**; Audit Trail shows 0 rate-limit rows |

New tests: `backend/tests/test_prepush_fixes.py` (5 tests). **Full suite: 171 / 171 pass.** Frontend build passes.

**Note:** because the rate limiter now actually works, these limits are enforced per user: bookings 60/min,
multi-service bills 10/min, donations 30/min, payments 30/min, report generation 20/min, backups 5/hour,
restores 3/hour.

## 9. Fixes F4–F8 (client-recommended behaviour) — applied and re-tested

| # | Fix | Files | Live re-test |
|---|---|---|---|
| F4 | Devotee codes come from the atomic counter (never reused; demo DEV-9xxxxxxx series ignored; counter lifted once past codes from the old numbering). A devotee with bookings / donations / auctions / Annadanam **cannot be deleted** (clear message); one without history can | `backend/app/routers/devotees.py` | Real devotee with 34 bookings → 409 "…cannot be deleted. Edit the details instead."; devotee without history deleted; next new devotee got a **new** code (DEV-00012821, not the deleted 12820); Counter Staff delete → 403 |
| F5 | Counter Staff can **add and edit** devotees on the Devotees screen (delete stays Administrator-only) | `frontend/src/pages/admin/Devotees.jsx` | counter1 saw Add New Devotee and Edit; edit saved (200); duplicate mobile correctly refused (409) |
| F6 | Same pooja already booked for the devotee that day → **warning + confirm**, not a block (Counter and Advance Booking) | `backend/app/routers/bookings.py` (`check_duplicate`, `_same_day_booking`), `Counter.jsx`, `NewBooking.jsx` | Amber note on the cart line; Bill → "Ramu … already has Ashtotharam / Archana on 2026-10-16 (TKT-…). Book this pooja again?" — **Cancel** = no booking, **Book again** = booked |
| F7 | Saving a role first warns how many users it affects | `frontend/src/pages/admin/RoleAccess.jsx` | "This will update module access for 11 Committee users. Any extra access given to an individual user with this role will be replaced." — Cancel = nothing saved |
| F8 | PDF file named by the report period (same as Excel) | `frontend/src/lib/pdf.js` | `daily-pooja-summary-2026-10-01-to-2026-10-16.pdf` |

Telugu added for all new messages (`LanguageContext.jsx`). Tests: `test_prepush_fixes.py` now 9 tests.
**Full suite: 175 / 175 pass** (after the F4 refinement). Frontend build passes. All "(Claude test)" data removed; booking counter reset; devotee counter set to the highest real code (DEV-00012818).

## 10. Cross-check of all fixes (F1–F8)

| Check | Result |
|---|---|
| Side effect found: Reports screen regenerates on every report change; with the rate limiter now working, 20/min could block an accountant browsing reports | **Adjusted** report limit to **60 per minute** (`backend/app/routers/reports.py`). Re-tested: 25 rapid report requests all 200 |
| Frontend auto-retry on 429/5xx could duplicate a bill? | No — POST requests are never retried (`api/client.js`); GET retries on 429 are harmless |
| Role-save warning count accurate? | Yes — uses the full user list of the role (not truncated) |
| Devotee form now open to Counter Staff | Includes Status and PAN fields — same as the server already allowed (Devotees write); delete remains Administrator-only |
| Refunds list still used by Daily Closing (Accountant / Committee) | Yes — list unchanged (Counter read); only creation became Administrator-only |
| Static checks | Python syntax + pyflakes clean on changed files (one pre-existing unused import in `reports.py`, not from these fixes) |
| Full backend suite / frontend build | 175 / 175 pass · build passes |
| Known limitation (not changed) | Two identical lines of the same pooja inside one cart are not warned by F6 (only an earlier saved booking is) |
