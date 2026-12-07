# Bookings → "All bookings" redesign (2026-11-14)

Approved by the user: "yes go ahead with all, keep reschedule and cancel visible. Cross check every fix
across the application and in every roles, and maintain proper integration".

## What was wrong
Three ways to filter (search + Search, 7 dropdowns + Apply Filters, column-header filters; Search and Apply
did the same); the filter row truncated ("Select d…"); it opened on every date; Ticket No. / Booked On /
Actions were off-screen at 1440 px; Booking ID and Ticket No. both shown; "List:" unclear; Confirmed green and
Completed blue (green read as done); no payment column; unlabeled action icons (View and Ticket the same page);
multi-day plans showed no validity; "Select All" unexplained; an unrelated footer hint; tall Telugu rows.

## Built
- **Toolbar**: Today (default) · Tomorrow · All dates · Pick dates (From–To); search as you type (devotee,
  mobile, ticket, pooja); Pooja; **More filters** popover (time slot, plan, payment) with a count badge.
  Filters apply at once and stay in the URL.
- **Status tabs with counts** (All · Confirmed · Completed · Cancelled / Pending when present) and
  **Collected ₹** for the filter — from `GET /api/bookings` → `summary` (whole result, not the page).
- **Table that fits** (cards on a phone): Ticket (Booking ID as tooltip) · Devotee + mobile · Pooja + plan
  (+ "until 11 Dec · 0/1 done" for multi-day) · Time (+ pooja slot) · Amount + Cash/UPI or "Not paid" · Status.
  A row opens the booking; **Reschedule** and **Cancel** (Administrator) stay visible; ✔ Mark performed.
  A single day sorts by pooja time; All dates by newest booking; Time / Amount headers sort.
- **Assign poojari** turns on the checkboxes (Counter Staff, Administrator); actions hide meanwhile.
- **Status colours, one meaning app-wide** (`frontend/src/lib/bookingStatus.js`): Confirmed amber (to perform),
  Completed green, Cancelled red, Pending grey — All bookings, Booking Details (badge was always green),
  Devotee pages (+ print sheet), Calendar, Dashboard recent bookings (no longer "Booked").
- **Integration**: Booking Details "Back" returns to the same filters; Devotee "View All Bookings" opens that
  devotee's bookings (all dates, by mobile) and shows only to roles that can open Bookings; Dashboard
  "Pooja Bookings" tile / overview row open the same dates by booking date (`by=booked`, what the tile counts),
  "View All" links are hidden for roles without Bookings (Committee); Dashboard "today" is IST, not UTC.

## Roles checked (test copy, desktop + phone + Telugu)
Administrator (all actions) · Counter Staff (Mark performed, Reschedule, Assign; no Cancel) · Accountant
(view only, no actions / assign) · Committee (no Bookings links; /admin/bookings redirects) · Poojari (no access).

Tests: `backend/tests/test_bookings_list.py`.

## Change after user test (2026-11-14, same day)
User/client: "keep All dates and a date range directly; no Tomorrow, no Today" · search bar narrower, not wider ·
**Apply Filters** — the client does not want the list to reload on every pick (large data, lag).
- Dates: no presets. Opens on every date (newest booking first); From – To boxes always shown.
- Search, dates, pooja and More filters are a draft until **Apply Filters** (badge = pending changes) or Enter
  in search. **Clear filters** resets everything at once. Status tabs, column sorting and pages stay instant
  (approved by the user).
- Dashboard "View All" and Devotee "View All Bookings" links no longer pass `when=all` (every date is the default).
- Header row: title · [All bookings | Half-hour slots] · Advance Booking on one line (tabs drop below on a phone).
  Search hint shortened to "Name, mobile or ticket" (full hint on hover).

## "Not paid" bookings — why they exist (checked 2026-11-14)
No screen creates an unpaid booking: Counter Billing (`quick-create` / `bulk-quick-create`) and Advance
Booking record the payment in the same transaction. Unpaid rows come from demo data only — `seed.py` sample
bookings (`BK<yymmdd>0001-0005`, no ticket, payment never set → default "Pending") and `mock_data.py`
(~30% of future demo bookings "Pending"). The bare `POST /api/bookings` can still save an unpaid booking
(meant for an online gateway, verified via /payments/verify) but no screen calls it.
- Large text (A+) / smaller laptops: Ticket and Devotee share one column; widths in rem grow with A+; table only
  from 1280 px (cards — two per row — below); the table keeps a minimum width (scrolls in its box rather than
  overlap); action buttons wrap in a narrow column and sit in one row on wide screens (2xl).
