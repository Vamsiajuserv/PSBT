# Hundi / Donation ↔ Tag ID links — Plan (PENDING USER PERMISSION)

**Status:** PLAN ONLY — NOT IMPLEMENTED. The user said "we will discuss later".
**Recorded:** 2026-10-28/29. Recommended option: **(A)**.

## Client requirement
"Donation id link to donated item in hundi collection."

## Findings (code checked)
- The data link already exists: `StockItem.hundi_id`, `StockItem.hundi_line_id`, `StockItem.donation_id`, `source_ref`.
- Missing on screen:
  1. Hundi → View → Counted Items (`frontend/src/pages/admin/Hundi.jsx`, ~line 774) doesn't show the Tag IDs per line.
  2. The Donations view (`Donations.jsx`) doesn't show the Tag IDs of a material donation.
  3. Item History (`stores/ItemHistory.jsx`, ~line 70): the Source is plain text, not a link.
- The API `GET /stores/source/{Hundi|Donation}/{id}` already returns the pieces (`stores.py` ~line 701).

## Plan (A) — recommended, UI only, no DB change (~half a day)
1. Hundi view: Tag ID chips under each counted line (click → Item History) + "2 of 3 tagged" / "Not tagged yet".
2. Donations view: the same Tag ID chips for material donations.
3. Item History: the source is clickable (HUN-… → hundi, RCPT-… → donation).
4. Check that Stock Register search finds pieces by hundi code / receipt no.

## Option (B) — NOT recommended
Give each hundi valuable its own Donation ID/receipt in the Donations register.
Risks double counting in reports (the hundi is already counted), and a receipt with no donor means nothing. It can be added on top of (A) later.

## Decision log
- 2026-10-28: The user asked for a recommendation → (A). The user: "keep this reminder, we will discuss later".
- 2026-11-02: Client modification #1. The user asked for the current state and an A-vs-B comparison; code re-checked
  (findings above still accurate; Stock Register search already matches RCPT-/HUN- codes). Still NOT approved — waiting.
- 2026-11-02: Clarified: the client means the **Donation ID (DON-0002797)**, not the receipt no. Gap found: Stores shows
  only RCPT-… (`StockItem.source_ref`), while the Donations list leads with DON-…. Plan A extended: show DON-… (via the
  existing `donation_id` join, no DB change) on piece screens + stickers, DON-… search in Stock Register. Waiting for permission.
- 2026-11-02: Re-verified. Corrections: (1) there is NO donation detail/View screen — the Donations eye button only
  shows the receipt, so the pieces need a new "Items" link + popup on material rows; (2) Quantity categories (rice,
  ghee, oil) have no Tag IDs — their Consumables ledger/batches also show only RCPT-…, so show DON-… there too.
  Confirmed: pieces are created only in `stores.py` tag_items, which always sets `donation_id`.
- 2026-11-02: **APPROVED by the user — implement corrected Option A.** Show BOTH numbers ("DON-0002797 · RCPT-2797")
  on piece screens, stickers and consumables; Stock Register search by either; "N items" popup on material donation rows.
