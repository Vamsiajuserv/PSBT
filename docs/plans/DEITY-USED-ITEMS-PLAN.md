# Deity-Used Items — offered first at auction

**Status:** IMPLEMENTED 2026-11-03 (approved by the user).

## Client requirement
Items used to dress the deity for special pujas / festivals (pancha, saree, ornaments) are kept as a
separate section and offered first at auction; if they are not enough, the other pieces follow.

## What was built
- `StockItem.deity_used` + `deity_used_note` (migrate.py `ADD COLUMN IF NOT EXISTS`).
- Marked automatically when a piece comes back from an Issue slip whose purpose is Alankaram or Festival
  (`stores_issue.return_items`), and by hand by the Stores Officer / Administrator with an occasion or
  reason (`PUT /api/stores/items/{id}/deity-used`). Every mark / unmark is a history line.
- Existing data: pieces already returned from an Alankaram / Festival slip are marked once at startup
  (settings key `deity_used_backfill`), so a mark removed later is never put back.
- Stock Register: "Deity-Used" filter, badge, "N Deity-Used item(s) in store" link (the separate section).
- Lot Auction: Deity-Used pieces listed first with a badge; "Pick count" takes them first, then others.
- Unsold Items: Deity-Used first. Open Sale: badge only — moving to Open Sale stays the Committee's choice.
- Gold / silver (tracked-only categories) can be marked but are never auctioned or sold (unchanged rule).

## Decision log
- 2026-11-03: Name chosen by the user: **"Deity-Used Items"** (not "Alankaram" / "Lent").
- 2026-11-03: Answers: mark both automatically and by hand; Open Sale flow unchanged (Committee/Admin
  decide); gold and silver never go to auction. Approved: "go ahead implement it".
- 2026-11-03: The user asked for a **separate screen**. Added Stores → **Deity-Used Items**
  (`/admin/stores/deity-used`, Stores module): tiles (total / in store / in auction / sold),
  filters, "Mark an item", unmark, "Send to auction" (one auctionable type, In Store pieces).
  New read endpoint `GET /api/stores/deity-used/summary`. No further DB change.
