# QA report — tester 6: Stores (consumables, approvals, overview, day closing, stock reports)

Screenshots are in `/tmp/claude-1023/-home-chaitanya-t-PSBT-Portal/f58ec9f5-fb84-449d-882d-508b583cbe9d/scratchpad/pw/` (names start `qa6_`).
The API helper and tokens are in `.../scratchpad/qa6/` (`api.sh <user> <METHOD> <path> [json]`).

**About the copy DB clock.** The copy Postgres runs with `TimeZone = Asia/Kolkata` (pg_settings source: configuration file). On the live data the `audit_logs.ts` server default matches the Python UTC `created_at` (USE-0001: 11:45:09 against 11:45:08), so **live runs in UTC**. On the copy, `manual_stock_entries.verified_at` / `created_at` come out 5h30m ahead of the `consumable_uses` / `consumable_moves` timestamps. So the consumable item history lists today's uses *before* today's purchases, and shows a negative running balance (`qa6_hist_all_1366_en.png`). **That is a test-setup artefact, not an app bug, so it is not reported.** (Optional hardening: pin `connect_args={"options": "-c timezone=UTC"}` in `database.py`.)

---

## 1. Checklist

### Consumable Stock — Balance tab (/admin/stores/consumables)
- Loads for Admin / Store Manager / Counter (read only) / Accountant / Committee; Poojari is redirected — PASS
- Columns (In stock right-aligned, Where kept, Next expiry), Low stock pill — PASS
- Search item, Show chips (All / Low stock / Expiring with counts), Clear filters — PASS
- Download PDF / Excel button present (pop-up flow is shared ExportButtons; not opened) — PASS (render only)
- Next expiry figure for a lot that has been moved — FAIL → 6-6
- "Record use" button per row and in the header: only Admin / Store Manager — PASS
- Shortage approvals box: Approve / Reject only for the chosen member / Admin; the Store Manager sees it read-only — PASS
- 1366 / 390 (no sideways scroll) / Telugu — PASS (Telugu: see 6-12)

### Record use (modal + POST /stores/consumables/use)
- Roles: Counter / Poojari / Accountant / Committee get 403; Store Manager and Admin allowed — PASS
- Quantity 0 / negative → 422; more than in stock → 422 "Only 13 Kg … is left." — PASS
- Quantity with more than 3 decimals (0.0001) — FAIL → 6-4
- Quantity "1e3" → handled (422 not enough stock) — PASS
- Purpose of spaces only → 422; purpose over 80 characters → 422 — PASS (server); the screen shows the raw message and has no maxLength → 6-10
- Future date → 422; 31 days back → 422; 30 days back with no stock then → 422 "Only 0 Kg … was in stock on …" — PASS
- Date on a closed Stores day (20 Nov 2026) → 409 — PASS
- location_id that does not exist → 404; location with no stock → 422 — PASS
- Not a quantity item → 422 — PASS
- Expired lots skipped: Flowers from room 2 (expired only) → 422 "Only expired Flowers is left — write it off first."; 15 Kg when only 10 fresh → 422 — PASS
- FEFO: the use takes from the earliest best-before lot (batch note "MSE-0018: 1.5 Kg, best before 15 Dec 2026") — PASS
- Telugu purpose, and HTML in "Issued to", are stored and shown as text (no injection) — PASS
- Modal: Item required, single location auto-picked, Reset + one main button, "Saving…" busy guard — PASS
- Messages for empty or out-of-step fields come from the browser, not the app — FAIL → 6-11
- Issue slip opens after saving; Print button; CANCELLED stamp — PASS (render)

### Move (POST /stores/consumables/move)
- Counter → 403; inactive / unknown destination → 422; same from/to → 422; more than held → 422; from a location with nothing there → 422 — PASS
- Valid moves (not set → Store Room → Main Vault); Kept-at figures update — PASS
- More than 3 decimals accepted (MOV-0002, 0.0004 stored as 0) — FAIL → 6-4
- Error text "is at —." for stock with no location — Low, folded into 6-12

### Count stock (POST /{cid}/count) and shortage approval
- Counter / Committee → 403; negative → 422; matches → "Matches"; differs without a member → 422; unknown member → 422 — PASS
- Short → a "Pending approval" use, plus an alert to the chosen member (qa_committee) and the Admin; link `/admin/stores/missing?focus=USE-…` — PASS
- Second count while one is pending → 409; second count while an extra waits for verification → 409 — PASS
- Extra → MSE entry (source Other) goes to the member for verification — PASS
- Approve: Store Manager / Accountant → 403; the recorder (Admin counted, then Admin approves) → 403 "The person who counted cannot decide…"; Admin on behalf → notes say "approved by QA Admin on behalf of QA Committee"; member approves → Active; approving twice → 409 — PASS
- Reject: reason under 5 characters → 422; reject → "rejected" alert to the Store Manager and Admin, link opens the item history with a "Showing USE-0026" chip — PASS
- Store Manager can cancel an approved, pending or rejected shortage — FAIL → 6-1, 6-2
- Approval counter on Write-offs & Approvals — FAIL (Low) → 6-9

### Cancel use / Write off expired / start date / expiry edit
- Cancel: Counter → 403; cancelled → 200; again → 409; unknown → 404 — PASS
- Cancel offered on write-offs and approved shortages — FAIL → 6-1
- Write off: Counter / Committee → 403; reason under 5 characters → 422; more than expired → 422; nothing expired → 409 — PASS
- Write off success — NOT TESTED live: needs an expired lot, and the only ones belong to shared Flowers / Fruits data. A QA lot cannot be made expired (the best-before date cannot be earlier than the received date).
- Write-off / count / approve / cancel on a closed day — FAIL (code) → 6-3
- Start date: Store Manager → 403; future → 422; uses exist → 409 — PASS. The "Change" button is still shown after it is fixed → 6-13
- Batch expiry edit: Counter → 403; before the received date → 422; unknown kind / id → 404; valid → 200 — PASS

### Item history side panel
- Big "In stock now", "Kept at", Record use / Move / Count stock (Write off expired only when expired stock exists), one Download — PASS
- All · Received · Used chips, 4 columns, totals line — PASS
- Deep link ?item=114&q=USE-0022: the "Showing" chip appears and can be removed — PASS
- A row opens EntryDetails (receipt, details, From, balance after, recorded by with the name) with Issue slip / Cancel use — PASS
- 390 / Telugu — PASS (some English left → 6-12)

### History and Expiry tabs
- History filters (Item, What happened, Location, Search), Clear, Download with totals, pager — PASS (render plus API filters `what` / `location` / `q`; a bad `what` → 422)
- Expiry windows 7 / 30 / 90 / All, Item filter, per-lot rows, Write off / pencil only for the Store Manager / Admin — PASS
- A moved lot counts as several batches in the Expiring count — FAIL → 6-6

### Write-offs & Approvals (/admin/stores/missing) and Alerts
- Visible to Admin / Accountant / Committee / Store Manager; Counter and Poojari redirected — PASS
- Shortage box with Approve / Reject for the chosen member — PASS. Focus outline clips the code ("JSE-0024") and the recorder shows as a login → 6-14
- Alerts page at 390, the "Stores approvals" chip, View links — PASS. A cancelled pending shortage leaves a stale unread alert → 6-2

### Stores Overview (/admin/stores/overview)
- Store Manager and Admin only (others redirected) — PASS
- Tiles against the APIs: Write-offs & Approvals = cases + shortages (2) ✓; Low stock 1 (Oil) ✓; Expiring 4 (inflated, 6-6) — PARTIAL
- Stock by status against `stock_items`: In Store 40, Issued 8, In Auction 26, Open Sale 10, Sold 25, Written Off 7, Kept 2, Write-off Requested 1 ✓; "Register balances" — PASS

### Stores Day Closing (view and refusals only — no day was closed)
- Visible to Store Manager / Admin / Committee / Accountant; Close button only for Store Manager / Admin — PASS
- POST close by Counter / Poojari / Accountant / Committee → 403; future date → 422; notes over 1000 characters → 422 — PASS
- Reopen: Store Manager and others → 403; Admin on a day that is not closed → 409; reason under 5 characters → 422 — PASS
- GET future date / bad date → 422; Poojari → 403; Counter → 200 (UI hides it) → 6-8
- Consumables today: section figures match the Consumable Summary (Camphor 13 / 0.5 / 12.5; Wicks 153 / 3 / 150) — PASS. "Used" includes write-offs → 6-15
- Needs attention leaves out consumable count shortages and expired lots → 6-15
- Close-day help text against the rule → 6-15
- Closing a date with no lower limit — confirmed in code only, not run (would create a closing others see) → 6-16
- Successful close / reopen / "changed after closing" — NOT TESTED (brief forbids closing)
- 1366 / 390 / Telugu — PASS

### Stock Reports (/admin/stores/report) and Reports → Stores Reports
- 7 reports listed in two groups; the old /admin/stores/report/consumables redirects to Consumable Summary — PASS
- Period buttons, From / To, Generate, Item / Location filters per report — PASS (render)
- API: unknown report → 404; end before start → 422; more than 10 years → 422; unknown item type / location → 404 — PASS
- Stock Summary (2020-01-01 → today) against the register: received 119, sold 25, written off 9 (7 + 2 kept), closing 85 = 40 + 8 + 26 + 10 + 1, value ₹4,21,158 equals the sum of est_value of held pieces — PASS
- Consumable Summary against Balance: Oil 21.2 − 7.5 = 13.7 ✓, Flowers 20 ✓, QA6 Camphor 12.5 ✓, QA6 Wicks 150 ✓ — PASS
- Consumables Used Register shows write-offs with their reason and approver; cancelled and rejected uses are left out — PASS
- A count "extra" is labelled "Opening stock" — FAIL → 6-7
- Counter Staff can call /stores/reports/generate and /stores/report although the UI hides them → 6-8
- Same reports on /admin/reports for the Accountant; Store Manager gets 403 on /reports (no Reports module, by design) — PASS
- 1366: the Consumable Summary's Closing / Status columns sit off-screen → 6-17. 390 and Telugu — PASS
- PDF / Excel export content — NOT TESTED in this round (export pipeline shared; a previous run in this folder, `sr_dl.*`, covered it)

### Role sweep (sidebar, routes, buttons) — `qa6_roles.cjs`
- Admin: everything; Counter: Stock Register + Sales only (Stock Reports, Approvals, Day Closing and Overview redirect); Poojari: no Stores; Accountant / Committee: no Overview, others view-only; Store Manager: flat Stores menu, no /reports — PASS, matches access.js and CLAUDE.md

### Committee member data check
- `users` 133 `ch.srinivas` and 140 `qa_committee` both point to `committee_member_id = 5`. Either login could approve requests addressed to "QA Committee", and the member row's name flips to whichever login synced last → 6-5

---

## 2. Bugs

### 6-1 [High] The Store Manager can cancel a committee-approved count shortage (and any write-off), undoing the committee's decision on their own
- Where: Consumable Stock › item history › entry › "Cancel use". Frontend `pages/admin/stores/Consumables.jsx:546` (the `onCancel` condition only checks `entry.kind === 'Use' && entry.status === 'Active'`). Backend `routers/consumables.py:803-815` `cancel_use` (no check on `purpose`).
- Role(s): Store Manager (also Admin)
- Steps: qa_stores counts QA6 Camphor 10 against a book of 11, member 5 → USE-0024 pending. qa_committee approves (status Active, "approved by QA Committee"). Then qa_stores runs `POST /api/stores/consumables/use/31/cancel {"reason":"QA6 reverse committee decision"}`.
- Expected: a committee-approved shortage (and an "Expired — written off" entry) cannot be cancelled by the Store Manager. Reversing it should need the committee, or at least the Administrator.
- Actual: 200 `{"status":"Cancelled"}`. Balance goes from 11.5 back to 12.5 and the shortage disappears from the reports. The same person who counted can wipe out the approved loss. The UI also offers "Cancel use" (and "Issue slip") on these rows.
- Evidence: the API responses above; the ledger shows `USE-0024 Written off Cancelled … approved by QA Committee`.
- Fix: in `cancel_use`, if `is_write_off(u.purpose)` then allow only the Administrator (`user.role in ADMIN_ROLES`), else return 403 "A write-off approved by the committee cannot be cancelled here." (or send it back to the committee). In `Consumables.jsx:546`, show Cancel only when `entry.what !== 'Written off'`, and hide "Issue slip" for write-offs. Add tests in `tests/test_consumables*.py`: Store Manager cancels an approved shortage → 403; Store Manager cancels an expired write-off → 403; Admin → 200.

### 6-2 [Medium] cancel_use also accepts "Pending approval" and "Rejected" shortages: it overwrites the committee's rejection and leaves a stale unread alert
- Where: `routers/consumables.py:809` — the only guard is `if u.status == "Cancelled"`.
- Role(s): Store Manager / Admin
- Steps: (a) Count QA6 Wicks 140 (book 150) → USE-0025 Pending. `POST /use/32/cancel` → 200 Cancelled. qa_committee's alert 111 "Stock count shortage waiting for approval USE-0025" stays **unread**, and its link goes nowhere. (b) Count 145 → USE-0026; qa_committee rejects it ("QA6 recount tomorrow please"); qa_stores runs `POST /use/33/cancel {"reason":"QA6 overwrite reject"}` → 200. In the DB, `cancel_reason` / `cancelled_by` now read "QA6 overwrite reject / QA Stores" — the committee's reason and name are lost (`qa6_rejlink_0.png` shows it "Cancelled").
- Expected: Cancel works only for `status == "Active"` (409 otherwise). Withdrawing a pending shortage, if wanted, is its own action that settles the alert.
- Fix: replace the check with `if u.status != "Active": raise HTTPException(409, "Only an active use can be cancelled.")`. If withdrawing a pending count is wanted, add a "withdraw" endpoint that calls `_count_alert(db, "decided", …)` / `settle_approval`. Tests: cancelling a Pending use → 409; cancelling a Rejected use → 409.

### 6-3 [Medium] The closed-day lock covers only "Record use": a write-off, a count shortage, its approval and a cancel all still change a closed Stores day (confirmed in code)
- Where: `routers/consumables.py` — `_check_use_day` (l.720) is called only by `record_use` (l.733). `write_off_expired` (l.700, dated today), `count_stock` (l.834, today), `approve_shortage` (l.909, makes a use dated `used_on` Active, possibly days later) and `cancel_use` (l.803, any date) never check `StoresDayClosing`. `move_stock` is not checked either.
- Role(s): Store Manager / Committee / Admin
- Steps (code path; not run, because closing a day is forbidden here): close day D; the next day the committee approves a shortage counted on D; that use (used_on = D) becomes Active, and D's signed consumables figures change. Likewise, cancelling a use dated on a closed day.
- Expected: per FORM-RULES date decision 7, a closed Stores day is locked for consumable movements (409 until the Admin reopens it).
- Fix: call `_check_closed(db, day)` (split the closed part out of `_check_use_day`) in `write_off_expired` / `count_stock` (today), `move_stock` (today), `cancel_use` (`u.used_on`) and `approve_shortage` (`u.used_on`). For approval, either refuse or date the approved use to the approval day. Add tests for each 409.

### 6-4 [Medium] Quantities with more than 3 decimals are accepted, then stored rounded (a 0-quantity use / move gets a slip number)
- Where: `routers/consumables.py:40` `UseIn.quantity`, `:746` `MoveIn.quantity`, `:688` `WriteOffIn`, `:828` `CountIn.counted`. The DB columns are `numeric(12,3)`.
- Role(s): Store Manager / Admin (API; the screen's `step=0.001` blocks it in the browser)
- Steps: `POST /api/stores/consumables/use {"category_id":114,"quantity":0.0001,"purpose":"QA6","used_on":"2026-12-13"}` → 201 USE-0021. The DB has `quantity 0.000` while `batch_note` says "MSE-0018 0.0001". Same for `move` 0.0004 → MOV-0002 with 0.
- Expected: 422 "Enter at most 3 decimal places." The checks also run on the unrounded value, so 0.0006 would check one figure and store another.
- Fix: `Field(..., gt=0, le=1000000, decimal_places=3)` on every quantity, here and in `stores.ManualIn`. Tests: 0.0001 → 422.

### 6-5 [Medium] Two Committee logins can share one committee-member row; nothing prevents it or repairs it, which breaks "only the chosen member approves"
- Where: `committee.py` `sync_all_members` / `sync_member_for_user`. There is no unique constraint on `users.committee_member_id`.
- Evidence: `select … from users where committee_member_id=5` → `ch.srinivas` (created 2026-11-25) and `qa_committee` (2026-12-11), both active Committee. `committee_members` 5 is now named "QA Committee", so old requests addressed to CH.SRINIVAS display as "QA Committee". Either login passes `check_approver` (`mine = user.committee_member_id == member_id`) and gets the member's alerts (`member_logins`).
- Note: qa_committee was probably linked by hand when the QA data was set up — `users.py:223` pops `committee_member_id`, so the app cannot create this today. But a link made before 2026-12-11 could look the same on live, and startup sync silently keeps it.
- Fix: in `sync_all_members`, give every login after the first that shares a member id its own new row (`u.committee_member_id = None` before `sync_member_for_user`). Add a unique partial index on `users(committee_member_id) WHERE committee_member_id IS NOT NULL` in migrate.py. Run on live: `select committee_member_id, count(*) from users where committee_member_id is not null group by 1 having count(*)>1`. Test: two users on one row → after the sync, two rows.

### 6-6 [Low] A moved lot is shown in parts: Balance "Next expiry" shows only one location's quantity, and "Expiring soon" counts the same lot several times
- Where: `routers/consumables.py:213-214` (`next_expiry = dated[0]`, one batch row) and `expiry_counts` l.509-517. A move makes copies of the lot per location (`all_batches` l.458).
- Steps: QA6 Camphor lot MSE-0018 (best before 15 Dec) split by moves: Store Room 2.0 + Main Vault 1.5. `GET /stores/consumables` → `next_expiry {ref MSE-0018, left 2.0}`, and the Balance tab reads "15 Dec 2026 · 2 Kg" (3.5 Kg actually expire). `GET /expiry/count` → total 4 (Fruits, Flowers, MSE-0018 ×2). The Overview tile says "4 batches" for 3 lots.
- Fix: group the batches by `(kind, id)` and sum `left` before choosing `next_expiry` and before counting in `expiry_counts`. Test with a lot split by a move.

### 6-7 [Low] Stock found in a count (an "extra") is reported as "Opening stock"
- Where: `stock_reports.py:53` `SRC_LABEL` / `consumables.manual_source` (every non-purchase manual entry → "Opening & other" → "Opening stock"). The count extra is created with `source="Other"` (consumables.py:866).
- Steps: count QA6 Wicks 150 against a book of 147 → MSE-0023 (+3). Consumable Summary for 13 Dec: "Received: Opening stock 103" (100 opening + 3 found). Consumables Received Register: MSE-0023 "Opening stock". Day Closing shows "Opening stock 103".
- Expected: "Found in count" / "Other" kept apart, or the label "Opening & other".
- Fix: label `SRC_OTHER` as "Opening / other", or add a 4th source "Found in count" for entries whose reason starts "Stock count:" (in `manual_source` and the reports' columns).

### 6-8 [Low] Counter Staff can read Stock Reports and Stores Day Closing through the API, although the screens are hidden from them
- Where: `routers/stock_report.py:31` `read = RequireModule("Stores")` (used by `/report`, `/report/detail`, `/reports/generate`); `routers/stores_day.py:35` (GET `/day-closing`, `/history`). Frontend `auth/access.js:62-63,72` excludes Counter Staff / limits the roles.
- Steps: as qa_counter, `GET /api/stores/reports/generate?report=Stock+Summary&start=2026-12-01&end=2026-12-13` → 200 (values, amounts realised). `GET /api/stores/day-closing?date=2026-12-13` → 200.
- Fix: a `report_read` dependency that refuses `Counter Staff` (403) on the report endpoints. For day closing, allow only `{Store Manager, Committee, Accountant} | ADMIN_ROLES`. Tests: Counter → 403.

### 6-9 [Low] Write-offs & Approvals: the "Open" / "Awaiting committee" counters read 0 while a count shortage waits on the same page
- Where: `pages/admin/stores/MissingItems.jsx` (counts come from missing cases only); the shortage box is separate (`ShortageApprovals`).
- Evidence: `qa6_appr_qa_committee_1366.png` — "Open 0", "Awaiting committee 0", "Nothing is waiting here", with USE-0024 waiting above. The Overview tile (`/missing/count`) correctly says 2.
- Fix: add `shortages_waiting` from `/stores/missing/summary` to the "Awaiting committee" chip, or show "(+1 stock count)" next to it.

### 6-10 [Low] Record use: "Used for" has no length limit on screen, and the server's raw message is shown
- Where: `Consumables.jsx:418` (Combobox, no maxLength); `whyCantRecordUse` does not check the length.
- Steps: type 95 characters in "Used for" → submit → the red line says "String should have at most 80 characters" (no field name, English in Telugu mode).
- Fix: in `whyCantRecordUse`, add `u.purpose.trim().length > 80 ? tr('Used for: at most 80 characters.')`, and pass `maxLength` through Combobox to its input.

### 6-11 [Low / UI] Record use, Move and the expiry date: the browser's own validation bubbles appear instead of the app's plain message line (FORM-RULES "message next to the field / above the buttons")
- Where: `Consumables.jsx:391, 442, 721` — the forms have `required` / `min` / `max` / `step` and no `noValidate`, so the browser stops the submit before `whyCantRecordUse` / `moveWhy` run.
- Evidence: `qa6_use1.png` — "Please fill out this field." (browser English) on Item.
- Fix: add `noValidate` to the three forms (the app checks already cover every field).

### 6-12 [Low] Telugu / wording leftovers in the consumable screens
- "Taken from MSE-0018: 1.5 Kg, best before 15 Dec 2026" (`consumables.batch_text`) stays English in Telugu mode — `qa6_entry_1366_te.png`.
- The Move error says "is at —." (`consumables.py:767`) where the screen says "Location not set".
- The Record use date error says "Donations are counted from …" (`Consumables.jsx:156`) where the server says "Consumables are counted from …".
- Fix: build the batch text from parts on the frontend (or `tr` the fixed words); use `where = names.get(...) or "Location not set"`; reword the screen message to "Consumables are counted from".

### 6-13 [Low] The "Change" counting start date button is shown even when the date can no longer change
- Where: `Consumables.jsx:307`. The server returns 409 "Uses are already recorded — the start date is fixed now".
- Fix: return `start_fixed: bool(db.query(ConsumableUse.id).first())` from `GET /stores/consumables`, and hide Change (show "fixed") when true.

### 6-14 [UI] Shortage box: the focus outline clips the code, and the person who counted shows as a login
- Where: `ShortageApprovals.jsx:56-58`. The row has no left padding inside the `data-focus-id` highlight, so "USE-0024" shows as "JSE-0024" (`qa6_appr_qa_committee_1366.png`). `staffName(p.created_by)` shows "qa_stores", not "QA Stores" (CLAUDE.md: names, not logins). Alerts also show "Recorded by qa_admin" / "qa_committee" (`qa6_alerts390_0.png`).
- Fix: add `px-1.5 -mx-1.5 rounded` to the row. Return `created_by_name` from `count_pending` (`_people(db)`) and show it; the same for the alert "Recorded by".

### 6-15 [Low] Stores Day Closing: "Used" includes write-offs, "Needs attention" leaves out consumables, and the help text contradicts the lock
- "Consumables today" puts the count write-offs under Used (QA6 Wicks "Used 3", all write-offs), while the Consumable Summary splits Used / Written off (`stores_day.py:177` `"used": r["out"]`). Fix: add `written_off` (left out while 0, so old snapshots still match — `_like` already allows this) and a column for it.
- "Needs attention" has no line for consumable count shortages waiting for the committee, or for expired consumable stock (USE-0029 was pending while the day showed all green) — `qa6_dcs_2.png`. Fix: add `shortages_waiting` (`stores_issue._shortages_waiting`) and `expiry_counts(db)["expired"]` to `attention`.
- The close box says "Entries for the day are not blocked." (`StoresDayClosing.jsx` close section), but a consumable use **is** blocked (the confirm dialog says so). Fix: "Entries are not blocked, except a consumable use dated on this day."

### 6-16 [Low] Stores Day Closing can be closed for any past date, even before the store started (confirmed in code)
- Where: `stores_day.py:204` `_check_day` checks only the future. `close_day` accepts e.g. 1900-01-01 and creates a signed closing.
- Fix: refuse dates before `consumables_start` / the first stock movement, or more than N days back (the same 30-day `BACKDATE_DAYS`), with 422. Test.

### 6-17 [UI] Stock Reports at 1366: Consumable Summary's key columns are off-screen
- Where: `qa6_sr_cs_1366_en.png` — 10 columns; "Expired / Written off", "Closing" and "Status" need a sideways scroll inside the card (the same on /admin/reports).
- Fix: shorten the headers ("Donated", "Purchased", "Opening" under one "Received" header group), or put Closing right after Item, or make the report list collapsible so the table gets the full width.

---

## 3. Test data created (copy DB)
- Donation categories: **QA6 Camphor** (id 114, Kg, Quantity, track expiry, low level 5) and **QA6 Wicks** (id 115, Nos, Quantity).
- Manual stock entries: MSE-0018 / 0019 / 0020 (Camphor purchases, bills QA6-B1/B2/B3, shop "QA6 Shop"); MSE-0021 (Wicks purchase QA6-W1); MSE-0022 (Wicks opening 100, verified by qa_committee); MSE-0023 (Wicks count extra +3, verified).
- Consumable uses: USE-0021 (0.0001 → stored 0, bug 6-4), USE-0022 (cancelled), USE-0023 (Homam 0.5 from Main Vault), USE-0024 (shortage approved then cancelled, 6-1), USE-0025 (pending then cancelled, 6-2), USE-0026 (rejected then cancelled, 6-2), USE-0027 (approved by Admin on behalf), USE-0028 (Admin count, approved by qa_committee), USE-0029 (rejected by qa_committee to clean up).
- Moves: MOV-0002 (0 qty, bug), MOV-0003, MOV-0004.
- Batch expiry of MSE-0020 set to 2027-01-10.
- Alerts generated by the above (ids 79, 86, 111, 112, …).
- No day closed or reopened, no settings or users changed, no shared records changed.
