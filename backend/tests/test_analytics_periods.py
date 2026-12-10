"""Analytics (2026-12-09):
- weekly / monthly trend buckets are built from the IST day (not UTC created_at) and use the
  ISO year with the ISO week, so labels sort in time order across New Year;
- the growth % compares the current period so far with the same number of days at the start
  of the previous period (1–9 Dec against 1–9 Nov, not against all of November).
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Donation
from app.routers import analytics as r

USER = SimpleNamespace(username="acct", role="Accountant", modules="Reports")


class Periods(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.n = 0

    def tearDown(self):
        self.db.close()

    def donate(self, utc: datetime, amount, voided=False):
        self.n += 1
        self.db.add(Donation(receipt_no=f"RCPT-{self.n}", donor_name="Ravi", fund="General", amount=amount,
                             mode="Cash", donation_type="Cash", voided=voided, created_at=utc))
        self.db.commit()

    def trend(self, granularity, start, end):
        return r.get_trends(metric="donation", granularity=granularity, start=start, end=end,
                            db=self.db, user=USER)["data"]

    # ── trend buckets ──
    def test_monthly_uses_ist_day(self):
        self.donate(datetime(2026, 11, 30, 20, 0), 100)   # = 1 Dec 01:30 IST
        self.donate(datetime(2026, 11, 30, 10, 0), 40)    # = 30 Nov 15:30 IST
        self.donate(datetime(2026, 12, 2, 10, 0), 7, voided=True)
        data = self.trend("monthly", "2026-11-01", "2026-12-31")
        self.assertEqual([(d["date"], d["count"], d["amount"]) for d in data],
                         [("2026-11", 1, 40.0), ("2026-12", 1, 100.0)])

    def test_weekly_uses_ist_day(self):
        self.donate(datetime(2026, 12, 27, 20, 0), 100)   # Sun 27 Dec UTC = Mon 28 Dec IST → 2026-W53
        data = self.trend("weekly", "2026-12-20", "2026-12-31")
        self.assertEqual([d["date"] for d in data], ["2026-W53"])

    def test_weekly_labels_sort_across_new_year(self):
        self.donate(datetime(2025, 12, 24, 6, 0), 10)     # Wed 24 Dec 2025 → 2025-W52
        self.donate(datetime(2025, 12, 29, 6, 0), 20)     # Mon 29 Dec 2025 → ISO 2026-W01
        self.donate(datetime(2026, 1, 2, 6, 0), 30)       # Fri 2 Jan 2026 → 2026-W01
        data = self.trend("weekly", "2025-12-20", "2026-01-10")
        self.assertEqual([(d["date"], d["amount"]) for d in data], [("2025-W52", 10.0), ("2026-W01", 50.0)])

    def test_daily_unchanged(self):
        self.donate(datetime(2026, 11, 30, 20, 0), 100)
        self.assertEqual(self.trend("daily", "2026-11-01", "2026-12-31"),
                         [{"date": "2026-12-01", "count": 1, "amount": 100.0}])

    # ── comparison periods ──
    def test_month_compares_same_days(self):
        self.assertEqual(r._comparison_periods(date(2026, 12, 9), "month"),
                         (date(2026, 12, 1), date(2026, 12, 9), date(2026, 11, 1), date(2026, 11, 9)))

    def test_month_end_capped_at_previous_month_end(self):
        self.assertEqual(r._comparison_periods(date(2026, 3, 31), "month")[2:],
                         (date(2026, 2, 1), date(2026, 2, 28)))

    def test_week_compares_same_weekdays(self):
        # Wed 9 Dec 2026: Mon 7–Wed 9 against Mon 30 Nov–Wed 2 Dec
        self.assertEqual(r._comparison_periods(date(2026, 12, 9), "week"),
                         (date(2026, 12, 7), date(2026, 12, 9), date(2026, 11, 30), date(2026, 12, 2)))

    def test_year_compares_same_days(self):
        self.assertEqual(r._comparison_periods(date(2026, 12, 9), "year")[2:],
                         (date(2025, 1, 1), date(2025, 12, 9)))

    def test_day(self):
        self.assertEqual(r._comparison_periods(date(2026, 12, 9), "day")[2:],
                         (date(2026, 12, 8), date(2026, 12, 8)))

    def test_growth_ignores_rest_of_previous_month(self):
        self.donate(datetime(2026, 12, 5, 6, 0), 1000)
        self.donate(datetime(2026, 11, 5, 6, 0), 1000)
        self.donate(datetime(2026, 11, 20, 6, 0), 5000)    # after 9 Nov — not compared
        with mock.patch.object(r, "ist_today", return_value=date(2026, 12, 9)):
            out = r.get_comparison(metric="donation", period="month", db=self.db, user=USER)
        m = out["metrics"]["donation"]
        self.assertEqual((m["current"]["amount"], m["previous"]["amount"], m["growth_amount"]), (1000.0, 1000.0, 0.0))
        self.assertEqual(out["previous"], {"start": "2026-11-01", "end": "2026-11-09"})


if __name__ == "__main__":
    unittest.main()
