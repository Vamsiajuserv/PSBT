# Staff alerts (live bell) — built 2026-11-13

Client ask: notify each role **within seconds** when something needs them. Polling was rejected
(constant requests and still late); we used **Server-Sent Events (SSE)**: free, built into browsers
and FastAPI, with no new service or Azure cost.

## How it works
- `backend/app/staff_alerts.py`: `push_alert()` saves a `StaffAlert` (table `staff_alerts`, read
  state in `staff_alert_reads`) addressed to roles, then wakes the open streams.
- `backend/app/routers/alerts.py`:
  - `GET /api/alerts` (latest + unread), `POST /api/alerts/read`, `GET /api/alerts/stream` (SSE).
  - Each stream checks the same-instance wake-up every 0.5 s and re-reads the table every 3 s,
    so alerts saved on another Azure instance still arrive within seconds. No LISTEN/NOTIFY or
    Redis is needed.
  - Keep-alive ping every 20 s; login re-checked every 60 s; the stream ends after 5 min and the
    screen reconnects, catching up with `?after=<last id>`.
  - `startup.sh` adds `--timeout-graceful-shutdown 10` so open streams never hold up a deploy.
- Frontend `components/admin/AlertBell.jsx` (header, every role):
  - Badge count, toast with a chime (sound on/off), dropdown, mark read, click opens the screen.
  - Reads the stream with `fetch()` so the normal Bearer header is sent.
  - Falls back to polling every 30 s while the stream is down.
  - Text is built on screen from `params`, so it shows in English or Telugu.
  - The Admin's dropdown links to the old SMS / Email / WhatsApp page.
- Verified 2026-11-13 on a throwaway DB: the toast appeared 0.04–0.2 s after the donation was saved.

## Alerts page (sidebar, every role) — 2026-11-13
- `/admin/alerts` (`pages/admin/Alerts.jsx`; API `GET /api/alerts/page`):
  - Every alert for the role from the last 90 days, read and unread. "Mark all read" never
    removes anything; read rows show "✓ Read".
  - Categories on the left (= the event) with counts and unread counts; on a phone they are a chip row.
  - Filters: All / Unread, All / Today / 7 Days / 30 Days / Custom dates, and search (donor, item, receipt).
  - Grouped by day (Today, Yesterday, date). Mark one read, one category read, or all.
  - Updates live: the bell publishes new alerts (`lib/alerts.js`).
- Sidebar "Alerts" with a red unread badge for every role (after Verify Ticket; the Stores
  Officer has it after Stores Overview). The Admin's old "Notifications" item is now
  "SMS / Email Settings".
- Retention: `KEEP_DAYS = 90`. Older alerts are hidden and deleted when the next alert is saved.

## Who gets what (client decisions 2026-11-13)
| Event | Roles |
|---|---|
| Medical donation (80G) | Administrator + Accountant |
| Gold / Silver (material) | Stores Officer + Administrator |
| Other material (oil, rice, lamps …) | Stores Officer (link: Receive & Tag for every item — consumables too, 2026-12-08) |
| Sponsorship | Administrator |
| Annadanam sponsorship (Annadanam screen) | Administrator (no kitchen role exists yet) |
| Cash ≥ Settings → Staff Alerts → Big Donation Alert (default ₹10,000; 0 = off) | Administrator |
| Normal cash donation | **No alert** (routine; dashboard / daily closing) |
| New devotee registered | **No alert** (client: skip) |

## Hundi counts (client decision 2026-11-13), category "Hundi"
Alerts can now also be addressed to particular logins (`staff_alerts.users` = ",3,7,", added by
`migrate.py`); `visible()` matches the role OR the user id.
| Step | Who |
|---|---|
| Count saved | The logins linked to the 2+ **assigned** committee members ("waiting for your approval"; other committee members get nothing) + Administrator |
| A member approves | Their own alert is marked read automatically (the other member's stays) |
| Rejected | Administrator + the login that counted it (with the reason) |
| Corrected & resubmitted | The same assigned members again ("approve again") + Administrator; the counter's "rejected" alert is marked read |
| Fully approved (or Admin override) | Counter Staff + Administrator ("deposit the cash" / "store the valuables"); Accountant: information only, stage `verified_info` (2026-12-08) |
Code: `hundi_alert()` in `staff_alerts.py`, called from `routers/misc.py`; tests in `tests/test_hundi_alerts.py`.
Links (2026-12-08): every Hundi / Auction / Other Sales alert opens its list with no date limit
(`start=&end=`, the lists open on this month) — waiting-for-approval alerts filtered to pending
(`?verification=Pending%20Verification`, `?approval=Pending`, `?verification=Pending`), the others
searched to the record (`?q=<code>`). Built by `list_link()` in `staff_alerts.py`.

## Auctions (client decision 2026-12-10, replaces 2026-11-13), category "Auction"
**Workflow change:** no approval before the auction. Creating (single re-auction or lot from stock) needs a
date today or later and the **committee member who will be present**. The **result** (Sold / Unsold) waits
for that member's approval — or the Administrator's, recorded "on behalf of {member}" in the audit log and
the auction history; never the person who recorded it. Until approved: no payment, no receipt, no
re-auction, and a lot moves no stock. Rejected (reason ≥ 5 characters) → Counter Staff correct it and it
waits for the same member again. Lot auctions: each item has its own base price (lot base = the sum).
Old auctions still waiting for the before-auction approval were set to Approved (`migrate.settle_old_auction_approvals`);
a result with no member is approved by the Administrator. See `docs/plans/AUCTION-FINDINGS.md` (last section).

New field: `auctions.committee_member_id` (FK committee_members). The result state reuses
`verification_status` (Pending → Verified / Rejected). Endpoints: `POST /api/auctions/{id}/verify`,
`/reject` (reason), `GET /api/auctions/members` (picker: active members + `has_login`). The 2026-11-13
`/approve`, `/decline`, `/resubmit` endpoints were removed (the columns stay for history).

| Step | Who |
|---|---|
| Created / re-auction | No alert |
| Result recorded or corrected (`stage: result`) | The login(s) linked to the chosen member ("waiting for your approval") + Administrator; member with no login → Administrator only. Other committee members get nothing |
| Result approved (`result_approved`) | Counter Staff + Administrator; the "waiting" alert is marked read for the member and the Administrators |
| Result rejected (`result_rejected`) | Counter Staff + Administrator, with the reason; the "waiting" alert is settled |
The "Waiting Approval" tile / `?verification=Pending` list shows results waiting for approval — a Committee
login sees only those assigned to its member. Alerts saved before 2026-12-10 (stages approve / approved /
rejected) keep their text on screen.
Code: `auction_alert()` / `settle_auction_result()` in `staff_alerts.py`; tests in `tests/test_auction_alerts.py`,
`test_auction_workflow.py`, `test_auction_lots.py`.

## Adding an event later
Call `push_alert(db, "<event>", "<English title>", [roles…], params={…}, link="/admin/…")` after
the commit, add a `case` in `alertText()` (AlertBell.jsx) with Telugu, and add tests in
`backend/tests/test_staff_alerts.py`. The user is reviewing the sidebar role by role for more events.

## Other Sales (waste / scrap material) — client decision 2026-11-13, category "Other Sales"
The money is already collected when the sale is recorded; a Committee member then verifies it.
| Step | Who |
|---|---|
| Sale recorded | Committee ("waiting for verification"; one member is enough) |
| Verified, or voided by the Admin | No alert; the Committee alert is marked read for every member |
| Rejected | Counter Staff + Administrator, with the reason |
Not built (optional, ask the client): an Admin alert for a big sale above a Settings amount.
Access fix (2026-11-13): the Committee opens Other Sales to verify / reject even without the Counter
module (`RequireModuleOrRole` in `security.py`; `alsoRoles` in `auth/access.js`); recording stays blocked.
The Verify / Reject buttons now also show for the Administrator (the screen checked only the old "Admin" name).
Code: `other_sale_alert()` in `staff_alerts.py`, called from `routers/waste.py`; tests in `tests/test_other_sale_alerts.py`.

## Stores approvals — client decision 2026-11-15 (user: "yes add alerts for the committee approvals"), category "Stores approvals"
| Step | Who |
|---|---|
| Write-off asked (damaged piece, or a missing piece reported lost) | Committee — "Write-off waiting for approval" |
| Gold / silver change asked (lower weight / other purity, or another weight on return) | Committee — "Gold / silver change waiting for approval" |
| Stock count shortage (consumables count below the book) | Committee — "Stock count shortage waiting for approval" |
| Approved | No alert; the Committee alert is marked read for every member |
| Rejected | Stores Officer + Administrator, with the reason |
Extra stock found in a count becomes a manual entry (no new alert). Code: `stores_alert()` in `staff_alerts.py`, called from
`routers/stores.py`, `stores_issue.py`, `consumables.py`; display `storesText()` in `frontend/src/lib/alerts.js`;
tests in `tests/test_stores_alerts.py`.

## Review status (2026-11-13)
- Counter Staff sections: done (Donations, Annadanam, Hundi, Auction, Other Sales). Bookings, Sevas, Devotees and
  Payments need no alerts (routine, no approval step).
- Next, with the Stores Officer review: Open Sale (Counter Staff to hear about new pieces and their price) and manual
  stock entries waiting for Committee verification.

## More Stores alerts — user decision 2026-12-08 ("do A, B, C alerts")
| Event | Who | Link | Cleared |
|---|---|---|---|
| (A) Manual stock entry with no bill, waiting for verification | Committee ("Stock entry waiting for verification") | Manual Entries | Verified or rejected by one member clears it for all |
| (A) Manual stock entry rejected | Stores Officer + Administrator, with the reason | Manual Entries | — |
| (B) Pieces put on Open Sale by the Committee | Counter Staff ("Pieces put on Open Sale": count, tags, price) | Open Sale | — |
| (C) Fewer arrived at the store than billed / counted (SHT-…), counter receipt or Hundi custody | Committee + Administrator ("Fewer items arrived at the store") | Receive & Tag → Shortages | Rest received, or a member closes the shortage |
A bought entry with a bill counts at once and alerts nobody. Category: A and C under "Stores approvals"; B is its own
"Open Sale" category. Code: `stores_alert()` stages `manual` / `shortage` / `settled` and `open_sale_alert()` in
`staff_alerts.py`, called from `routers/stores.py`, `stores_receive.py`, `open_sale.py`; tests `MoreStoresAlerts` in
`tests/test_stores_alerts.py`. Not built (asked, not chosen): Items Lent Out overdue, consumable low stock / expiring.


## ONE committee member approves — client rule 2026-12-10 (copied from Auction)
Wherever a record waits for the Committee, the person recording it picks ONE member from the Committee Member
Master (a list, never typed; required — 422 if missing, unknown or inactive). Applies to:
Other Sales (replaces the free-text "Verified By"), stores write-off (damaged / lost), gold / silver weight change
(lower weight, or another weight on return), consumable count that does not match the book, fewer arrived at the
store (receipt or Hundi custody), and manual stock entries without a bill no.

| Who | What |
|---|---|
| The chosen member's login(s) | The "waiting" bell alert; the only Committee login that may approve / reject |
| Administrator | Also gets the alert (as on Auction); may approve / reject **on behalf of** the member — written on the record ("admin on behalf of R. Rao") and in the audit log. A member with no login → the Administrator approves |
| The person who recorded it | Can never approve it (403), even the Administrator |
| Any other member | 403 "Only {name} (the committee member chosen) or the Administrator can approve or reject this." |

Old pending rows (saved before 2026-12-10, no member): any Committee member or the Administrator may decide them,
and their alerts went to the whole Committee — nothing to migrate.
Not an approval: the Hundi **Officer** is now required and picked from the master (active members only, checked on
the server); still stored by name, approves nothing. Users: a Committee-role login must be linked to a member (422).
Open Sale unchanged. Code: `app/committee.py` (pick_member, check_approver, member_logins), `staff_alerts._approvers()`,
`GET /api/committee/approvers`, `frontend/src/components/admin/CommitteeMemberSelect.jsx`; new column
`committee_member_id` on waste_sales, store_receipts, manual_stock_entries, consumable_uses, missing_cases.
Tests: `tests/test_committee_approvals.py`, `test_other_sale_alerts.py`, `test_stores_alerts.py`.
