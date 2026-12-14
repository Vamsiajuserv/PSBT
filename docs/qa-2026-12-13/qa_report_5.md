# QA report 5: Stores, tagged pieces (General Stock)

Tester N=5. The API was on the copy DB (127.0.0.1:8199) and the frontend at 127.0.0.1:5199. I tested at 1366×900 and 390×844, in English and in Telugu.
Screenshots are in `scratchpad/pw/qa5_*.png`. The API helper is `scratchpad/qa5/api.sh`.

**Copy DB timezone (environment only, not reported as a bug).** The copy Postgres runs in Asia/Kolkata, so `server_default=func.now()` columns on new rows are 5h30m ahead. Examples: `stock_movements.at`, `issue_slips.issued_at`, `created_at`, and a tz-aware `verified_at`. So item history shows "05:39 AM" for actions done at 00:09 IST, and "Issued today" / "Returned today" are skewed. Older live rows (missing_cases id 3, 4) have `reported_at` (naive UTC) equal to `stock_movements.at`, which proves the live DB is UTC. The code is right for a UTC server, so this is a test-setup artefact.

---

## 1. Checklist

### Roles and access (all 6 logins)
- PASS: sidebar per role. The Store Manager sees a flat Stores menu. Committee and Accountant see the Stores group. Counter sees only Stock Register and Sales from Stock. Poojari sees nothing of Stores.
- PASS: routes by URL.
  - Counter is sent away from pending, manual, locations, issue and missing (to /admin/counter). It can open register, item, unsold and sold.
  - Poojari is sent to my-poojas from every Stores route.
  - Accountant and Committee are sent away from locations.
  - Admin opens everything.
- PASS: backend refusals.
  - tag, move, write-off, correct, deity-used, place, issue, return, found and manual create give 403 for Counter, Accountant, Committee and Poojari.
  - Location create/edit gives 403 for everyone except the Administrator, including the Store Manager.
  - Approve/verify gives 403 for the Store Manager.
  - Poojari GET /stores/items gives 403.
- PASS: buttons hidden for view-only roles. Counter's register has no tick boxes, actions or Issue. Committee gets the approve/verify buttons only on rows addressed to its member.

### Purchased Items (/admin/stores/manual, /admin/stores/bought redirects here)
- PASS: bought with a bill no. counts at once (Verified, by the recorder).
- PASS: duplicate bill check (same category + bill + shop, case-insensitive) gives 409.
- PASS: refusals.
  - No bill no. or opening stock without a member gives 422.
  - Decimal count for pieces gives 422.
  - No location or an inactive location gives 422.
  - Future bill date gives 422.
  - Bill date more than 30 days back gives 422.
  - Reason of spaces only gives 422.
  - Bad source gives 422.
  - Bad mobile gives 422.
  - A money category gives 422.
- FAIL (→5-15): a purchase without a bill no. drops the bill date the user entered.
- FAIL (→5-5): a purchased piece's value is not taken from the bill amount.
- PASS: verification rules.
  - The chosen member only (other member gives 403).
  - The Admin can act on behalf ("QA Admin on behalf of Committee Member 1").
  - Double verify gives 409.
  - A reject reason under 5 characters gives 422.
  - The bell alert goes only to the chosen member's logins plus the Admin. A rejection alerts the Store Manager and the Admin.
- FAIL (→5-1): verify and reject sent at the same moment both succeed.
- FAIL (→5-16, Low): alert text says "Open Manual Entries". The list shows the login "qa_stores" instead of the staff name.
- UI: the Committee sees an empty Actions column on verified rows (part of 5-20).

### Donation Items (/admin/stores/pending), tagging, stickers
- PASS: count tagging.
  - Over the received count gives 422.
  - No location gives 422.
  - pieces=0 gives 422.
- PASS: gold/silver tagging.
  - A bundle gives 422.
  - No weight gives 422.
  - Over the grams left gives 422.
- PASS: tag ID formats. Running PAN-00054…58, SLV-00004/5, UTN-00026. Parts are PAN-00054/1…/5 and are never reused.
- PASS: receipt value per piece (₹1000 ÷ 4 = ₹250). A different value with no reason is refused on screen ("Row 1: …") and by the server. With a reason it is saved, plus a "Value set" line in the history.
- PASS: double-click on "Tag 4 piece(s)" creates 4 pieces only.
- PASS: the sticker sheet shows each ID, description, donor, DON/RCPT, date and location. A bundle sticker says "Bundle · N pieces".
- PASS: "Tag later" toast. The list reloads when the sticker sheet closes.
- FAIL (→5-2): after a lower gold/silver weight is approved, its source comes back to "To tag".
- UI (→5-20): bulk "Value ₹" placeholder shows the category default (500) instead of the receipt value (250). The placeholder text and "Apply to all rows" are clipped or wrapped.
- NOT TESTED: hundi custody tagging and the "Fewer arrived" shortage (hundi flows belong to another tester). Code reviewed only.

### Stock Register General Stock (/admin/stores/register)
- PASS: chip counts add up: In hand 73 = 30+8+25+10+0, Gone out 29 = 21+6+2, All = sum. The "Register balances" check holds after bundle splits, merges, kept pieces and write-offs (10 tagged = 7+1+2).
- PASS: chips filter the list. Write-off Requested shows only when it is above 0.
- PASS: filters.
  - Search works by tag, donor, DON code (DON-0002845 → 4), bill no. (QA5-B1 → bundle and parts) and receipt.
  - Item type, location, source and deity filters work.
  - Apply/Clear work, the "Filtered by" line shows, and filters stay in the URL.
  - /admin/stores/deity-used redirects to ?deity_used=true.
- FAIL (→5-11): search treats `%` and `_` as wildcards.
- FAIL (→5-6): the "Came from" label disagrees with the Source filter for opening/other manual stock.
- PASS: pager "N entries (M pieces)" appears when bundles make the counts differ.
- PASS: row main button plus ⋯ menu. In Store shows Issue (Move and Write off in ⋯). Lent out shows none. An emptied bundle shows no Issue, Move or Write-off.
- FAIL (→5-8): the backend still moves an emptied bundle.
- PASS: Move refusals: same location gives 422, inactive gives 422, an Issued piece gives 409.
- PASS: Write-off refusals: an Issued piece gives 409, no member gives 422, 5 of 4 pieces gives 422, a short reason gives 422. A bundle write-off takes only the asked pieces (/2, /3).
- PASS: Print stickers stays disabled until pieces are ticked. Issue selected works.
- UI FAIL (→5-17): in Telugu at 1366 the "Write-off Requested" chip is clipped off-screen.
- PASS: phone 390, no sideways page scroll. The table scrolls inside its own box.

### Item page (/admin/stores/item/:tag)
- PASS: history, bundle badge "Bundle of 10 · 0 left" and the deity badge show.
- PASS: an encoded "/" tag (PAN-00054%2F1) and an unencoded one both open. A lower-case tag works. An unknown tag gives 404 "No item with ID NOPE-1".
- PASS: the correction dialog.
  - Nothing changed is refused.
  - A lower gold weight asks for a member, then shows "Waiting for the committee".
  - A second change gives 409.
  - A higher weight than received gives 422.
  - Sold or written-off pieces cannot be corrected.
- FAIL (→5-10, API only): a correction body without a field wipes that field.
- FAIL (→5-13): the page says "Donor: Manual — Temple purchase" and "Source: Manual · MSE-…" for a purchased piece.
- UI FAIL (→5-18): Telugu history transliterates system phrases and staff reasons.

### Gold/silver change approval and write-off approvals (Write-offs & Approvals)
- PASS: only the chosen member or the Admin on behalf can decide. The Store Manager gets 403. The other member gets 403 "Only Committee Member 1 … or the Administrator".
- PASS: approve applies the weight. Reject keeps it, with "Change rejected" in the history.
- PASS: rejecting a damaged write-off puts the pieces back into the bundle. Approving gives Written Off, with "on behalf of …" when the Admin decides.
- PASS: a second decision gives 409.
- PASS: alerts reach the member's logins plus the Admin. A rejection alerts the Store Manager and the Admin.
- PASS: Report lost (UI) asks for a reason and a member. Double-click sends once. The Committee approve (UI) gives Written Off.
- FAIL (→5-3): a piece with a pending weight change can be issued, and is then stuck on return.
- FAIL (→5-4): there is no way in the UI to make a piece Missing. I used the API's POST /stores/checks to test Found / Report lost.

### Items Lent Out (/admin/stores/issue)
- PASS: issue refusals.
  - Past return date gives 422.
  - Bundle 11 of 10 gives 422, 0 gives 422.
  - "Issued to" of spaces gives 422.
  - An emptied bundle gives 409.
  - A non-In-Store piece gives 409.
- PASS: partial bundle issue (6 of 10 → part /1).
- PASS: returns.
  - "Kept 2" plus Damaged returns 4 into the bundle and records the kept part (/4 Kept by Poojari).
  - Kept 6 of 6 is refused.
  - Kept with no note is refused.
  - A re-return gives 409.
  - Silver: no weight is refused, Kept is refused.
  - A different weight asks for a member and creates a Weight change. Double-click creates one case only.
- FAIL (→5-9): return date 9999-12-31 is accepted.
- FAIL (→5-12): a bundle line partly kept shows only "Damaged" on the slip. "Returned today" counts kept pieces.
- UI FAIL (→5-19): the weight box in the Return dialog is squeezed.
- NOT TESTED live: an overdue slip (cannot be created without a past date or DB writes). Code reviewed: `return_by < ist_today()`, OK.

### Store Locations (/admin/stores/locations)
- PASS: Admin add and rename.
  - A duplicate name (case/space-insensitive) gives 409.
  - Spaces only gives 422.
  - Over 120 characters gives 422. loc_type over 30 characters gives 422.
  - A Telugu name works.
  - Renaming to an existing name gives 409.
  - An unknown id gives 404.
- PASS: deactivate is refused with pieces on the shelf ("17 piece(s) are still kept here") and with pieces out ("7 piece(s) … out on issue").
- PASS: the Store Manager sees "View only" with no edit buttons.
- FAIL (→5-14): the "Pieces in store" link opens the register with a different count.
- UI: location codes wrap on the phone ("LOC-/0002"), part of 5-20.

### Unsold / Sold / Check / Deity-used
- PASS: /stores/check redirects to /missing and /stores/deity-used redirects to the register filter.
- FAIL (→5-7): Unsold lists an emptied bundle (0 left, ₹0).
- Sold and Open Sale were only looked at; they belong to the auction/open-sale tester.

### Double-submit and concurrency (backend)
- PASS: tag (locks the source row), issue (locks items), return (locks the slip), write-off, correct and approve/reject of cases (lock).
- FAIL (→5-1): manual verify/reject takes no lock.

---

## 2. Bugs

### 5-1 [Medium] Verify and reject of a stock entry can both succeed at once (no row lock)
- **Where:** Purchased Items. Backend `backend/app/routers/stores.py` `_pending_manual` (~line 1776) uses `db.get(ManualStockEntry, mid)` with no lock. Callers are `verify_manual` (1795) and `reject_manual` (1806).
- **Role(s):** Committee member and Administrator acting on their behalf.
- **Steps to reproduce:**
  1. Create MSE-0027 for member 5.
  2. At the same moment send `POST /stores/manual/31/verify` as qa_committee and `POST /stores/manual/31/reject {"reason":"QA5 race reject"}` as qa_admin.
- **Expected:** one succeeds and the other gets 409 "already verified/rejected".
- **Actual:** both return 200. The final row is Rejected. The audit log has both "Verified MSE-0027" and "Rejected MSE-0027 …", and both alerts were sent. An entry seen as Verified could also be tagged in between.
- **Fix:** in `_pending_manual`, load with `db.query(ManualStockEntry).filter(ManualStockEntry.id == mid).with_for_update().first()`. Add a test that the second decision on a decided entry gives 409. The existing sequential case already passes.

### 5-2 [High] Approving a lower gold/silver weight sends its source back to "To tag" with phantom grams
- **Where:** Donation Items and the Purchased Items "Tagged x / y" line. Backend `stores.py` `_progress` (365) adds up the pieces' *current* `weight_g`, and `apply_change` (1379) lowers `weight_g`.
- **Role(s):** Store Manager (sees the row), Committee (approves).
- **Steps to reproduce:**
  1. MSE-0016 Silver 50.5 g is tagged fully as SLV-00004 (30.25 g) and SLV-00005 (20.25 g).
  2. Correct SLV-00005 to 19.5 g with member 5. qa_committee approves case 8.
- **Expected:** the entry stays fully tagged. The 0.75 g loss is recorded on the piece only.
- **Actual:** `GET /stores/pending` lists MSE-0016 again with `{'needed': 50.5, 'done': 49.75, 'complete': False}`. Purchased Items shows "Tagged 49.75 / 50.5", and the sidebar badge goes up. "Tag now" would let staff create a 0.75 g silver piece that does not exist, which is fake valuables in the register. The same happens after a "Weight on return" approval, and for counter gold donations (Daily Closing then lists the receipt as untagged).
- **Evidence:** `scratchpad/pw/qa5_cm_0.png` (MSE-0016 "Tagged 49.75 / 50.5"); API output above.
- **Fix:** measure tagging progress on the weight at tagging time.
  - Option A: add `StockItem.tagged_weight_g`, set it at tagging, and have `_progress`, `_pending_donations`, `untagged_donations`, `_hundi_progress` and the correct-item over-received check add it up.
  - Option B: count `max(weight_g, weight before approved changes)`.
  - For old rows, fill the new column from the "Tagged" weight (equal to `weight_g` when there is no Corrected movement).
  - Add a test: approve a lower weight, then expect the source still complete and absent from `/pending`.

### 5-3 [Medium] A piece with a pending weight change can be issued, then cannot be returned at its real weight
- **Where:** `stores_issue.py` `create_slip` (178) does not check `open_change`. `return_items` (222 → `request_change` at 269) raises 409 when a change is already open.
- **Role(s):** Store Manager.
- **Steps to reproduce:**
  1. `PUT /stores/items/134/correct {"weight_g":19.5,…,"committee_member_id":5}` (pending).
  2. `POST /stores/issue {"ids":[134],…}` gives 201.
  3. `POST /stores/issue/16/return {"lines":[{"line_id":18,"condition":"Good","weight_g":19.0}],"committee_member_id":5}`.
- **Expected:** either issuing is refused while a change waits, or the return is recorded.
- **Actual:** 409 "A change to SLV-00005 is already waiting for the committee." The only way to close the slip is to type the old weight (20.25), which is false, or to wait for the committee.
- **Fix:** in `create_slip`, refuse pieces with an open change: `bad = [i.tag_id for i in items if open_change(db, i.id)]` → 409 "waiting for the committee — decide the change first". Alternatively, in `return_items` skip `request_change` when one is open and put the weighed value in the return note. Add a test for each refusal.

### 5-4 [Medium] There is no UI to mark a piece Missing, so the Missing flow cannot be reached (needs a client decision)
- **Where:**
  - `frontend/src/api/client.js:398` `recordCheck` is called by no page.
  - Backend `stock_report.py` `POST /stores/checks` still exists.
  - The Missing chip, "Missing now", Found and Report lost all assume pieces become Missing.
  - The tag drawer comment and screen copy (shared.jsx TagItemsDrawer, "one really missing is recorded in Stores › Missing Items") point to a place with no such action.
- **Role(s):** Store Manager.
- **Steps to reproduce:** look for any button that makes a piece Missing (register ⋯, item page, Write-offs & Approvals). There is none. I created case 11 only through `POST /stores/checks`.
- **Expected:** a piece not found can be reported Missing, then Found or written off as lost.
- **Actual:** the only option in the UI is "Ask to write off", which records kind Damaged. A lost piece is recorded as damaged.
- **Fix:** add "Report missing" to the register ⋯ menu for In Store / In Open Sale pieces. Back it with a small endpoint `POST /stores/items/{iid}/missing {reason}` that sets the status to MISSING and opens a `MissingCase` with `kind="Missing"`, reusing `take_pieces` for bundles. Otherwise, confirm with the client and remove the Missing chip, filter and copy. Needs tests (403 roles, 409 states).

### 5-5 [Medium] A purchased piece's value ignores the bill amount, and any value is accepted with no reason
- **Where:** `stores.py` `tag_items`: the value falls back to `c.default_value * r.pieces` (~978). `piece_value` (398) handles only donations. The frontend `TagItemsDrawer` `expectedOf` (shared.jsx) is null for Manual entries.
- **Role(s):** Store Manager.
- **Steps to reproduce:** MSE-0015, Cloth ×10, bill amount ₹5,000. Tag it as a bundle. `est_value` comes out ₹5,000, but only because the category default is ₹500 × 10. With a ₹20,000 bill it would still be ₹5,000. The tagger can also type any value (₹1 or ₹10,00,000) with no reason.
- **Expected:** the piece value defaults to bill_amount ÷ quantity. A different value needs a reason, as for donations.
- **Actual:** the category default is used, so Value-in-hand / Value by Location reports drift from what was paid.
- **Fix:** extend `piece_value(src)` to `ManualStockEntry` with `source == "Temple purchase"` and `bill_amount` set (bill_amount ÷ quantity, not for weight units). Drop the `body.source_type != "Manual"` guard in the `expected` loop. Return `piece_value` in `_source_summary` for Manual. Add tests.

### 5-6 [Low] "Came from" calls opening/other manual stock "Purchased item", but the Source filter calls it "Opening stock"
- **Where:** `frontend/src/pages/admin/stores/StockRegister.jsx:39` `cameFrom`, where `c.kind === 'Manual entry'` → `'Purchased item'`.
- **Steps to reproduce:**
  1. MSE-0025 "Received without receipt" (verified) is tagged as UTN-00026.
  2. The register row says "Purchased item · MSE-0025".
  3. Source = Purchased finds 0 rows. Source = Opening stock finds it (API `origin=Other` → 1).
- **Evidence:** `scratchpad/pw/qa5_reg_en_0.png`.
- **Fix:** use `tr(ORIGIN_LABEL[r.origin])`, or show the manual source text ("Received without receipt") for kind "Manual entry". Never use "Purchased item" for non-bought stock.

### 5-7 [Low] Unsold Items lists an emptied bundle (0 left, ₹0) as ready to re-auction
- **Where:** `stores.py:827` `_unsold_query` has no `pieces > 0` filter.
- **Steps to reproduce:** open /admin/stores/unsold. PAN-00051 shows "Bundle of 10 · 0 left", Est ₹0, and the header says "1 unsold pieces in store". `/unsold/count` says 0.
- **Evidence:** `scratchpad/pw/qa5_sm_d_8.png`.
- **Fix:** add `StockItem.pieces > 0` to `_unsold_query`. Show the header from the pieces count ("piece(s)").

### 5-8 [Low] The backend moves an emptied bundle (the screen hides Move); its lent-out part stays tied to the old shelf
- **Where:** `stores.py:1394` `move_item` checks only `status in ON_SHELF`.
- **Steps to reproduce:**
  1. Issue all 7 remaining pieces of PAN-00054. It is now In Store with 0 pieces, at QA5 Shelf A1.
  2. `POST /stores/items/132/move {"location_id":5}` gives 200.
- **Actual:** a movement is recorded for a bundle that holds nothing. QA5 Shelf A1 could not be deactivated ("7 piece(s) … out on issue") although those pieces were due back to Store Room.
- **Fix:** in `move_item`, `if is_bundle(item) and (item.pieces or 0) < 1: raise HTTPException(409, "No pieces of this bundle are on the shelf …")`. Add a test.

### 5-9 [Low] Issue "Return by" accepts any far-future date (9999-12-31)
- **Where:** `stores_issue.py:64` `IssueIn.return_by` and `create_slip` check only for a past date. Frontend `issue.jsx:116` DateField has `min` only.
- **Steps to reproduce:** `POST /stores/issue {"ids":[133],…,"return_by":"9999-12-31"}` gives 201. ISS-0012 shows "Return by 31 Dec 9999" and never goes overdue.
- **Fix:** cap at a reasonable window, for example `ist_today() + 365 days` (422 "at most 1 year ahead"), with the same `max` on the DateField. Add a test.

### 5-10 [Low] A correction body that leaves out a field wipes it (API)
- **Where:** `stores.py:1276` `correct_item`: `new = {"description": clean(body.description), ...}`.
- **Steps to reproduce:** `PUT /stores/items/134/correct {"weight_g":19.5,"reason":"QA5 reweighed","committee_member_id":5}`. The history gets "Description QA5 Silver lamp → —". The screen always sends every field, so this is API-only.
- **Fix:** only compare and set fields present in the body (`body.model_fields_set`). Add a test.

### 5-11 [Low] Register search treats `%` and `_` as wildcards
- **Where:** `stores.py:1003` `_register_filters` builds `like = f"%{q}%"` without escaping (likewise in list_manual, list_missing and list_slips).
- **Steps to reproduce:** `GET /stores/items?q=%25` gives all 101 pieces. `q=PAN_0005` gives 13 matches.
- **Fix:** escape `\`, `%` and `_` and use `.ilike(like, escape="\\")`. Consider one shared helper.

### 5-12 [Low] A bundle line partly kept by the poojari is not shown on the slip; "Returned today" counts kept pieces
- **Where:** `stores_issue.py` `_slip_dict` (line has no kept count). `issue_summary` line 136 sums `tagged_pieces` of returned lines.
- **Steps to reproduce:** ISS-0013: 6 pieces out, returned with kept=2 and Damaged. The slip line shows "· 6 items … 13 Dec 2026 · Damaged". It does not mention that 2 were kept (they are only on part /4). "Returned today" adds 6.
- **Fix:** store `kept` on `IssueLine` (or find the KEPT part made with `kept — ISS-…`). Show "4 back · 2 kept by poojari" on the slip. Count returned pieces as `tagged_pieces - kept`.

### 5-13 [Low] Item page and stickers name a purchased piece's donor "Manual — Temple purchase" and its source "Manual"
- **Where:**
  - `stores.py` `tag_items`: `donor_name=obj.donor_name or f"Manual — {obj.source}"`.
  - `ItemHistory.jsx:66` (Donor) and `SourceLink` (Source: `tr(item.source_type)`).
  - `StickerSheet` "Donor: …".
- **Steps to reproduce:** open /admin/stores/item/PAN-00054. It shows "Donor: Manual — Temple purchase" and "Source: Manual · MSE-0015". In Telugu this becomes "మనుఅల్ — ఆలయం పుర్చస్". The register calls the same piece "Purchased · QA5 Shop".
- **Evidence:** `scratchpad/pw/qa5_sm_d_4.png`, `scratchpad/pw/qa5_te_d_1.png`.
- **Fix:** for Manual pieces, show "Purchased · {shop} · Bill {no}" or "Opening stock · MSE-…" (reuse `came_from` from `_attach_came_from` in `item_detail`). Hide the Donor rows when there is no donor.

### 5-14 [Low] Store Locations "Pieces in store" link opens a register showing a different number
- **Where:** `StoreLocations.jsx:72` links to `/admin/stores/register?location_id=X`. The count uses ON_SHELF (In Store + In Open Sale). The register defaults to In hand (adds In Auction, Issued, Missing and Write-off requested that still carry that location_id).
- **Steps to reproduce:** Store Room shows 18. Clicking it opens the register with In hand = 44 (18 In Store + 25 In Auction + 1 Write-off Requested).
- **Fix:** make the link `?location_id=X&status=In Store`, or add a register filter for "on the shelf" (In Store + In Open Sale) and link to it.

### 5-15 [Low] A purchase saved without a bill no. silently drops the bill date
- **Where:** `ManualEntries.jsx:118` sends `bill_date: drawer.bill_no.trim() ? drawer.bill_date || null : null`. The 30-day check (line 103) also runs only with a bill no.
- **Steps to reproduce:** Purchased Items → Add → source Temple purchase, shop and amount filled, no bill no., bill date 05 Dec. The saved entry has no bill date.
- **Fix:** always send `bill_date` for bought entries. The server already validates future dates and 30-days-back.

### 5-16 [Low] Stale screen name in the alert, and logins shown instead of names
- **Where:**
  - `frontend/src/lib/alerts.js:170` says "Open Manual Entries and verify or reject it". The screen is now "Purchased Items".
  - `ManualEntries.jsx` row shows `created_by` (qa_stores) under the code.
  - The alerts page shows "Recorded by qa_stores".
- **Fix:** change the text to "Open Purchased Items and verify or reject it" (add the Telugu key). Show the staff name: add `created_by_name` to `_manual_dict`, as `by_name` was done for consumables.

### 5-17 [UI] Telugu: the "Write-off Requested" chip is cut off at 1366, and "All" sits alone on its own row
- **Where:** `StockRegister.jsx:240-245`. The In hand group is an `inline-flex … shrink-0` span, so it never wraps inside itself.
- **Steps to reproduce:** set Telugu and open the register while one piece is Write-off Requested. The chip "రద్దు అభ్యర్థించబడింది 1" ends at x=1397 on a 1366 viewport and is clipped. In English it fits only just (x=1322). On both, the "All" chip takes a whole row by itself.
- **Evidence:** `scratchpad/pw/qa5_te_d_0.png`, `scratchpad/pw/qa5_reg_en_0.png`.
- **Fix:** let the group spans wrap on desktop (drop `shrink-0`, keep `max-sm:flex-nowrap` for the phone scroller). Put "All" in the same flex row as the groups.

### 5-18 [UI] Telugu item history transliterates system phrases and staff-typed reasons
- **Where:** `shared.jsx:91-135` `storeDetail`. Unknown patterns fall to `teScript(s)` (line 135), and the correction branch transliterates the reason. This contradicts its own doc ("free text staff typed is shown as written").
- **Examples** (PAN-00054):
  - "write-off asked" → "రైట్-ఆఫ్ అస్కేడ్"
  - "write-off rejected — …" → "రైట్-ఆఫ్ రేజేక్టేడ్"
  - "Damaged on return · QA5 poojari kept two" → "డ్యామేజ్డ్ ఆన్ రేటర్న్ · QA5 పూజారి కేప్ట్ టూ"
  - correction reason "QA5 detail fix" → "QA5 డీటెయిల్ ఫిక్స్"
- **Evidence:** `scratchpad/pw/qa5_te_d_1.png`.
- **Fix:** add patterns for `… — write-off asked`, `write-off rejected — X`, `found — X`, `kept — ISS-…`, and `ISS-… · Damaged on return · note` (the current regex needs ` — back to`, so a merged return misses it). Show staff text unchanged instead of `teScript`. Run `npm run check:telugu`.

### 5-19 [UI] Return dialog: the gold/silver "Weight now (g)" box is squeezed to about 30 px
- **Where:** `issue.jsx:263`: `input.input` inside a `flex` row next to two `whitespace-nowrap` spans, with no width.
- **Steps to reproduce:** Items Lent Out → ISS-0012 → Return. The weight box is about 30 px wide and the typed 30.1 cannot be read. The tag ID also wraps "SLV-/00004" and the description is truncated.
- **Evidence:** `scratchpad/pw/qa5_ret_1.png`.
- **Fix:** give the input `w-28 shrink-0`, add `whitespace-nowrap` to the tag ID span, and let the label row wrap.

### 5-20 [UI] Smaller layout issues
- **Tag drawer** (`shared.jsx:468`): the bulk "Value ₹" placeholder shows the category default (500) while the receipt value is 250. Use `src.piece_value ?? src.default_value`. The "Description for all" placeholder is clipped ("e.g. Pancha, sill"), and "Apply to all rows" wraps to two lines (`scratchpad/pw/qa5_tag_1.png`).
- **Store Locations on the phone:** the code wraps "LOC-/0002". Add `whitespace-nowrap` (`scratchpad/pw/qa5_sm_m_5.png`).
- **Purchased Items for the Committee:** an empty ACTIONS column on pages with no pending rows (`scratchpad/pw/qa5_r_qa_committee_1.png`). Hide it when no row has actions.
- **Grammar:** "1 entries", "1 unsold pieces". Use singular/plural.

---

## 3. Test data created (copy DB)
- **Locations:** LOC-0006 "QA5 Shelf A" (renamed "QA5 Shelf A1"; active; holds no pieces) and LOC-0007 "QA5 గది ఒకటి".
- **Manual entries:**
  - MSE-0015: Cloth ×10, bought, bill QA5-B1. Tagged as bundle PAN-00054, with parts /1–/5.
  - MSE-0016: Silver 50.5 g. Tagged as SLV-00004 and SLV-00005.
  - MSE-0017: rejected.
  - MSE-0025: tagged as UTN-00026.
  - MSE-0026: pending, member 16.
  - MSE-0027: race test, rejected.
- **Donations:** DON-0002845 / RCPT-2845, Cloth ×4, ₹1000 (counter, material), tagged PAN-00055…58. DON-0002846 / RCPT-2846, Gold 10.5 g, left untagged in Donation Items.
- **Issue slips:** ISS-0012 (SLV-00004, returned), ISS-0013 (6 pieces, 2 kept), ISS-0014 (SLV-00005, returned) and ISS-0015 (7 pieces, returned).
- **Missing cases:**
  - 8: SLV-00005 change, approved (now 19.5 g).
  - 9: rejected.
  - 10: PAN-00054/3 written off.
  - 11: PAN-00057 lost, written off.
  - 12: PAN-00056 damaged write-off, still pending for member 16. Left open on purpose.
  - 13: SLV-00004 weight change, rejected.
- **Stock check:** CHK-0003 (QA5 Shelf A1).
- No day closings, settings, roles or qa_* users were changed.
