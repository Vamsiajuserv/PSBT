# PSBT-Portal — full pre-go-live QA round (2026-12-13)

Tested on a throwaway copy of the data (never the live DB), all 6 login roles + the no-login Officer role,
desktop 1366 and phone 390, English and Telugu. 7 areas tested in parallel; each area's full report (checklist,
steps to reproduce, evidence, code-level fix) is in this folder: `qa_report_1.md` … `qa_report_7.md`.

| # | Area | Bugs | Crit | High | Med | Low | UI |
|---|------|-----:|-----:|-----:|----:|----:|---:|
| 1 | Login, sidebar/header per role, API role sweep (309 endpoints), Users, Roles, Settings, Audit, Backup, public site | 22 | 0 | 0 | 8 | 10 | 4 |
| 2 | Counter, bookings, Verify, Pooja Master, poojari screens, slots, auto-perform, devotees | 24 | 1 | 3 | 6 | 9 | 5 |
| 3 | Donations, Donation Master, Hundi, Hundi Items, Annadanam, payments/refunds | 27 | 1 | 2 | 11 | 9 | 4 |
| 4 | Auction, Open Sale, Other Sales, vendors, waste materials | 21 | 2 | 2 | 7 | 9 | 1 |
| 5 | Stores general stock: Purchased/Donation Items, tagging, register, item page, lent out, locations, approvals | 20 | 0 | 1 | 4 | 11 | 4 |
| 6 | Consumables, Write-offs & Approvals, Overview, Stores Day Closing, Stock Reports | 17 | 0 | 1 | 4 | 10 | 2 |
| 7 | Reports, Analytics, Dashboard, Daily Closing, alerts, exports, cross-module totals | 26 | 0 | 3 | 13 | 7 | 3 |
|   | **Total (before merging duplicates)** | **157** | 4 | 12 | 53 | 65 | 23 |

What passed everywhere: every role's backend refusals (except the gaps in group F), routes hidden per role,
"only the chosen committee member (or Admin on their behalf), never the recorder" approvals, alert bell both ways,
double-click → one save on normal forms, auction lot payment race (the earlier fix holds), Stock Summary / Consumable
Summary = registers, public website at 1366/390 EN/TE.

## Fix groups (duplicates merged), in the order I recommend fixing

### A. Critical — payment endpoint lets staff change money without proof
- 2-1, 2-2, 3-1: `/api/payments/order` + `/verify` (sandbox when Razorpay keys are empty) let Counter Staff switch a
  saved Cash donation to UPI (cash vanishes from Daily Closing, works on voided/closed days) and mark a pending
  booking Paid with mode "Free" and no UTR. No screen uses this router.
- Fix: remove the router from main.py (and `PaymentsAPI` from client.js) until online payment is really built; if it
  must stay, refuse when no provider keys, refuse non-pending / non-online targets, closed days. Tests.

### B. Critical/High — two clicks at the same moment both succeed (no row lock)
- 4-1 lot "did not pay" vs "collect payment" → receipt issued but money missing from Daily Closing.
- 4-3 auction result approved 4× → stock moves applied 4×. 4-4 Open Sale back-to-store vs sell. 5-1 stock entry
  verify vs reject. 4-14 Other Sale verified twice.
- Fix: `with_for_update()` on the record before checking its status in each of these endpoints; tests.

### C. Critical/Medium — bad input saved or crashes (500)
- 4-2 Other Sales weight/rate "NaN"/"Infinity" saved, then 500; the list, stats and Daily Closing summary broke for everyone.
- 500s / junk accepted: 1-1 (users, audit page 0), 2-8 Pooja Master, 2-12 cancel refund "nan", 2-15 devotee, 2-16 poojari,
  3-5 Annadanam, 3-6 Donation Master, 3-4 delete used hundi item (+ false audit row), 4-5/4-11/4-12 Other Sales &
  vendors, 6-4/3-18 more than 3 (qty) / 2 (money) decimals silently rounded (0-quantity slip), 5-9 return date 9999.
- Fix: one shared rule — reject non-finite numbers, bound lengths to the column size, check FKs/masters, strip
  spaces-only text, 422 with a plain message; commit only after validation. Tests per router.

### D. High/Medium — the same money shows differently on different screens (client needs to confirm the rules)
- Hundi gold/silver estimates counted as money: 7-1 (Consolidated, Monthly Trends, Dashboard, Analytics) and 3-3
  ("Cash Deposited", Hundi Bank Deposits). Oct: ₹7,61,971 vs ₹1,04,021 in the cash reports.
- Goods donations carrying an amount counted as money: 3-2, 7-7 (live already has 142 such rows, ₹8,25,702).
- Paid-then-cancelled bookings: 7-4. Analytics: 7-5 (lot sales, Open Sale missing), 7-6 (hundi by entry date),
  7-11 (growth % of another period), 7-13 (payment-mode split). 4-7 scheduled lots' base price as "Winning Bid".
  4-8 rejected Other Sales counted in Daily Closing. 7-14 unpaid bookings in Receipt Register. 3-14/7-18 hundi
  pending counts include rejected ones. 7-8 some reports group by the UTC day.
- Fix: one helper per head used by Reports, Dashboard, Analytics and Daily Closing (cash part of hundi only;
  valuables a separate "est." line; material donations never money). Tests that assert the screens agree.

### E. High/Medium — closed days can still change
- 7-3 a closed day's Daily Closing recomputes live (15 Jul: saved ₹1,58,589 vs shown ₹30,352 and a fake "Excess").
- 6-3 Stores closed-day lock covers only Record use (write-off, count, approval, cancel, move still change it).
- 7-16 an online payment is counted on the creation day (may be closed). 6-16 Stores day closable before the store began.
- Fix: return the stored snapshot for closed days; apply the closed-day check in every stores write. Tests.

### F. High/Medium — exports and role gaps
- Exports stop at 200 rows (screen asks for 10,000): 7-2, 3-11, 4-20; 7-9 blank From/To says "all records" but only
  this month. Fix: `validate_pagination(..., max_size=10000)` for exports + correct guard wording.
- API role gaps: 1-3/2-5 Poojari can (re)assign any booking's poojari; 6-8/7-12 Counter Staff can read Stock Reports
  and Stores Day Closing (valuations); 1-2 first-login password change only enforced by the screen; 1-14 2FA step
  issues a token to a user deactivated after the password step; 7-19 anyone can write EXPORT audit rows.

### G. High/Medium — booking rules
- 2-3 Sai Vratam Monthly (Pournami) quota 30 instead of 1 → performed twice when the next Pournami is < 30 days,
  devotee refused as duplicate; live bookings 7725–7764 already carry 30 (needs a data fix too).
- 2-4 reschedule of a Yearly booking keeps the old dates (never performed; Verify fails on the new date).
- 2-6 Life Long detected by plan NAME. 2-7 plan with no fee bills whatever amount is sent.
  2-10 `force=true` pooja delete hard-deletes its paid bookings. 2-13 Cancel shown on Completed bookings.

### H. High/Medium — approvals and stores rules
- 6-1 Store Manager can cancel a committee-approved count shortage / write-off (stock comes back, no committee).
  6-2 cancel works on pending / rejected shortages (overwrites the rejection).
- 5-2 approving a lower gold/silver weight leaves phantom grams "to tag". 5-3 pending weight change → piece can be
  issued but not returned at its real weight. 4-10 a rejected Other Sale can later be verified. 3-12 reject reason of spaces.
- 7-10 / 3-20 / 7-24 alerts left unread or pointing to nothing after another person decides.
- 3-7 / 6-5 two Committee logins share one member row — on the copy this came from the QA setup (qa_committee
  linked by hand); still add a unique rule and check live once (query in qa_report_6.md).

### I. Medium — donations / hundi rules
- 3-8 Card/Cheque/Online accepted with no reference (UTR rule bypass; cheque no. dropped). 3-13 unknown hundi item
  type counted as cash. 3-17 voided donations vanish though the dialog says they stay. 3-15 Counter Staff see "—"
  for material quantity. 3-21 7-digit mobile accepted in Annadanam. 2-14 counter bill without mobile via API.

### J. Medium/Low — login & users
- 1-4 two tabs: tab A shows the old user's menu while acting as the new one; /staff-login shows the form when signed in.
- 1-5 "Username / Employee ID" label but Employee ID never works. 1-8 login IDs from names can be Telugu/symbols;
  a deleted user's ID is reused (old records show the new person). 1-10 anyone can lock any account 15 min.
  1-12 username case-sensitive. 1-13 2FA tries off by one. 1-15 no reason shown after being signed out.
  1-16 no-access routes redirect silently. 1-17 public translate API unlimited. 1-9 foreign country codes offered.

### K. Needs a client decision (not built today)
- ~~5-4 no screen to mark a piece Missing~~ — BUILT 2026-12-14: Stock Register ⋯ "Report missing".
- ~~1-6 staff cannot change their own password~~ — BUILT 2026-12-14: header avatar menu → Change password.
- ~~1-7 2FA can't be switched on from User Management~~ — BUILT 2026-12-14: switch in the user form + unused settings rows removed.
- ~~3-9 the goods category "MEDICAL DONATION" forces 80G + PAN~~ — BUILT 2026-12-14: 80G for Medical money only.
- ~~3-10 80G receipts have no donor address~~ — BUILT 2026-12-14: address required on 80G, on receipt + report.
- ~~4-8 should rejected Other Sales count as money?~~ — DECIDED 2026-12-14: yes, until voided (doc fixed).
- ~~4-9 Admin void button for Other Sales~~ — BUILT 2026-12-14.
- ~~D: goods-donation amounts never money + the 142 old rows~~ — BUILT 2026-12-14: amount → estimated value (backup table).
- ~~5-5 purchased piece value~~ — BUILT 2026-12-14: bill amount ÷ quantity, a different value needs a reason.

### L. UI / layout / Telugu (23 + many Low)
- 2-11 alert pop-ups cover the Counter's Bill button. 3-25 Annadanam register wider than its card (Void clipped).
  6-17 Consumable Summary key columns off-screen at 1366. 7-25 Reports Total row wraps "₹"; export buttons wrap.
  7-27 phone: report result below a 34-item list. 5-17 Telugu chip cut off; 5-18 Telugu item history transliterates
  typed reasons. 5-19 return dialog weight box 30 px. 1-19/3-23/6-11 browser "Please fill out this field." (English
  in Telugu mode) instead of the app's message line. 2-17 validity date without year. 2-20 CSV without UTF-8 BOM
  (Telugu garbled in Excel). 1-18, 1-21, 2-18, 2-19, 2-21, 3-24, 3-26, 3-27, 4-18, 5-20, 6-14, 7-26 — see reports.

## Before go-live, check on the LIVE server (read-only)
1. `SHOW timezone;` on the live database must be `UTC` — the code's IST-day logic assumes it (7-15). The copy runs
   in Asia/Kolkata, which is why new rows looked 5h30m off during this test (not an app bug).
2. Whether Razorpay keys are set on live (decides how exposed group A is).
3. Duplicate committee-member links (query in qa_report_6.md, 6-5).

## Test data
All test records on the copy are prefixed QA2/QATWO, QA3…QA7 / "QA-ONE"; a snapshot of the copy from before the round
is `scratchpad/psbt_copy_before_qa.dump` (the copy can be reset). Nothing was done on the live site.
