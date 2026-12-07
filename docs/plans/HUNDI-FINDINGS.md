# Hundi — findings & use cases (2026-11-15) — NOTHING CHANGED YET

Checked on the test copy: code review (`misc.py` hundi router, `Hundi.jsx`, Hundi Item Master, Daily Closing),
30 API probes across all roles, browser look as Counter Staff and Committee.

## Use cases
| # | Use case | Today |
|---|---|---|
| U1 | Open the hundi, count item-wise (notes, coins, foreign currency, gold / silver by weight, jewellery) with ≥2 committee members present; record the count | ⚠ H1–H5 |
| U2 | Two of the assigned committee members approve (or one rejects with a reason) | ✅ solid (2 different members, not the counter, no double approval) |
| U3 | Correct a rejected count and resubmit — approvals start again | ✅ (any Counter Staff — H8) |
| U4 | Deposit the cash in the temple bank account with the challan number | ✅ only after verification, proof required (H6) |
| U5 | Hand the valuables to the vault (store location, custodian) → Stores tags the pieces | ⚠ H7 |
| U6 | See the month: counted, deposited, pending deposit, pending custody | ⚠ H10 |
| U7 | Daily Closing for the day | ❌ H9 |
| U8 | Fix a count entered by mistake (duplicate / wrong day) | ❌ H11 — no way |

## Problems
**Money / data**
- **H1 Committee members can record a count** (the Record button shows for them and the server accepts it). The
  committee is meant to witness and approve, not record — separation of duties.
- **H2 The item's type comes from the screen, not the Hundi Item Master.** Gold sent as type "Cash" was taken as
  ₹2,00,000 of cash: it goes to "Pending Deposit" and never to the vault / Stores. An item not in the master
  ("Whatever") is accepted and counted as cash. The form lets staff type a new item name.
- **H3 A line of −₹5,000 or ₹0 is accepted** when recording (the correction step already refuses it).
- **H4 Back-dating**: a count dated 3 months ago was accepted (only closed days are refused).
- **H5 Officer** is free text ("Select or type name").
- **H6 The same challan number** was accepted on two deposits (fine if one bank deposit carried both counts —
  but nothing shows they belong together).
- **H7 Valuables go to the vault with no custodian named** (custodian is optional free text).
- **H8 Any Counter Staff can correct a rejected count** (the code comment says "the one who counted it").
- **H9 Daily Closing adds every count's full amount as cash on the collection day** — pending, rejected and the
  rupee value of gold / jewellery included. Today's test day showed ₹8,22,460 "cash" from Hundi. Hundi cash does
  not pass through the counter drawer at all — it goes to the bank.
- **H10 The month figures** (tiles) include counts still pending or rejected.
- **H11 No void** for a count entered by mistake — it stays in the register forever (reject → resubmit only).

**Set-up (check on the live site)**
- **S1** No Committee login was linked to a Committee Member → nobody but the Administrator override can approve.
- **S2** No Store Location → valuables cannot be put in custody.
- **S3** Gold / silver by weight needs the day's rate (refused clearly when missing — OK).

## Questions → suggested answers (from the use case)
- Q1 Who records a count? → **Counter Staff and Administrator only**; the Committee approves.
- Q2 Items? → **Only Hundi Item Master items**; the server takes the type and unit from the master.
- Q3 Line values? → **Every line more than ₹0.**
- Q4 Dates? → Same rule as donations: Counter Staff today; Administrator up to "Days Back for Late Entries".
- Q5 Daily Closing? → **Hundi on its own row, not in the counter's cash**: verified cash only (valuables never).
- Q6 Month tiles? → Verified counts only; pending shown on its own.
- Q7 One challan for two counts? → **Allowed** (one bank trip), and each count shows "challan also used for HUN-…".
- Q8 Custodian? → **Required — a Committee Member** from the master.
- Q9 Correction? → Any Counter Staff (the team changes); who corrected is already recorded.
- Q10 Wrong / duplicate count? → **Administrator void with a reason**, only before it is verified.
- Q11 More than one hundi box? → If yes, a "Hundi boxes" list in Settings and the box chosen on each count. (**Your answer needed.**)
- Q12 Denomination tally (₹500 × n …)? → Optional tally that fills the Cash Notes line. (**Your answer needed.**)
- Setup: Administrator gets a clear warning on the Hundi screen when no committee login is linked / no store location exists.

## Decisions (2026-11-15, user: "yes go ahead with your suggestions, one hundi box only")
Q1–Q10 as suggested; Q11: **one hundi box** — no box list; Q12: optional denomination tally (fills the Cash Notes
line); the set-up warning for the Administrator. A wrong count is voided by status ("Voided", reason in the notes)
so no new columns are needed.

## Built (2026-11-15)
**Server** (`misc.py` hundi router)
- Recording and correcting: Counter Staff / Administrator (`h_record`); the Committee only approves / rejects.
- Lines: Hundi Item Master items in use only; name, type and unit taken from the master (the type decides bank
  or vault); every line above ₹0 (create and correction).
- Dates: Counter Staff today; Administrator up to "Days Back for Late Entries"; never future.
- Custody: the custodian must be an active Committee Member.
- `challan_shared_with` on each row (one bank trip for several counts).
- `DELETE /api/hundi/{id}`: Administrator voids a pending / rejected count (status "Voided", reason in the notes),
  not once verified, not on a closed day; voided counts are hidden unless filtered for.
- `GET /api/hundi/setup`: linked committee logins and store locations (Administrator warning).
- Month tiles: verified counts only; `pending_verification_amount / count` on their own.
- Daily Closing: Hundi removed from the counter's modules and totals / expected cash; `hundi` block = verified
  counts of the day, cash part only (+ waiting for approval).
- Reports / dashboard / analytics: Hundi money = verified counts; cash reports count the cash part only; the
  register lists every status except Voided.
**Screens**
- Hundi: "Record New Collection" for Counter Staff / Administrator only; items from a list; date locked for
  Counter Staff; optional "Count by denomination" (₹500 … ₹1 notes and coins → fills the line, kept in its remarks);
  custodian chosen from committee members; Administrator "Void count"; "Challan also for HUN-…"; Voided filter;
  month tile "verified · N waiting for approval"; Administrator warning when fewer than two committee logins are
  linked or no store location exists; date under the Hundi ID (fits at large text).
- Daily Closing: Hundi line under the module table — "Verified cash for the bank … Not part of the counter cash".
Tests: `test_hundi_rules.py` (11); hundi alerts / counting time / two-member / store-receive tests updated to the
new rules. Browser: 16 checks (Counter Staff, both committee members, Administrator, Accountant).
