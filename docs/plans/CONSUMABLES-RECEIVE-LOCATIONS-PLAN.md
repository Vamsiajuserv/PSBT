# Consumables — received at the store, kept in a location (client, 2026-11-27)

Consumables (oil, rice, ghee…) follow the same steps as panchas, without IDs or stickers:
Counter bills → Store Manager **receives** it (how much arrived, which location, best before) →
**used** from a location on a date → optionally **moved** between locations.

## Decisions (user, 2026-11-27 — all 4 confirmed)
1. A consumable donation waits in **Receive & Tag** ("Receive" button) and counts in the balance only once
   received. Less than billed → a shortage (SHT-…), closed by the Committee (or the rest arrives later) — as panchas.
2. Stock is kept **per location**; Record use asks "From which location".
3. **Move** between locations (Oil Room → Kitchen), quantity at a time.
4. Consumable donations already made count as received, location "—" (no location).

## Model
- `store_receipts` (already used for pancha / hundi receipts) also holds consumable receipts: `mode = "quantity"`,
  new `location_id`. The best-before date stays on the donation (`donations.expiry_date`).
- Setting `consumables_receive_after_donation` = the last donation id when this went live (set once at startup);
  donations up to it count as received in full, no location. No setting (tests, fresh DB) = step off.
- `consumable_uses.location_id` (NULL = old uses / expired write-off / count shortage: taken from any location).
- New table `consumable_moves` (MOV-0001): category, quantity, from (NULL = "—"), to, date, note, by.
- Batches are replayed (uses and moves in date order). A move takes from the batches at its "from" location,
  earliest best-before first, and makes copies at "to" with the same best-before — so expiry follows the oil.

## Screens
- Receive & Tag: consumable rows with **Receive** → Received [ ] · Location · Best before · (if less: why).
- Consumable Stock Management: "Where kept" column (Oil Room 5 L · Kitchen 3 L), Move (⇄) button,
  "Waiting: N not received yet"; Record use has "From" location; history shows receipts, uses, moves.
- Stock Report / Day Closing consumables: received = what the store received, on the day it was received.
