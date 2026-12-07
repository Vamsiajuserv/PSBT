# Consumables — received split by source (Option A)

**Status:** IMPLEMENTED 2026-11-03 (approved by the user: "go ahead implement option A").

## Decision
Keep ONE balance per item (rice is rice — donated and purchased stock cannot be told apart on
the shelf). Only "received" is shown split by source: **Donated / Purchased / Opening & other**.
Separate balances (B) and first-in-first-out allocation (C) were NOT chosen; tagged-item
purchases (D) not requested.

## What was built (no DB change)
- `consumables.py`: `_received` returns donated / purchased / other; balances, ledger and
  batches carry `received_purchased`, `received_other` (`received_manual` kept = both), a per-row
  `source`, and `purchased_amount` (₹ of Purchase Request bills received).
  Purchased = verified manual entries with source "Temple purchase" (Purchase Requests use it).
- Stock Report quantity rows: `received_donated`, `received_purchased`, `received_other` (+ export).
- Stores Day Closing: `consumables_sources` — kept OUT of the signed figures, so closings signed
  earlier never look "changed".
- Consumables screen: split line under Received (with ₹ of purchases), ledger "Source" filter and
  source pill, batch source.
