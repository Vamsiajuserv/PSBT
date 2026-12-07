# PSBT Portal — Phase 1: Stores & Inventory Independent Functional Review (read-only)

Status: inspection only — nothing was changed. Date: 15 Oct 2026.
Labels: **IMPL** exists in code · **TEST** covered by unit test · **CODE** confirmed by reading code ·
**LIVE** confirmed by read-only DB query · **NV** not verified · **GAP** known gap.

Reference: `docs/STORES_INVENTORY_IMPLEMENTATION_REVIEW.md` (intended implementation).

---

## A. Executive assessment

- **Inventory lifecycle confidence: high.** Tagging, history, lot auctions, unsold, Open Sale and stock
  check behave as documented; every `StockItem` status / location write is paired with a `StockMovement`
  (CODE); 60 Stores-related unit tests pass (TEST).
- **Financial reconciliation confidence: low.** Daily Closing and collection reports do not reconcile
  with the auction and Open Sale records (see Phase 2A).
- **Major risks:** (1) Daily Closing expected cash wrong on days with hundi valuables or auction payments
  (LIVE); (2) lot-auction payments not used by any money report; three different date bases for auction
  money; (3) donation Unit ignored — quantity always read in the category unit; (4) no correction path for
  tagged pieces / donations, and void of a tagged donation is a dead end; (5) concurrency gaps on
  payments, tagging and Open Sale back / write-off versus sale.
- **Not verified:** production timezone, real two-copy simultaneous startup, browser UI for the issues
  found, concurrent behaviour under load.
- **Correction to own documentation:** the implementation review says Hundi record / deposit / custody is
  Admin + Counter only — the **Committee can also do these** (server and UI).

---

## B. Workflow findings

**A. Material donation → tagging → history** (IMPL, TEST, CODE). Source of truth: `Donation` →
`StockItem` + `StockMovement`. `stores.tag_items` creates pieces + "Tagged" movements in one commit;
counters give gap-not-duplicate IDs on rollback. Donation unit ignored (`_is_weight(cat.unit)`; test
`test_void_blocked_once_tagged_and_unit_from_category`). No lock on the source donation. No edit endpoint
for donation or piece (GAP).

**B. Hundi → 2 approvals → custody → tagging** (IMPL, TEST, CODE). Recorder blocked; Admin override
recorded; each assigned member once; `min(2, assigned)`. Custody requires an active Store Location.
Approvals JSON updated without lock (concurrent approvals can lose one). `HUNDI_VALUABLES` includes
Foreign Currency / Jewellery, which need a tagged category — none exists for Foreign Currency, so such a
hundi stays in Pending Tagging forever.

**C. Manual entry → maker-checker** (IMPL, TEST, CODE). Pending Verification → verify / reject
(`RequireRole("Committee")`, Admin also admitted); creator blocked by username. No undo after
verification. Admin can verify Counter entries without Committee.

**D. Consumables → use → slip → ledger → cancel** (IMPL, TEST, CODE). Balance = donations
(`fund == cat.name`, not voided, on/after start date) + verified manual − active uses; category row locked
on use. Exact-name matching splits case-variant categories (LIVE). No unit conversion.

**E. Lot auction** (IMPL, TEST, CODE). `create_lot` locks pieces; result → committee approval →
`apply_outcome`; void → `release_pieces`; per-buyer payment. Maker-checker by username. No row lock on
verify / payment. `unsold_count` not reverted on void after approval.

**F. Unsold → re-auction / Open Sale** (IMPL, TEST, CODE). Sold pieces cannot re-enter (both paths
require In Store). `open_sale.sell` locks the row, but `back_to_store`, `change_price` and `write_off` do
not — racing a sale can flip a sold piece back to In Store / Written Off while its OSR receipt remains.

**G. Stock check** (IMPL, TEST, CODE). Expected = In Store + In Open Sale at the location; stale list →
409; missing → history only, no write-off. No Missing status / follow-up workflow (GAP).

---

## C. Prioritized findings

**P0 — confirmed (LIVE, 15 Oct 2026):** Daily Closing expected cash wrong.
- Hundi head uses `counted_amount` (all lines) as cash → HUN-2026-00498 silver ₹30,000 shown as cash.
- Auction head forced to UPI, uses `current_amount` by `auction_date`, paid or unpaid → ₹2,500 of
  cash-paid lot auctions shown as UPI.

**P1**
1. Lot-auction payments (`AuctionSale`) in no money report; Daily Cash Collection, Receipt Register,
   Payment Mode Analysis have no auction rows; Monthly Trends includes Scheduled auctions; Dashboard uses
   `created_at`, Consolidated uses `auction_date`.
2. Donation Unit ignored (wrong stock possible, e.g. 1 Kg into a Grams category = 1 g).
3. Void guard dead end (`_assert_stock_allows_void` counts written-off pieces too); no correction path.
4. Valuables can be written off / moved by Counter Staff with only a reason (control decision).
5. UTC vs IST business date (`func.date(UTC ts)` vs IST `on`; `assert_txn_date_open(date.today())` uses
   server date).

**P2**
1. Tagging over-count race (no source lock).
2. Payment race (no lock; last write wins on receipt number); concurrent approvals.
3. Open Sale state race (back / write-off vs sell).
4. Pending Tagging has no start date / close-out (badge 50 from historical donations).
5. Migration re-grants Stores module to users on every startup (cannot revoke).
6. Committee has Hundi write; a committee-recorded count can get stuck at 1/2.
7. Free-text single auctions can auction gold outside stock.
8. Auction receipt numbers not unique-constrained.

**P3:** 43/49 static server messages untranslated; `unsold_count` not reverted on void; `change_price`
unlocked; category / location audits lack before/after; donor / buyer mobile visible to all Stores readers.

---

## D. Financial and stock reconciliation

Stock side consistent: Received = In Store + In Auction + In Open Sale + Sold + Written Off; Stock Report
replay handles reject / re-record (no movements) and void (received back or sale cancelled).

| Source | Lot auction | Single auction | Open Sale | Hundi |
|---|---|---|---|---|
| Record | `AuctionSale` (paid_at, mode, AUCR) | `Auction` (paid_at, mode, AUCR) | `OpenSale` (sold_at, mode, OSR) | lines cash / valuables |
| Daily Closing | current_amount, auction_date, **UPI**, unpaid incl. | same | sold_at UTC, mode ✅ | **all lines as cash** |
| Daily Cash Coll. / Receipt Reg. / Payment Mode | **missing** | **missing** | ✅ | counted_amount as cash |
| Dashboard | created_at, Completed | same | ✅ | – |
| Stock Report Realised | approval date, sold_amount | n/a | ✅ | n/a |

No outstanding-payments view besides the auction list's Partially Paid status.

---

## E. Permissions and audit

- Stores read: module in `user.modules` (Admin bypass). Stores write: Counter Staff (+ Admin).
- Explicit-role endpoints: `committee_only` (Open Sale price, Admin excluded); `RequireRole("Counter Staff")`
  (sell, payments, write-off); `RequireRole("Committee")` (verify / reject manual, auction, hundi — Admin
  admitted); `RequireRole("Counter Staff","Committee")` (stock check); `require_admin` (locations,
  category settings, cancel use, void, edit, resubmit).
- Frontend gates match the server for Stores screens. Mismatch with documentation: Committee can record
  hundi / deposit / custody.
- Maker-checker (username): hundi, auction results, manual entries. Not covered: write-off, move,
  consumable use, Open Sale sale (single-actor).
- Audit: `log_action` on every write; `StockMovement` per piece; auction history JSON with admin-edit
  diffs. Missing before/after for category / location edits; no piece correction history.

---

## F. Questions requiring temple / user decisions

1. Daily Closing rules (cash lines only; payments by paid date and mode) — answered in Phase 2A Rule 1.
2. Business day — answered in Phase 2A Rule 2 (IST).
3. Pending Tagging for old donations: tagging start date, "close as not tracked" action, or both?
4. Who can write off / move gold and silver — Counter with reason, or Committee approval / two persons?
5. Should Admin keep the power to approve auction results and verify manual entries?
6. Should Committee members record hundi / deposits / custody, or only approve?
7. Foreign Currency / Jewellery hundi lines: tagged pieces, money, or excluded from tagging?
8. Corrections with history (piece weight / purity / value / donor / category; donation quantity / unit) —
   allowed, and who approves?
9. Missing / found pieces: Missing status? Restore a written-off piece if found?
10. Units: lock donation Unit to the category unit, or support conversion?
11. Duplicate categories: merge, and match names case-insensitively?

---

## G. Recommended next steps (not executed)

1. Decide financial rules → fix Daily Closing heads; add lot sales to collection reports.
2. Lock donation Unit to the category.
3. Fix void-guard dead end; decide correction path.
4. Row locks on payments, tagging, Open Sale back / write-off / price; disable submit while saving.
5. Decide Pending Tagging, valuables write-off, Committee hundi write, foreign currency.
6. Make the migration's Stores grant one-time.
7. Two-copy startup test on staging; confirm production timezone.
8. Translate server messages.

---

## H. Evidence and limitations

**Inspected:** backend `routers/stores.py`, `consumables.py`, `open_sale.py`, `auction_lots.py`,
`stock_report.py`, `misc.py` (hundi and auctions), `daily_closing.py`, `reports.py`, `dashboard.py`,
`donations.py`, `donation_master.py`, `security.py`, `helpers.py`, `migrate.py`, `models.py`; frontend
`stores/*.jsx`, `Hundi.jsx`, `Donations.jsx`, `access.js`, `AdminLayout.jsx`, `LotAuction.jsx`, `OpenSale.jsx`.

**Executed:** 60 unit tests in 7 Stores-related files (all pass, in-memory SQLite); i18n audit; server-message
dictionary check; read-only live queries (Daily Closing heads for 15 Oct 2026, hundi lines and auction
payment modes behind them); local server timezone (IST).

**Not verified:** production timezone, concurrency under load, two-copy migration, browser UI for the
issues, report rendering, `Auction.jsx` payment double-submit guard.
