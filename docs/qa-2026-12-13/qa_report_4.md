# QA report — Tester 4: Auctions, Open Sale, Other (Waste) Sales, Vendors, Materials, Metal rates

Environment: copy DB `psbt_copy` on port 55432, API on 8199, vite on 5199. Date 2026-12-13, IST about 00:09–00:25.
Scripts: `qa4_api.py`, `qa4_race*.py`, `qa4_lots.py` and `pw/qa4_*.cjs`, all in the scratchpad.
Screenshots: `pw/qa4_*.png`.

Copy-DB clock note: the copy Postgres runs in Asia/Kolkata, so `server_default=now()` columns hold IST on the copy. On live data, `created_at` is UTC: waste row 208 has paid_at 16:56 and created_at 11:26. No date-shift finding below depends on this artefact. Every bug listed is wrong on a UTC server too.

---

## 1. Checklist

### Auction — /admin/auction (Auction.jsx, auction/LotAuction.jsx, misc.py, auction_lots.py)
| Check | Result |
|---|---|
| Create lot: Counter Staff OK, Administrator OK | PASS |
| Create lot: Committee / Accountant / Store Manager / Poojari get 403 | PASS |
| Create: committee member required, officer required, unknown member or officer refused (422) | PASS |
| Create: base 0 or NaN (422), same piece twice (422), unknown piece (404), wrong item type (409), Gold not auctionable (422) | PASS |
| Create: date in the past, start time already passed today, bad time "25:99", more than 90 days ahead (all 422) | PASS |
| Create: bundle "how many" 0, -2 or 9 of 3 refused; 2 of 3 makes part /1 | PASS |
| Create: base 100.555 accepted and silently stored as 100.56 | FAIL → 4-16 |
| Same piece put in two lots by 3 concurrent requests: only one succeeds | PASS |
| Record result before the day or before the start time refused | PASS |
| Lot result: below base, piece on two lines, bad or missing mobile, piece from another lot, unknown devotee, empty piece list, digits-only name, blank name, negative bids | PASS |
| Lot result: role refusals (Accountant read-only, Store Manager and Poojari have no module) | PASS |
| Committee may record a result (WRITE_MATRIX and screen comment agree); the recorder then cannot approve (403); the Administrator approves | PASS (by design) |
| Alert "Auction result waiting for your approval" reaches the chosen member's login (qa_committee) | PASS |
| Approve: recorder, Counter, Accountant, Store Manager get 403; a member who was not chosen gets 403; the Administrator approves on the member's behalf (verified_by "QA Admin on behalf of …") | PASS |
| Reject: reason under 5 chars gets 422; reject on behalf works; pay or verify after a reject gets 409; corrected result waits again | PASS |
| Approve twice in sequence gets 409 | PASS |
| Approve concurrently (4 requests) | FAIL → 4-3 |
| Correct the result after approval and before payment: undo works (pieces back In Auction) | PASS |
| Payment or "did not pay" before approval gets 409; Committee paying gets 403 | PASS |
| Pay the same buyer concurrently (4 requests): one receipt, 409 for the rest ("lock only the auction row" fix retested) | PASS |
| Pay: UTR too short, UPI without UTR, mode "Cheque", unknown buyer | PASS |
| Pay vs "buyer did not pay" at the same time | FAIL → 4-1 |
| Re-auction: before approval 409, Committee 403, missing officer 422; a concurrent double re-auction gives one lot; per-piece base override applied | PASS |
| Admin edit: Counter 403, lot base refused, past date, short reason, nothing changed, bad time | PASS |
| Void: paid lot 409; Counter and Committee 403; a voided approved lot releases its Sold piece back to In Store | PASS |
| Lot sale amount split over pieces | FAIL → 4-13 |
| Money text in history, audit and stock movements | FAIL → 4-15 |
| Lot payment through the UI, with a double-click on Collect: one POST, receipt AUCR-2026-0437 shown | PASS |
| Export total (Highest Bid) | FAIL → 4-7 |
| List "All" includes voided auctions | FAIL → 4-17 |
| delete (void) error handling on the screen | FAIL → 4-19 |
| Phone 390: no sideways page scroll (scrollWidth 390) | PASS; header button clipped → 4-18 |
| Desktop 1366: Actions column clipped, date filter text truncated | FAIL → 4-18 |
| Telugu at 1366: labels translated; tag IDs break at the hyphen | FAIL (UI) → 4-18 |
| URL access: Store Manager → stores overview, Poojari → my-poojas; Counter, Accountant, Committee open the page | PASS |

### Auction Item Master — /admin/auction-items
| Admin-only route (others are redirected); masters `_price` rejects non-finite values | PASS |
| Master no longer feeds new auctions (`create_auction` always returns 422 and new auctions come from Stock), yet it is still in the sidebar | NOTE (not filed: behaviour may be intended) |

### Open Sale — /admin/stores/open-sale (open_sale.py, OpenSale.jsx)
| Move to Open Sale: only Committee (Administrator and Counter get 403, by design); price 0 gets 422; a piece never unsold gets 409; duplicate ids are de-duplicated | PASS |
| Counter Staff alert "Pieces put on Open Sale" | PASS |
| Sell: Committee, Accountant, Store Manager get 403; bad mobile, digits-only name, UPI without UTR, a UTR already used on another bill, too many pieces of a bundle | PASS |
| Sell Cash/UPI: receipt OSR-…; Stock Register shows `sold_via: Open Sale` with the receipt | PASS |
| Change price: Administrator and Counter get 403; Committee works (piece already sold gives 409) | PASS |
| Sell vs "back to store" at the same time | FAIL → 4-4 |
| Phone and Telugu screenshots | PASS (small misalignment of the "10 pieces" count beside Clear) |

### Other Sales — /admin/waste-sales (waste.py, WasteSales.jsx)
| Record: Accountant and Committee read-only (403), Store Manager has no module; missing committee member 422; negative weight 422; bad mobile 422; future date, more than 7 days back, garbage paid_at (all 422); Counter's paid_at ignored (now is used) | PASS |
| NaN / Infinity weight | FAIL → 4-2 (Critical) |
| Unknown material accepted; vendor_id "abc" or 999999 gives 500; inactive vendors offered on the form | FAIL → 4-5 |
| Weight 1.235 stored as 1.24 but amount 12.35 | FAIL → 4-6 |
| Huge weight, unit over 20 chars, reject reason over 300 chars: 500 | FAIL → 4-12 |
| Digits-only buyer name "12345" accepted | FAIL → 4-16 |
| Verify: recorder (Administrator) 403; chosen Committee member works; Counter and Accountant 403; a member not chosen 403; Administrator on behalf works ("qa_admin on behalf of Committee Member 1") | PASS |
| Reject: blank reason 422; reject works | PASS |
| A rejected sale can then be verified | FAIL → 4-10 |
| Concurrent verify: all succeed | FAIL → 4-14 |
| Void: Counter 403, short reason 422, a voided sale cannot be verified | PASS |
| No Void action on the screen; rejected money still counted | FAIL → 4-8, 4-9 |
| Stats / list / Daily Closing / reports agree | FAIL → 4-8 |
| Phone 390: no sideways page scroll; main header button clipped | FAIL (UI) → 4-18 |
| Telugu: translated; approver name shown in English | PASS (minor) |

### Vendors — /admin/vendors and Waste Materials — /admin/waste-materials
| Vendor create: Counter 403, blank name 400, bad phone 422, unknown material 400 | PASS |
| Vendor: name over 120 chars or `active:"no"` gives 500; blank name on update is saved; null name gives 500; exact duplicates allowed | FAIL → 4-11 |
| Delete a vendor that has sales gives 409 (code) | PASS (code only) |
| Waste material rate: non-finite, negative and too-large values refused; rename or delete blocked when sales exist | PASS (code) |
| Non-admin roles are redirected from both routes | PASS |

### Metal rates (metal_rates.py)
| Daily gold/silver rate was removed on 2026-11-15 (client); only `metal_of()` remains; no UI | NOT APPLICABLE |

### Money: Reports and Daily Closing (view only, no day closed)
| Daily Closing "Auction Receipts" equals the money paid … except the receipt from 4-1 | FAIL → 4-1 |
| Daily Closing Open Sale ₹1,000 (2 receipts) and Other Sales match the Other Sales Register | PASS |
| Auction Register / Auction Summary totals | FAIL → 4-7 |
| Export of more than 200 rows | FAIL (Low) → 4-20 |

---

## 2. Bugs

### 4-1 [Critical] Lot "buyer did not pay" racing with "collect payment": receipt issued, money missing from Daily Closing, pieces back in store
- Where: Auction → Buyers & Payments. Backend `backend/app/routers/auction_lots.py` `buyer_did_not_pay` (around line 318): `au = db.get(Auction, aid)` takes no lock and never re-checks after a lock. `collect_sale_payment` locks the auction row, but not-paid does not.
- Role(s): Counter Staff (payment) together with Administrator (not paid).
- Steps: an approved lot AUC-2026-0516, sale 33 (QA4 Buyer B, ₹300) Pending. At the same moment send `POST /api/auctions/137/sales/33/payment {"mode":"Cash"}` as qa_counter and `POST /api/auctions/137/sales/33/not-paid {"reason":"QA4 race test"}` as qa_admin (script `qa4_race2.py`).
- Expected: one succeeds and the other gets 409.
- Actual: both return 200. `auction_sales` 33 has payment_status **Not Paid** with receipt_no **AUCR-2026-0436**. The auction shows payment_status "Paid". Pieces UTN-00016/1 were merged back into bundle UTN-00016 (In Store). `/daily-closing/summary` shows Auction Receipts ₹333.33 (1 receipt), so the ₹300 cash the clerk took and gave a receipt for is missing from the drawer total. `auction_receipts` only counts payment_status == "Paid".
- Evidence: SQL `select id,amount,payment_status,receipt_no from auction_sales where id=33` gives `33 | 300.00 | Not Paid | AUCR-2026-0436`. Daily closing JSON shows "Auction Receipts" cash 333.33, count 1.
- Fix: in `buyer_did_not_pay` start with `au = db.query(Auction).filter(Auction.id == aid).with_for_update(of=Auction).first()`, then `db.query(AuctionSale).filter(AuctionSale.id == sid).with_for_update().first()`. Re-read `sale.payment_status` after the lock, exactly as `collect_sale_payment` does. Apply the same lock to the single-item `winner_did_not_pay` (misc.py) and to `collect_auction_payment` ordering. Tests needed: test_auction_lots, payment after not-paid gets 409 and not-paid after payment gets 409; a Postgres concurrency test if possible.

### 4-2 [Critical] Other Sales accepts NaN / Infinity weight or rate. The row is committed, then a 500, which breaks the Other Sales list, waste stats and the Daily Closing summary for everyone
- Where: `backend/app/routers/waste.py` `create_sale` (around lines 245–260). `Decimal(str(body["weight_kg"]))` accepts "NaN" and "Infinity". `assert_positive` (helpers.py:338) uses `float(v) <= 0`, which is False for NaN, so it passes. Postgres numeric stores NaN. The 500 only happens after `db.commit()`, when `_sale()` serialises the NaN.
- Role(s): Counter Staff, Administrator (API).
- Steps: `POST /api/waste/sales {"buyer_name":"QA4 Scrap Buyer","committee_member_id":5,"material":"Coconut Shells","weight_kg":"NaN","rate":10}` (and the same with "Infinity").
- Expected: 422 "Weight must be a number".
- Actual: 500, yet rows 210 and 211 (WMS-2026-0564 and 0565) were saved with weight NaN and amount NaN. After that, `GET /api/waste/stats`, `GET /api/waste/sales` (any filter) and `GET /api/daily-closing/summary` all returned 500. Voiding the rows fixed stats and Daily Closing. The list stayed 500 because `list_sales` sums `amount` over every row, voided ones included. With the lead's approval I repaired my two rows on the copy (`UPDATE … SET weight_kg=1, amount=10 WHERE id IN (210,211)`), and the list returns 200 again.
- Evidence: SQL showed `210 | Coconut Shells | NaN | 10.00 | NaN`. api.log has the traceback.
- Fix (both parts):
  1. Reject non-finite numbers before anything is written. In `create_sale` after parsing, add `if not weight.is_finite() or not rate.is_finite(): raise HTTPException(422, "Enter the weight and rate as numbers.")`, plus an upper bound (weight and rate below 10^10, since columns are Numeric(12,2)), and check that `amount` is finite and below 10^10. Better still, make `assert_positive` refuse non-finite values: `if not math.isfinite(v) or v <= 0`. That covers every caller with the same gap. Better again, replace `body: dict` with a Pydantic model (`Decimal` fields reject NaN with `finite_number`, as the auction and open-sale schemas already do).
  2. Make `list_sales` robust: compute `total_amount` from the filtered query, with `.filter(WasteSale.status != "Void")`, and skip or zero non-finite values in `_sale()` (`float(x) if x is not None and x.is_finite() else 0`), so one bad row cannot take down the screen.
  Add tests in test_waste: NaN, Infinity and "1e20" each give 422 and leave no row behind.

### 4-3 [High] Concurrent result approvals all succeed, so the lot outcome is applied several times
- Where: `backend/app/routers/misc.py` `_pending_result` (around line 1175) and `verify_auction` / `reject_auction`. `_get_auction` reads with no row lock, so N simultaneous approvals all see "Pending".
- Role(s): Committee member present and Administrator (also a double-click from two tabs).
- Steps: lot AUC-2026-0516 waiting for approval. Fire `POST /api/auctions/137/verify` 4 times at once as qa_committee and qa_admin (`qa4_race.py`).
- Expected: one 200 and 409 for the rest.
- Actual: 4 × 200. `apply_outcome` ran 4 times: 16 stock movements ("Sold" ×4 per piece, "Unsold" ×4), 4 audit-log approvals (two "by QA Committee", two "on behalf of"), result alerts re-sent, and `unsold_count` / `settle_bundle` run repeatedly (lost updates). Approve and reject could also both "win", leaving status Rejected after the stock already moved.
- Evidence: SQL `stock_movements` for item 136 shows "Sold to QA4 Buyer B for ₹300 in AUC-2026-0516" four times. `audit_logs` has 4 "Approved the result of AUC-2026-0516" rows.
- Fix: in `_pending_result` run `db.query(Auction).filter(Auction.id == aid).with_for_update(of=Auction).first()` before `_get_auction`. Do the same in `record_lot_result`, `delete_auction`, `edit_auction` and `reauction` (orig), so result, approval and void are serialised. Test needed.

### 4-4 [High] Open Sale "back to store" (or change price) racing with "sell": a piece is sold with a receipt and also back in store
- Where: `backend/app/routers/open_sale.py` `back_to_store` and `change_price` call `_on_sale(db, iid)` without `lock=True`. Only `sell` locks.
- Role(s): Committee (back / price) and Counter Staff (sell).
- Steps: UTN-00016/2 (3 pieces) In Open Sale at ₹250. At the same moment send `POST /api/stores/open-sale/155/sell {"buyer_name":"QA4 Race Buyer"}` as qa_counter and `POST /api/stores/open-sale/155/back` as qa_committee (`qa4_race3.py 155`).
- Expected: one succeeds and the other gets 409 ("not in Open Sale").
- Actual: both 200. Receipt OSR-2026-0005 for ₹750 was issued, and the 3 pieces were merged back into bundle UTN-00016 (In Store, pieces 3). Stock shows 3 sellable pieces that were already sold and paid for.
- Evidence: SQL shows `131 UTN-00016 In Store pieces 3` and `155 UTN-00016/2 Merged sold_amount 750.00`; open_sales has OSR-2026-0005 at ₹750.
- Fix: `_on_sale(db, iid, lock=True)` in `back_to_store` and `change_price`. That is the same SELECT … FOR UPDATE, so the second request re-reads the status after the first commits. Test needed (back after sold gives 409, price after sold gives 409).

### 4-5 [Medium] Other Sales: material and vendor are not checked against their masters; a bad vendor_id gives 500; the form offers inactive vendors
- Where: `waste.py` `create_sale`: `material=body["material"]` is free text, and `vendor_id=int(vendor_id)` has no lookup. Frontend `WasteSales.jsx:508` uses `vendors.map(...)` with no `v.active` filter, and the list comes from `/waste/vendors/master` (all vendors).
- Spec: PSBT-FLOWS-AND-RULES section 7: "Vendor and material from their masters (active only) … An unknown or switched-off material is refused."
- Steps / actual:
  - `material:"QA4 Unobtainium"` was saved (WMS-2026-0563).
  - `vendor_id:"abc"` gives 500 (ValueError).
  - `vendor_id:999999` gives 500 (FK IntegrityError).
  - Inactive vendor WV23 still appears in the "Vendor" dropdown.
- Fix: in `create_sale`, look up `WasteMaterial` by name (case-insensitive, active) and 422 when it is not found. When `vendor_id` is given: `v = db.get(WasteVendor, int)`, 422 if it is missing or inactive (catch ValueError). In the frontend, `vendors.filter((v) => v.active)` for the form (keep all for display). Tests needed.

### 4-6 [Medium] Other Sales amount is computed from the unrounded weight; the stored weight is rounded, so the receipt math does not add up
- Where: `waste.py` create_sale `amount = weight * rate`. Columns `weight_kg` and `rate` are Numeric(12,2), so Postgres rounds them afterwards.
- Steps: as qa_admin, `weight_kg:1.235, rate:10` gives WMS-2026-0566.
- Actual: stored weight 1.24, rate 10.00, amount **12.35**. The list, receipt and register show "1.24 kg × ₹10 = ₹12.35" (should be ₹12.40, or the weight should be 1.235). The screenshot `pw/qa4_qa_admin_te_1366__admin_waste_sales.png` shows it.
- Fix: quantize first: `weight = weight.quantize(Decimal("0.01"))` (or refuse more than 2 decimals with 422; the frontend NumberField should use step 0.01), `rate = rate.quantize(Decimal("0.01"))`, then `amount = (weight * rate).quantize(Decimal("0.01"), ROUND_HALF_UP)`. If grams matter, widen weight_kg to Numeric(12,3). Test needed.

### 4-7 [Medium] Auction Register / Auction Summary report and the Auction screen export count base prices of scheduled lots and unpaid results as "Winning Bid / Highest Bid" money
- Where: `backend/app/routers/reports.py` around lines 677–717 sum `a.current_amount` over every non-void auction. A scheduled lot's `current_amount` is its base total (set in `create_lot`). Frontend `Auction.jsx` `exportTotal` sums `current_amount` over all rows. The list row also shows "Highest Bid ₹700" for a Scheduled lot.
- Steps: `GET /api/reports/generate?report=Auction%20Register&start=2026-12-13&end=2026-12-13` as qa_accountant.
- Actual: total ₹913.89, which includes Scheduled AUC-0522 ₹320, AUC-0515 ₹50 and AUC-0514 ₹100.56, plus unpaid AUC-0520. Auction Summary shows "Scheduled 3 — ₹470.56". Daily Closing "Auction Receipts" for the same day is ₹333.33, so the reports disagree with the closing.
- Fix: for status not in ("Completed",) show 0 or "—" in amount and in the total (or label the scheduled figure "Base"). Show a separate "Paid (₹)" column from `auction_receipts`. In Auction.jsx, sum `current_amount` only for `status === 'Completed'` (or for paid rows), and render "—" for a Scheduled row's Highest Bid. Test for the report.

### 4-8 [Medium] A rejected Other Sale counts as money in Daily Closing, reports and stats, but not in the screen export total; the flows doc says it is not counted
- Where: `daily_closing.py` `_head(... WasteSale ..., extra_filter=WasteSale.status == "Paid")` (a rejected sale keeps status "Paid"). `reports.py` `_live_cond` excludes only Void. `waste.py stats` excludes only Void. `WasteSales.jsx` exportTotal excludes Rejected. The doc section 7 step 3b says "A rejected sale is not counted as money". The code comment in `delete_sale` says "A rejected sale stays in the day's cash until it is voided".
- Actual: WMS-2026-0568 (rejected) appeared in Daily Closing "Other Material Sales" and the Other Sales Register, while the screen PDF/Excel total leaves it out. Same day, two different totals.
- Fix: decide the rule with the client. Then use ONE predicate (for example a helper `waste_money_filter()`) in daily_closing, reports, stats and the frontend export total. If rejected = still cash until voided, remove the Rejected filter in WasteSales.jsx and update the doc. Test needed.

### 4-9 [Medium] Other Sales has no Void action on the screen, although the backend and the doc give the Administrator a void
- Where: `api/client.js:506` `WasteAPI.removeSale` exists but nothing calls it (grep). `WasteSales.jsx` actions only show View, Verify, Reject and Print. Backend `DELETE /api/waste/sales/{id}` (admin, reason required) works.
- Impact: a wrong or rejected sale (which stays in the day's cash, see 4-8) cannot be removed by the Administrator without the API.
- Fix: add an admin-only "Void" icon (Ban) per row where `status !== 'Void'`, with a `promptDialog` reason (5+ characters) calling `WasteAPI.removeSale(id, {reason})`. Note that `api.del` must send a body. Show the error in a toast.

### 4-10 [Medium] A rejected Other Sale can later be verified (API)
- Where: `waste.py verify_sale` only refuses Void and Verified. `reject_sale` treats Rejected and Verified as "decided once".
- Steps: reject WMS-2026-0568 as qa_committee, then `PUT /api/waste/sales/215/verify` gives 200 Verified.
- Fix: `if s.verification_status in ("Verified", "Rejected"): raise HTTPException(409, f"This sale is already {…}.")`. Also change "already verified" from 400 to 409. Update the test.

### 4-11 [Medium] Vendor Master API: blank name saved, several 500s, exact duplicates allowed
- Where: `waste.py` `create_vendor` / `update_vendor` (body: dict).
- Steps / actual:
  - `PUT /api/waste/vendors/23 {"name":""}` returns 200 and stores name "" (also "   ").
  - `{"name":null}` gives 500 (NOT NULL).
  - A name over 120 chars on create or update gives 500.
  - `{"active":"no"}` gives 500.
  - Creating "QA4 Vendor One / 9876500011" twice gives WV22 and WV23.
- Fix: a Pydantic `VendorIn` (name 1–120 characters, stripped, required; phone via clean_mobile; active: bool; material_types list). On update, apply the same rules when a field is present. Return 409 when an active vendor with the same name and phone exists. Tests needed (test_waste vendors).

### 4-12 [Low] Other Sales: unvalidated inputs give 500s
- Where: `waste.py create_sale`, `reject_sale`.
- Actual: `weight_kg: 99999999999` gives 500 (numeric overflow). `unit` longer than 20 chars gives 500. A reject `reason` of 400 chars gives 500 (column is 300).
- Fix: in the same Pydantic model as 4-2: `unit` limited to the UNITS list (or at most 20 chars), weight and rate at most 10^8, reason `Field(max_length=300)`. Tests.

### 4-13 [Low] A lot buyer's amount is split equally over lines, ignoring each piece's base and the size of a bundle part
- Where: `auction_lots.py record_lot_result`: `share = amount / len(line.piece_ids)`.
- Actual: Buyer A paid ₹333.33 for UTN-00012 (base 100) and UTN-00013 (base 150). Each got about ₹166.66 / ₹166.67. A line holding one single piece and a 5-piece bundle part would split 50/50. `sold_amount` feeds stock valuation reports.
- Fix: split in proportion to `base_price` (the remainder goes to the last line), which also weights bundle parts correctly. Test.

### 4-14 [Low] Concurrent verify of the same Other Sale all succeed
- Where: `waste.py verify_sale` / `reject_sale` use `db.get` with no lock.
- Steps: 3 concurrent `PUT /api/waste/sales/216/verify` as qa_committee give 3 × 200 (3 audit entries, settle alerts ×3).
- Fix: `db.query(WasteSale).filter(WasteSale.id == sid).with_for_update().first()`. The same applies to manual-entry verify in stores.py if it shares the pattern.

### 4-15 [Low] Auction history, audit log and stock movements round money to whole rupees
- Where: `_inr()` in `auction_lots.py` and `misc.py` formats with `:,.0f`.
- Actual: history "Sold 4 of 5 … for ₹633" (real 633.33). Movement "Sold to QA4 Buyer A for ₹167" (real 166.66).
- Fix: `f"₹{v:,.2f}"` with the trailing ".00" dropped only when it is whole (`.rstrip('0').rstrip('.')` style), as the alerts already do ("₹633.33").

### 4-16 [Low] Decimal and name input inconsistencies
- Lot base price 100.555 is accepted and stored as 100.56 (`LotItemIn.base_price` has no `decimal_places=2`). Fix: `Field(..., decimal_places=2)`, or quantize. The same applies to `LotLineIn.amount` and `MoveIn.price`.
- Other Sales accepts a digits-only buyer name "12345" (WMS-2026-0570). Auction and Open Sale refuse it ("Enter the buyer's name in letters"). Fix: reuse the same regex check in `create_sale`.

### 4-17 [Low] Voided auctions appear in the "All" list with winner and amount; the All chip (82) differs from stats.total
- Where: `misc.py list_auctions` does not exclude Void when `status` is empty. `stats.total` excludes Void.
- Actual: AUC-2026-0519 (void) is listed with winner "QA4 Buyer D" and ₹120.
- Fix: exclude `status == 'Void'` by default (add a "Void" chip if needed), or show Highest Bid as "—" for Void rows.

### 4-18 [UI] Layout problems
- Phone 390: the main header button is clipped at the right edge: "Auction from Stoc…" (`pw/qa4_qa_admin_en_390__admin_auction.png`), "Record Other Mate…" (`pw/qa4_qa_admin_en_390__admin_waste_sales.png`). Fix: `flex-wrap` on the PageTitle actions span (Auction.jsx and WasteSales.jsx `actions={<span className="inline-flex …">`), changing it to `flex flex-wrap gap-2`.
- Desktop 1366: the Auction table's last column is cut off (delete / approve icons partly hidden; scrolling needed), see `pw/qa4_auction_admin.png`. Fix: drop the separate "Winner" column into Item, or let the Result Approval column wrap, so the table fits.
- Date filters show "01 Dec 2…" / "13 Dec 2…" truncated on Auction and Other Sales (w-[8rem]). Fix: w-[9.5rem], or a shorter date format in DateField.
- Telugu at 1366: tag IDs in the Item column break at the hyphen ("UTN-" / "00023"). Fix: `whitespace-nowrap` on the tag range div.
- Open Sale: the "10 pieces" count wraps next to Clear (`pw/qa4_opensale_committee.png`).

### 4-19 [Low] Error handling on screens
- `WasteSales.jsx` handleVerify / handleReject use native `alert()` for errors. Fix: `toast(..., 'error')` per FORM-RULES.
- `Auction.jsx remove()` has no try/catch. A 409 (for example a buyer paid in the meantime) gives an unhandled promise rejection and no message. Fix: wrap it in try/catch with `toast(errText(ex, 'Could not void the auction.'), 'error')`.

### 4-20 [Low] Exports are capped at 200 rows; N+1 query on Other Sales
- The Auction and Other Sales screens request `size=10000` for PDF/Excel, but `validate_pagination` clamps to `MAX_PAGE_SIZE = 200` (verified: `/auctions?size=10000` returns size 200). The exportGuard warns, but a month with more than 200 records cannot be exported in full. Fix: allow `max_size=5000` for these list endpoints when called for export (or add an export endpoint).
- `waste.py _sale()` reads `s.committee_member` per row. `WasteSale.committee_member` is a lazy relationship (models.py around line 626), so a 200-row page runs up to 200 extra queries. Fix: `.options(joinedload(WasteSale.committee_member))` in list_sales.

### 4-21 [Low] Quantity unit labels
- Other Sales export header "Weight (kg)" and the report "Qty (kg)" / "Total Qty (kg)" sum quantities of mixed units (Kilogram, Tonne, Piece, Bundle). Fix: label it "Quantity", show the unit per row, and in the summary group by material and unit.

---

## 3. Test data created (copy DB only)
- Purchased Items: MSE-0014 (8 Utensils, bill QA4-B1) and the entry with id 28 (10 Utensils, bill QA4-B2), both from "QA4 Shop".
- Pieces: UTN-00011 … UTN-00016 (UTN-00016 a bundle of 3; parts /1, /2), UTN-00017 … UTN-00025 (UTN-00025 a bundle of 2; parts /1, /2).
- Auctions: AUC-2026-0514 (20 Dec, scheduled), 0515 (21 Dec), 0516 (paid AUCR-2026-0435, plus the 4-1 race receipt AUCR-2026-0436), 0517 (unsold, waiting), 0518 (unsold, re-auctioned as 0522 on 25 Dec), 0519 (void), 0520 (paid AUCR-2026-0437), 0521 (unsold approved), 0522. Buyers "QA4 Buyer A–E" with mobiles 98765000xx.
- Open Sale: UTN-00014 sold OSR-2026-0004 (UPI, ref AUCR20260435); UTN-00016/2 sold OSR-2026-0005 (race, see 4-4). Buyers "QA4 OS Buyer" and "QA4 Race Buyer".
- Other Sales: WMS-2026-0563 … 0570 (buyer "QA4 Scrap Buyer" or "12345"); 0564/0565 voided and repaired (NaN to finite, with lead approval); 0566 voided; 0568 rejected then verified (4-10).
- Vendors: WV22 "QA4 Vendor One", WV23 "QA4 Vendor Dup" (set inactive).
- No day was closed. No settings, roles or qa_* users were changed.
