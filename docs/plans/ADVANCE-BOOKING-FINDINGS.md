# Advance Booking — findings & use cases (2026-11-15) — NOTHING CHANGED YET

User: "there are many problems here, before direct implementation, first find problems and use case of this
module". Checked on the test copy: code review of `frontend/src/pages/admin/NewBooking.jsx` (909 lines) and
the server rules, a browser walkthrough as counter1 (desktop, phone, Telugu) and 20 API probes.

## How it works today
One page, 3 steps: **1 Booking Details** (devotee search / quick-add + Sankalpam · pooja · plan table · date
+ time chips + half-hour list + optional poojari) → **2 Review & Payment** (summary, Cash / Online + optional
UTR) → **3 Ticket** (print). One pooja per booking, paid in full at booking (`/bookings/quick-create`,
source "Advance"). Who: Counter Staff and Administrator.

## Use cases (what the screen must support)
| # | Use case | Today |
|---|---|---|
| U1 | Book a pooja for a future date — registered devotee (walk-in or phone) | ✅ works |
| U2 | New devotee: register and book in one go | ✅ works (Quick Add) |
| U3 | Multi-day plan (Monthly, 9-Day, Full Month) from a start date | ⚠ see P3, P9 |
| U4 | Enrol in a long-term plan (Life Long, Yearly Once / Thrice) | ⚠ see P5 |
| U5 | Pournami-only pooja (Sai Vratam) on a Pournami day | ✅ only Pournami dates offered |
| U6 | Festival pooja inside its festival window, committee price | ⚠ see P3 |
| U7 | Occasion pooja (Namakaranam, Annaprasana…) for a family event — in the child's name | ✅ (Beneficiary) |
| U8 | Vehicle pooja on a date (subject to poojari) | ✅ vehicle no saved |
| U9 | Pick the time / half-hour list; optionally assign a poojari | ⚠ see P6, P10 |
| U10 | Pay Cash / Online (UTR), print ticket | ⚠ see P1, P2 |
| U11 | Several poojas, or several dates, for one devotee in one visit | ❌ not possible — P7 |
| U12 | Phone reservation, pay on the day | ❌ not possible — question Q3 |

## Problems found
**Money / data integrity (server)**
- **P1 Any payment method is accepted.** "Free", "Card" were saved as Paid; Daily Closing counts anything not
  "Cash" as online money — a booking marked "Free" adds ₹20 to the online total with no payment. (Counter
  Billing uses the same endpoints — same gap.)
- **P2 The same UTR can be used for several bookings.** One UPI payment was recorded against two bookings —
  reconciliation cannot catch it. UTR is also optional for Online.
- **P3 Festival multi-day plans run past the festival.** Karthika Masam "Full Month" booked from 17 Nov is
  valid to 16 Dec, but Karthika Masam ends 10 Dec (6 days outside the festival). The screen even lets the start
  be the festival's last day (validity then runs a month past it). Validity preview shows no warning.
- **P4 No limit on how far ahead.** `advance_booking_max_days` is not set — a booking 5 years ahead (2031) was
  accepted; fees / timings may change by then.
- **P5 Yearly plans have no performance dates.** The Pooja Queue lists every Confirmed booking as due every
  day until validity ends, so Yearly Thrice (3 poojas) / Yearly Once show in the poojari's queue daily for a
  year and could be used up on the first days. Who decides those dates? (Q5)
- **P6 Poojari can be double-booked.** Same poojari, same date and time, two devotees — both accepted; the
  screen only shows a small amber note.

**Screen / workflow**
- **P7 One pooja per booking.** A devotee wanting 2 poojas (or the same pooja on 3 dates) goes through all 3
  steps each time and gets separate payments / tickets. Counter Billing has a cart but is today-only.
- **P8 Long single page + a review step that repeats it.** Step 1 has 4 big sections; step 2 mostly repeats
  step 1. The page is far longer than the screen; Next sits at the very bottom.
- **P9 Multi-day plans and the half-hour list** — a Monthly booking takes one half-hour for its whole month
  (already OPEN in HOURLY-SLOTS-PLAN.md).
- **P10 Auto-assigned poojari is invisible until the ticket.** The server assigns the Poojari Schedule's
  poojari when none is chosen, but step 1 / review say "Not assigned".
- **P11 Cash is pre-selected** — easy to confirm without asking how the devotee paid.
- **P12 Leaving loses everything.** Cancel / Back to Bookings / browser Back on a filled form leave without asking.
- **P13 Ticket differs from Counter's.** Advance ticket shows no Receipt No; Counter's shows no Booking ID label.
- **P14 Half-hour list is a dropdown** here but chips on Counter Billing (same choice, two looks).

## Questions for the client (decide before building)
- Q1 Several poojas / dates in one advance booking (one payment, one receipt)? (P7)
- Q2 How many days ahead may a pooja be booked? (P4)
- Q3 Phone booking with payment on the day — needed, or always paid at booking?
- Q4 Festival multi-day plans: must the whole plan fit inside the festival, or may it run past? (P3)
- Q5 Yearly Once / Thrice: who fixes the performance dates — booked dates, or the temple later? (P5)
- Q6 May a poojari have two bookings at the same time (group poojas) or must it be blocked? (P6)
- Q7 Online payment: is the UTR mandatory? (P2)

## Decisions (2026-11-15, user)
Purpose: **Counter = today, next open slot. Advance = choose the date (and time), pay now, get the ticket** —
event-date poojas, Pournami, festivals, plans starting later, vehicles, devotees who missed today.

- **D1 (Q1) Several poojas and dates in one booking — yes.** A cart on Advance Booking (devotee + Sankalpam once,
  then add lines: pooja · plan · date · time · half-hour · poojari), one payment. Built on the existing
  `bulk-quick-create` (up to 20 lines); for Advance it is **all-or-nothing** (one payment — no partial bills).
  The cart is the review, so the separate "Review & Payment" step goes (P8).
- **D2 (Q2) 90 days ahead by default**; Settings › advance booking max days still overrides (P4).
- **D3 (Q3) Always paid at booking** — no reservations.
- **D4 (Q4) A festival plan must fit inside its festival window** (a 9-Day / Full Month plan must end by the
  festival's last day; otherwise the 1-Day plan) (P3).
- **D5 (Q5) Yearly Once / Thrice: dates fixed at booking** (Once = the booked date; Thrice = 3 dates picked at
  booking); due only on those dates, not every day (P5). Built after the cart.
- **D6 (Q6) A poojari may have several bookings at the same time** (one poojari performs a half-hour list) —
  the warning stays.
- **D7 (Q7) Online: UTR required on Advance Booking and never reused** for another bill (P2).
- **D8 Only Cash and Online are accepted** by the server (P1). No payment mode pre-selected (P11). Leaving a
  filled booking asks first (P12). The poojari the Poojari Schedule will assign is shown before paying (P10).
- **D9 Counter Billing gets an "Advance Booking" button at the top right** (like Bookings), for roles that can
  book in advance.

## Build order
1. Server safety: payment methods, unique UTR, festival window, 90-day default (+ tests).
2. Advance Booking cart (all-or-nothing), no review step, no default payment mode, leave guard, scheduled
   poojari preview; Counter Billing button.
3. Yearly Once / Thrice dates (D5).

## Built — phases 1 and 2 (2026-11-15)
- Server: only Cash / Online (stored "UPI/QR Code"); UTR letters+digits, required for Advance online, never on
  two bills (a cancelled bill frees it); a festival plan must end by the festival's last day (message says the
  latest start, or "book the 1-Day plan instead"); 90 days ahead when Settings is blank.
  `bulk-quick-create` takes `source`, `txn_ref`, `atomic` (Advance: every line or none) and a poojari per line.
  `batch-options?pooja_id=` also returns the poojari the Poojari Schedule will assign.
- Advance Booking screen rebuilt as a cart: devotee + Sankalpam once → "Add a pooja" (plan list; a pooja with
  one plan takes it; date / Pournami chips; time chips; half-hour chips like Counter; poojari "As scheduled — X";
  vehicle no) → "This booking" list (per-line checks: active plan, same pooja + date twice, Daily covered by a
  Monthly in the list, already booked that day) → no payment mode pre-selected, Online needs the UTR, QR for the
  total → Confirm & Pay → one ticket per pooja, "Print all tickets" (one A4 page each). Leaving with a filled
  booking asks first; changing the devotee asks before clearing the list.
- Counter Billing: "Advance Booking" button at the top right (asks first if a bill is half-filled).
- Fixed on the way: Accountant could open /admin/bookings/new (route guarded by "bookings" instead of
  "bookings/new").
- Tests: `backend/tests/test_counter_billing.py` (AdvanceBooking class). Browser: 19 checks as counter1.

## Built — phase 3: Yearly pooja dates (2026-11-15)
- `bookings.perform_dates` (migration adds it): Yearly Once = the booked date; Yearly Thrice = three dates picked
  at booking (the first is the Pooja Date, the others within its year). The server refuses Yearly Thrice without
  its three dates ("book it from Advance Booking") and dates outside the year.
- Due only on those dates: `almanac.off_tithi_ids` / `off_tithi_reason` (already used by Pooja Queue, half-hour
  lists, Print & Send, complete-all-due and Mark performed for Sai Vratam) also check the booked dates; Mark
  performed on another day says when the next one is. Older yearly bookings (no dates) are unchanged.
- Advance Booking asks for the 2nd and 3rd dates; the list, the ticket and Booking Details show the dates.
  Counter Billing sends Yearly Thrice to Advance Booking.
- Tests: `test_counter_billing.py` (yearly cases). Browser: 8 checks (Counter redirect, dates, ticket, queue).

## Decision 2026-12-10: festival seasons in Pooja Master (Festival Master and Almanac Review removed)
- Client/TL: Festival Master and the "Pournami & Festivals" review screen are not needed — staff use outside
  calendars. Both screens, their menu items, access keys and Dashboard alerts are gone (old links go to Pooja Master).
- A Festival-category pooja has "Season from" / "Season to" in Pooja Master (`app/pooja_seasons.py`). Each season
  is still a `festivals` row (name = pooja, one pooja per row) so `bookings.festival_id`, the Festival Collection
  report, the booking window and `festival_expiry` work unchanged. A new season after the old one ended is a new
  row (history kept); an old row shared by several poojas is split when one pooja's season is edited.
- Active only with season dates that are not over and a fixed plan fee (422 otherwise). The price is the plan fee;
  startup fix copies the committee's last known fee (`festivals.plan_fees`) onto "Committee Decided" festival plans.
- The almanac engine publishes every day it computes, close calls too (startup fix publishes old DRAFT rows).
  The public Festivals page lists upcoming Pournami days only (no festival dates).
