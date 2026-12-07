# SSRI Medical Donations — Plan (PENDING TL APPROVAL)

**Status:** PLAN ONLY — NOT IMPLEMENTED. Waiting for the TL's decision (go ahead / changes).
**Recorded:** Wed 2026-10-28. **Client demo: Friday 2026-10-30. VERY IMPORTANT.**
Do not write any code for this until the user says the TL approved, or gives the changes.

## Client requirement (as understood)
1. The temple has two trusts: **SHRI** (existing: Shri Shirdi Sai Premsamaj) and **SSRI** (medical / healthcare work).
2. SSRI needs **Medical Donations**, placed inside the Donations section.
3. Medical donation data must be stored in a **separate database** from temple donations.
4. SSRI gets its **own login**. An SSRI user sees **only Medical Donations**, nothing else of the temple.

## Current code (checked 2026-10-28)
- Only one trust exists: `trust_name` in settings (`backend/app/routers/settings.py`), `site_content.py`.
- All donations are in one table `donations` (`Donation` model, `backend/app/models.py`).
- `User` has `role` + `modules` (CSV); there is no trust field. A single DB engine is built from `PG*` settings (`backend/app/config.py`, `database.py`).

## Proposed plan
1. **Separate database**
   - New PostgreSQL DB (e.g. `psbt_ssri`) on the same Azure server; a second engine and session in the app.
   - SHRI and SSRI data never share a table. It gets its own backup/export.
2. **Trust-based login**
   - Add a `trust` field on users (`SHRI` | `SSRI`); existing users become SHRI.
   - New role "SSRI Donation Staff": the menu shows only Medical Donations, reports and receipts.
   - The backend blocks SSRI users from all temple APIs, and SHRI users from the medical APIs. The Super Admin creates SSRI users.
3. **Medical Donations screens** (under Donations, SSRI only)
   - Category master: Free Pharmacy, Physiotherapy, Pathology Lab, Medical Equipment, General Medical Fund.
   - Entry form: donor, mobile, address, PAN, amount, mode Cash/UPI, UTR, 80G. Optionally material (medicines/equipment + qty).
   - Own receipt numbering `SSRI-RCPT-0001`, with the SSRI name, address and 80G number on the receipt.
   - List with filters (search, category, mode, date range, voided); void with a reason; Excel/PDF export.
   - Reports: daily, monthly and category-wise totals.
4. **SSRI trust settings** (separate): name, address, PAN, 80G no., receipt footer, own UPI ID/QR.
5. **Test** on a local throwaway DB (incl. access isolation both ways), then deploy.
   - Azure: create the new DB and add one app setting.

## Questions for the client / TL
1. SSRI full name, address, PAN, 80G/registration no.
2. Can the temple Super Admin also see medical donations, or only SSRI logins?
3. Cash only, or medicines/equipment too?
4. Online donation from the public website, or counter only?
5. Separate UPI ID / bank account for SSRI?
6. Is a separate DB on the same Azure server OK, or a fully separate server?

## Decision log
- 2026-10-28: Plan given to the user. Waiting for the TL. (Update here when the TL replies.)
