# QA report — Tester 7: Reports, Analytics, Dashboard, Daily Closing, Staff alerts, Exports, cross-module consistency

Environment: copy DB `psbt_copy`, API :8199, vite :5199. Tested 12–13 Dec 2026, around midnight IST, so the IST/UTC day boundary was live during testing.
Helper scripts: `scratchpad/qa7/` (curl wrapper `c.sh`, `rep.py`) and `scratchpad/pw/qa7_*.cjs`. Screenshots: `scratchpad/pw/qa7_*.png`.

**Environment note for the lead (not an app bug):** the copy Postgres runs with `TimeZone = Asia/Kolkata` (pg_settings source: configuration file). Every `server_default=func.now()` column (`created_at`) on rows created during this QA round is therefore stored in IST, but the code reads it as UTC. All testers' new rows sit 5 h 30 m "in the future" for IST-day logic. Example: Dashboard → Recent Pooja Bookings shows 05:40 AM for bookings made at 00:10 AM IST. Older rows (from the live dump) are UTC. See 7-15.

Also seen: one burst of HTTP 500s (dashboard / analytics / daily-closing, about 00:17 IST). It did not reproduce on retry seconds later, probably a restart or lock caused by another tester. Not reported as a bug.

---

## 1. Checklist

### Reports (/admin/reports, routers/reports.py, pages/admin/Reports.jsx)
- Catalog shows 5 groups / 34 reports (Pooja 8, Donation 7, Collection 6, General 6, Stores 7): PASS
- Each report generates without error for this month: PASS (all 34 via API, every role that has Reports)
- Period buttons Today / This Week / This Month / Last Month / This Year (IST-based ymd): PASS
- From > To: the UI clears To, and the API returns 422 "Start date cannot be after end date.": PASS
- Range > 366 days refused with 422: PASS. The message suggests Monthly Trends, which is refused too: FAIL → 7-17
- Blank From/To: API falls back to this month, but the export says "All dates": FAIL → 7-9
- Future dates (2027) accepted and give zeros, no warning: PASS (acceptable)
- Bad date string → 422; unknown report name → 200 "No data": PASS
- Rate limit of 60/min per user exists: PASS (code)
- Empty result state: FAIL (UI) → 7-20
- Totals rows are correct sums: PASS. Total row layout: FAIL (UI) → 7-25
- ₹ format with 2 decimals, Indian grouping; numbers right-aligned with tabular-nums: PASS
- Column sort dropdown (dates, %, numbers): PASS
- Export PDF / Excel: guard pop-up shows report, period and count; file heading carries "Taken by"; Audit Trail gets an EXPORT row: PASS. Wrong period text when dates are blank: FAIL → 7-9
- Mobile column hidden in exports unless "Include mobile numbers" is ticked: PASS (code)
- Telugu labels on the list, headers and buttons: PASS (screenshot qa7_qa_accountant_1366_te_reports_…png)
- 390 px: no sideways scroll (scrollWidth 390): PASS. Usability on phone: FAIL → 7-27
- Cross-report consistency for the same period: FAIL → 7-1, 7-7, 7-8, 7-14, 7-18
- Roles: Admin / Accountant / Committee get 200; Counter / Poojari / Store Manager get 403 on catalog, generate and summary: PASS
- amountRoles: every Reports role is an amount role, so nothing is hidden there. The Stock Reports API leaks values to Counter Staff: FAIL → 7-12

### Dashboard (/admin, routers/dashboard.py)
- Only Admin / Accountant / Committee (API 403 for Counter, Poojari, Store Manager): PASS
- Period buttons, custom range, Refresh; bad date silently falls back to today: PASS
- KPI tiles and overview vs Daily Closing / Consolidated Summary on the same day: FAIL → 7-4, 7-6, 7-7, 7-1
- Week chart "Change" when the previous period is 0: FAIL (Low) → 7-21
- Recent bookings times: correct for live data (wrong only on copy-created rows, see 7-15)
- Alerts box (pending hundi verification / deposit, open auctions): PASS
- 1366 and 390 layout: PASS

### Analytics (/admin/analytics, routers/analytics.py)
- Loads for Admin / Accountant / Committee, 403 for others: PASS
- Summary vs Consolidated Summary (Oct / Nov / Dec): FAIL → 7-5, 7-1, 7-4
- Tile growth % meaning: FAIL → 7-11
- Payment modes vs Payment Mode Analysis report: FAIL → 7-13
- Hundi funnel uses created_at: FAIL → 7-6
- Very long range (2000–2026): 200 in 40–150 ms: PASS
- UI at 1366 / 390 / Telugu: FAIL (UI) → 7-26

### Daily Closing (/admin/daily-closing, routers/daily_closing.py). View and refusals only; nothing was closed.
- Future day summary → 422: PASS. UI date `max=today`: PASS
- Close refusals:
  - Accountant on a past day → 403: PASS
  - future day → 422: PASS
  - no cash → 422: PASS
  - mismatch without a note → 422: PASS
  - unknown denomination "2000" → 422: PASS
  - negative cash → 422: PASS
  - note > 500 characters → 422: PASS
  - already closed → 409: PASS
  - Counter / Store Manager → 403: PASS
- Reopen: Committee → 403, Admin on a day that is not closed → 404: PASS (code: Admin only, deletes the row, audit entry)
- A successful close / reopen was NOT TESTED by instruction (shared DB). Code review: a unique constraint on closing_date stops double-close races: PASS
- All-zero denominations are refused as "enter actual cash": FAIL (Low) → 7-23
- A closed day blocks new money: donations, hundi create / resubmit / deposit / custody / void, auctions, annadanam, other sales, open sale, refunds, booking create / reschedule all call `assert_txn_date_open`: PASS (code). Gap: online booking payment → 7-16
- A closed day shows its stored snapshot: FAIL → 7-3
- Material donations left out of totals (flows doc §10): PASS in Daily Closing, but reports and dashboard differ → 7-7
- Untagged material warning: PASS
- 390 layout: PASS (table scrolls sideways inside its card)

### Staff alerts (alerts.py, staff_alerts.py, AlertBell.jsx, lib/alerts.js)
- Per-role delivery matches CLAUDE.md item 4 and the module doc: PASS. Checked on the copy for every role:
  - Admin: all categories
  - Counter: hundi approved/rejected, auction result decided, other sale rejected
  - Accountant: medical + hundi verified_info
  - Committee: member-addressed hundi / auction / other_sale / stores approvals
  - Store Manager: valuable / material / stores rejected
  - Poojari: none
- Deep links (18 sampled across 4 roles) land on the right screen, filtered to the record, and the `data-focus-id` row is found: PASS. A decided ConsumableUse lands on an empty Open tab: Low → 7-24
- Roles that cannot open the target screen: none found (every link targets a screen that role can open): PASS
- Unread count / mark read / mark all / category filter / To < From → 422 / search > 100 characters → 422: PASS (code + API)
- "Waiting for your approval" cleared after the decision: auctions, other sales and stores PASS; hundi FAIL → 7-10
- SSE: `ready`, alert events, `retry: 3000`, 300 s stream cap with reconnect, re-auth every 60 s, polling fallback after 2 failures, `after=` catch-up: PASS (code review). Live reconnect across an API restart: NOT TESTED (not allowed to restart)
- 90-day purge: PASS (code)

### Calendar / Almanac / Panchangam
- /admin/calendar loads at 1366 / 390 (Admin; Poojari by access rule), festivals list, Pournami / Amavasya: PASS
- /admin/almanac redirects to Pooja Master: PASS
- /api/panchangam/*: works offline (PyEphem); validation month 13 → 400, 30 Feb → 400, range > 31 days → 400: PASS
- /api/prokerala/* with no keys → clean 503 with a message; no screen calls it: PASS
- /api/tithi is not mounted (404); no screen calls it: PASS (dead code, noted only)

### Export consistency across registers (ExportButtons / exportGuard)
- Pop-up + heading + audit on Donations, Hundi, Auction, Other Sales, Annadanam, Pooja History, Stores: PASS
- Row count equals the records matching the filters: FAIL → 7-2
- File names: Reports include the period; registers do not ("Donation_Register.xlsx"): FAIL (Low) → 7-28
- Money columns removed for non-amount roles in register exports (Donations / Hundi / Auction / Waste / Annadanam): PASS
- `/api/audit/export` accepts free text from any role: FAIL (Low) → 7-19

---

## 2. Bugs

### 7-1 [High] Hundi valuables (gold / silver estimate) counted as money in Consolidated Summary, Monthly Trends, Dashboard and Analytics, but as cash only elsewhere
- **Where:**
  - backend/app/routers/reports.py:766-769 (Consolidated) and :720-721 (Monthly Trends) use `HundiCollection.counted_amount`
  - dashboard.py:96 and analytics.py (trends / comparison / summary) use `counted_amount` too
  - reports.py:607-608 (Daily Cash Collection), :852-854 (Payment Mode Analysis) and daily_closing.py:112-124 use `hundi_cash(h)`, the cash part only
- **Role(s):** Admin, Accountant, Committee
- **Steps:**
  1. Run Consolidated Summary for 01–31 Oct 2026.
  2. Run Daily Cash Collection and Payment Mode Analysis for the same period.
- **Expected:** The same hundi money in all three. Flows doc §5: hundi valuables go to the vault and are not cash.
- **Actual:**
  - Consolidated Summary: Hundi ₹6,67,950, grand total ₹7,61,971
  - Daily Cash Collection / Payment Mode Analysis: Hundi ₹10,000, grand total ₹1,04,021
  - Dashboard and Analytics also show ₹6,67,950
  - HUN-2026-00507 (₹1,43,950) is 100 % valuables
  - On 16 Oct the Dashboard shows Hundi ₹2,82,000 while Daily Closing shows hundi cash ₹0
- **Evidence:** `qa7/rep.py` output (Oct): `('Hundi Collections', 13, 667950.0)` vs Daily Cash `{'Hundi Collection': 10000.0}`. SQL on hundi_collection_items shows those counts are Gold/Silver lines.
- **Fix:**
  - Choose one rule. Recommended: money heads use `hundi_cash(h)`. Valuables get their own "Hundi valuables (est.)" row, outside the money total.
  - Apply it in reports.py (Consolidated, Monthly Trends), dashboard.py (tile + overview + `reports_summary`) and analytics.py (`_live_filters` amount col for hundi → precompute cash per collection or join items with item_type in CASH_TYPES).
  - Add tests in tests/test_reports.py: one count with cash + gold lines; assert Consolidated == Daily Cash == Daily Closing hundi cash.

### 7-2 [High] Register exports silently stop at 200 rows, so the exported totals are wrong
- **Where:**
  - Frontend requests `size: 10000`: Donations.jsx:172, Hundi.jsx:196, Auction.jsx:177, WasteSales.jsx:204, annadanam/shared.jsx:446, PoojaHistory.jsx:91
  - Backend clamps through `validate_pagination` with MAX_PAGE_SIZE = 200 (helpers.py:436, 504-506): donations.py:84, misc.py:277 (hundi), :869 (auction), waste.py:219, bookings.py:561/1241
- **Role(s):** Accountant, Admin, Committee (anyone exporting)
- **Steps:**
  1. Log in as qa_accountant.
  2. Open `/admin/donations?start=2025-12-13&end=2026-12-13`.
  3. Click Excel.
- **Expected:** All 635 matching donations, with the Total over all of them.
- **Actual:** The pop-up says "200 records ⚠ Only the first 200 of 635 records are included — choose a date range." A date range is already chosen. The file has 200 rows and its Total sums only those 200.
- **Evidence:**
  - `GET /api/donations?start=2025-01-01&end=2026-12-13&size=10000` → 200 items, total 763
  - File: pw/qa7_don_export_Donation_Register.xlsx
  - Dialog text is in the run log
- **Fix:**
  - Give these list endpoints an export allowance, e.g. `validate_pagination(page, size, max_size=10000)` when an `export=1` flag is passed (consumables.py:323 already uses max_size=5000). Or page through on the client until `total` is reached.
  - Change the guard text to "Narrow the filters" when a range is set.
  - Add a test per router that size=10000 returns more than 200 when that many exist.

### 7-3 [High] A closed day's screen recomputes live figures and shows a fake Excess / Short against the stored count
- **Where:**
  - daily_closing.py:150-167 (`summary` always calls `_summary()` live; the stored `breakdown`, `expected_cash`, `opening_cash` and `difference` are ignored)
  - DailyClosing.jsx:153-159 (difference = stored actual_cash − live expected_cash)
- **Role(s):** all who view Daily Closing
- **Steps:** Call `GET /api/daily-closing/summary?day=2026-07-15` for an already closed day, then compare with the `daily_closings` row.
- **Expected:** A closed day shows exactly what was signed off: total ₹1,58,589, expected ₹67,784, actual ₹67,784, difference 0.
- **Actual:** The API returns total ₹30,352, expected ₹31,080, actual ₹67,784. The screen therefore shows an "Excess" of ₹36,704. 14 Jul and 13 Jul behave the same way.
  - On the copy this is magnified by mock data.
  - On live, any change after closing alters every closed day's view: the Settings opening cash, a rule change (as on 2026-11-15), or a booking paid later (7-16).
- **Evidence:** SQL `select closing_date,total_amount,expected_cash,actual_cash from daily_closings` compared with the API output (see the run log).
- **Fix:**
  - In `summary()`, when `existing`, return the stored snapshot: `modules=json.loads(existing.breakdown)`, `total` from total/cash/upi/txn_count, plus `opening_cash`, `refunds`, `expected_cash`, `difference` from the row.
  - Optionally add `live_total` with a "changed since closing" warning when it differs.
  - Test: close a day, add a row on a different path / change opening cash, and assert the summary still returns the stored numbers.

### 7-4 [Medium] Dashboard and Analytics drop paid-then-cancelled bookings, so they disagree with Daily Closing and all pooja reports
- **Where:** dashboard.py:76-77 and :232-233 (`Booking.status != "Cancelled"`); analytics.py:87-88 `_live_filters`. The comment says "so KPIs reconcile with Daily Closing", but Daily Closing (daily_closing.py:83) and reports (`_paid_bookings`) count paid bookings even if cancelled later. Flows doc §10: "A paid booking is counted on the day it was paid, even if cancelled later."
- **Steps:** Open the Dashboard with 04 Nov 2026 – 04 Nov 2026, then Daily Closing for 04 Nov.
- **Actual:**
  - Dashboard: Pooja Bookings 0 / ₹0
  - Daily Closing and Consolidated Summary: 1 / ₹501
  - Nov total: Dashboard / Analytics 124 / ₹77,154 vs Consolidated 126 / ₹78,155
- **Fix:**
  - Use the same filter as `_paid_booking_filter`: Paid, any status.
  - Show refunds separately, or as net = collected − refunds by refund date.
  - Test: dashboard pooja amount == Daily Closing pooja head for a day with a cancelled paid booking.

### 7-5 [Medium] Analytics auction figures miss lot (from-stock) sales and use the wrong date; Open Sale is missing from Analytics totals
- **Where:** analytics.py `get_data_points` / `get_period_stats` / `get_stats` with `(Auction, Auction.current_amount)` filtered by `Auction.created_at` and `Auction.payment_status=="Paid"`. Lot buyers are paid on `AuctionSale`, which is not counted. OpenSale is not in any analytics query.
- **Steps:** `/api/analytics/summary?start=2026-10-01&end=2026-10-31` vs Consolidated Summary for the same period.
- **Actual:**
  - Analytics: auction 8 / ₹6,700; total revenue ₹7,19,371
  - Consolidated / Dashboard: 11 / ₹49,200 (from `auction_receipts`); open sale ₹100; total ₹7,61,971
- **Fix:**
  - Build analytics auction series from `misc.auction_receipts(db, s, e)`, bucketed by `r["day"]`.
  - Add an `open_sale` metric (OpenSale.sold_at, amount) to summary, trends, comparison and revenue share.
  - Add tests.

### 7-6 [Medium] Dashboard and Analytics bucket hundi by the entry date (created_at), not the collection date
- **Where:** dashboard.py:69-70 `_rng` (`ist_day(model.created_at)`) for HundiCollection; analytics.py trends / breakdown / comparison / hundi-funnel / summary. Reports and Daily Closing use `collected_on`.
- **Steps:** Run the Dashboard and Consolidated Summary for 17 Sep 2026, then the Dashboard for 24 Sep.
- **Actual:**
  - 17 Sep: Dashboard Hundi 0 / ₹0; Consolidated 2 / ₹77,000
  - 24 Sep: Dashboard 9 counts / ₹3,49,000 (all entered that day for earlier collections)
- **Fix:** Use `HundiCollection.collected_on` as the date column everywhere for hundi (`date_col=HundiCollection.collected_on`; no ist_day needed, it is a Date). Add a test.

### 7-7 [Medium] Material donations: money and counts included in reports / dashboard / analytics but excluded from Daily Closing
- **Where:** daily_closing.py:87-88 excludes `donation_type == "Material"`. reports.py (rep_daily via `_live_cond`, Donation Register `amount`, Category-wise, Daily Cash Collection :590, Receipt Register :673, Consolidated :761-764, Monthly Trends :718, Payment Mode :821) and dashboard.py / analytics.py do not exclude them. The API also accepts an amount on a Material donation (donations.py:254-262 only rejects < 0); the donations tester's QA3 row "QA3 MatAmt" has amount ₹500, mode "-".
- **Steps:** For 13 Dec 2026, compare Daily Closing donations with the Daily Donation Summary and the Dashboard.
- **Actual:**
  - Daily Closing: 15 / ₹4,245
  - Daily Donation Summary and Dashboard: 20 / ₹4,745. The ₹500 material row is counted (as "Online" in rep_daily because mode "-" ≠ "Cash"), and 5 goods-only donations are counted as transactions.
  - Mock data holds ₹8.25 lakh of Material rows with amount > 0, counted as money in reports.
- **Fix:**
  - Add `Donation.donation_type != "Material"` to `_live_cond(Donation)` for money heads (keep material rows in the Donation Register with their Goods value column).
  - Do the same in dashboard `_live` / `_live2` and analytics `_live_filters`.
  - Force `data["amount"] = 0` for Material in donations.py create (that part is the donations tester's area).
  - Tests: material donation with an amount → excluded from Consolidated and Daily Closing alike.

### 7-8 [Medium] Some reports group or show dates by the UTC day: rows appear under the previous date near midnight IST
- **Where:**
  - reports.py:112-113 `_daily_summary` buckets by `(paid_at or created_at).date()`. This affects Daily Donation Summary and Annadanam Summary (created_at fallback); the filter itself is IST.
  - :236 Cancelled Bookings Report `b.created_at.strftime`
  - :411 Lifetime/Yearly "Registered On"
  - :671 Receipt Register booking date
- **Steps:**
  1. Run Daily Donation Summary for 30 Jun 2026 – 30 Jun 2026.
  2. Run Receipt Register for 05 Jul 2026.
- **Actual:**
  - Daily Donation Summary has a single row "29 Jun 2026" (donations RCPT-D9100017 and D9100064 created 19:15 UTC = 00:45 IST on 30 Jun). Daily Closing for 30 Jun shows the same 2 donations under 30 Jun.
  - Receipt Register for 05 Jul lists RCPT-9100100 dated "04 Jul 2026".
- **Fix:**
  - Use `ist_date_of(created_at)` for UTC columns, i.e. `d = r.paid_at.date() if paid_at else ist_date_of(r.created_at)`, in `_daily_summary`.
  - Use `ist_date_of(b.created_at)` in Cancelled Bookings, Lifetime and Receipt Register.
  - Add a test with a created_at of 19:00 UTC.

### 7-9 [Medium] Export with blank From/To says "ALL records from the beginning", but the report and the file only cover this month
- **Where:** Reports.jsx:203-206 `withHeading`: `start: g.start ? … : ''`. Blank dates are dropped by `qs()` and the API defaults to the 1st of the month → today (reports.py:899-900), but the guard is told there are no dates.
- **Steps:**
  1. Open `/admin/reports?category=general&report=Consolidated+Summary&start=&end=`.
  2. Click Export Excel.
- **Actual:**
  - The pop-up says "⚠ No date range selected — this is ALL records from the beginning. Period: All dates".
  - The file is named `Consolidated_Summary_2026-12-01_to_2026-12-13.xlsx` and holds both "Period: All dates" and "Period: 01 Dec 2026 to 13 Dec 2026".
- **Evidence:** pw/qa7_rep_blank_*.xlsx (shared strings dumped in the run log)
- **Fix:**
  - Always pass `result.range.start/end` to `guardExport`: `start: result?.range?.start, end: result?.range?.end`.
  - Better: when dates are blank, fill them in on screen from `result.range` after Generate.

### 7-10 [Medium] Hundi "waiting for your approval" alerts stay unread for the other members after an Admin override, a rejection or a void
- **Where:** misc.py:466/476/509 only call `staff_alerts.mark_entity_read(db, user, …)`, i.e. the acting user. There is no hundi equivalent of `settle_auction_result` / `settle_approval`.
- **Steps:** HUN-2026-00516 was verified by "QA Admin (Admin override)".
- **Actual:** The "Hundi count waiting for your approval" alert (id 96, users ,53,133,140,) has no read marks. qa_committee's bell still shows it as unread and asks for approval of an already verified count. Same for alert 87 / HUN-2026-00514, still unread for users 53 and 133.
- **Evidence:** SQL on staff_alerts / staff_alert_reads (run log); qa_committee bell list.
- **Fix:**
  - On verify, reject or void, call a `settle_hundi(db, h)` that marks every `entity='Hundi', entity_id=h.id` alert with `params.stage == 'approve'` read for all users in `alert.users` + Administrators. The pattern is in `settle_auction_result`.
  - Test in tests/test_staff_alerts*.

### 7-11 [Medium] Analytics tiles mix two periods: the amount is the selected range, the growth % is a different "comparison" period
- **Where:** Analytics.jsx:550-563. The amount comes from `summary` (start..end, default 30 days); `growth` comes from `comparison` (`period` = month-to-date vs the same days last month), with only a hover title to explain it.
- **Steps:** Open /admin/analytics with the 30d default.
- **Actual:** The Hundi tile shows ₹35,000 (last 30 days) with "-100.0%", because December-to-date hundi is 0. A user reads it as "the 30-day hundi fell 100 %".
- **Fix:** Compute growth for the selected range against the previous equal-length range (`prev = start - span … start - 1`), or show the comparison amounts next to the % ("Dec 1–13 vs Nov 1–13").

### 7-12 [Medium] Counter Staff can read Stock Reports (stock valuations) through the API although the screen is hidden from them
- **Where:** backend/app/routers/stock_report.py:33 `read = RequireModule("Stores")` for `/api/stores/reports/generate` and `/report`. Frontend access.js:62 excludes Counter Staff from 'stores/report'.
- **Steps:** `curl -H "Authorization: Bearer <qa_counter>" "/api/stores/reports/generate?report=Stock%20Summary&start=2026-12-01&end=2026-12-13"`
- **Actual:** 200, with "Value in hand (₹)" (e.g. Gold ₹2,10,278) and "Amount realised".
- **Fix:** Add a dependency that refuses Counter Staff (e.g. `RequireRole(STORES_OFFICER, "Committee", "Accountant")` + Admin) on the stock-report endpoints, mirroring access.js. Add a 403 test for Counter Staff.

### 7-13 [Medium] Analytics payment-mode split leaves out most modes and heads, so its total matches nothing
- **Where:** analytics.py:376-394 counts only bookings with payment_method in Cash / UPI / UPI/QR Code / Online and donations with mode Cash / UPI / UPI/QR Code. Card / Cheque / "Online" donations, annadanam, auctions, other sales, open sale and hundi are all left out.
- **Steps:** 13 Dec 2026.
- **Actual:**
  - Analytics payment-modes total: ₹5,756
  - Payment Mode Analysis report: ₹6,616 (Cash 5,555 / Card 100 / Cheque 100 / Online 861)
  - Daily Closing: ₹6,116
- **Fix:**
  - Reuse the report's logic: treat anything except Cash as Online, as `_is_cash` does.
  - Include annadanam, other sales (Paid), open sale and auction receipts.
  - State in the UI whether hundi is included.

### 7-14 [Medium] Receipt Register lists unpaid bookings that carry a receipt number; booking modes are not normalised
- **Where:** reports.py:668-672 filters only `receipt_no IS NOT NULL` (no `payment_status == "Paid"`), and shows `b.payment_method` raw.
- **Steps:** Run Receipt Register for 15 Jul 2026.
- **Actual:**
  - RCPT-9100103 (payment Pending, ₹5,000) is listed as a receipt (dated 14 Jul, see 7-8). 54 such bookings (₹96,687) exist in the data.
  - Modes read "UPI" / "Card" / "Online" while every other report shows "Online".
- **Fix:** Use `*_paid_booking_filter(start, end)` and `mode_label(...)`. The list also leaves out Auction receipts and Hundi; either add them or say so in the subtitle.

### 7-15 [Medium] IST-day logic depends on the database server running in UTC
- **Where:** models.py `created_at = Column(DateTime, server_default=func.now())` everywhere; helpers.ist_day / ist_date_of assume UTC; database.py does not pin the session time zone.
- **Evidence:** On this copy (Postgres TimeZone = Asia/Kolkata) new rows store IST. The Dashboard "Recent Pooja Bookings" shows 05:40 AM for bookings made at 00:10 AM IST. Bookings made after 18:30 IST would fall on the next day in every report and in Daily Closing.
- **Fix:** In database.py `create_engine(..., connect_args={"options": "-c timezone=UTC"})` for Postgres, or `server_default=text("timezone('utc', now())")`. Add a startup check that warns if `SHOW timezone` is not UTC.

### 7-16 [Medium] A booking paid later (online payment) is counted on its creation day, which may already be closed (confirmed in code only)
- **Where:** payments.py:137-147 `_confirm_entity` sets `payment_status="Paid"` with no paid-at stamp and no `assert_txn_date_open`. Every report and Daily Closing buckets booking money by `created_at`.
- **Effect:** A Pending booking from a closed day that is paid today changes the closed day's live figures (and, with 7-3, its shown difference). Today's figures never show the money.
- **Fix:**
  - Add `Booking.paid_at`, set it in `_confirm_entity` and counter billing.
  - Bucket booking money by `coalesce(paid_at, created_at)` in reports and closing.
  - Refuse confirmation when the payment day is closed.
  - Test.

### 7-17 [Low] The "range too large" message recommends Monthly Trends, which is refused the same way
- **Where:** reports.py:906-909
- **Steps:** `report=Monthly Trends&start=2025-01-01&end=2026-12-13` → 422 "… use Monthly Trends for longer periods."
- **Fix:** Exempt Monthly Trends (e.g. allow up to 5 years) or remove that sentence.

### 7-18 [Low] Hundi Collection Register's Total mixes rejected and pending counts with verified ones
- **Where:** reports.py:177-178 (`_live_cond` keeps every status except Voided) and :445
- **Effect:** Its Total (e.g. includes Rejected ₹41,000 and Pending ₹1,07,565) never matches the hundi money anywhere else.
- **Fix:** Show the Total over Verified only, or add a "Verified total" row; label the column "Counted (₹)".

### 7-19 [Low] Any logged-in user can write arbitrary EXPORT entries into the Audit Trail
- **Where:** dashboard.py:259-275 (`get_current_user`, free text screen / summary / records)
- **Evidence:** I posted `{"screen":"QA7 test",...}` as Counter, Poojari, Store Manager, Accountant and Committee → 200 each (5 rows "QA7 test").
- **Fix:** Accept only known screen names (allow-list), record the role, and rate-limit. Acceptable as-is if the audit is informational.

### 7-20 [Low] Empty report state
- **Where:** Reports.jsx:362-373, 377
- **Steps:** Hundi Bank Deposits, 01–02 Jan 2027.
- **Actual:**
  - A "Total ₹0.00" row is drawn above "No records for the selected period."
  - The footer says "Showing 1 to 0 of 0 records".
  - Export Excel stays enabled and downloads an empty file, while Export PDF is disabled.
- **Evidence:** pw/qa7_rep_empty2.png
- **Fix:** Hide the total row and the footer when `sortedRows.length === 0`, and disable Excel too (`disabled={!result?.rows?.length || exporting}`).

### 7-21 [Low] Dashboard "Change" shows 0% when the previous period had 0 bookings
- **Where:** dashboard.py:139
- **Evidence:** This period 5 vs previous 0 → "↗ 0%" (qa7_qa_admin_1366_en_home.png).
- **Fix:** Return null and show "—" / "new" when `prev_period == 0`.

### 7-23 [Low] A drawer counted as all-zero notes cannot close the day
- **Where:** schemas.py:921 (zeros are dropped, so `{}` is falsy) and daily_closing.py:200-205
- **Steps:** `POST /close {"date":today,"denominations":{"500":0}}`
- **Actual:** 422 "Enter the actual cash…"
- **Fix:** Use `if body.denominations is not None:` (keep `{}` as a ₹0 count).

### 7-24 [Low] An alert for an already-decided Stores approval opens an empty "Open" list
- **Where:** staff_alerts.py:428-430 (ConsumableUse → `/admin/stores/missing?focus=…`)
- **Evidence:** qa_committee alert for USE-0028 → Write-offs & Approvals Open tab, "Nothing is waiting here" (pw/qa7_link_qa_committee_1.png).
- **Fix:** Add `q=code` and let the screen fall back to the Closed tab when the focused row is not open.

### 7-25 [UI] Reports: the Total row wraps "₹" onto its own line; export buttons wrap at 1366
- **Where:** Reports.jsx:370-371 (the total `td` has no whitespace-nowrap; '₹ ' + amount) and :312-313
- **Evidence:** pw/qa7_qa_admin_1366_en_reports.png ("₹" above "7,691.00"; "Export / PDF" on two lines)
- **Fix:**
  - Add `whitespace-nowrap` to money cells (total and body).
  - Add `whitespace-nowrap` to the export buttons, or use the shorter labels "PDF" / "Excel" as in ExportButtons.

### 7-26 [UI] Analytics: truncated controls, raw axis labels, inconsistent ₹ decimals
- **Where:** Analytics.jsx filter card and charts
- **Actual:**
  - At 1366 EN the date boxes read "13 Nov 20…" / "13 Dec 20…".
  - In Telugu the granularity and comparison selects read "రోజు…" / "గత నెల అదే రో…".
  - The trend x-axis shows ISO "11-13".
  - The funnel shows "₹53,945.5" while tiles show 2 decimals.
- **Evidence:** pw/qa7_qa_admin_1366_en_analytics.png, pw/qa7_qa_accountant_1366_te_analytics.png
- **Fix:**
  - Widen the date fields (w-[9.5rem] as in Reports) and the selects (min-w), or let them wrap.
  - Format axis ticks with `toLocaleDateString('en-IN',{day:'2-digit',month:'short'})`.
  - Use the same money formatter (2 decimals) in the funnel.

### 7-27 [UI] Phone (390): the report result sits below the 34-item list and picking a report does not scroll to it
- **Where:** Reports.jsx:276-308 (list before the result in a single column)
- **Evidence:** pw/qa7_rep_dcc390.png. The result starts about 1,800 px down.
- **Fix:** On `<lg`, collapse the list into a Select / disclosure, or `scrollIntoView` `#print-area` after `pickReport`.

### 7-28 [Low] Register export file names carry no period, unlike Reports
- **Evidence:** "Donation_Register.xlsx" vs "Consolidated_Summary_2026-12-01_to_2026-12-13.xlsx"
- **Fix:** Pass start / end into exportReportToExcel/Pdf from ExportButtons so the file name gets `_<start>_to_<end>`.

(Bug id 7-22 was merged into 7-8.)

---

## 3. Test data created
- 5 Audit Trail rows: action EXPORT, entity "QA7 test", one each from qa_counter, qa_poojari, qa_stores, qa_accountant, qa_committee (bug 7-19 probe).
- Audit EXPORT rows from my own report and register downloads, as qa_admin and qa_accountant: Consolidated Summary, Festival Collection, Hundi Bank Deposits, Donation Register.
- No business records created. No day closed or reopened. No settings, roles or users changed.
