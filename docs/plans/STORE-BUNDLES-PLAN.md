# Store bundles — one tag for many pieces (client, 2026-11-27)

Tagging every pancha one by one is too much work for the temple. Receive & Tag gets a choice:
**One tag per piece** (as before) or **Bundle tags** — one ID (and one sticker) for a group of pieces,
e.g. PAN-00041 = 8 panchas. Gold / silver (weight) and hundi valuables stay one tag per piece.

## Decisions (user, 2026-11-27)
- Option A: a bundle can be split — screens that take pieces out ask "How many? [ 3 ] of 8".
- **No new sticker** when pieces are taken out. The bundle keeps its one ID. Pieces that come back
  go back into the same bundle (count returns to 8). Sold / kept / written off pieces just leave.
- Stock Register: reprint the **same** sticker any time (existing "Print stickers", bundles show their count).
- Existing tagged pieces stay single pieces.

## Model
- `stock_items.pieces` — pieces held under this record now (1 for a single piece).
- `stock_items.tagged_pieces` — pieces when tagged (bundle size; progress counts these).
- `stock_items.bundle_id` — a *part*: pieces taken out of bundle `bundle_id`. Shown as `PAN-00041/1`
  on screens (no sticker). A part moves like any single record (issue, sale, auction…); when it comes
  back In Store it merges into its bundle and is kept only as history (status `Merged`).

## Steps
1. Receive & Tag bundle option · piece counts (progress, locations, overview, register) · bundle stickers. ✅ 2026-11-27
2. Issue & Return (how many; return merges back; some kept by the poojari, the rest back). ✅ 2026-11-27
3. Open Sale (price per piece, sell some) and Auction (lot of N pieces; unsold back into the bundle; re-auction, correct, void). ✅ 2026-11-27
4. Write-off (how many; approve → Written Off, reject → back) · Missing found → back into the bundle. Used mark is per bundle; Festival Kits were removed 2026-11-15 (a kit takes a whole bundle). ✅ 2026-11-27
5. Stock Check (expected vs counted for bundles) · Stock Reports / Day Closing / Item Tracker. ✅ 2026-11-27
   - Stock Check: a ticked bundle shows "Counted [ 8 ] of 8 pieces"; a short count takes the missing pieces out as a
     part (PAN-00041/2 ×1) that goes Missing with a case — found → back into the bundle. A bundle not ticked keeps its
     shelf with 0 and all its pieces go Missing as one part. Expected / found are pieces.
   - Stock Report / Day Closing replay every record with the pieces it holds (`_piece_histories` walks all
     movements in order; pieces moving between a bundle and its parts are neither received nor gone out).
   - Item Tracker already shows the bundle badge and its movements (Step 1) — no change.
