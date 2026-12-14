# QA report N=2: Poojas, bookings and the counter

Tester 2. Copy DB/API at 127.0.0.1:8199, run on 13 Dec 2026 between 00:08 and 00:25 IST. Because of that hour, every slot for today was still ahead of the clock, so the live "time over" refusals could only be checked in code (see NOT TESTED).
Evidence: screenshots are in `scratchpad/pw/qa2/*.png`. Repro scripts are in `scratchpad/qa2/py/` and are run with `backend/.venv/bin/python -I <script>`. The curl helper is `scratchpad/qa2/c.sh`.

**Copy DB clock (lead's note):** on the copy, Booking Details showed "Booking Date / Payment 13 Dec 2026 05:39 AM" for a bill made at 00:09 IST. The cause is the copy Postgres running in `Asia/Kolkata`, so `server_default=func.now()` stores IST and the screen then adds another 5h30. On a UTC server the code is correct, so this is a **test-setup artefact and not reported as a bug**.

---

## 1. Checklist

### Counter Billing `/admin/counter`
| Check | Result |
|---|---|
| Mobile lookup → existing devotee strip / "New devotee, will be registered" strip | PASS |
| Name required, spaces-only name refused (screen and server 422) | PASS |
| Name with digits refused (server: "Name cannot contain numbers") | PASS |
| Telugu name and Telugu gothram billed and shown on receipt and lists | PASS |
| Mobile: 10 digits starting 6–9 (server refuses 1234567890) | PASS |
| Mobile required on the server too | FAIL → 2-14 |
| Pooja grid, category chips, search; Pournami plan off-Pournami refused on tap with "next Pournami: 24 Dec 2026" | PASS |
| Yearly Thrice at the counter refused ("book it from Advance Booking") | PASS |
| Past date refused (422); future date at the counter refused (wording "Today's time … is over" is the decided text) | PASS |
| Fixed-slot plan: a wrong slot is refused ("timings are fixed — choose one of …") | PASS |
| A plan belonging to another pooja is refused | PASS |
| Amount is server-authoritative (sent ₹1, billed ₹50 / ₹300) | PASS for priced plans; FAIL for a plan with no fee → 2-7 |
| Festival pooja inside its season billed; 5-Day clipped to the 3 days left at full fee (decided rule); outside the season refused | PASS |
| Festival / Vehicle bookings put on no half-hour list (batch_slot null) | PASS |
| All-day Namakaranam goes on the first open half-hour (06:00 at midnight) | PASS |
| Payment mode: Card refused, Cash OK, UPI needs UTR (6–40 letters/digits), a reused UTR is refused (409, case-insensitive) | PASS |
| Several poojas on one bill share one BILL-… number and the receipt QR verifies all of them | PASS |
| Receipt shown after save (FORM-RULES 2); ticket numbers, payment mode and total correct | PASS |
| Double-click guard (billingRef plus rate limit) | PASS (code) |
| Slot over today / 5:30 PM bookable until 5:30 PM | NOT TESTED live (00:10 IST). Code checked: the server allows up to 17:30:00 and the screen up to 17:30:59 → 2-24 |
| Live alert toasts do not block the form | FAIL → 2-11 |
| Phone 390 (no sideways scroll) | PASS for scrollWidth; layout FAIL → 2-18 |
| Telugu mode | PASS (texts translated) |

### Advance Booking `/admin/bookings/new` (API plus screen)
| Check | Result |
|---|---|
| Days-ahead limit (90): a booking 120 days ahead is refused | PASS |
| Pournami plan on a non-Pournami date refused, naming the next Pournami | PASS |
| Yearly Thrice with 3 dates booked; dates stored | PASS |
| Atomic cart: one bad line → nothing booked | PASS |
| Buttons follow FORM-RULES | FAIL (UI) → 2-19 |

### Bookings list / details / cancel / reschedule
| Check | Result |
|---|---|
| Filters (dates, search by name/mobile/ticket, pooja, more filters), status tabs with counts, collected total | PASS |
| Accountant: list only, no Advance Booking / Cancel / Reschedule buttons | PASS |
| Committee, Store Manager: bookings API 403 and route hidden | PASS |
| Cancel and void are Admin-only (Counter, Poojari, Accountant, Committee, Stores all get 403) | PASS |
| Cancel refund clipped to the amount paid less earlier refunds; refund row created | PASS |
| Cancel with bad refund input | FAIL → 2-12 |
| Cancel button on a Completed booking | FAIL → 2-13 |
| Reschedule is Admin-only (403 for the others) | PASS |
| Reschedule of Yearly plans | FAIL → 2-4 |
| Validity line in the list | FAIL (UI) → 2-17 |
| Booking Details page, print ticket | PASS |
| Paying a pending booking through `/api/payments` | FAIL → 2-2 |

### Verify Ticket `/admin/verify-ticket`
| Check | Result |
|---|---|
| BILL code → every pooja with its own verdict; "2 of 2 valid today" | PASS |
| Ticket typed lower-case without dashes found; cancelled → "Cancelled — not valid"; future → "Not started — valid from …"; unknown → 404 message; blank → screen message | PASS |
| No mark-performed button (removed on purpose) | PASS |
| Poojari, Admin, Counter, Accountant may look up; Committee and Stores get 403 | PASS |
| Phone 390 / Telugu | PASS for scroll; input too narrow → 2-18 |

### Poojari screens
| Check | Result |
|---|---|
| qa_poojari sidebar = My Poojas, Verify Ticket, Alerts, Calendar; every other route redirects to My Poojas | PASS |
| My Poojas half-hour tiles, Mine + All, unassigned bookings shown to all poojaris | PASS |
| Poojari cannot change bookings except through the old complete endpoint (decided) | FAIL: can reassign poojaris → 2-5 |
| Poojari Schedule list and filters (admin) | PASS (visual) |
| Poojari Master list; create/edit validation | FAIL → 2-16 |
| Pooja History list, filters, Download CSV, Print | PASS; badge wrap → 2-21; CSV encoding → 2-20; no size cap → 2-22 |
| Calendar (Pournami / Amavasya / festivals / tithi, booking counts) | PASS |
| `/admin/festivals` and `/admin/almanac` redirect to Pooja Master (decided) | PASS |

### Pooja Master `/admin/pooja-master`
| Check | Result |
|---|---|
| Admin-only route; all write APIs give 403 for the 5 other roles | PASS |
| Festival season rules (both dates, end ≥ start, Active only in season, price required) | PASS |
| Negative fee or paise refused | PASS |
| Name, category, code and plan validation on the server | FAIL → 2-8, 2-9 |
| Force delete via the API | FAIL → 2-10 |
| Edit drawer buttons | FAIL (UI) → 2-19 |
| Phone 390 | FAIL (UI) → 2-18 |

### Auto "performed" (`app/auto_perform.py`, code review plus in-memory repro)
| Check | Result |
|---|---|
| Window end: batch list end / fixed time + 30 min / range end / 9 PM | PASS |
| One per day, catch-up of missed days, quota cap, row lock plus unique key | PASS |
| Yearly fixed dates only | PASS (but see 2-4 after a reschedule) |
| Pournami only for Sai Vratam | FAIL: two poojas in a 29-day lunar month → 2-3 |
| Life Long detection | FAIL → 2-6 |
| IST/UTC: performed_at = IST combine − 5:30 (UTC) | PASS |

### Devotees `/admin/devotees`, `/admin/devotees/:id`
| Check | Result |
|---|---|
| List, search, KPIs; profile with Sankalpam, family, totals | PASS |
| Duplicate mobile refused (409 plus a unique DB index); create without mobile refused | PASS |
| Counter bill auto-registers a new devotee by mobile; a bill with no mobile registers none | PASS |
| Edit validation | FAIL → 2-15 |
| Poojari, Accountant, Committee, Stores get 403 on /devotees | PASS |

---

## 2. Bugs

### 2-1 [Critical] `/api/payments/verify` changes a recorded Cash donation's mode (Cash → UPI or any text) without a UTR
- **Where:** backend `app/routers/payments.py` (`/order`, `/verify`) and `app/payments.py` `_confirm_entity` (DONATION branch: `d.mode = po.method …`). The frontend never calls these endpoints (`PaymentsAPI` is unused).
- **Role(s):** anyone with Counter write (Counter Staff, Admin).
- **Steps:** create Cash donation id 2270 (RCPT-2844, ₹101) → `POST /api/payments/order {"purpose":"DONATION","reference_id":2270}` → `POST /api/payments/verify {"payment_order_id":"<ref>","method":"UPI"}`.
- **Expected:** refused. A recorded receipt's mode is never changed this way.
- **Actual:** 200. SQL: `donations id=2270 mode=UPI txn_ref=NULL`. The cash is no longer counted in the drawer in Daily Closing, with no UTR and no audit of the mode change. This works on any donation id, including other staff's receipts, old or closed days and voided rows (no checks in `_load_payable`).
- **Fix:** delete the `payments` router from `main.py`, since no screen uses it and counter payments go through `/bookings/quick-create` and `bulk-quick-create`. If it must stay: remove the DONATION purpose, require Admin, run `_payment_mode()` and `_check_utr()`, and refuse when the entity's day is closed. Add tests in `tests/test_payments_router.py` (403 for Counter, 422 for a bad mode).

### 2-2 [High] Pending booking can be paid through `/api/payments/verify` with any mode ("Free", "Card") and no UTR
- **Where:** same endpoints; `app/payments.py` `_confirm_entity` sets `b.payment_method = po.method` with no check.
- **Role(s):** Counter Staff, Admin.
- **Steps:** `POST /api/bookings` (Pending, id 7773) → `/payments/order {"purpose":"SEVA_BOOKING","reference_id":7773,"method":"Card"}` → `/payments/verify {"method":"Free"}`.
- **Actual:** booking 7773 is Paid / Confirmed with a ticket issued and `payment_method='Free'`, `payment_ref=sandbox_pay_…`. The Bookings list shows "Free" (screenshot `admin_1366_en_bookings.png`). This bypasses decision D8 (Cash or Online only) and the UTR-required rule. Daily Closing counts non-"cash" as online money.
- **Fix:** as in 2-1 (remove the router, or apply `_payment_mode`, `_check_utr` and `assert_txn_date_open(today)`). Test needed.

### 2-3 [High] Sai Vratam (Monthly, Pournami) gets a quota of 30. Auto-perform records 2 poojas when the next Pournami is within 29 days, and the devotee cannot book that next Pournami
- **Where:** `app/helpers.py:224` `plan_terms` ("month" → `allowed = dur or 30`, valid_until = start + 29). Used by `routers/bookings.py:_apply_booking_rules`. Auto-perform uses `due_days` in `app/auto_perform.py`.
- **Rule:** `routers/almanac.py:280`: "A Monthly Pournami plan is ONE pooja on Pournami within its 30-day validity". CLAUDE.md item 5.
- **Steps / evidence:**
  - Live bookings 7725–7764: scheduled 2026-12-24, valid_until 2027-01-22, performances_allowed = 30. 2027-01-22 is the next Pournami (29-day gap; almanac rows).
  - Repro `qa2/py/qa2_sai.py` (in-memory, real `plan_terms` + `auto_perform`) prints `recorded: 2 [2026-12-24, 2027-01-22]`.
  - Verify Ticket shows "remaining 30".
  - `GET /bookings/check-duplicate?pooja_id=4&plan_id=7&devotee_id=429&scheduled_date=2027-01-22` returns `has_duplicate:true`. So the devotee's paid booking for 22 Jan is blocked, while the old ticket silently gets a free second pooja.
  - The test `test_sai_vratam_only_on_pournami` passes only because it books with `allowed=1`.
- **Fix:**
  - In `plan_terms` (or in `_apply_booking_rules`, `reschedule_booking` and `clip_to_festival` callers): when `plan.tithi_type` is set, return `allowed = 1` and keep `valid_until = start + 29` (or end it the day before the next tithi).
  - Add a one-time migration setting `performances_allowed = 1` for open bookings whose plan has a tithi_type.
  - Update `test_auto_perform` to use the real quota (30 → 1), and add a test for a 29-day lunar month.

### 2-4 [High] Rescheduling a Yearly booking keeps the old `perform_dates`, so it is never performed and Verify says "not today" on the new date
- **Where:** `routers/bookings.py:1097-1163` `reschedule_booking`. It recomputes scheduled_date, valid_until and quota but not `perform_dates`. `auto_perform.due_days` filters to `booked_dates(b)`, and `off_tithi_reason` / `off_tithi_ids` use them too.
- **Role:** Administrator (the Reschedule button is shown on Yearly rows).
- **Steps:** Advance-book Yearly Once (Sai Pooja with Gothranamam) for 2026-12-20 → TKT-2026-007774 → `POST /bookings/7774/reschedule {"scheduled_date":"2026-12-27"}`.
- **Actual:** response `scheduled_date 2026-12-27, valid_until 2027-12-27, perform_dates "2026-12-20"`. The 20 Dec date is before the new start, so auto-perform never records it. My Poojas hides it on 27 Dec, and Verify on 27 Dec returns "This Yearly Once pooja is performed only on its booked dates".
- **Fix:**
  - In `reschedule_booking`: when `booked_dates(b)` is non-empty and allowed == 1, set `b.perform_dates = nd.isoformat()`.
  - For Yearly Thrice, either require `perform_dates` in the body (validated as in `_apply_booking_rules`) or shift every date by `nd - old`, checking that each stays ≤ valid_until.
  - Add a test.

### 2-5 [Medium] Poojari role can assign or unassign the poojari of any booking. Assign also accepts inactive or deleted poojaris and cancelled bookings
- **Where:** `routers/poojaris.py:20` `write = RequireModule("Bookings", write=True)` (the Poojari has Bookings write, kept only for the old complete endpoint), used by `/assign` (538) and `/assign-bulk` (472). No checks on `Poojari.active/deleted` or `Booking.status`.
- **Steps (as qa_poojari):**
  - `POST /api/poojaris/assign {"booking_id":7769,"poojari_id":1}` → 200 (poojari 1 is inactive).
  - `POST /api/poojaris/assign-bulk {"booking_ids":[7770],"poojari_id":1}` → 200 (7770 is Cancelled).
  - As admin, assigning deleted poojari 4 → 200.
  - All reverted afterwards.
- **Expected:** 403 for Poojari. 422 for an inactive or deleted poojari. 409 for a Cancelled or Completed booking.
- **Fix:** `write = RequireRole("Counter Staff")` (Admin always passes) on assign and assign-bulk. Refuse `pr.deleted or not pr.active`. Skip or refuse bookings with status in (Cancelled, Completed). Add tests.

### 2-6 [Medium] Auto-perform treats a Life Long plan as Life Long only if its NAME contains "life". A plan with Validity Type "Life Long" and another name completes after 1 day
- **Where:** `app/auto_perform.py` `due_days` and `_perform` (`"life" not in plan_name → allowed = 1`, then status = Completed). `helpers.plan_terms` treats `validity_type` "Life Long" as unlimited (None, None).
- **Steps:** repro `qa2/py/qa2_life.py`, plan "Nithya (Permanent)" with validity_type "Life Long". `plan_terms → (None, None)`, and auto_perform then gives `status Completed allowed 1 done 1`. Pooja Master lets the admin name plans freely.
- **Fix:** treat `performances_allowed is None and valid_until is None` as unlimited. Only legacy rows with a non-null valid_until get the default of 1. Add a test.

### 2-7 [Medium] A plan with no fee (fee null, not committee-decided) bills whatever amount the client sends
- **Where:** `routers/poojas.py` `_add_plan`, `update_pooja`, `update_plan` accept `fee: null` with `committee_decided: false`. `routers/bookings.py:_apply_booking_rules` (`elif plan.fee is not None: …`) otherwise keeps `data["amount"]`.
- **Steps:** create active pooja "QATWO Nofee Pooja" (id 57, plan 62, fee null) → counter bill with `"amount":1` → TKT-2026-007778 billed ₹1. Then cancelled and the pooja made inactive.
- **Fix:** refuse a non-committee plan with fee None in `_add_plan`, `update_pooja` and `update_plan` (422 "Enter the rate…"). In `_apply_booking_rules`, raise 422 when `plan.fee is None and not plan.committee_decided`. Add tests.

### 2-8 [Medium] Pooja Master API: no server validation of name, category, code or plan fields (500s and junk data)
- **Where:** `routers/poojas.py` `create_pooja`, `update_pooja`, `_add_plan`.
- **Steps / actual (admin):**
  - `PUT /poojas/51 {"name":"  "}` → 200, name saved as blank (restored).
  - `{"name":null}` → 500.
  - `POST` with `"category":"Bogus"` → 200.
  - `POST` with `"name":"Abhishekam"` (existing) → 200, a duplicate pooja.
  - `POST` with `"code":"PJ053"` (existing) → 500.
  - `PUT … plans:[{"plan_name":"1-Day","validity_value":"abc"}]` → 500.
  - `POST` with `"duration_days":"abc"` → 500.
  - Two plans both named "Daily" → 200.
  - Test rows deleted afterwards.
- **Fix:**
  - Strip and require the name (2–120 characters) on create and update.
  - `category in CATEGORIES`.
  - Pre-check a unique name (case-insensitive) and a unique code → 409.
  - Cast validity_value and duration_days with `int()` → 422.
  - Refuse duplicate plan names inside one pooja.
  - Tests in `tests/test_masters_forms.py`.

### 2-9 [Low] Pooja Master edit: "Pooja Code" is editable but the change is silently ignored
- **Where:** `pages/admin/PoojaMaster.jsx` drawer sends `code`. `routers/poojas.py:update_pooja` loops only over name, name_te, category, …, so code is not applied. Screenshot `qa2/pm_edit.png`.
- **Fix:** make the field read-only in edit mode, or apply it on update with a uniqueness check.

### 2-10 [Medium] `DELETE /api/poojas/{id}?force=true` hard-deletes every booking (money records) of the pooja
- **Where:** `routers/poojas.py:delete_pooja` ("Force delete … for test data cleanup").
- **Role:** Administrator via the API (the screen does not send force). Erasing paid booking rows breaks receipts, Daily Closing history and refunds. BookingPerformance and refund rows are left orphaned or fail.
- **Fix:** remove the `force` branch (always 409 "Mark it Inactive instead"), or allow it only for zero paid bookings. Add a test.

### 2-11 [UI/Medium] Live alert toasts sit over the Counter's Bill button
- **Where:** `components/admin/AlertBell.jsx:211` (fixed bottom-right, 22 rem wide, 9 s each, stacked) on top of `pages/admin/Counter.jsx`'s right panel.
- **Evidence:** `qa2/cnt_counter_1366_en_2.png`: three "Auction result approved" toasts cover Pooja slots and the Bill button right after sign-in. A click there opens the alert and leaves the counter mid-bill.
- **Fix:** on `/admin/counter`, place the toasts top-right under the header (or `bottom-24`). Alternatively, suppress replayed (old) alerts as toasts on connect.

### 2-12 [Low] Cancel booking: non-numeric refund_amount → 500; "nan" cancels a paid booking with no refund; reason not required on the server
- **Where:** `routers/bookings.py:1180` `float(raw)` is unguarded and `min(nan, left)` gives nan, so `amt > 0` is False.
- **Steps:** `POST /bookings/7770/cancel {"refund_amount":"abc"}` → 500. `{"refund_amount":"nan"}` → 200 Cancelled, no refund row.
- **Fix:** parse with Decimal in try/except → 422; refuse non-finite values; require a reason of ≥ 5 characters, the same as `create_refund`. Add tests.

### 2-13 [Low] Bookings list shows "Cancel" on Completed bookings, but the server always refuses (409)
- **Where:** `pages/admin/Bookings.jsx:286` `isAdmin && b.status !== 'Cancelled'`, and `rowHasAction`.
- **Fix:** `isAdmin && !['Cancelled','Completed'].includes(b.status)`.

### 2-14 [Low] Counter bill accepted by the API without a mobile number (the screen requires one)
- **Steps:** bulk-quick-create item with no mobile → 200, TKT-2026-007770.
- **Fix:** in `quick_create` / `bulk_quick_create`, when source == "Counter", require mobile (422 "Enter the mobile number."), per FORM-RULES "server refuses the same bad input". Add a test.

### 2-15 [Low] Devotee edit API: clearing mobile → 500; rasi over 40 characters → 500; any status accepted; family member names with digits accepted
- **Where:** `routers/devotees.py:update_devotee`, `_check_devotee_form`, `add_family_member`.
- **Steps (qa_counter, devotee 437):**
  - `PUT {"mobile":""}` → 500 (NOT NULL).
  - `PUT {"rasi":"a"*300}` → 500.
  - `PUT {"status":"Hacked"}` → 200 (restored).
  - `POST /437/family {"name":"1234567"}` → 201 (deleted).
- **Fix:**
  - 422 when mobile is cleared.
  - Length checks for rasi and preferred_language.
  - `status in ("Active","Inactive")`.
  - Reuse the name rule for family members.

### 2-16 [Low] Poojari Master API: blank or digit names accepted; a name over 120 characters → 500; name_te dropped on create
- **Where:** `routers/poojaris.py:create_poojari` / `update_poojari`, `schemas.PoojariCreate` (min_length=1 only).
- **Steps:** `POST /poojaris {"name":"   "}` → 200, `{"name":"QATWO 12345"}` → 200 (both soft-deleted), 150-character name → 500.
- **Fix:** strip, then 2–120 characters, no digits; save `name_te` on create. Add tests.

### 2-17 [UI/Low] Bookings list validity drops the year: "until 27 Dec · 0/1 done" for valid_until 2027-12-27
- **Where:** `pages/admin/Bookings.jsx:67` `fmtDay(b.valid_until, false)`.
- **Fix:** show the year when it differs from the current year.

### 2-18 [UI/Low] Phone 390 layout
- **Counter:** the mobile input shows only "900" (grid-cols-2 plus the country select), and pooja names are cut to about 5 letters ("Sahasra…", Telugu "సహస్రనా…"). Screenshots `cnt_counter_390_en_2.png`, `cnt_counter_390_te_2.png`. Fix: `grid-cols-1 sm:grid-cols-2` for mobile/name and for the pooja grid; let names wrap (`line-clamp-2` instead of `truncate`).
- **Verify Ticket (Telugu):** the ticket input shows about 6 characters (`ver_poojari_390_te_1.png`). Fix: stack the input above the buttons below `sm`.
- **Pooja Master:** only Name and Category are visible; Edit, Active and Delete are off-screen inside the table scroller (`pm_390.png`). Fix: card layout below `md`.

### 2-19 [UI/Low] FORM-RULES rule 3/5 deviations
- The Pooja Master drawer has both an X and a "Cancel" button (`pm_edit.png`).
- Advance Booking has a "Cancel" link next to "Start over" although "Back to Bookings" exists, and Start over (Reset) sits under the main button instead of to its left.
- **Fix:** drop the Cancel buttons; order the footer as Reset · main button.

### 2-20 [Low] CSV downloads (Pooja History, Pooja Queue) have no UTF-8 BOM, so Telugu names and headings are garbled when opened in Excel (the client is on Windows)
- **Where:** `pages/admin/PoojaHistory.jsx:149`, `pages/admin/PoojariQueue.jsx:256`.
- **Fix:** `new Blob(['﻿' + csv], …)`.

### 2-21 [UI/Low] Wrapping
- The Pooja History "One-Time" plan badge breaks into "One-/Time" (`admin_1366_en_pooja-history.png`).
- On Bookings, "Pooja slot: 9:30 AM – 10:00" leaves "AM" on its own line.
- **Fix:** `whitespace-nowrap` on the plan badge and the slot label.

### 2-22 [Low] `/api/pooja-history` page and size are not bounded (no `validate_pagination`)
- The bookings list caps them; here `size=100000` loads everything.
- **Fix:** call `validate_pagination`, and give the export its own capped size.

### 2-23 [Low] Festival window error uses ISO dates
- Message: "…(QATWO Festival Pooja: 2026-12-13 to 2026-12-15)".
- **Where:** `routers/bookings.py:297` and `:1138`.
- **Fix:** `f"{f.start_date:%d %b %Y}"`.

### 2-24 [Low] Fixed-slot cut-off differs by up to 1 minute between screen and server
- The server refuses after 17:30:00 (`helpers.slot_is_over`: `now > end` on time with seconds). The screen allows until 17:30:59 (`lib/slots.js` minutes). Between 17:30:01 and 17:30:59 the screen offers the slot and the server refuses it. Confirmed in code only.
- **Fix:** compare whole minutes on the server (`now.replace(second=0, microsecond=0) > end`).

---

## 3. Test data created (copy DB only)
- **Devotees** (auto-registered by counter bills or created): QATWO Ravi (437, 9000000201), రవి కుమార్ (9000000202), QATWO Upi (…203), QATWO Pending (…204), QATWO Donor (…205), QATWO Yearly (…206), QATWO Fest (…207), QATWO Browser (…209), QATWO Nofee (…212), రవి (…213, via POST /devotees), QATWO Adv (…215).
- **Bookings:** 7768, 7769 (BILL-2026-000006), 7770 (cancelled), 7771, 7772 (UPI, UTR QATWOUTR0001), 7773 (paid as "Free" via /payments — bug 2-2), 7774 (Yearly Once, rescheduled to 27 Dec), 7775 (festival 5-Day), 7776, 7777 (BILL-2026-000007, via the browser), 7778 (cancelled, refund REF-000410 ₹1), 7779 (Yearly Thrice, 20 Dec).
- **Donation** 2270 / RCPT-2844 ₹101 Cash, now mode "UPI" because of bug 2-1. Donation testers: ignore it.
- **Poojas:** "QATWO Festival Pooja" (id 51, Festival, season 13–15 Dec 2026, active; switches off after the season) and "QATWO Nofee Pooja" (id 57, now Inactive). Poojas 52, 53 and 55 were created and deleted. Poojaris PR27 and PR28 were created and soft-deleted.
- Temporary poojari assignments on 7769, 7770 and 7776 were reverted. Devotee 437 status was restored and family member 170 deleted.
- No day was closed; no settings, roles or qa_* users were changed.
