# Donations — findings & use cases (2026-11-15) — NOTHING CHANGED YET

Checked on the test copy: code review (`routers/donations.py`, `donation_master.py`, Annadanam in `misc.py`,
`pages/admin/Donations.jsx`, `annadanam/shared.jsx`), 30 API probes, browser walkthrough as counter1.

## Use cases
| # | Use case | Today |
|---|---|---|
| U1 | Cash donation — walk-in or registered devotee — receipt printed | ⚠ walk-in mobile lost (D1) |
| U2 | Online donation with UTR | ⚠ UTR reusable (D3) |
| U3 | Medical donation with 80G receipt + PAN | ✅ only Medical, PAN required |
| U4 | Material: gold / silver weighed and valued at the day's rate → tagged in Stores; rice / ghee → Consumables (expiry) | ✅ (wrong-type category accepted — D2) |
| U5 | Sponsorship (festival, aarti, annadanam) | ✅ |
| U6 | Annadanam: persons × rate, occasion, date | ⚠ rate editable, no void (D8) |
| U7 | Find a donation (name / mobile / receipt), filter, export the register | ⚠ mobile search finds nothing (D1) |
| U8 | Reprint a receipt | ✅ |
| U9 | Void a wrong receipt (Administrator, with reason) | ⚠ also on a closed day (D5) |
| U10 | Category master (Administrator) | ⚠ Reset (D9) |
| U11 | Devotee page shows their donations | ⚠ only if picked from the search, never for walk-ins (D1) |

## Problems
**Money / data (server)**
- **D1 The donor's mobile is never saved.** The form has "Mobile (Optional)" and validates it, but the save
  leaves it out (and the server schema has no field). So: list search by mobile finds nothing, no SMS to
  walk-ins, and a walk-in is never linked to a devotee record (not on any Devotee page).
- **D2 Any category is accepted** — a typed name ("Random Typed Fund"), a switched-off category, a Cash category
  for a Material donation. The category box lets staff type freely. Reports split; 80G depends on the name
  containing "medical".
- **D3 UTR**: the same UTR was accepted twice, and a UTR already on a pooja booking; the 12–22 length rule is only
  in the browser (server took "12"). Annadanam online needs no UTR at all.
- **D4 Back-dating**: the donation date is editable — 2 years ago was accepted (only closed days are refused).
  Money received today can land in an old month and change reports already shared.
- **D5 Void on a closed day**: an Administrator voided a donation from a closed day — that day's closing no
  longer matches the register.
- **D6 Very large amounts**: ₹5 crore saved with no confirmation (a typo is easy).
- **D7 Server "today"** is the server clock (UTC on Azure): 00:00–05:30 IST counts today as "future", and the
  "Today's donations" tile counts by UTC. Low impact (temple opens 6 AM); cross-cutting.
- **D8 Annadanam**: the per-person rate (Settings ₹50) can be changed by staff on the form; no void / cancel.
- **D9 Donation Master "Reset"** deletes every category and re-creates a standard list with different names
  ("General Donation (Hundi)" → "General Donation") even when donations exist (only stock blocks it). Renaming a
  Cash category (e.g. Medical) is not guarded.

**Screen**
- **S1** Two ways to name a donor (devotee search vs name + mobile); typing a registered mobile does not link the
  devotee (Counter Billing does).
- **S2** Counter Staff see "—" instead of amounts in the list, even for donations they just recorded.
- **S3** UTR rule differs: Donations 12–22 characters, Bookings 6–40.

## Questions → suggested answers (from the use case)
- Q1 Back-dating? → Counter Staff: today only. Administrator: up to 7 days back, open days only.
- Q2 Void on a closed day? → Blocked; the correction is a refund on today's date (Daily Closing has refunds).
- Q3 Large amounts? → Ask to confirm above the "big donation alert" amount in Settings.
- Q4 Annadanam rate? → Fixed from Settings (server applies it); anything extra is a separate donation.
  Add an Administrator void with reason, like donations.
- Q5 Walk-in donor with mobile? → Save it; link the devotee on that number or register them (same as Counter).
- Q6 Counter Staff amounts? → Keep hidden in the list (privacy rule), show on their own receipt only.
- Q7 Reset? → Refuse once any donation exists (fresh install only).
- Q8 UTR? → One rule everywhere: 6–40 letters/digits, required for online, never on two bills (donation,
  booking or annadanam).

## Decisions (2026-11-15, user: "yes go ahead with your suggestions")
All suggested answers Q1–Q8 approved. Plus: **anything the temple may need to change goes in Admin Settings with a
plain explanation** — there is no IT team to change code. So:
- New Settings section **"Donations & Payments"**: UPI ID and payee name (the QR on Counter / Advance Booking —
  could not be changed from any screen before), bank list (Hundi forms), Annadanam rate per person (was not on
  the screen either), days back an Administrator may date a donation (default 7), and the amount above which a
  donation asks "Are you sure?" (default ₹1,00,000 — kept apart from the ₹10,000 alert so counter staff are not
  asked on every big donation).
- Also not editable on any screen (other modules, later): public-site social links, Panchangam / temple location.

## Built (2026-11-15)
**Server**
- Donations: the donor's mobile is saved; a 10-digit mobile links the devotee on it or registers them (not
  "Anonymous") — shared `devotees.link_devotee_by_mobile` (Counter Billing uses it too); list search includes mobile.
- Category must be a Donation Master category, in use, of the donation's kind.
- One UTR rule on every bill (`helpers.assert_utr`): 6–40 letters/digits, required for online, never on two
  bills across bookings, donations and annadanam (a cancelled / voided bill frees it).
- Date: Counter Staff today only; Administrator up to `donation_backdate_days` back (Settings, default 7); never
  future. Server "today" is IST everywhere money dates are checked (`assert_txn_date_open`).
- Above `donation_confirm_amount` (Settings, default ₹1,00,000; 0 = never) the counter must confirm.
- Void refused on a closed day ("record a refund today instead").
- Annadanam: rate from Settings (client rate ignored), UTR rule, date rule, mobile links the devotee; new
  Administrator void (`DELETE /api/annadanam/{id}`, reason kept; `annadanam.voided`, `void_reason` columns);
  voided entries left out of the list, stats, Daily Closing, reports, analytics, dashboard and devotee page.
- Donation Master: reset refused once donations exist; a category with donations is not renamed or deleted
  (switch it off instead).
- Settings: `donation_backdate_days`, `donation_confirm_amount` (+ validation of these, annadanam rate, UPI ID,
  bank list); `/settings/config` returns them.

**Screens**
- Donations drawer: mobile → "Registered" link or "New devotee — registered on this mobile"; category is a list;
  Administrator date picker (N days back); UTR 6–40; "Is the amount right?" above the Settings amount.
- Annadanam: rate shown from Settings (read-only); payment time fixed for Counter Staff; Administrator "Void
  receipt" in the register.
- Settings › **Donations & Payments**: UPI ID + payee name, annadanam rate, days back, confirm amount, banks —
  each with a plain explanation.

Tests: `backend/tests/test_donations_rules.py` (22); older donation / staff-alert / hundi tests updated to the new
rules. Browser: 25 checks across Counter Staff, Administrator, Accountant, Committee.
