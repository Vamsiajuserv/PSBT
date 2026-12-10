# Pooja bookings — hourly slots, poojari alert and print sheet

**Status:** IMPLEMENTED 2026-11-03 (approved by the user: "ok go ahead implement it").

## What the client asked
Group the day's pooja bookings into 1-hour windows by each pooja's slot (e.g. Ashtotharam
5:30 PM → 5–6 PM, 10 devotees), alert the poojari in the app every hour, and print a list per hour.

## Decisions (defaults proposed, approved without change)
- Alert 15 minutes before each hour that has poojas; it stays until closed (once per hour per browser).
- Count only paid, uncancelled bookings due that day (same rule as the Pooja Queue — recurring
  Monthly / Life Long poojas included; ones already performed today stay listed as Done).
- Print columns: # / Ticket / Devotee name (+ "For" beneficiary, notes) / Gothram / Nakshatram.
- A slot's hour = its start time ("09:00 AM - 11:30 AM" → 9–10 AM); no time → "Any time".
- Poojari "mine": assigned to them; unassigned + Poojari Schedule names them; unassigned + nobody
  scheduled (anyone may perform those, as in the queue).
- Not under the bell: the bell opens the Notifications admin screen, which poojaris cannot open.
  The alert pop-up + the "Next" banner on My Poojas cover it.

## What was built (no DB change)
- `GET /api/poojaris/hourly?day=&mine=&pooja_id=` (Bookings / Counter module), `slot_hour()`,
  `_due_on()` shared with the queue.
- `components/admin/HourlySlots.jsx`: hour list, next-slot banner, print sheet, poojari alert.
- Bookings: "All bookings | Hourly slots" tab (date / pooja / hour filters, Print per hour).
- Pooja Queue / My Poojas: "By hour" section (open for poojaris; mine / all follows the screen).
- AdminLayout: the alert for Poojari logins.

## "Show all slots" (added 2026-11-03, approved by the user)
- Bookings → Hourly slots has a "Show all slots" checkbox (`all_slots=true`): every slot of every
  active pooja plan (Pooja Master) is listed, free ones greyed with 0 devotees; the Hour filter then
  lists every hour that has a slot.
- Plans without fixed timings: each Settings slot is shown once as "General slot" (not pooja ×
  slot), and only when no booking already shows that time.
- Tithi plans (Pournami / Amavasya) and inactive poojas / plans: not listed as free; a tithi pooja
  still shows when booked.
- The print sheet, the "Next" banner and the poojari alert stay booked slots only.

## Checked against docs/Pooja Categories slots.pdf (2026-11-03, approved by the user)
- The Pooja Master matches the sheet (27 timed slots). Exact-time poojas (A, B, C, Rudrabhishekam)
  sit in one hour; vehicle windows stay once at their start hour (counts never repeated).
- Temple-hours poojas (slot 06:00 AM - 09:00 PM — section D) are one "Temple hours (6 AM – 9 PM)"
  group, first (hour TEMPLE_HOUR = -1); no hourly alert / "Next" for it.
- Show all slots: a tithi plan (Sai Vratam) only on its tithi day (almanac); a festival pooja only
  inside a linked Active festival's window (no linked festival = any day) — the booking rules.
- Hour filter = `slot_hours`: every hour of any Pooja Master timing (+ Settings slots for plans
  without fixed timings, + booked hours), read live — a new pooja / timing appears at once.

## All bookings: Time Slot column + filter (2026-11-03, approved by the user)
- New "Time Slot" column (temple-hours slot shows "All day"); "Date & Time" is now "Date".
- Time Slot filter: All Slots / each hour ("Whole hour") / each exact slot, from
  `GET /api/bookings/slot-options?pooja=` — Pooja Master (live) + Settings slots for plans without
  fixed timings + slots bookings already hold; one pooja's only when a Pooja is chosen.
- `GET /api/bookings` takes hour= ("17", "-1" = Temple hours) and slot= ("05:30 PM", any spelling).
- Sorting by Date orders a day's bookings by slot time; the Time Slot column sorts by time of day.
- Checked on SQLite and on a throwaway Postgres 16 container (the time-sort SQL).

## New look: Design 4 "Hour tiles" (2026-11-09, chosen by the user)
- The user picked Design 4 from `docs/designs/hourly-slot-designs.html`, with hours written as
  ranges like "6 AM – 7 AM" (Telugu: "ఉదయం 6 – 7").
- Bookings → Hourly slots (`HourTilesView` in `HourlySlots.jsx`): the filters, four totals (Devotees,
  Pooja slots, Still to do, Next hour), then one tile per hour with its devotee count and a bar.
  Click a tile (or pick it in the Hour filter) to see that hour below: each pooja, its exact time,
  devotees, poojari, "View names" (the devotee table) and Print for the hour.
- Tiles: "All day" (temple-hours poojas) first, then every hour from 6 AM to 9 PM, stretched to
  the earliest / latest Pooja Master timing (the 09:00 PM Ashtotharam gives "9 PM – 10 PM"), then
  "Any time" if a booking has no time. Hours with nothing booked are greyed out. Today's next hour
  is gold and is opened first. The Hour filter's "All hours" lists every hour one below the other.
- A window slot (Car 09:00 AM – 11:30 AM, Bike 01:00 PM – 05:30 PM, Auto 07:00 PM – 09:00 PM)
  still counts once, in the hour it starts. Its row shows the full window.
- The hour label ("6 AM – 7 AM") is also used in the Pooja Queue "By hour" list, the print
  sheet, the poojari alert and the Bookings Time Slot filter. The Pooja Queue keeps its list layout.
- No backend change (same `GET /api/poojaris/hourly`).

## Half-hour pooja lists + Print & Send (2026-11-12, approved by the user: "ok go ahead implement it")
Client call 2026-11-11: hourly windows are wrong (a 9:30 pooja under "9–10"); a 6:15 walk-in must not
wait until 7:00. Lists are every half-hour, and once a list is handed to the poojari the next walk-in
goes on the next half-hour.
- **Day range** = first pooja start → last pooja end in the Pooja Master (+ Settings slots for plans
  without fixed timings), read live; a fixed time ends 30 min after it. No timings at all → 6 AM – 9 PM.
- **`Booking.batch_slot`** ("06:30" = 6:30–7:00 AM), set by `_apply_booking_rules` / reschedule through
  `app/pooja_batches.py → assign_batch()`:
  - fixed-time pooja (Ashtotharam 05:30 PM) → its own half-hour, even when that list was sent;
  - time window (Car 9:00–11:30, temple hours 6 AM–9 PM) or no time → the current half-hour, or the
    next one not sent (never a past one); all sent → 409; a no-time pooja after the day → the last list;
  - later date → the half-hour the counter picks (Counter cart dropdown, Advance Booking "Pooja slot
    (half-hour)"), default the first; 422 outside the pooja's time / not on :00 or :30 / over, 409 sent.
  - Startup migration adds the column and backfills old bookings from their time (`BACKFILL_BATCH_SLOT_SQL`,
    checked on Postgres 16).
- **`SlotDispatch`** (`pooja_slot_dispatches`): one row per sent list (day, slot, bookings on it, who, when).
  `POST /api/poojaris/slots/send` — Counter Staff + Administrator, today only, 409 twice / empty list.
  `POST /api/poojaris/slots/undo` — Administrator only (Counter Staff 403). Both audited (SEND / UNDO, PoojaList).
- `GET /api/poojaris/hourly` now returns half-hour blocks `{start, end, total, slots, sent, late}` and `range`;
  a booking added to a list after it was sent is `late` ("Added after sending", reprint).
- `GET /api/bookings/batch-options?day=&time_slot=` (Counter / Advance Booking), `GET /api/bookings?half=06:30`,
  `slot-options` also returns `halves`.
- UI: Bookings → "Half-hour slots" (Morning / Evening tiles: Sent / Open now / Open / Not sent; one
  "Not sent to the poojari" banner with Send now; detail with Print & Send · Reprint · Undo (admin)),
  the All bookings Time Slot filter (half-hour lists + exact times) and "List: …" under the slot,
  Counter cart / ticket, Advance Booking, Booking Details, Verify Ticket, Pooja Queue "By half-hour".
  The poojari pop-up now appears when a list of theirs is sent (replaces the alert 15 min before each hour).
- The four summary cards stay removed (client request 2026-11-10); the totals line shows "N sent · N open".
- Tests: `tests/test_half_hour_slots.py` (new), `tests/test_hourly_slots.py` (updated to half-hours).

## Sent list closes its fixed pooja time (2026-11-13, approved by the user)
- A fixed-time pooja (Ashtotharam 10:30 AM) can no longer join a list already sent to the poojari:
  `assign_batch` → 409 "The 10:30 AM – 11:00 AM list was already sent to the poojari — choose another time."
  Admin Undo opens it again.
- The devotee chooses: the system never moves them to the next time by itself. Counter cart and
  Advance Booking show the sent time greyed out with 🔒, select nothing, mark the next free time
  "Next", and block billing until a time is picked ("Choose a time — ask the devotee"). If every
  remaining time today is sent: "Today's list for this pooja is already sent — book it for another date".
- `GET /api/bookings/batch-options` also returns `sent` (today's sent half-hours).
- Tests: `test_fixed_time_pooja_keeps_its_own_half_hour_until_sent`, `test_booking_rules_refuse_a_sent_fixed_time`.

## Counter Billing picks the half-hour for today (2026-11-14, approved by the user: "Chips (b), leave other dates as is — go ahead")
Client rule, restated by the user 2026-11-14:
- A half-hour list stays **open until it is sent** — starting does not close it. At 9:05 or 9:20 an unsent
  9:00–9:30 list still takes devotees. Only Print & Send closes a list (a list whose time is over is not offered).
- The earliest open half-hour is only the **default**: the counter and the devotee may choose any later open
  half-hour within the pooja's time.
- Counter Billing is for today; a devotee after the day's last list comes back tomorrow or uses Advance Booking.
  The Counter's existing other-date lines (Pournami, Festival, Occasion, "today's time over → tomorrow")
  stay as they are for now — to be revisited with the Advance Booking work.
Built:
- Counter cart: for a pooja with a time window / no fixed time, every half-hour still open today for that pooja
  is a tappable chip (grouped Morning / Evening; sent ones greyed with 🔒; over ones hidden); the earliest open
  one is highlighted as the default. A fixed-time pooja shows its own half-hour (read-only). The chips change
  with the selected pooja / time, refresh every minute and when a list is sent; a picked half-hour that gets
  sent meanwhile falls back to the default with a note.
- The cart sends the picked `batch_slot` for today too (before: only for a later date). The API already
  validated it (422 outside the pooja's time / over, 409 sent); the 409 now says "choose another half-hour".
- Tests: `test_counter_today_choice_while_list_is_open` in `tests/test_half_hour_slots.py`.

## OPEN (raised 2026-11-14, user: "decide later") — multi-day plans and the half-hour chips
The user noted that the Counter's half-hour chips make no sense for multi-day plans (Monthly, Full Month,
9-Day, Yearly, Life Long): the devotee pays once and the poojari performs it daily without them. Today such
a booking keeps the half-hour it was billed in and shows on that list every day until it expires.
To decide: hide the chips for these plans, and which daily list they go on —
(a) billing day: earliest open half-hour, from day 2: the first list of the pooja's day (proposed);
(b) always the first list of the day; (c) keep the billing half-hour (only hide the chips).
Not built — wait for the user.

## Compact layout: list + detail (2026-11-14, approved by the user: "yes go ahead, keep Print & Send name")
The user: Print & Send is only a record — the printed list goes to the poojari offline, so no online
integration. The tile screen was too big and repeated options. Replaced (frontend only, `HourlySlots.jsx`):
- One toolbar row: Date · Pooja · "Empty slots" (was "Show all slots") · summary chips **N Not sent · N Upcoming ·
  N Sent** (each a filter) · total devotees. Removed: the 31 tiles, the red "Not sent to the poojari" banner,
  the "Pooja slot" dropdown, Clear (a "Today" link shows on another date) and the footer hint on this tab.
- Left: only half-hours with devotees (or sent), grouped **Not sent to the poojari** (time over) → **Now & upcoming**
  → **Sent** (folded). Row = time · poojas on it · count · status (Sent 8:58 AM · +N added after sending).
- Right (desktop, sticky): the chosen list — Print & Send / Reprint / Undo (Admin), names open when ≤ 12 devotees.
  Phone: the list opens right under its row. Default: the current half-hour, else the next one.
- Morning / Afternoon (12–4 PM) / Evening in `lib/halfSlots.js` (`PERIODS`), used by the Counter chips too.
- Cross-check (2026-11-14, user: "a bit confusing UI"): one word per state everywhere — **Not sent / Open / Sent**
  (group, row dot, panel chip; the current half-hour has a "Now" tag); the summary filter chips were removed (they
  repeated the groups); rows show the same "7:30 PM – 8:00 PM" as the panel plus "N devotees"; only the selected row
  has the maroon bar + arrow; "Empty slots" → "Show free times"; devotee table "Status: Due" → "Performed: Not yet".

## Sai Vratam (Pournami) only on Pournami (2026-11-14, approved by the user: "yes go ahead with the Sai Vratam fix")
The user saw a Monthly Pournami booking on an ordinary day's 6:00 AM list. A tithi plan (`PoojaPlan.tithi_type`
Pournami / Amavasya) is one pooja on its tithi within its validity, but the "due today" query ignored the tithi.
Now (`routers/almanac.py` → `booking_tithi`, `off_tithi_ids`, `off_tithi_reason`):
- left out on other days from the half-hour lists, the Pooja Queue / My Poojas, Print & Send and "complete all due"
  (skipped, reason "not its tithi day");
- "Mark performed" refused (409 "Monthly poojas are performed on Pournami — 14 Nov 2026 is not a Pournami day.
  The next Pournami is 24 Nov 2026."), so the devotee's single pooja is not used up early;
- older bookings without plan_id are matched on pooja + plan name. Tests: `tests/test_tithi_due.py`.

## Poojari pop-up removed (2026-11-18, user: "remove the poojari pop-up")
Real use is manual: staff hand the printed sheet to the poojari 5–10 minutes before the half-hour; nothing is
sent through the app. Removed `HourlySlotAlert` (HourlySlots.jsx) and its mount in AdminLayout.jsx. Print & Send
stays as a record (SlotDispatch, Undo = Administrator only). No backend change. See docs/PSBT-FLOWS-AND-RULES.html §3.5.

## Vehicle poojas share the temple-hours timing (2026-11-18, user: "start B")
Car (09:00 AM – 11:30 AM), Bike / Scooter (01:00 PM – 05:30 PM) and Auto (07:00 PM – 09:00 PM) had a window each;
now all three are `TEMPLE_HOURS` (06:00 AM – 09:00 PM) in `app/pooja_slot_sheet.py`. Fees unchanged. A fresh database
gets it from the seed; an existing one needs `python -m app.pooja_slot_sheet --apply --slots-only` (dry run first).
Not yet: leaving temple-hours poojas off the half-hour lists (festival + vehicle) — that is step D.

## Multi-day plans: one slot at billing, start tomorrow if it is gone (2026-11-18, user: "start C")
Monthly / Life Long: the devotee picks one of the pooja's slots and comes at it every day (the booking keeps its
`time_slot` / `batch_slot` and appears on that list each day). Life Long is treated like Monthly for now — open question
for the client: does a Life Long devotee attend daily, or is the pooja done in their name?
- `bookings._starts_tomorrow` / `_daily_multi_day`: a daily multi-day plan billed today whose fixed time is over, or whose
  half-hour list was already sent, starts TOMORROW in the same slot (validity counted from tomorrow) instead of 422 / 409.
  One-day poojas, Pournami / Amavasya plans, yearly plans and festival plans are not moved.
- `GET /bookings/batch-options?plan_id=` adds `starts_tomorrow` and `start_date` (and shows tomorrow's lists).
- Counter Billing (`Counter.jsx`): a multi-day line no longer greys out / blocks a gone slot; it shows "Tomorrow" on the chip
  and "Starts tomorrow (date)". Advance Booking keeps its explicit date and its "Book for Tomorrow" button.
- `pooja_slot_sheet.py`: Monthly Ashtotharam now offers the five morning slots (9:30 – 11:30 AM). Existing databases need
  `python -m app.pooja_slot_sheet --apply --slots-only`.
- Tests: `tests/test_multi_day_slot.py` (14).

## Festival and vehicle poojas: no slot, no list (2026-11-18, user: "start D")
The devotee comes any time in temple hours and shows the ticket / QR; the scan (Verify Ticket) records the visit.
- `pooja_batches.NO_LIST_CATEGORIES = ("Festival", "Vehicle")`: `batch_of` returns None for them (also old bookings
  that were saved with a list), so they are on no half-hour list, never counted by Print & Send and never block it.
- `bookings._apply_booking_rules` and reschedule save `batch_slot = None` for those categories; `poojaris.hourly_slots`
  skips them. Counter Billing / Advance Booking show no half-hour box for them. Occasion and daily poojas keep their lists.
- Tests: `tests/test_festival_no_slot.py` (6). `test_half_hour_slots.py` now uses an Occasion window pooja as its
  window example (it used Car Pooja, which no longer has a list). Pre-push smoke test 2026-11-19: all green.

## Change 2026-11-20 — print only, no "Print & Send" (client)
- Client: "Print & Send" locked a time as soon as the list was sent (e.g. 5:30 PM locked at 5:10), so later devotees
  were refused before the pooja time. New rule: lists are only **printed** (any time, as often as needed);
  **only the clock closes a time** — 5:30 PM is bookable until 5:30 PM, then refused as over. No Send, no Undo.
- Backend: `pooja_batches.assign_batch` / `options` no longer read `SlotDispatch` (no `sent` in the options);
  `bookings._starts_tomorrow` uses the clock only; `poojaris.hourly_slots` has no `sent` / `late`;
  `POST /api/poojaris/slots/send` and `/slots/undo` removed. `SlotDispatch` table kept (old records) but unused.
- Frontend: `HourlySlots.jsx` one **Print** button, groups Open / Over (by the clock); Counter Billing and Advance
  Booking no longer fetch sent lists or show 🔒; `fixedTimeSent` and the API calls removed.
- Window / temple-hours poojas: current half-hour, the next once it is over.
- Tests: `test_half_hour_slots.py` rewritten for the rule (client's 5:30 example, printing closes nothing, old
  send records ignored, endpoints gone); `test_multi_day_slot`, `test_festival_no_slot`, `test_tithi_due`,
  `test_hourly_slots` updated.


## Change 2026-12-10 — Bookings tab renamed "Slot-wise", uses the My Poojas sheet (user)
- Bookings → "Half-hour slots" is now **"Slot-wise"** and shows the same day sheet as the Poojari's My Poojas
  (`SankalpamSheet.jsx`: Morning · Afternoon · Evening time tiles, one open half-hour with its devotee table,
  print, search / group by gothram), for every poojari, with a date + pooja picker (`Bookings.jsx` `SlotWiseView`),
  the poojari chosen on each pooja shown beside it, and devotees with no fixed time as their own "Any time" box.
  Today's sheet reloads every minute. "Show free times" was dropped. The old board (`HalfBoardView`) was removed;
  the Pooja Queue "By half-hour" list (`HalfListView`) is unchanged. No backend change (`/poojaris/hourly` already
  takes `pooja_id`).
