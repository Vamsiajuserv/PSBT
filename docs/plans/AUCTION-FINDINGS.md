# Auction — findings & use cases (2026-11-15) — BUILT 2026-11-15

Checked on the test copy: code review (`misc.py` auction router, `auction_lots.py`, `Auction.jsx`, Daily Closing,
reports, dashboard), 25 API probes across all roles.

## Use cases
| # | Use case | Today |
|---|---|---|
| U1 | Auction donated pieces from Stores (tagged gold, silver, sarees…) — one lot, one or more buyers | ✅ solid (pieces In Store → In Auction → Sold / back to store) |
| U2 | Auction a single item typed by name | ⚠ A3 — not linked to Stores |
| U3 | One committee member approves before the auction (may change the base price), or rejects with a reason | ✅ (the creator cannot approve) |
| U4 | Record the result: sold (winner, amount ≥ base, bids) or unsold; correct it until payment | ✅ (A4: winner's mobile not kept) |
| U5 | Collect payment at the counter — cash or online with UTR — receipt; each lot buyer separately | ⚠ A5 |
| U6 | Unsold → re-auction (approved again) | ✅ |
| U7 | Winner does not pay → item goes back up | ⚠ A8 — only by correcting the result to Unsold |
| U8 | Administrator edits (with reason) or voids before payment | ✅ |
| U9 | Auction money in Daily Closing and reports | ❌ A6, A7 |

## Problems
**Money / data**
- **A1 Committee members can create auctions** (the committee approves them — separation of duties).
- **A2 Single-item auction dates**: 3 months in the past and 2 years ahead were accepted (lots refuse past dates).
- **A3 Single-item auctions are free text** — nothing ties them to the Stock Register, so an item can be sold here
  while its tagged piece stays "In Store" (and could be auctioned again as a lot).
- **A4 The winner's mobile is never recorded** for a single-item auction (the column exists; the register shows "—").
  Lot buyers do have a mobile.
- **A5 UTR rules not applied** to auction payments: "12" was accepted, and a UTR already used on a donation.
- **A6 Daily Closing counts a sold auction as collected on the auction date, as online money, before payment.** A
  ₹2,500 sale showed in the day's online total while still unpaid; a lot counts every buyer even if one paid.
- **A7 Reports**: the day-wise collection report counts *scheduled* auctions (their base price) as income; the
  summary counts sold-but-unpaid auctions; the Daily Cash Collection report leaves auction money out entirely (its
  code comment says auctions have no payment mode — they now do).
- **A8 Unpaid winner**: the only way is to correct the result to Unsold — the record no longer says the winner
  defaulted (only the history line does).
- **A9 Server "today"** is UTC in a few auction checks (same as before).

## Questions → suggested answers
- Q1 Who creates? → **Counter Staff and Administrator**; the Committee approves.
- Q2 Single-item free-text auctions? → **New auctions from Stock only** (one piece = a lot of one); old ones stay as they are.
  Every donated item is tagged in Stores, so it is sold from there and its piece follows the sale.
- Q3 Dates? → Not in the past (Administrator up to "Days Back for Late Entries"); ahead — **up to 90 days** (same
  window as Advance Booking).
- Q4 Winner's mobile? → **Required for a sold result** (to contact for payment); it links / registers the devotee.
- Q5 UTR? → **The one rule everywhere** (6–40 letters/digits, never on two bills) — auction and each lot buyer.
- Q6 Money? → **Counted when paid, on the payment date, by payment mode** (cash / online), each lot buyer separately —
  Daily Closing, every report, the dashboard.
- Q7 Unpaid winner? → **"Winner did not pay"** (Administrator, with a reason): the sale is cancelled but kept on
  record, the item becomes Unsold and can be re-auctioned.

## Decisions (2026-11-15, user: "yes go ahead with your suggestions")
Q1–Q7 as suggested. New auctions come from Stock only (a single piece is a lot of one); old free-text auctions keep
working (result, payment, re-auction).

## Built (2026-11-15)
**Server**
- A1: creating, resubmitting and re-auctioning are open to Counter Staff and the Administrator (`a_create`); the
  Committee only approves.
- A3/Q2: `POST /api/auctions` (free text) is refused with 422. New auctions come from Stock (`/auctions/stock`); old
  free-text auctions still work (result, payment, re-auction).
- A2/Q3: `check_auction_date`: auctions run from today up to the Advance Booking window (Settings, 90 days by
  default), and never on a closed day.
- A4/Q4: a sold result needs the winner's 10-digit mobile, which links or registers the devotee. Each lot buyer
  also needs a mobile. `winner_mobile` is now returned by the API.
- A5/Q5: auction and lot payments use `assert_utr`: 6–40 letters/digits, and a UTR used on any other bill is refused.
- A6/A7/Q6: `auction_receipts()` counts money only when it is paid, by the IST pay date and payment mode, with
  each lot buyer counted separately. It feeds Daily Closing, the Daily Cash Collection, day-wise, summary and
  mode-wise reports, the dashboard and analytics.
- A8/Q7: two Administrator actions:
  - `POST /auctions/{id}/not-paid` (single auction): the auction becomes Unsold, and the winner, amount and
    reason are kept in the notes and history.
  - `POST /auctions/{id}/sales/{sid}/not-paid` (lot buyer): only that buyer's pieces go back In Store, and
    that buyer can no longer pay.

**Screens** (`Auction.jsx`, `auction/LotAuction.jsx`, Stores › Unsold / Deity-Used)
- "Create New Auction" (free text) is removed, so only "Auction from Stock" remains. That button, plus Re-auction
  and Resubmit, shows only for Counter Staff and the Administrator. The Stores auction buttons follow the same rule.
- The Record Result form asks for the "Winner's Mobile *". Each lot buyer's mobile is required.
- In the payment form, the UTR box shows only for Online. It takes letters and digits only and is checked for 6–40.
- Administrator actions: "Winner did not pay" (row action) and "Buyer did not pay" (per buyer in Buyers &
  Payments). Each needs a reason. A buyer marked this way shows a red "Not Paid".
- Date pickers stop at the Settings window, and today is the IST date.
- The misleading line "This result goes to the committee for approval." is removed, and the workflow note is
  updated.

**Checks**
- Unit tests: `tests/test_auction_rules.py` (8 tests), with the existing auction tests updated. The full suite has
  522 tests and passes.
- Browser checks on the test copy as Counter, Committee and Administrator: all pass.
  - Mobile is required and links the devotee.
  - UTR: the box shows only for Online, and a short UTR is refused.
  - The Committee has no create buttons.
  - "Not paid", single auction: the auction becomes Unsold and the reason is kept.
  - "Not paid", lot: the right pieces go back to the store.
  - The calendar stops at +90 days.
- Layout sweep (1440 en, 1280 large te, 390 en) over Auction is clean.
- `npm run build` and `check:telugu` pass at 100%.

## Decision log — result approval by the member present (client, 2026-12-10)
Replaces the 2026-11-13 "approve before the auction" rule.
1. **Create** (Counter Staff / Administrator): no approval; the base price stands. The date must be today or
   later (single, lot, re-auction and date edits). One **committee member who will be present** must be picked.
2. **Recording the result** (Sold: winner + bid · Unsold) sends it for approval to **that member only**
   (bell alert + Approve / Reject) and the Administrator.
3. **Who approves:** the chosen member or the Administrator — not the person who recorded the result. When the
   Administrator approves in the member's place, the audit log and the auction history say "on behalf of {member}".
4. **Until approved:** no payment, no receipt; Unsold cannot be re-auctioned; a lot moves no stock (sold pieces
   out / unsold back to store only after approval).
5. **Rejected:** with a reason → Counter Staff correct the result and send it again (same member).
6. **Lot auctions:** every item has its own base price (table on the create screen, total at the bottom); each
   buyer's amount is checked against the base of the pieces they bought.
7. **Old auctions:** anything waiting for the old before-auction approval counts as approved; with no member
   assigned, their results are approved by the Administrator.
8. **Member logins — to decide later:** the picker lists all active committee members; when the chosen member
   has no linked login only the Administrator can approve (the screen says so).

### Built (2026-12-10)
- **Backend** (`routers/misc.py`, `routers/auction_lots.py`): no approval before the auction (`approval_status`
  is Approved for new auctions; `/approve`, `/decline`, `/resubmit` removed). `present_member()` — the committee
  member present is required and active on lot create and re-auction; dates today or later (lot create,
  re-auction, Administrator date edits). Recording / correcting a result sets `verification_status` Pending;
  `/verify` and `/reject` (reason ≥ 5) are allowed only for the login linked to that member or an
  Administrator ("… by {admin} on behalf of {member}" in audit log + history), never the recorder.
  `assert_result_approved()` guards payment (single + lot buyer), "did not pay" and re-auction (409). Lot stock
  moves only on approval (`apply_outcome`); correcting an approved result undoes it and waits again.
  Lots: `items: [{piece_id, base_price}]` (each > 0), lot base = sum, each buyer ≥ the base of their pieces;
  a lot re-auction keeps each piece's earlier base unless one new per-piece base is given.
  `GET /api/auctions/members` for the picker. `AuctionOut` adds `committee_member_id / _name / _name_te`,
  `member_has_login`.
- **Migration**: `auctions.committee_member_id`; `settle_old_auction_approvals()` sets old Pending to Approved.
- **Alerts**: result → the member's login(s) + Administrator; approved / rejected → Counter Staff + Administrator
  (see STAFF-ALERTS-PLAN "Auctions").
- **Screens**: Auction from Stock — table of the picked items with a base price per row (+ "same price for every
  piece"), total at the bottom, member picker. Auction register — "Result Approval" column ("Waiting for approval
  by {member}" / "… — the Administrator approves"), Approve / Reject only for that member's login and the
  Administrator, Collect / receipt only after approval; re-auction asks for the member. Daily Closing,
  dashboard and analytics already count only paid auction money (unchanged).
- **Tests**: `test_auction_workflow.py`, `test_auction_lots.py`, `test_auction_alerts.py`, `test_auction_rules.py`
  rewritten to the new rules (+ store bundle / deity-used / placement / issue / open-sale call sites).

