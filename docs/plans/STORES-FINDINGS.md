# Stores & Inventory — findings & use cases (2026-11-15) — NOTHING CHANGED YET

Checked on the test copy (psbt_check):
- Code review of all Stores routers: `stores.py`, `stores_receive.py`, `stores_issue.py`, `stores_kits.py`,
  `stores_day.py`, `stores_purchase.py`, `stores_valuables.py`, `stock_report.py`, `consumables.py`,
  `open_sale.py`, `waste.py`.
- Code review of the 18 Stores screens.
- About 20 API probes across roles.

The client requirement has only the heading "Asset & Inventory Management", so the scope is ours to set for a
small / mid temple.

## How the store works today (one line per step)
| # | Step | Who | Record |
|---|---|---|---|
| 1 | Devotee gives goods at the counter (saree, plate, oil, gold…) | Counter Staff | Donation receipt RCPT-… (Material) |
| 2 | Goods reach the store and are counted against the receipt; fewer → shortage SHT-… (Committee closes) | Stores Officer | Store receipt |
| 3a | **Tagged** goods (cloth, utensils, gold, silver): one Tag ID per piece, sticker, shelf | Stores Officer / Counter | Stock item PAN-00001 … + history |
| 3b | **Quantity** goods (rice, oil, ghee, flowers): only a running balance | — | received − used |
| 4 | Stock with no receipt (opening balance, old stock, purchase) | Stores Officer / Counter enters, Committee verifies | Manual entry MSE-… |
| 5 | Lend pieces for alankaram / festival and take them back | Stores Officer | Issue slip ISS-… (Festival Kit = saved set) |
| 6 | Use consumables (oil for deepam, rice for annadanam) | Counter / Stores Officer | Use USE-… + issue slip print |
| 7 | Buy consumables when low: request → Committee approves → receive with bill | Stores Officer → Committee | Purchase request PR-… |
| 8 | Physical check per shelf; not found → Missing → found, or Committee approves "lost" | Stores Officer → Committee | Check CHK-…, missing case |
| 9 | Sell pieces: auction from stock (done 2026-11-15); unsold → Committee prices → Open Sale at the counter | Counter / Committee | AUC-…, OSR-… |
| 10 | Damaged piece → write off | Counter / Stores Officer (alone) | history line |
| 11 | End of day: Stores Officer signs off the day (snapshot, locks nothing) | Stores Officer | Stores day closing |
| 12 | Gold / silver statement for the auditors (grams × day's rate) | read only | Valuables Statement |
| — | Scrap / waste sold to vendors — **not linked to Stores** | Counter → Committee verifies | WMS-… |

## Use cases
U1 Material donations counted into the store. U2 Hundi gold / silver into custody. U3 Tag IDs and stickers.
U4 Opening / old stock. U5 Shelves and moves. U6 Lend and return. U7 Daily consumable use. U8 Buy when low.
U9 Physical check, missing, lost. U10 Auction / Open Sale. U11 Damaged / write off. U12 Day sign-off.
U13 Gold / silver statement. U14 Scrap sales.

## Problems (✔ = proven by an API probe on the test copy)
**Valuables / money**
- **S1 ✔ One person writes off any piece, gold included.** The "lost" path needs Committee approval
  (`stores_issue.py`), but "write off" (`stores.py:1164`) does not. Probes: Counter Staff wrote off UTN-00906;
  Stores Officer wrote off a 10 g gold chain. Both returned 200.
- **S2 ✔ Gold weight and value can be cut by one person.** The Stores Officer "corrected" a 10 g 22K chain to
  9 g 18K with value ₹0 (`stores.py:1020`). Only raising the weight above the receipt is blocked.
- **S3 ✔ Counter Staff can write off a priced Open Sale piece** instead of selling it. No receipt, no money.
- **S4 ✔ Open Sale UTR not checked:** "12" was accepted. **Waste sale UTR not checked:** a donation's UTR was
  accepted. `assert_utr` does not look at these two tables.
- **S5 ✔ A rejected waste sale still counts in Daily Closing.** "Other Material Sales" was unchanged after
  the Committee rejected a ₹200 sale.
- **S6 ✔ Waste void needs no reason and has no closed-day check.** Voiding a verified sale changes a closed
  day's totals.
- **S7 Open Sale is dated in UTC:** `date.today()`, `sold_at` = DB `now()`, and `func.date(sold_at)` in
  Daily Closing and reports. A 1 AM IST sale lands on yesterday. Open Sale has no void or refund.
- **S8 Lent gold / silver comes back with no weight check.** "Damaged" returns go back In Store as if good.
- **S9 An issued piece that never comes back has no path to "lost".** Stock check skips Issued pieces, and
  write-off refuses them.
- **S10 Valuables Statement counts Missing pieces in the closing grams.** Metal is decided by the category
  *name*, so "German Silver" would be valued as silver. A weight correction rewrites past months.

**Data integrity**
- **S11 ✔ Material quantity at the counter is not checked:**
  - −2 utensils accepted.
  - 2.5 utensils accepted (the store can then never finish tagging it).
  - **"500 ml" of oil was added to the balance as 500 Liters.** The unit is free text and is ignored.
- **S12 ✔ A receipt can be voided after the store counted it in (before tagging).** The goods sit in the store
  with no live record.
- **S13 ✔ Stock check with no list marks everything Missing.** The stale-list guard is skipped when
  `listed_ids` is empty; CHK-0001 marked UTN-00905 Missing.
- **S14 Consumables:**
  - `date.today()` (UTC): a use at 2 AM IST is refused as "future".
  - The start date can be moved by the Stores Officer alone and silently changes balances.
  - A back-dated use is checked against today's balance, not that day's.
  - There is no physical count for rice, oil and the like.
- **S15 Stores day closing locks nothing.** Back-dated uses still land in a closed day (by design today;
  only marked "changed after closing").
- **S16 Purchase:**
  - The received quantity is not capped (10 kg approved, 100 kg received → all verified stock).
  - With no approximate cost there is no budget check.
  - Duplicate bill numbers are allowed.
  - The over-budget review can only "accept".
  - The money spent appears in no report.
- **S17 Two people tagging the same receipt at once can over-tag** (no row lock).
- **S18 Hundi lines counted by value only can be tagged into any number of pieces.**
- **S19 Locations:**
  - A location can be renamed to an existing name; hundi custody finds its location by name.
  - A double "receive" click gives a 500 error.
  - The location on a manual entry is ignored at tagging.
- **S20 UTC dates** in tagging (`received_on`), manual-entry ledger dates, and the donation closed-day check.

**Usability**
- **S21 Roles are mixed:**
  - Counter Staff can write off but cannot correct.
  - The Missing Items banner says Counter Staff can mark found, but the server says Stores Officer only.
- **S22 Many steps for a small temple:**
  - receive / shortage / "receive the rest"
  - Awaiting Placement
  - hundi value-only lines
  - kits
  - day closing
  - over-budget review
- **S23 Waste sales** have two names on screen ("Other Material Sales" / "Other Sales"), and their API takes an
  untyped `dict`.

**Checked and fine:**
- Tag IDs are never reused.
- Committee checks are never done by the maker (manual entry, shortage, lost, purchase).
- Consumable use can never exceed the balance.
- Return twice or more than issued is refused.
- Issued / In Auction pieces cannot be sold.
- Kits deduct once.
- Open Sale price (Committee) and collection (Counter) are always different people.

## Questions → suggested answers
- Q1 Write-off?
  - Suggested: **always a request, with a reason, approved by one Committee member** (never the requester),
    like "lost".
  - Counter Staff cannot write off. A priced Open Sale piece goes back to store first.
- Q2 Does the client's temple have a separate Stores Officer?
  - If yes: **Stores work is the Stores Officer's**: tag, place, move, consumable use. Counter Staff only
    records donations and sells.
  - If no: Counter Staff keeps tag / place / move / use, but never write-off or correction.
- Q3 Gold / silver correction?
  - Suggested: **lowering weight, purity or value of gold / silver needs Committee approval**.
  - Description and size stay direct, with a reason.
- Q4 Void after the store counted it?
  - Suggested: **refused**. Message: "the store has received it — ask the Stores Officer". Only the
    Administrator can undo the store count first.
- Q5 Material quantity and unit?
  - Suggested: **quantity > 0**, and whole numbers for pieces (Nos).
  - **The unit is fixed by the category** (no typing); ml → L and g → kg are converted on save.
- Q6 Open Sale?
  - Suggested: **one UTR rule** and **IST dates**.
  - **Administrator void with a reason** before the day is closed; the piece goes back to Open Sale.
- Q7 Waste (Other) sales?
  - Suggested: Rejected / Void are **not money**.
  - Void needs a reason and an open day.
  - One UTR rule.
  - Payment time is now for Counter Staff (like Donations).
- Q8 Lending gold / silver?
  - Suggested: **weigh it out and weigh it back**. A difference over 0.01 g, or "Damaged", opens a case for
    the Committee.
  - Pieces past their return date can be reported lost (Committee approves).
- Q9 Stock check?
  - Suggested: always the full list (the server builds it).
  - Add a **monthly consumables count**; a shortage needs Committee approval.
- Q10 Stores day closing?
  - Suggested: **lock the day**: after sign-off, entries dated that day are refused; the Administrator
    reopens with a reason.
  - Or keep it as a snapshot only — your call.
- Q11 Purchase?
  - Suggested: received quantity ≤ approved; approximate cost required; a duplicate bill number is refused;
    the review can be "Accept" or "Query".
  - Add a "Stores purchases" line to the Accountant's reports.
- Q12 Consumables start date? → Administrator only, and locked once any entry exists.
- Q13 Simplify for a small temple? → Which of these does the client actually use?
  - Receive / shortage step
  - Awaiting Placement
  - Festival Kits
  - Stores Day Closing
  - Valuables Statement
  - Purchase over-budget review

  The ones not used can be switched off in Settings rather than deleted.

## Screen trim — decisions (2026-11-15, user)
| # | Screen / step | Decision |
|---|---|---|
| 1 | Gold & Silver Rate (Donations menu) | **Remove**: no daily rate; gold / silver recorded by **grams + description**, **purity optional** (Not known by default · 24K/22K/18K · silver 999/925 — picked only when a hallmark is readable), **no ₹ value** (user 2026-11-15) |
| 2 | Valuables Statement | **Remove** |
| 3 | Stores Day Closing | **Keep as a history only** — the store's own day record of what came in / went out / was used; never locks. Counter Daily Closing stays money only |
| 4 | Festival Kits | **Remove** (user: not needed) |
| 5 | Deity-Used Items | **Merge into Stock Register** as a filter — the user will explain the use case before it is built |
| 6 | Stores Overview | **Keep, trimmed** to today's to-dos |
| 7 | Purchase Requests | **Remove completely** everywhere (API, screen, menu, alerts, badges, reports) — not asked by the client |
| 8–16 | Pending Tagging, Manual Entries, Stock Register + Item Tracker, Consumables, Issue & Return, Unsold / Open Sale, Stock Check + Missing, Stock Report, Store Locations | **Keep** (fix the S-problems on them) |
| 17 | Receive at store (separate count + shortage) | **Merge into tagging** |
| 18 | Awaiting Placement | **Remove** — shelf required when tagging |
Old records of removed screens stay in the database (hidden, never deleted).

## Store use case — decisions (2026-11-15, user: "yes go with your suggestions on all three")
- **Source on every item: Donated or Bought.** New "Add bought items" (Stores Officer): item, quantity, shop, bill no.,
  bill date, shelf, **optional bill amount** (shown as purchased value in the Stock Report; never counter cash / Daily
  Closing). **No Committee verification** — the bill no. is the proof. Donated / Bought filter in Stock Register,
  Stock Report, Consumables. Opening / old stock stays in Manual Entries (Committee verifies, go-live only).
- **Take out (Issue):** to whom (poojari list or typed), reason; return-by date optional.
- **Close each line:** Returned (back on its shelf, marked **Used** with the history) · **Kept by poojari** (leaves
  stock, reason kept — allowed for **any non-gold/silver** item) · Damaged (→ write-off request, Committee).
  Gold / silver: only Returned or reported lost.
- **"Deity-Used" becomes "Used"** — Yes/No filter in Stock Register; no forced "used first" in auctions, only a
  "Used" badge in the auction picker.
- **Tagging by value (suggested, Donation Master setting):** gold, silver, vessels / lamps Tagged; ordinary cloth
  Quantity (counted); silk sarees a separate Tagged category only if sold / auctioned one by one — to confirm with
  the client. Auction from stock works on tagged pieces only.

## Built — part 1 (2026-11-15): removals + Bought items API
- **Gold & Silver Rate removed:**
  - The screen, menu, `/api/metal-rates` and the daily-rate check are all gone.
  - Counter and hundi gold / silver are kept by **grams + description**, with **no ₹ value**.
  - Purity is optional ("Not known" by default, else from the list).
  - Hundi gold / silver lines need grams > 0 instead of a ₹ value.
  - Tagging shows a purity list and no value box for gold / silver.
  - Receipts made before this keep the rate and value they were saved with.
- **Valuables Statement, Festival Kits, Purchase Requests removed:** screens, menu, routes, API routers, sidebar
  badges, Overview tiles and the Consumables "Raise request" button. Their tables and old records stay.
- **Old Purchase Request bills move onto the stock entry they made** (startup data fix), so past purchased ₹ stay
  in Consumables.
- **Add Bought Items API:** `POST /api/stores/bought` (Stores Officer / Administrator).
  - Shop, bill no., bill date and an optional amount.
  - Counts at once, with no Committee step.
  - The same item on the same shop bill is refused.
  - Manual entries can no longer use the "Temple purchase" source.
- **Tests:**
  - `test_gold_silver.py` replaces `test_metal_rates.py`.
  - `test_store_extras.py` gains a Bought class; its Purchase / Kits / Valuables classes are removed.
  - `test_consumables_source_split.py` and `test_deity_used_items.py` were updated.
- **Probes and browser checks:**
  - Gold with no rate is saved with "Not known" purity; a wrong purity gets a 422.
  - A hundi with 10 g of gold is accepted; 0 g gets a 422.
  - The removed APIs return 404.
  - Bought ghee: 201, a duplicate gets a 409, Counter Staff get a 403, and the balance and ₹ update.
  - No role's menu shows the removed screens.

## Built — part 2 (2026-11-15): the store flow
- **Bought Items screen** (Stores › Receive):
  - The Stores Officer / Administrator adds item, quantity, shop, bill no. and date, plus an optional ₹.
  - It counts at once. Tagged items open tagging right away.
  - Manual Entries no longer offers "Temple purchase" and no longer lists bought entries.
- **Receive merged into tagging:** every receipt / hundi custody is tagged straight away, and the "To receive"
  tab is gone. When fewer pieces arrived, **"Fewer arrived"** on the row records how many came (never fewer than
  already tagged) with a reason. That opens the usual shortage, which the Committee closes. Old store counts are
  still honoured.
- **Awaiting Placement removed for new pieces:** a shelf is required at tagging. Pieces already waiting can
  still be placed, and their tile shows only while any are left.
- **Issue & Return:**
  - The return date is optional (blank = never overdue), and "Nithya pooja" is added to the purposes.
  - Each piece closes as **Back — good / Back — damaged** (back on its shelf, marked **Used** with what it was
    used for) or **Kept by poojari**: it leaves stock with the reason, as the new status "Kept by Poojari".
  - Kept by poojari is never allowed for gold / silver.
  - The Stock Report and Stores Day Closing count it as out, and the register still balances.
- **Deity-Used → Used:**
  - The separate screen / tab is gone; the old link opens the register filtered on Used.
  - Every return marks the piece Used.
  - There is no forced "used first" order in auction or unsold lists, only the badge.
- **Stock Register:** a **Source** filter (Donated / Bought / Opening & old stock) and a **Used** filter. A
  bought piece shows "Bought".
- **Stores Overview:** "To receive" is gone; shortages show on the Pending Tagging tile.
- **Stores Day Closing:** kept as the store's daily history, already never locking. Unchanged.
- **Tests:**
  - `test_store_receive.py` updated for the merge.
  - `test_placement.py`: tagging without a shelf is refused, and legacy waiting pieces still place.
  - `test_issue_missing.py`: a new KeptAndUsed class.
  - `test_deity_used_items.py`: the Used rules.
  - `test_store_extras.py`: the origin filter.
- **Checks:**
  - Full suite: 520 OK.
  - Browser walk as the Stores Officer: all pass.
    - Bought ghee is saved and counted with ₹1,800.
    - "Fewer arrived" 2 of 3 opens SHT-0001.
    - A plate kept by the poojari leaves stock; the other comes back marked Used.
    - The Source / Used filters work.
    - The register balances, with Kept counted.
  - Layout sweep: clean apart from ID placeholders, which stay as codes by design.

## Built — part 3 (2026-11-15): fixes on the kept screens
- **S1/S3 Write-off needs the Committee:**
  - "Ask to write off" is for the Stores Officer / Administrator only.
  - The piece becomes **Write-off Requested** and cannot be issued, auctioned or sold meanwhile.
  - It shows in Missing Items as "Damaged". One Committee member approves (Written Off) or rejects (back In
    Store); the person who asked can do neither.
  - Counter Staff can no longer write off. Open Sale has no "Mark damaged" (the Committee takes the piece back to
    store first).
- **S11 Goods at the counter:**
  - The quantity must be > 0 and ≤ 1,000,000.
  - Pieces are whole numbers.
  - **The unit is the category's own** (a read-only box on the form; a typed "ml" is ignored).
- **S12:** a receipt can't be voided once the store has recorded its goods ("Fewer arrived" / an old store count).
  The wrong "write them off first, then void" message is fixed.
- **S4 One UTR rule** on Open Sale and Other (scrap) sales. `assert_utr` now also checks those two tables.
- **Scrap sales:**
  - The payment mode must be Cash / Online.
  - Counter Staff's sale is recorded as paid now; only the Administrator enters an earlier time.
  - A void needs a reason (kept) and an open day.
- **S5 reversed after review:** a rejected scrap sale **stays in Daily Closing**. The vendor paid, so the cash is
  in the drawer; the Administrator voids it with a reason if it should not count.
- **S7:** Open Sale's closed-day check and receipt year use the IST day. Daily Closing still groups it the same way
  as every other module (see the open item below).
- **S13:** a stock check must send the list it was checked against; otherwise 422 and nothing is marked Missing.
- **S14:** the consumables start date is for the Administrator only, and fixed once any use is recorded. Consumables
  "today" is the IST day. Tagged `received_on` uses IST.
- **S21:** the Missing Items banner now names the right roles.
- **Tests:**
  - `test_stores_money_rules.py` (new): scrap mode / UTR / paid time / void, and the stock-check list.
  - WriteOffRequest class in `test_issue_missing.py`.
  - Goods quantity / unit / void in `test_donations_rules.py`.
  - Old write-off, Open Sale UTR and start-date tests changed to the new rules.
- **Checks:**
  - Full suite: 529 OK.
  - The original API probes are all refused or corrected now.
  - Browser:
    - The Committee approves a damaged write-off.
    - Counter Staff has no write-off / damage buttons.
    - The goods unit is read-only.
  - Layout sweep: clean.

## Still open (not built — for a later decision) — all built below, 2026-11-15
- ~~App-wide UTC day~~ — **fixed 2026-11-15**, see "Daily Closing — the IST day" below.
- **Q3:** lowering a gold / silver piece's weight or purity has no Committee step (traced in history only).
- **Q8:** no weight check when lent gold / silver comes back.
- **S17:** no row lock when tagging the same receipt twice at once.
- **S18:** hundi value-only lines can be tagged into any number of pieces.
- **S19:** a location can be renamed to an existing name.
- **Consumables:** no physical count.
- **Stores Day Closing:** counts "Kept by poojari" inside its written-off figure.

## Daily Closing — the IST day (2026-11-15, user: "go ahead with the daily closing IST fix")
**Problem:**
- The database runs on UTC: `created_at`, `sold_at` and audit `ts` are UTC.
- `func.date(created_at)` put every bill made between 00:00 and 05:30 IST on the previous day, in Daily Closing,
  reports, the dashboard, analytics and the "today" lists.
- `coalesce(paid_at, created_at)` mixed IST (`paid_at` of annadanam / other sales) with UTC.

**Fix** (`backend/app/helpers.py`):
- `ist_day(col)` gives the IST calendar day of a UTC timestamp in SQL (Postgres `DATE(col + INTERVAL '330 minutes')`,
  SQLite `DATE(col, '+330 minutes')`).
- `ist_paid_day(paid, created)` uses the IST `paid_at`, else the UTC `created_at` shifted.
- `ist_date_of(dt)` is the same in Python.

**Used in:** `daily_closing.py`, `reports.py` (`_stamp` and every collection report), `dashboard.py`, `analytics.py`,
`bookings.py` and `donations.py` (lists by day, stats), `misc.py` (annadanam stats, annadanam void guard),
`waste.py` (stats, void guard).

**Left alone:**
- Plain date columns (`scheduled_date`, `collected_on`, `auction_date`, `donated_on`) were already right.
- Auction money keeps `auction_receipts()`.
- Weekly / monthly analytics buckets still use the raw timestamp (an edge only at midnight of a week / month boundary).

**Checks:**
- `tests/test_ist_day.py`: a bill at 01:30 IST lands on its IST day in Daily Closing and reports; an IST `paid_at`
  is not shifted twice.
- Full suite: 533 OK.
- On the test Postgres, a donation at 01:30 IST on 13 Nov showed in the 13 Nov closing and reports (not the 12th);
  every changed endpoint returned 200.

**Deploy note:** days already closed in production keep their saved totals. If a closed day had bills between 00:00
and 05:30 IST, its live figures now differ from what was saved (those bills move to the correct day). See the SQL in
the hand-over to count them first.

## Built — open items (2026-11-15, user: "go ahead with the remaining stores open items")
1. **Q3 Gold / silver correction:** a lower weight or another purity becomes a **"Change requested"** case (kind
   Correction) in Missing Items. One Committee member (never the one who asked) approves (applied) or rejects
   (unchanged). Description / size and a higher weight (within the receipt) still apply at once. The item page shows
   "Waiting for the committee".
2. **Q8 Weighing on return:**
   - Lent gold / silver must be weighed when it comes back ("Weight now (g)").
   - Off by more than 0.01 g → a **Weight** case for the Committee. The piece is back in store either way; the new
     weight is saved only on approval.
3. **S17:** the receipt / hundi / manual entry row is locked while tagging, so two people can't over-tag it together.
4. **S18:** a hundi line counted only by value is tagged once (all its pieces together).
5. **S19 Locations:**
   - No renaming onto an existing name.
   - A rename carries over to hundi custody.
   - No deactivating while pieces of that location are Issued, Missing or Write-off Requested.
6. **Consumables physical count:** a "Count stock" button (Stores Officer / Administrator).
   - Matches → noted.
   - Short → a "Stock count shortage" use **Pending approval** (not in the balance) until one Committee member
     approves / rejects it on the Consumables screen.
   - Extra → a manual entry (source Other) for the usual Committee verification.
7. **Stores Day Closing:** "Kept by poojari" is its own figure (only on days that had one, so older signed closings
   stay unchanged).

**Tests:**
- `test_gold_silver.py`: correction request / approve / reject.
- `test_issue_missing.py`: ReturnWeighing, and the day-closing kept figure.
- `test_store_receive.py`: the value line is tagged once.
- `test_stores.py`: location rename / deactivate.
- `test_consumables.py`: count matches / short / extra, approve / reject, roles.
- Existing returns now weigh silver back.
- Full suite: 540 OK.

**Checks on the test Postgres:** silver 20 g → 18 g waited, then was applied on Committee approval (403 for the asker);
return without weighing gave 422; 17.5 g opened a Weight case; an oil count of 2 short waited, then the balance went
520 → 518 on approval; renaming to an existing name gave 409. Browser: the Committee sees the case with Approve /
Reject; Consumables has Count and the waiting banner; the item page shows the pending change.

## Decision log — 2026-11-16: Bought Items merged into Manual Entries; Stock Register redesign

**Manual Entries (user decision: "Option A, stores officer and admin only"):**
- One screen. The source "Bought from a shop" (stored as `Temple purchase`) is the first choice; shop name, bill no.,
  bill date and bill amount are all optional.
- **With a bill no.** → counts at once (the bill is the proof). **Without a bill**, and every other source → one
  Committee member verifies it (never the maker).
- Entry by **Stores Officer + Administrator only** (Counter Staff no longer).
- The Bought Items screen and `POST /api/stores/bought` are removed; `/admin/stores/bought` redirects to Manual Entries
  filtered on Bought. The same item on the same bill (and shop) is still refused (409).

**Stock Register (user: "yes go ahead with all"):**
1. Tabs **In hand** (In Store, Issued, In Auction, In Open Sale, Missing, Write-off Requested) and **Gone out** (Sold,
   Written Off, Kept by Poojari); the chips show only that tab's statuses. A donation link (`?q=DON-…`) shows its
   pieces wherever they are.
2. **Came from** with its proof: Donated · donor · receipt · date / Hundi · count / Bought · shop · bill / Opening or
   old stock · entry · verified by (`came_from` on each row).
3. **Where now:** shelf, "With X · ISS-… · return by", "In auction AUC-…", "Last at … · case", "Sold in AUC-…".
4. One **Value** column: the sold price once sold, otherwise the estimate; "—" when there is none.
5. The filter bar fits on one line with Apply and Clear at the end; search also finds a bill no. or shop.
6. **By item** (`GET /api/stores/items/by-type`): per item type, In store / Issued / In auction-sale / Missing /
   In hand (+ grams for gold and silver) / Gone out; a row opens that item's pieces.
7. Row actions: 👁 history stays; Move / Issue / Ask to write off / Place are in a "⋯" menu (only those the role may do).

**Tests:** `test_store_extras.py`: Bought class moved onto Manual Entries, without-a-bill verification, role guard,
bill fields dropped for other sources, In hand / Gone out, Came from, By item, bill search. `test_stores.py` manual
entry made by the Stores Officer. Full suite: 548 OK.
**Browser (test copy):** merge 8/8; register 87/87 checks across Administrator, Stores Officer, Counter Staff,
Accountant, Committee (Poojari has no access) at 1366 and 390 wide.
