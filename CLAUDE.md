# PSBT-Portal — notes for Claude

## !!! STRONG REMINDERS — PENDING TASKS (CLIENT DEMO FRIDAY 2026-10-30) !!!
At the start of every session, and after every conversation compaction, remind the user about the open tasks below and ask for their status.
Do NOT implement any of them until the user explicitly confirms. When they reply, update that plan's Decision log, then build it.

1. **SSRI Medical Donations**: `docs/plans/SSRI-MEDICAL-DONATIONS-PLAN.md`
   - PENDING TL APPROVAL — NOT IMPLEMENTED. Ask whether the TL approved the plan or wants changes.
   - The Friday demo depends on it. Leave time to build, test and deploy (the API first, then the frontend).
2. **Hundi / Donation ↔ Tag ID links**: `docs/plans/HUNDI-TAG-LINK-PLAN.md`
   - DONE for counter donations (2026-11-02, Option A: DON-… · RCPT-… shown together, Stock Register search,
     Donations "N items" popup). Hundi-view Tag ID chips were not built — ask only if the user raises it.
3. **Hourly slots screen — DONE 2026-11-09**: the user picked Design 4 (Hour tiles), with hours as "6 AM – 7 AM".
   Built in `frontend/src/components/admin/HourlySlots.jsx`; details in `docs/plans/HOURLY-SLOTS-PLAN.md`.
   **Changed 2026-11-12 to half-hour lists** (client call): `app/pooja_batches.py`, `Booking.batch_slot`.
   **2026-11-20: Print & Send and its Undo removed** — lists are only printed; only the clock closes a time
   (5:30 PM bookable until 5:30 PM). `SlotDispatch` is kept but unused. See the plan's last section.
4. **Staff alerts (live bell, SSE) — DONE 2026-11-13**: `docs/plans/STAFF-ALERTS-PLAN.md` (who gets what).
   Donation events + Hundi count approvals + Auction result approval by the committee member present, or the Administrator on their behalf (2026-12-10; no approval before the auction) + Other Sales verification + Stores approvals (write-off, gold/silver change, count shortage — 2026-11-15) + manual entry verification, Open Sale → Counter Staff, store shortages (2026-12-08), website Contact-page inquiry → Administrator (2026-12-15, audit AUD-1.12: live has no e-mail provider; 5 messages / hour per IP) so far. **2026-12-10: ONE chosen committee member approves** Other Sales and every Stores approval (only that member's login gets the alert and may decide; the Administrator on their behalf; never the recorder; old rows with no member → any Committee member) — `app/committee.py`, see the plan's last section; the user is reviewing the sidebar role by role for more events — build those only after they confirm.
5. **Auto "performed" — DONE 2026-11-26** (client + TL confirmed). `app/auto_perform.py`, started from
   main.py's startup (every 5 min; `AUTO_PERFORM=off` disables it). Every paid booking is recorded as
   performed (performed_by "auto") once its window ends: on a half-hour list → that list's end (all-day
   Namakaranam billed at noon → 12:30 PM), else fixed time → end of its half-hour, a range → its end, no time → 9:00 PM; one per day, Pournami days only for Sai Vratam, Yearly fixed dates only, within quota;
   missed days caught up. No devotee notifications. The "Mark Performed" / "Mark all" / Undo buttons were
   removed from Poojari Queue, Bookings, Booking Details and Verify Ticket (QR scan only checks the ticket).
   The old complete / undo-performed / complete-due API endpoints were REMOVED 2026-12-15 (audit AUD-002: a Poojari or
   Counter login could record a pooja before its time through the API); auto-perform is the only way.

6. **Users / roles / committee — DONE 2026-12-11** (user decision):
   - **Six fixed roles** (`security.FIXED_ROLES`; seven since 2026-12-12 with Officer): no "Add role", no rename / switch-off; the Administrator's
     modules are locked on. What a role may CHANGE is fixed in code; Role & Access only sets what it SEES.
   - **Access comes from the role only**: no per-user module ticks; `migrate.sync_role_access` keeps every
     login's modules = its role's on each startup (one-time reset of the drifted role rows, marker in settings).
   - **Committee Member Master removed**: a committee member IS a Committee user (User Management, with a
     Designation — listed or typed). `committee.sync_member_for_user` keeps an internal `committee_members`
     row per Committee login automatically, so the approval code and old records are unchanged; the
     approver lists show exactly the active Committee users. `/admin/committee` redirects to Users.
     Festival Pricing tab removed with it (festival fees live in Pooja Master).
   - Written into `docs/PSBT-FLOWS-AND-RULES` (.html + .pdf, 2026-12-11): sections 1 (six fixed roles, access
     from the role, who approves), 3.8 (festival fees), 5 (hundi members) and 13 (users and masters).
     The older stale parts were fixed 2026-12-15: 3.4–3.6 / 3.9 (print only, the clock closes a time; performed
     recorded automatically; Verify Ticket only checks), 3.8 festival seasons in Pooja Master, role cards + matrix,
     12 Live Alerts rewritten from `staff_alerts.py` (one chosen member, Open Sale, Medical goods → Stores).
   - **Officers (2026-12-12, user decision, changed the same day): a ROLE with NO login.** Officer is the 7th fixed
     role (`security.OFFICER`, no modules, shown in Role & Access for clarity — its switches are locked). The Admin adds an
     officer in User Management like any user, role "Officer": no email / password / 2FA, mobile optional; login and every
     API refuse the account; a user cannot move into or out of the Officer role. Each Officer user keeps its `officers` row
     in step (`officers.sync_officer_for_user`, `users.officer_id`), so the Hundi count's and the auction's required
     "Officer *" still lists the active rows (auctions keep `officer_id` + name; hundi keeps the name). A name already on
     records can't change; a deleted officer's row is switched off. The old Officers tab + `/api/officers` were removed;
     the old rows became Officer users once (settings marker `officers_to_users`).
   - Both written into `docs/PSBT-FLOWS-AND-RULES` (.html + .pdf, 2026-12-12: role cards, 5.2, 6.2, 8.10, 13).
   - **"Stores Officer" renamed "Store Manager" (2026-12-12, user):** the stored role name too — migrate.py renames the role
     row (code stays STORES_OFFICER), users, staff-alert roles and settings on startup; code constants keep STORES_OFFICER.

7. **Stock Reports in the Reports style — DONE 2026-12-12** (user: "Reports is way better"). Stores → Stock Reports
   is the Reports screen (`ReportsView` in `pages/admin/Reports.jsx`) with **7 reports** from `app/stock_reports.py`
   (cut from 12 on 2026-12-12, user: "too many options"): General Stock — Stock Summary, Pieces Received / Sold /
   Written Off registers; Consumable Stock — Summary, Received, Used (write-offs in the same list, "What" = Written off).
   Filters: item type (+ location for General Stock); NO Source filter. Same 7 are a "Stores Reports" group on Reports. Figures reuse
   `routers/stock_report.py`'s replay. The old two-tab page and its side panels are gone (`/report/detail` kept, unused).
8. **Stock Register clean-up — DONE 2026-12-12** (user: "screens and filters not easily understandable"). General Stock:
   ONE chip row (All · In hand + its statuses · Gone out + its statuses; "Issued" shown as "Lent out", "Awaiting Placement"
   as "Not placed yet" — stored values unchanged), ONE labelled filter bar (search, item type, location, source, "Used for
   the deity") shared by "List of pieces" and "Count by item type" (`/stores/items/by-type` takes all the list filters),
   filters in the URL (`useFilterParams`), Apply + Clear kept like the other 13 registers with the shared `FilterActions`
   (ui.jsx) marking unapplied changes, a "Filtered by …" line, the waiting links as one notice box, the row's main action as
   a button (rest in ⋯), "48 entries · 56 pieces" when bundles make them differ, bundle badge "Bundle of 10 · 4 left".
   Consumable Stock: the same two rows on Balance / History / Expiry (tabs + Download, then labelled `FilterField`s),
   "Location not set" (was "No location"), staff names (`by_name`) instead of logins, moved quantity in Qty.
   **Second check (2026-12-12):** Stock Reports groups use the menu names (General Stock · Consumable Stock — "Tagged Items"
   was renamed General Stock, NOT "Donation Items", which is the old Receive & Tag); report filters have labels; Source words
   everywhere = Donated / Purchased / Opening stock; a piece sold in Open Sale after an unsold auction says "Sold in Open Sale"
   (`list_items` gives `sold_via` + `open_sale_receipt`); an emptied bundle offers no Move / write-off; the batch a use came
   from reads "MSE-0002: 1 Liters, best before 23 Oct 2026" (`consumables.batch_text`; stored note unchanged); Consumable
   Summary "Received: Opening stock" (was a second "Opening"); "Value in hand", "Not placed yet", "Lent to", "Still out".
   **Simplified (2026-12-12, user):** General Stock has NO yellow notice box and NO "Count by item type" view (the list
   only; per-type counts are in Stock Reports). A consumable's item history panel: name, big "In stock now", "Kept at",
   Record use / Move / Count stock, one Download; ONE filter (All · Received · Used — no search / source / location /
   dates; a link's `q` shows as a removable "Showing …" chip); four columns (Date · What happened · Qty · Balance);
   a row opens `EntryDetails` (receipt, details, location, best before, recorded by, Issue slip / Cancel use).

9. **Full QA round + fixes — 2026-12-13** (user: "test everything like it goes live, then fix A, test, then B…").
   Reports (157 findings, 7 areas, steps + fixes): `docs/qa-2026-12-13/` (QA-SUMMARY.md + qa_report_1..7.md). Fixed in
   order A–L (not D/K decisions below): A `/api/payments` router REMOVED (sandbox let staff turn cash into UPI;
   app/payments.py kept for counter billing). B row locks (`with_for_update`) on every approve / pay / void / sell /
   verify (auctions via `misc._get_auction`, lot not-paid, Open Sale back/price, manual entry, Other Sales, hundi).
   C shared input rules `helpers.to_number / to_int / clean_text / to_bool` (no NaN/∞, column-size text, decimals refused
   not rounded). E a closed day's Daily Closing returns its stored snapshot (+ "changed since closing" note); every
   consumable write checks the closed Stores day. F exports up to `helpers.EXPORT_MAX_SIZE` (10000); poojari assign =
   Admin + Counter; Counter Staff can't read Stock Reports / Stores Day Closing; `must_change_password` enforced by the
   server; `password_changed_at` stored naive UTC. G Pournami (tithi) plans = 1 pooja, valid booked day + 28
   (`migrate.fix_tithi_quotas`, once); Yearly reschedule moves `perform_dates`; Life Long by validity type; pooja delete
   never removes bookings. H Store Manager can't cancel a write-off (Admin only); `stock_items.tagged_weight_g`;
   `staff_alerts.settle_entity`; one committee_members row per Committee login (`migrate.unshare_committee_members`,
   unique index). I non-cash payment refs (cheque no. kept); voided receipts shown under a chip; `lib/formInvalid.js`
   replaces the browser's English "Please fill out this field." app-wide. J sign-in by username (any case) or Employee
   ID (`auth.find_login`); ASCII login ids never reused; lockout per (account, IP), Administrator never locked globally.
   D one money rule for every screen: `app/money.py` (= Daily Closing: hundi CASH only — valuables a separate
   "est." line; goods donations never money; paid-then-cancelled bookings counted; IST day). L layout / Telugu items.
   **Built 2026-12-14 (user: "go with the suggestions"):** 5-4 Stock Register ⋯ "Report missing" (In Store / In Open
   Sale, reason ≥ 5, bundle = only the missing pieces) → `POST /stores/items/{iid}/missing` (Store Manager + Admin) opens
   a Missing case like a stock check (then Found / Report lost); 1-6 header avatar menu (name, role, Change password,
   Sign out) — `ChangePasswordModal open/onClose`, Close X, other sessions signed out. Tests: `test_report_missing.py`,
   `test_auth_rules.ChangeOwnPassword`.
   **Built 2026-12-14 (user agreed):** 3-9 80G only for Medical MONEY donations (`donations.is_80g`): Medical goods
   get the normal receipt, PAN optional, the Stores alert (not the 80G one); 3-10 donor `address` (10–250 letters)
   REQUIRED on 80G, printed on the receipt, filled in the 80G report. Old Material rows with g80 kept as they are.
   In `PSBT-FLOWS-AND-RULES` (.html + .pdf, section 3 80G row). Ties in with the SSRI plan — show the TL.
   **Built 2026-12-14 (user: "go with the suggestions for all"):** 1-7 "Two-factor sign-in" switch in the user form
   (not Officer; setup code opens after saving; off clears `totp_secret`) + `migrate.drop_dead_settings` (5 unread
   settings rows); 4-8 rejected Other Sale = money until voided (doc fixed); 4-9 Admin "Void sale" button on Other
   Sales (row lock); 5-5 bought piece value = bill_amount ÷ quantity (`stores.piece_value` for Temple purchase, not
   weight units), a different value needs a reason; D goods never money — a goods amount is stored as `est_value`,
   amount 0; `migrate.goods_amount_to_value` once (marker `goods_amount_to_value`) after copying the rows to
   `donations_goods_amount_backup` (fail-safe: an error is logged, never stops startup; Postgres advisory lock so
   one instance runs it). Tests: test_users_twofa, test_goods_never_money, test_store_extras.Bought,
   test_stores_money_rules. QA K list is now empty.
   **Live check before go-live:** `SHOW timezone` on the live DB must be UTC (the copy runs Asia/Kolkata).
   **Whole-rupee donations (2026-12-15, owner decision, validation Q-VAL-3.A):** a NEW donation's amount and estimated
   value are whole rupees on the screen AND in the API (`donations._whole_rupees`, 422 "Whole rupees only — remove the
   paise."; 250.00 is fine). The 3 older live rows with paise (RCPT-1938/1939/1945) are kept as they are; refunds keep 2
   decimals so they can be refunded in full; Other Sales keep paise (weight × rate). Tests: `test_donation_whole_rupees`.

## Tests — keep them current (MANDATORY on every change)
`backend/tests/` is the backend unit suite (stdlib `unittest`, in-memory SQLite, never the real DB).
CI runs it before every deploy (`.github/workflows/deploy-app.yml`, "Backend tests"): any failure stops the deploy.

Whenever you add a feature or change existing behaviour:
1. Add or update tests in `backend/tests/test_<area>.py` for the new / changed rules: the happy path,
   every refusal (403 wrong role, 409 wrong state, 422 bad input) and each role that may / may not do it.
   Follow the existing style (`tests/test_hundi_two_member_approval.py`: call the router function directly
   with a `SimpleNamespace` user, assert the `HTTPException` status).
2. A changed rule means changing its old test too — never delete or weaken a test just to make it pass.
3. Run the full suite from `backend/`: `.venv/bin/python -m unittest discover -s tests -t .` — it must be OK.
4. Run `npm run build` (frontend) and `npm run check:telugu` when UI or backend message text changed.
5. In the final message, report the test count and result.

Routers with NO tests yet (add tests when you next touch them):
prokerala, tithi, translate. (sevas got its first tests on 2026-12-15, `test_bad_input_x3.py`.) (schedules got its first tests on 2026-12-10.) (auth, users, payments, masters, pooja_history, backup, analytics
and public got their first tests on 2026-12-09.)

Manual / browser testing: never against the live DB (`backend/.env` → `psbt_db`, shared with the live site).
Restore a `pg_dump` copy into a throwaway local Postgres container and run the API on a free port against it.
