# ADR-0006 — Pournami, Amavasya and festival days from an in-house almanac engine

- Status: Accepted
- Date: 2026-10-09

## Context

Pournami (Sai Vratam), Amavasya and Hindu festival dates drive bookings, the
Calendar and the devotee site. They came from three sources that disagreed:

- a `tithis` table loaded once from an external sync — it used the
  vratam-day convention, so it put Pournami a day before TTD in 6 of 24 months
  (e.g. 25 Oct 2026 vs TTD's 26 Oct) and used North-Indian month names
  ("Kartika Amavasya (Diwali)");
- `lunar.py` (Swiss Ephemeris) computing sunrise at **Shirdi**, which put
  Margashira Pournami 2026 on 23 Dec (TTD: 24 Dec); `pyswisseph` was also not in
  `requirements.txt`, so Azure and Windows silently fell back to the table;
- Prokerala, which has **no festival endpoint** (verified against its v2 spec)
  and charges 2,000 credits per lunar-month lookup.

The temple follows the **TTD panchangam**. No free or paid API is an authority on
which day a temple observes — every provider applies its own rule and location.

## Decision

1. **One engine, in-house** — `backend/app/almanac.py`, pure calculation with
   PyEphem (ready-built wheels for Windows/Linux, Python 3.11–3.13; matched Swiss
   Ephemeris within 12 s over 2025–2030). No network, no credits, works for any year.
2. **TTD rules.** Sunrise is computed for **Tirumala** (setting
   `panchang_latitude/longitude`). Pournami/Amavasya = the tithi at sunrise
   (vridhi → first day, kshaya → day the tithi begins). Lunar months are Amanta
   with Lahiri ayanamsa; a month without sankranti is Adhika.
3. **Festivals are rules in code, each proven by tests** against official dates
   (Telangana government holiday GOs 2025/2026, TTD Garuda Seva schedules): the
   kala (sunrise, madhyahna, aparahna, pradosha, nishita) that reproduces the
   official day is the rule. Telugu practice differs from textbook rules for
   Sri Rama Navami and Sri Krishna Ashtami (sunrise). Makara Sankranti moves to
   the next day when the Sun enters Makara after midday.
4. **Stored, reviewed, published** — table `almanac_events`. The server keeps
   this year + the next two generated. Days the engine is sure about are
   published automatically; close calls (boundary within 30 min of sunrise /
   the kala, vridhi/kshaya, kala on two days, sankranti near a new moon) stay
   provisional until an Administrator confirms or moves them (with a reason) in
   **Pooja Management → Pournami & Festivals**. Recalculation never touches a
   day a person confirmed or moved.
5. **Every screen reads the almanac**: Counter, Advance Booking, Calendar,
   Festival Master, dashboard alerts and the public Festivals page
   (`GET /api/almanac`, `GET /api/public/almanac`). The server rejects a
   Pournami-plan booking (`plan.tithi_type = Pournami`) on any other day.
6. **Festival Master** entries link to an almanac festival (`almanac_code`);
   linked entries are shown once and flagged when their dates miss the almanac day.
7. **Retired:** the `/api/tithis` router, `/api/prokerala/festivals`,
   `/api/prokerala/pournami`, the seeded Pournami list and the frontend
   `TithiAPI` / `ProkeralaAPI` clients. The `tithis` table is kept, unread, so
   its historical rows are not lost.

## Consequences

- Dates match TTD by construction and are covered by CI: 17 TTD Pournami days,
  12 Amavasya days and 22 official festival days fail the deploy if they drift.
- The only manual work is confirming a handful of flagged days a year against
  the TTD calendar (dashboard reminds four months ahead, and from October for
  the next year).
- Adding a festival means adding a rule **with an official-date test**; rules
  without a verifiable source (Datta Jayanti, Vaikunta Ekadashi, Varalakshmi
  Vratam…) are deliberately not shipped.
- The daily Panchangam panel (`/api/panchangam/*`) now uses the same PyEphem
  astronomy (`app/panchangam.py`) at the temple's own location (settings
  `temple_latitude/longitude`), with tithi/nakshatra/yoga/karana end times. It
  matches Swiss Ephemeris for every day of 2025–2027 except two yogas that change
  within seconds of sunrise, and Drik Panchang (Hyderabad) within 2 minutes.
  Times are astronomical (drik); TTD's printed (Siddhantic) times can differ by
  up to about an hour. `lunar.py` is no longer imported anywhere.
- Follow-up, not done here: the remaining `/api/prokerala/*` endpoints are
  unauthenticated and spend API credits per call — put them behind admin auth or
  remove them if Prokerala is not adopted; delete `lunar.py`.
