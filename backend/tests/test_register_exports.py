"""Register exports take every matching row (QA 2026-12-13, 7-2 / 3-11 / 4-20).

The Donation, Hundi, Auction, Annadanam and Other Sales registers download their file by asking the list
endpoint for size=10000. The lists used to clamp every request to 200 rows (helpers.MAX_PAGE_SIZE), so a file
and its Total silently held only the first 200. They now allow up to helpers.EXPORT_MAX_SIZE (10,000);
other lists keep the 200 cap. The Other Sales list loads each sale's committee member with the rows
(no query per row).
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.helpers import EXPORT_MAX_SIZE, MAX_PAGE_SIZE, validate_pagination
from app.models import Annadanam, Auction, Base, CommitteeMember, Donation, HundiCollection, WasteSale
from app.routers import donations as dn
from app.routers import misc
from app.routers import pooja_history as ph
from app.routers import reports as rr
from app.routers import waste as w

N = MAX_PAGE_SIZE + 5            # more rows than the ordinary page cap
ADMIN = SimpleNamespace(username="admin", name="EO", role="Administrator", modules="")
DAY = date(2026, 11, 10)


class RegisterExports(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add_all([CommitteeMember(id=i + 1, code=f"CM{i}", name=f"Member {i}") for i in range(N)])
        for i in range(N):
            self.db.add_all([
                Donation(receipt_no=f"R-{i}", donation_code=f"DON-{i}", donor_name="Ravi", fund="General",
                         amount=10, mode="Cash", donated_on=DAY),
                HundiCollection(code=f"HUN-{i}", counted_amount=100),
                Auction(code=f"AUC-{i}", item="Lamp"),
                Annadanam(code=f"ANN-{i}", donor="Sita", plates=10, amount=500, mode="Cash"),
                WasteSale(code=f"WMS-{i}", vendor_name="Scrap", material="Paper", weight_kg=1, rate=10, amount=10,
                          mode="Cash", committee_member_id=i + 1),
            ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def lists(self, size):
        return {
            "donations": dn.list_donations(start=DAY, end=DAY, page=1, size=size, db=self.db, user=ADMIN),
            "hundi": misc.list_hundi(page=1, size=size, db=self.db, user=ADMIN),
            "auctions": misc.list_auctions(page=1, size=size, db=self.db, user=ADMIN),
            "annadanam": misc.list_annadanam(page=1, size=size, db=self.db, user=ADMIN),
            "other sales": w.list_sales(q="", material="", mode="", start=None, end=None, sort_by="", sort_dir="desc",
                                        col_filters="", page=1, size=size, db=self.db, user=ADMIN),
        }

    def test_export_size_returns_every_row_and_the_true_total(self):
        for name, out in self.lists(10000).items():
            self.assertEqual(out["total"], N, name)
            self.assertEqual(len(out["items"]), N, name)            # was cut at 200
        self.assertEqual(self.lists(10000)["other sales"]["total_amount"], N * 10)

    def test_a_screen_page_is_still_a_page(self):
        for name, out in self.lists(50).items():
            self.assertEqual((out["total"], len(out["items"])), (N, 50), name)

    def test_the_export_cap_and_the_ordinary_cap(self):
        self.assertEqual(EXPORT_MAX_SIZE, 10000)
        self.assertEqual(validate_pagination(1, 50000, max_size=EXPORT_MAX_SIZE), (1, EXPORT_MAX_SIZE))
        self.assertEqual(validate_pagination(1, 10000), (1, MAX_PAGE_SIZE))     # other lists keep 200
        self.assertEqual(validate_pagination(0, -3, max_size=EXPORT_MAX_SIZE), (1, 1))
        self.assertEqual(ph.EXPORT_MAX_SIZE, EXPORT_MAX_SIZE)
        for name in ("donations", "hundi", "auctions", "annadanam"):
            self.assertEqual(self.lists(50000)[name]["size"], EXPORT_MAX_SIZE, name)
        with self.assertRaises(HTTPException) as cm:
            misc.list_annadanam(page=10 ** 6, size=50, db=self.db, user=ADMIN)   # annadanam had no bounds at all
        self.assertEqual(cm.exception.status_code, 422)

    def test_other_sales_list_reads_committee_members_with_the_rows(self):
        selects = []
        listener = lambda conn, cur, stmt, *a: selects.append(stmt) if stmt.lstrip().upper().startswith("SELECT") else None
        event.listen(self.engine, "before_cursor_execute", listener)
        try:
            self.db.expunge_all()
            out = w.list_sales(q="", material="", mode="", start=None, end=None, sort_by="", sort_dir="desc",
                               col_filters="", page=1, size=10000, db=self.db, user=ADMIN)
        finally:
            event.remove(self.engine, "before_cursor_execute", listener)
        self.assertEqual({s["committee_member_name"] for s in out["items"]}, {f"Member {i}" for i in range(N)})
        self.assertLessEqual(len(selects), 5)          # count + sum + rows — not one per sale (was 200+)


class RangeTooLarge(unittest.TestCase):
    """QA 2026-12-13, 7-17: the message no longer sends the user to Monthly Trends, which has the same limit."""
    def test_message_and_monthly_trends_limit(self):
        from unittest import mock
        req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        for report in ("Consolidated Summary", "Monthly Trends"):
            with mock.patch("app.routers.reports.enforce_rate_limit"):
                with self.assertRaises(HTTPException) as cm:
                    rr.generate_report(report, req, date(2025, 1, 1), date(2026, 12, 13), None,
                                       SimpleNamespace(username="acc", role="Accountant"))
            self.assertEqual(cm.exception.status_code, 422)
            self.assertNotIn("Monthly Trends", cm.exception.detail)
            self.assertIn("Please choose a shorter period.", cm.exception.detail)


if __name__ == "__main__":
    unittest.main()
