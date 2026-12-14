# QA report — Tester 3: Donations, Donation Master, Hundi, Hundi Items, Annadanam, Payments / Refunds

Environment: copy DB `psbt_copy`, API :8199, vite :5199, run on 13 Dec 2026 (IST, just after midnight).
Helper scripts are in `scratchpad/qa3/api.sh`. The Playwright scripts and screenshots are in `scratchpad/pw/qa3_*`.

**Clock note (from the lead's message).** The copy Postgres runs in Asia/Kolkata, so `created_at` is stored as IST.
The code reads `created_at` as UTC (`ist_day`, the `parseUTC` in Donations.jsx), so every time shown on the copy is 5h30m
ahead (for example "05:43 AM" for a 00:13 entry). This is a **test-setup artefact**: the code is correct on a UTC server.
It is **not** reported as a bug. No bug below depends on it.

---------------------------------------------------------------------------------------------------

## 1. Checklist

### Donations (/admin/donations) — backend `routers/donations.py`, frontend `pages/admin/Donations.jsx`
| Check | Result |
|---|---|
| Cash donation happy path → DON-… / RCPT-…, devotee linked or registered by mobile | PASS |
| Amount 0 / negative → 422 | PASS |
| Amount NaN / Infinity → 422 | PASS |
| Amount 3 decimals → rounded without a message (10.555 → 10.56) | FAIL → 3-18 |
| Huge amount (99,999,999,999) → 500 | FAIL → 3-5 |
| Large amount above Settings limit (₹1,00,000) without `confirmed` → 409; with it → saved | PASS (message format Low → 3-27) |
| Donor name: blank / spaces → 422; >120 → 422; Telugu → saved | PASS |
| Name with digits: screen strips digits ("QA3 UI Donor" saved as "QA UI Donor") | PASS (sanitizeName by design) |
| Notes >250 → 422 | PASS |
| Category: unknown / wrong kind / inactive → 422 | PASS |
| Mobile: bad → 422; valid → devotee linked or registered | PASS |
| PAN: bad format → 422; Medical without PAN → 422; 80G on non-Medical → 422; PAN encrypted, masked XXXXXX234F | PASS |
| 80G receipt has the donor's address | FAIL → 3-10 (confirmed in code) |
| Material category named "MEDICAL DONATION" forces 80G + PAN on goods | FAIL → 3-9 |
| Date: future → 422; Counter back-date → 422; Admin 3 days back → OK; Admin 30 days back → 422 | PASS |
| UPI: no UTR / bad UTR → 422; duplicate UTR (any case) → 409 | PASS |
| Modes Card / Cheque / Online / Bank Transfer through the API with no reference | FAIL → 3-8 |
| Material: Gold (grams, unit forced to the category unit), Cloth (whole numbers, 2.5 → 422), Ghee (expiry ≥ today), qty 0 / missing → 422 | PASS |
| Material with `amount` > 0 accepted and counted as money | FAIL → 3-2 |
| Material quantity: screen allows 3 decimals, DB keeps 2 (1.005 → 1.01) | FAIL → 3-18 |
| Stores side gets the same quantity, unit and category (Receive & Tag / consumables "To receive") | PASS |
| Void: Counter / Accountant → 403; reason <5 or spaces → 422; second void → 409; 404; untagged gold void removes it from Stores pending; void after a refund → 409 | PASS |
| Void dialog says the receipt "stays in the register as voided" | FAIL → 3-17 |
| Double-click Save in the UI → one record | PASS |
| Two parallel POSTs → two records (no server idempotency) | Low, noted in 3-19 |
| Role matrix: Admin and Counter write; Accountant read-only (403 on POST, "View only" on screen); Poojari / Committee / Store Manager → 403 and redirected | PASS |
| Counter Staff list hides material quantity | FAIL → 3-15 |
| Receipt: amount in words, PAN, UTR | PASS; pooja Terms printed on a donation receipt → 3-16 |
| "N items" popup (DON-… · RCPT-…, IDs, location, status, link to Stock Register); Consumables link | PASS |
| Filters, search, Apply / Clear, URL state | PASS; inactive categories missing from the filter → 3-22 |
| Export (PDF / Excel): cut at 200 rows even with a date range | FAIL → 3-11 |
| Phone 390: no sideways page scroll | PASS (Amount column needs scrolling inside the table) |
| Telugu mode | PASS; native English tooltips → 3-23; names transliterated oddly ("QA3 TC" → "క3 టిసి") — Low, not filed |
| Console errors | none (only React Router future-flag warnings) |

### Donation Master (/admin/donation-master) — `routers/donation_master.py`
| Check | Result |
|---|---|
| Counter create → 403; screen route redirects non-admins | PASS |
| Empty name → 400 | PASS (should be 422 — Low) |
| Type not Cash / Material / Sponsorship ("Foo") accepted | FAIL → 3-6 |
| Duplicate name (same type, any case) accepted | FAIL → 3-6 |
| Name >120, unit >30, duplicate `code` → 500 | FAIL → 3-6 |
| PUT name "   " accepted | FAIL → 3-6 |
| Type change Cash → Sponsorship while donations exist | FAIL → 3-6 |
| Rename blocked when donations exist; tagged category needs a prefix; stock rules | PASS |
| Deactivating a used category: new donations refused (422); old records unchanged | PASS |
| Delete a used category → 409 | PASS |

### Hundi (/admin/hundi) — `routers/misc.py` hundi_router, `pages/admin/Hundi.jsx`
| Check | Result |
|---|---|
| Officer required; bogus id / free name → 422; list = active Officer users | PASS |
| ≥2 different, active committee members required (same id twice → 422; inactive → 422) | PASS |
| Lines must be master items, active, value > 0, gold by grams | PASS |
| Collection date: future → 422; Counter back-date → 422; counted-on in the future → 422 | PASS |
| Record roles: Counter / Admin OK; Accountant / Committee / Store Manager → 403 | PASS |
| Totals math (12,500 + 345.50 + 100 = 12,945.50; gold 3.456 g, ₹0) | PASS |
| Bell: assigned members get "waiting for your approval"; a non-assigned member does not; Admin gets "Hundi counted"; Counter and Accountant get "approved" | PASS |
| Stale "waiting for your approval" after Admin override | FAIL → 3-20 |
| Approve: recorder / Counter / Accountant → 403; non-assigned Committee → 403 (approve and reject); assigned → 1/2; again → 409; reject after approve → 409; Admin override → Verified | PASS |
| Reject: reason of spaces only accepted | FAIL → 3-12 |
| Resubmit: Accountant → 403; note <5 → 422; Counter → back to Pending, approvals cleared | PASS |
| Void: Counter → 403; verified → 409; Admin → Voided; verify / resubmit after void → 409 | PASS |
| Deposit: before verify → 409; future / before collection date / ref <3 → 422; Accountant → 403; Store Manager → 403; twice → 409; bank comes from Settings | PASS |
| Custody: bad location / custodian → 422; future date → 422; stored → reaches the Stores pending list with grams | PASS |
| Deposited amount / reports / KPI include valuables | FAIL → 3-3 |
| Pending-deposit / custody counts include rejected and unverified counts | FAIL → 3-14 |
| Unknown item type counted as cash and deposited | FAIL → 3-13 |
| Two Committee logins share one member row | FAIL → 3-7 (check whether the QA setup caused it) |
| Approvals read-modify-write race (two members at the same moment) | Low, confirmed in code only → 3-19 |
| Daily Closing hundi line = cash only (13,945.50) | PASS |
| Dashboard hundi amount includes valuables (18,945.50) | noted in 3-3 |
| UI: role views, phone 390, Telugu | PASS; UI notes in 3-24 and 3-26 |

### Hundi Item Master (/admin/hundi-items)
| Check | Result |
|---|---|
| Counter create → 403; screen route redirects | PASS |
| Duplicate name (any case) → 409; >160 → 422; blank → 422 | PASS |
| Free-text item_type / unit ("Foo" / "Bar") | FAIL → 3-13 |
| Delete an item used in a count → 500, and the audit trail says DELETE | FAIL → 3-4 |

### Annadanam (/admin/donations?view=annadanam; /admin/annadanam redirects there)
| Check | Result |
|---|---|
| Happy path: amount = persons × Settings rate (client rate / amount ignored), devotee linked, receipt | PASS |
| Blank donor "   " accepted | FAIL → 3-5 |
| Donor >120, occasion >120, persons 999,999,999 → 500 | FAIL → 3-5 |
| Persons 0 → 422; scheduled before payment / >90 days → 422; paid in the future → 422; Counter back-date → 422 | PASS |
| UTR duplicate across modules → 409 | PASS |
| Card with no reference accepted (API) | FAIL → 3-8 |
| Mobile "1234567" accepted | FAIL → 3-21 |
| Roles: Accountant read-only (403 on POST); Poojari / Committee / Store Manager → 403 | PASS |
| Admin Void button visible at 1366 | FAIL → 3-25 (clipped) |
| Daily Closing annadanam line = 650 (matches) | PASS |

### Payments / Refunds
| Check | Result |
|---|---|
| Provider "sandbox" with empty keys; bad purpose → 400; 404; Accountant → 403 | PASS |
| Sandbox verify changes a donation's mode / pays a booking with no money | FAIL → 3-1 (Critical) |
| Refund: Counter → 403; reason <5 → 422; above the remaining amount → 422; material / voided → 404; Annadanam type → 422; future / bad date → 422; partial OK; appears in Daily Closing | PASS |
| Refund ₹0.001 → a ₹0.00 refund row; mode free text, >20 chars → 500 | FAIL → 3-19 |
| Refund list: Accountant / Committee can read; Store Manager → 403 | PASS |

### Cross-check of money totals (today)
| Check | Result |
|---|---|
| Daily Closing Donations = 3,532.56 at the time, vs Dashboard / Donations stats / Daily Donation Summary = 4,032.56 (the ₹500 difference is a goods donation) | FAIL → 3-2 |
| Hundi: Closing cash 13,945.50; Bank Deposits report 18,945.50; Dashboard 18,945.50 | FAIL → 3-3 |
| Refund ₹5 reduces expected cash in Closing | PASS |
| Closing a day | NOT TESTED (forbidden; the screens were viewed only) |

---------------------------------------------------------------------------------------------------

## 2. Bugs

### 3-1 [Critical] `/api/payments` sandbox lets Counter Staff turn a cash donation into "UPI" (or mark a booking Paid) with no money, on any day
- Where: `backend/app/payments.py:95-160` (`verify_and_confirm`, `_confirm_entity`), `routers/payments.py`. The UI never calls these endpoints (only defined in `api/client.js:241`).
- Role(s): Counter Staff, Administrator.
- Steps:
  ```
  POST /api/payments/order  {"purpose":"DONATION","reference_id":2249,"method":"Online"}   (as qa_counter)
  POST /api/payments/verify {"payment_order_id":"<id>","method":"UPI"}
  ```
- Expected: refused (no screen uses it, and recorded money must not change).
  Actual: 200 PAID. Donation RCPT-2823 (₹1,001 cash) now has mode `UPI` (SQL: `2249|RCPT-2823|UPI|1001.00`), so Daily Closing expected cash drops by ₹1,001.
  - It also creates orders for voided (2250) and material (2258) donations.
  - There is no closed-day check: a closed day's totals can change after the fact.
  - For `SEVA_BOOKING`, any Pending booking becomes Paid / Confirmed with a sandbox ref and no money taken (confirmed in code; not run, so others' bookings stay untouched).
  - This is a cash-skimming path: record cash, then flip it to online.
- Fix:
  1. In `config.payment_provider`, return "sandbox" only when `settings.is_dev`; otherwise raise 503 "Online payment not configured".
  2. Remove the `PURPOSE_DONATION` branch (donations are recorded already), or refuse unless the donation is non-voided, non-material, mode "Online"-pending and its day is open.
  3. Call `assert_txn_date_open`, and refuse `method` values outside `PaymentMode`.
  4. Add tests in `tests/test_payments.py` (production + empty keys → 503; DONATION refused).

### 3-2 [High] Goods (material) donations with an "amount" are counted as money — shown as "Online" in Reports and added to Dashboard / Donations totals
- Where:
  - `routers/donations.py:254-262`: Material keeps `amount` from the body (only negatives are refused).
  - Totals that sum `Donation.amount` without `donation_type != 'Material'`:
    - `routers/donations.py` `stats()` (`amt`)
    - `routers/dashboard.py:94` and `:165`, and `sum_between` at `:244`
    - `routers/reports.py` `rep_daily` for "Daily Donation Summary" (mode "-" goes to the Online bucket); Donation Register / Category-wise / Top Donors `amount`; Daily Cash Collection (:789); Receipt Register (:872); Payment Mode Analysis (:917); Consolidated (:960); Monthly Trends
  - Daily Closing (`daily_closing.py:85`) correctly excludes Material, so the screens disagree.
- Role(s): any recorder through the API; already present in data: `select count(*),sum(amount) from donations where donation_type='Material' and amount>0 and not voided` → **142 rows, ₹8,25,702**.
- Steps: `POST /api/donations {"donor_name":"QA3 MatAmt","donation_type":"Material","fund":"Pooja Materials","quantity":2,"amount":500,"mode":"-"}` → 201 (RCPT-2832).
- Expected: goods carry no cash amount; every total equals Daily Closing.
  Actual (13 Dec):
  - Daily Closing Donations = ₹3,532.56.
  - Dashboard / Donations "Today" = ₹4,032.56.
  - Daily Donation Summary = cash 3,532.56 + **online 500**.
  - Daily Cash Collection row `RCPT-2832 … mode "-" … online 500.0`.
- Fix:
  1. In `create_donation` for Material: `data["amount"] = 0`. A stated value belongs in `est_value`; move a sent `amount` there if `est_value` is empty.
  2. Add `Donation.donation_type != "Material"` to every money sum listed above (or one helper `cash_donation_filter()` used everywhere, like `_live_cond`).
  3. One-time migration: `update donations set est_value=coalesce(est_value,amount), amount=0 where donation_type='Material' and amount>0`.
  4. Tests: material amount ignored; Dashboard = Closing.

### 3-3 [High] Hundi "Cash Deposited" tile, the "Hundi Bank Deposits" report and the Dashboard count the valuables' ₹ estimate as cash deposited
- Where:
  - `routers/misc.py:224` `deposited_month_amount` (and `pending_deposit_amount` :228) use `counted_amount`.
  - `routers/reports.py:654-672` "Hundi Bank Deposits" uses `h.counted_amount`.
  - `routers/dashboard.py:95` `hundi_amt = csum(counted_amount)`.
- Role(s): all who see Hundi / Reports.
- Steps:
  1. Count HUN-2026-00516: Cash ₹1,000 + "Valuables" (watch) ₹5,000.
  2. Admin verify; Counter deposits with challan QA3CHALLAN02.
- Expected: deposited ₹1,000.
  Actual:
  - Stats `deposited_month_amount` went from 12,945.5 to 18,945.5 (+6,000).
  - The Bank Deposits report row shows `HUN-2026-00516 … amount 6000.0`.
  - Daily Closing correctly shows hundi cash 13,945.50, the Dashboard 18,945.50.
  - Screenshot: `pw/qa3_hundi_admin.png` ("Cash Deposited ₹18,945.50" next to "Cash (this month) ₹13,945.50").
- Fix: use `hundi_cash(h)` (cash lines only) for deposited / pending-deposit sums and in the Bank Deposits report. Label the Dashboard figure "Hundi (cash)" and use the cash part, or show cash and valuables separately. Add a test.

### 3-4 [Medium] Deleting a Hundi item already used in a count → 500, and the audit trail records a DELETE that never happened
- Where: `routers/masters.py:222` `hi_delete` (log_action runs before `db.delete`; FK `hundi_collection_items.hundi_item_id`).
- Role(s): Administrator.
- Steps: `DELETE /api/hundi-items/17` (QA3 Weird, used in HUN-2026-00514) → `Internal Server Error [500]`.
- Evidence: `audit_logs` 10919 `DELETE|HundiItem|QA3 Weird`; the item is still there (`select … where id=17` → present).
- Expected: 409 "Used in hundi counts — mark it Inactive instead" (flows doc §13: "An item in use is switched off, not deleted").
- Fix: before deleting, `if db.query(HundiCollectionItem.id).filter_by(hundi_item_id=iid).first(): raise HTTPException(409, …)`. Log only after a successful commit. Add a test.

### 3-5 [Medium] Bad input crashes the API (500) or is accepted: blank Annadanam donor, long text, huge numbers
- Where:
  - `routers/misc.py` `create_annadanam`: no strip / required / length check on `donor` and `occasion`, no upper bound on `plates`.
  - `routers/donations.py`: no upper bound on `amount`.
  - Columns are `Numeric(12,2)` / `String(120)`.
- Steps / Actual:
  - Annadanam `{"donor":"   ","plates":1,…}` → **201** ANND-2026-0594 with an empty name (`pw/qa3_anna_admin.png`, the row with no devotee name).
  - Annadanam donor of 130 chars → 500; occasion of 130 chars → 500 (the screen's occasion Combobox has no maxLength either).
  - Annadanam persons 999,999,999 → 500 (the screen's persons input has no max either).
  - Donation amount 99,999,999,999 (confirmed) → 500. The screen caps at 99,999,999; the API does not.
- Expected: 422 with plain messages (FORM-RULES "server refuses the same bad input on its own").
- Fix:
  - `AnnadanamCreate`: `donor: str = Field(min_length=1, max_length=120)` plus strip-and-refuse-blank in the router; `occasion` max 120; `plates: int = Field(gt=0, le=10000)`.
  - Donations: `if amount > 99_999_999: 422`.
  - Frontend: `maxLength={120}` on the occasion and `max` on persons.
  - Tests for each.

### 3-6 [Medium] Donation Master accepts invalid categories: any type, duplicate names, blank rename, type change with donations; 500 on long text
- Where: `routers/donation_master.py` `create_category` / `update_category` (body is a raw `dict`); `DonationMaster.jsx:234` (name has no maxLength, no duplicate check).
- Role(s): Administrator.
- Steps / Actual:
  - `POST {"name":"QA3 BadType","type":"Foo"}` → 200 with type "Foo".
  - "QA3 Dup Fund" Cash created twice → 200 both times (ids 117, 118). "general donation " → 200, duplicating "General Donation": the Record Donation category dropdown then showed two "General Donation" options (Playwright strict-mode clash).
  - Name of 130 chars → 500; unit of 40 chars → 500; `"code":"CAT-0001"` → 500 (unique violation).
  - `PUT {"name":"   "}` → 200, name saved as spaces.
  - "QA3 TypeChange" (Cash, with donation RCPT-2843) → `PUT {"type":"Sponsorship"}` → 200. The list now shows a Sponsorship category with "Cash Donation" rows (`pw/qa3_don_admin.png`), and new Cash donations to it are refused.
- Expected: type ∈ {Cash, Material, Sponsorship}; name required, trimmed, ≤120, unique per type (case-insensitive); code generated only; type locked once donations exist; 422 / 409 instead of 500.
- Fix: a pydantic `DonationCategoryIn` with `Literal` type and length limits; a `_unique_name` check (as Hundi items do); ignore `code` from the body; in `_assert_category_change` refuse a type change when `Donation.fund == c.name` rows exist. Frontend: `maxLength={120}`. Add tests.

### 3-7 [Medium] Two Committee logins share one committee-member row: one person's approvals are recorded under the other's name
- Where: data on the copy, plus `app/committee.py:147` `sync_all_members` (no check for two logins on one row).
- Evidence:
  - `users` 133 `ch.srinivas` "CH.SRINIVAS" and 140 `qa_committee` "QA Committee" both have `committee_member_id = 5`.
  - The member row is named "QA Committee" (renamed by the sync from the last login processed).
  - `/api/committee/approvers` lists only "QA Committee": CH.SRINIVAS cannot be picked, and if he approves, the approval says "QA Committee".
  - qa_committee was created 2026-12-11 13:06. `users.py:223` drops `committee_member_id` from the body, so the link was probably made directly in SQL by the QA setup. **Check whether this row exists on live** before treating it as an app bug. The code gap stands either way.
- Expected: one member row per login (CLAUDE.md item 6).
- Fix: in `sync_all_members`, keep the first login per `committee_member_id` and set `u.committee_member_id = None` for the others before `sync_member_for_user` (each then gets its own row). Optionally add a unique partial index on `users.committee_member_id`. Add a test.

### 3-8 [Medium] Donation / Annadanam APIs accept Card, Cheque, "Online", Bank Transfer with no reference: bypasses the UTR rule; cheque number thrown away
- Where:
  - `routers/donations.py` (`txn_ref` kept only for "UPI/QR Code", else None)
  - `routers/misc.py` `create_annadanam`, the same logic
  - `schemas.PaymentMode`
  - The screens offer only Cash / Online(UPI).
- Steps: `POST /api/donations {… "mode":"Online"}` → 201 with no UTR (RCPT-2840); `"mode":"Cheque","txn_ref":"CHQ123"` → 201 with `txn_ref null` (RCPT-2839); `"mode":"Card"` → 201; Annadanam `"mode":"Card"` → 201 (ANND-2026-0596).
- Expected: only the modes the counter offers; any non-cash mode needs its reference.
- Fix: for counter entry, restrict `mode` to {"Cash","UPI/QR Code"} (422 otherwise), or require and keep `txn_ref` for every non-cash mode (cheque no. / card ref). The Donations "Payment Mode" filter then also covers everything stored. Add tests.

### 3-9 [Medium] A Material category named "MEDICAL DONATION" forces an 80G receipt and a PAN for goods
- Where: `routers/donations.py` `is_medical_fund` (any fund name containing "medical", any type); `Donations.jsx:264`.
- Steps: Material tab → category "MEDICAL DONATION" (Material, Nos) → the form shows "80G receipt — PAN is required" (`pw/qa3_drawer_medmat.png`). The API without a PAN → 422 "A valid PAN … is required for an 80G receipt".
- Expected: 80G for Medical **money** donations only (goods carry no deductible amount). A walk-in giving medical equipment should not need a PAN.
- Fix: `is_medical_fund(fund) and donation_type != "Material"` on server and screen. Ask the client whether material medical donations should be eligible at all. (The SSRI Medical plan is pending, so confirm with the TL.)

### 3-10 [Medium] An 80G receipt cannot carry the donor's address (never captured); the 80G report's Address column is always "-"
- Where: `schemas.DonationCreate` has no `address` (model column `Donation.address` exists, comment "donor address for 80G certificate"); `reports.py` "80G Donations Report" shows `d.address or "-"`; the Donations form has no address field. Confirmed in code and report output.
- Expected: an 80G receipt / Form 10BE needs name, address and PAN.
- Fix: add `address: Optional[str] = Field(max_length=250)` to `DonationCreate`, required when g80; add a textarea on the Medical form and print it on the receipt. (Confirm with the client; it is linked to the pending SSRI Medical plan.)

### 3-11 [Medium] Donation / Hundi / Annadanam exports are cut at 200 rows even with a date range
- Where: `Donations.jsx` export fetch uses `size: 10000`, but `helpers.validate_pagination` caps it at `MAX_PAGE_SIZE = 200` (Hundi.jsx:196 and the Annadanam register work the same way).
- Steps: `GET /api/donations?start=2026-01-01&end=2026-12-13&size=10000` → `total 624, size 200, items 200`.
- Actual: the export warning says "Only the first 200 of 624 … choose a date range", but a range is already chosen. A busy month cannot be exported whole.
- Fix: give export calls their own limit (e.g. `validate_pagination(page, size, max_size=10000)` when `export=1`), or page through on the client. Add a test.

### 3-12 [Medium] A hundi count can be rejected with a reason of spaces only
- Where: `schemas.py:986` `HundiRejectIn.reason = Field(min_length=1)` checks length before the router's `.strip()`.
- Steps: `PUT /api/hundi/141/reject {"reason":"   "}` (Admin) → 200. Notes read "Rejected by QA Admin: " and the counter's alert reads "by QA Admin: " (empty).
- Expected: 422 "Enter the reason (at least 5 characters)", like void and resubmit.
- Fix: reuse the `DonationVoidIn` validator (strip, ≥5). Add a test.

### 3-13 [Medium] The Hundi Item Master accepts any type / unit; an unknown type silently counts as cash and is "deposited"
- Where: `masters.py` `hi_create` / `hi_update` (`item_type` / `unit` free text); `misc.py` `_calc_cash_valuables` ("Unknown type defaults to cash").
- Steps:
  1. Create item "QA3 Weird", type "Foo", unit "Bar" → 200.
  2. Use it in HUN-2026-00514 with ₹100.
- Actual: the ₹100 goes into Cash (₹12,945.50) and is marked Deposited. It never reaches the Stores pending list (only the gold line does).
- Fix: validate `item_type ∈ {Cash, Coins, Foreign Currency, Gold, Silver, Jewellery, Valuables}` and `unit ∈ {Amount, Count, Grams}`. Use a Select in `HundiItemMaster.jsx`. Add a test.

### 3-14 [Medium] Hundi "Pending Deposit" / "Pending Custody" counts include rejected and still-unverified counts
- Where: `misc.py:228-229` and the `pending_custody_count` stat (filtered only on `deposit_status` / `valuables_status`); `Hundi.jsx:536` shows "N Pending Deposit".
- Evidence: SQL rows with `deposit_status='Pending Deposit'`: HUN-00009 **Rejected**, HUN-00502 **Rejected**, HUN-00515 **Pending Verification**, plus 2 Verified. The tile says "5 Pending Deposit"; only 2 can be deposited.
- Fix: add `verification_status == "Verified"` to the pending-deposit / custody stats. On reject, optionally set deposit / valuables status to "N/A" / None.

### 3-15 [Low] Counter Staff see "—" instead of the material quantity in the Donations list
- Where: `Donations.jsx:526` `{canSeeAmounts ? amountCell(d) : '—'}`. `amountCell` also renders goods quantity (e.g. "10.5 Grams").
- Evidence: `pw/qa3_don_counter.png`: the QA5 Gold row shows "—", while the Accountant sees "10.5 Grams".
- Note: the amounts are hidden only on screen; the API still returns them to Counter Staff.
- Fix: for Material rows show the quantity to everyone; hide only the ₹ value.

### 3-16 [Low] The donation receipt prints pooja terms and the temple address twice
- Where: `components/common/Receipt.jsx:73` (`showTerms` defaults to true) and `Donations.jsx` (no `showTerms={false}`).
- Evidence: `pw/qa3_ui_receipt.png`. "Please arrive 15 minutes before the scheduled pooja time" and "valid only for the date and service mentioned" appear on RCPT-2847. The header shows "Dwarakapuri Colony, Punjagutta" and then "Dwarkapuri Colony, Punjagutta, Hyderabad…" (two spellings).
- Fix: pass `showTerms={false}` (or donation-specific terms) for donations and annadanam; show the full address line only once.

### 3-17 [Low] Voided donations vanish from the register although the dialog says they stay "in the register as voided"
- Where: `donations.py` `list_donations` always filters `voided.isnot(True)`; dialog text in `Donations.jsx` `voidDonation`. The same holds for Annadanam.
- Result: a gap in RCPT numbers that no screen can explain (only the audit trail shows it).
- Fix: add a "Show voided" chip (`?voided=1`) that lists voided rows struck through with their reason, or change the dialog text.

### 3-18 [Low] Decimals beyond 2 places are rounded without a message (stock and money)
- Where: `Donation.quantity` / `amount` are `Numeric(12,2)`; `Donations.jsx` quantity `step 0.001` / `allowDecimal` for non-whole units.
- Steps: Rice Bags quantity 1.005 → stored **1.01** (the Stores receive list shows 1.01); Gold 12.345 g → 12.35; cash amount 10.555 (API) → 10.56.
- Fix: the screen uses step 0.01 to match the DB, and the server returns 422 "at most 2 decimals". Alternatively widen `quantity` to `Numeric(14,3)` like hundi lines.

### 3-19 [Low] Smaller backend gaps (confirmed)
- Refund ₹0.001 → creates REF-000408 with `amount 0.0`. Fix: round to 2 places first, then `assert_positive`.
- Refund `mode` is free text; 40 chars → 500. Fix: `mode ∈ PaymentMode`.
- Two parallel identical donation POSTs → two receipts (RCPT-2835 / 2836). The UI guards double clicks; the server has no idempotency key. Optional: an `Idempotency-Key` header.
- Hundi verify appends to the `approvals` JSON without a row lock (`misc.py` verify_hundi). Two members approving at the same moment can lose one approval (confirmed in code only). Fix: `db.query(HundiCollection).filter_by(id=hid).with_for_update().first()`.
- Donation Master empty name returns 400 (other masters return 422).

### 3-20 [Low] Stale bell alerts
- A voided donation's alert stays in the Store Manager / Admin bell ("QA3 Gold Void · Gold · 5 Grams", RCPT-2834 voided).
- After an Admin override, qa_committee still has "Hundi count waiting for your approval HUN-2026-00516" (unread). `staff_alerts.mark_entity_read` marks it read only for the actor.
- Fix: on void / verify / reject, mark the entity's alerts read for all recipients (`mark_entity_read_all(db, "Hundi", h.id)`).

### 3-21 [Low] Annadanam accepts a 7-digit mobile with no country code
- Where: `misc.py` `create_annadanam` uses `clean_mobile(..., foreign_ok=True)`; donations use `foreign_needs_code=True`.
- Evidence: ANND-2026-0595 saved with mobile `1234567`.
- Fix: use `foreign_needs_code=True` as in donations.

### 3-22 [Low] Donations filters cannot reach some stored data
- The Category filter lists only active categories (`Donations.jsx` `setCats(r.items.filter(c => c.active))`), so past donations under a switched-off category cannot be filtered.
- The Payment Mode filter offers only Cash / Online; Card / Cheque rows (see 3-8) cannot be filtered.
- Fix: load all categories for the filter (inactive ones marked), and keep only active ones in the drawer.

### 3-23 [Low] Browser-native "Please fill out this field." tooltips replace the screen's own all-at-once errors (and stay English in Telugu mode)
- Where: `required` attributes on Donor Name / amount / quantity (`Donations.jsx`) and on the hundi line value (`Hundi.jsx`). The custom check that "shows every wrong field together" (FORM-RULES) never runs while a native required field is empty.
- Evidence: `pw/qa3_drawer_cash_empty.png`, `pw/qa3_hdrawer_save.png`.
- Fix: add `noValidate` to these `<form>`s so the app's own checks always run.

### 3-24 [UI] Misleading Hundi controls
- The "Save Collection" button shows a ChevronDown, as if it were a dropdown (`Hundi.jsx:799`).
- Committee users see a "View only" badge (Telugu "చూడటం మాత్రమే") although they approve, reject and store custody.
- In the list, a gold-by-weight count shows Valuables "—" (`pw/qa3_hundi_committee.png`, HUN-00514 with 3.456 g).
- Fix: remove the chevron; hide the badge for Committee (or say "Approve only"); show grams in the Valuables cell when the value is ₹0.

### 3-25 [UI] Annadanam register is wider than its card at 1366: the Admin Void button is clipped
- Evidence: measured table 1109 px in a 1065 px box (`overflow-x:auto`); the "Void receipt" button's right edge sits at 1359 px, past the card (`pw/qa3_anna_admin.png`).
- Fix: merge Mobile under Devotee (as Donations does), or shrink the Date / Time column, so the table fits at 1366.

### 3-26 [UI] Truncated labels and wrapping
- Donations: "Search by Devotee Na…" and the placeholder "Search name o…".
- Hundi: date fields "01 Dec 2…" / "13 Dec 2…".
- Telugu Donations: Apply / Clear drop to a second row (`pw/qa3_don_admin_te.png`).
- Fix: widen the date fields to ~9.5rem and use a shorter label ("Search"), or allow `flex-wrap` with Apply / Clear kept on the first row.

### 3-27 [UI] Wording / format
- Daily Closing banner: "6 material donation(s) … not tagged yet · The Store Manager tags" also lists consumables (Rice, Ghee, Pooja Materials), which are received, not tagged.
- The large-amount 409 reads "₹150,000 is more than ₹100,000" (Western grouping; the screens use ₹1,50,000).
- Fix: split the banner into "to tag" / "to receive"; format with `en-IN` grouping in `donations.py`.

---------------------------------------------------------------------------------------------------

## 3. Test data created (copy DB)

- **Donations, all prefixed "QA3"** (one was saved as "QA UI Donor"): RCPT-2823 … RCPT-2848, ids 2249-2274.
  - Includes cash, UPI, Card, Cheque, Online, material (Gold 2255, Cloth 2256, Ghee 2257, Pooja Materials ₹500 2258, Rice 2259), Medical 80G 2252 and an admin back-dated one (2274).
  - Voided: 2250, 2260.
  - RCPT-2823 (2249) mode was changed Cash → UPI by the payments sandbox (bug 3-1).
- **Refunds:** REF-000408 (₹0.00), REF-000409 (₹5) on RCPT-2825.
- **Payment orders:** 3 sandbox orders (donations 2249 PAID; 2250 and 2258 CREATED).
- **Donation categories** (active unless marked):
  - 117 "QA3 Dup Fund" (inactive)
  - 118 "QA3 Dup Fund" (inactive)
  - 121 "QA3 TypeChange" (now Sponsorship)
  - Deleted again: 116, 119, 122.
- **Hundi items:** 16 QA3 Cash Notes, 17 QA3 Weird (Foo / Bar), 18 QA3 Coins, 19 QA3 Gold Grams. QA3 Temp was created and deleted.
- **Hundi counts:**
  - HUN-2026-00514 (140): verified, deposited (QA3CHALLAN01), stored in Main Vault; its gold line waits in Stores Receive.
  - HUN-2026-00515 (141): rejected, resubmitted, then voided.
  - HUN-2026-00516 (142): verified, deposited (QA3CHALLAN02), custody pending.
  - HUN-2026-00517 (143): pending, members 5 and 21.
- **Annadanam:** ANND-2026-0593 … 0596 (ids 528-531; 529 has a blank donor).
- **New devotees** auto-registered by mobile: 9876500301, 9876500302, 9876500303.
- **No** day was closed. No settings, roles or qa_* users were changed.
