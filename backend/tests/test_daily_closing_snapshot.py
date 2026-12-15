"""Daily Closing (QA 2026-12-13):
- 7-3: a closed day shows the figures signed off (stored totals, heads, opening cash, refunds, expected /
  actual cash, difference), never figures recomputed now; `changed_since_closing` / `live_total` tell the
  screen when the day's live figures differ. An older closing with no (or an unreadable) stored breakdown
  never breaks the screen: its totals stay the signed ones.
- 7-23: a drawer counted as all-zero notes is a real ₹0 count (it closes a day whose expected cash is ₹0;
  against a non-zero expected cash it needs the usual closing note).
The clock is frozen. Run from backend/:  python -m unittest discover -s tests -t .
"""
import json
import unittest
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Booking, DailyClosing, Refund, Setting
from app.routers import daily_closing as dc
from app.schemas import DailyClosingCloseIn

DAY = date(2026, 7, 15)
NOON_UTC = datetime(2026, 7, 15, 6, 0)          # 15 Jul 11:30 IST
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role, modules="Reports")


ADMIN = login("admin", "Administrator")
ACCOUNTANT = login("acc1", "Accountant")


class Base_(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        for target, value in (("app.routers.daily_closing.ist_today", DAY), ("app.routers.daily_closing.log_action", None)):
            p = mock.patch(target, return_value=value); p.start(); self.addCleanup(p.stop)
        self.db.add(Setting(skey="opening_cash", svalue="1000"))
        self.db.commit()
        self.n = 0

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def booking(self, amount, mode="Cash", at=NOON_UTC):
        self.n += 1
        self.db.add(Booking(booking_code=f"BK{self.n:06d}", devotee_name="Ravi", seva_name="Archana", amount=amount,
                            status="Confirmed", payment_status="Paid", payment_method=mode, created_at=at))
        self.db.commit()

    def close(self, user=ACCOUNTANT, **kw):
        return dc.close_day(DailyClosingCloseIn(date=DAY, **kw), REQ, self.db, user)

    def summary(self):
        return dc.summary(DAY, self.db, ACCOUNTANT)


class ClosedDayShowsItsSnapshot(Base_):
    def test_closed_day_keeps_the_signed_figures(self):
        self.booking(500)
        self.booking(300, mode="UPI")
        self.close(denominations={"500": 3})                    # 1,000 opening + 500 cash = 1,500 counted
        s = self.summary()
        self.assertTrue(s["closed"])
        self.assertFalse(s["changed_since_closing"])
        self.assertEqual((s["total"]["total"], s["expected_cash"], s["actual_cash"], s["difference"]), (800, 1500, 1500, 0))
        # later: a booking lands on the day another way, the opening cash setting changes, a cash refund is entered
        self.booking(200)
        self.db.query(Setting).filter(Setting.skey == "opening_cash").update({"svalue": "5000"})
        self.db.add(Refund(refund_code="RF-1", entity_type="Booking", amount=50, mode="Cash", refund_date=DAY))
        self.db.commit()
        s = self.summary()
        self.assertEqual(s["total"], {"cash": 500, "upi": 300, "total": 800, "count": 2})
        self.assertEqual((s["opening_cash"], s["refunds"], s["cash_refunds"], s["expected_cash"]), (1000, 0, 0, 1500))
        self.assertEqual((s["actual_cash"], s["difference"], s["net_collections"]), (1500, 0, 800))
        self.assertEqual((s["cash_txns"], s["upi_txns"], s["cash_pct"]), (1, 1, 62.5))
        heads = {m["name"]: m for m in s["modules"]}
        self.assertEqual((heads["Pooja Bookings"]["total"], heads["Pooja Bookings"]["count"]), (800, 2))
        self.assertTrue(s["breakdown_saved"])
        # the screen is told the live figures moved on
        self.assertTrue(s["changed_since_closing"])
        self.assertEqual(s["live_total"], 1000)

    def test_open_day_is_live(self):
        self.booking(500)
        s = self.summary()
        self.assertFalse(s["closed"])
        self.assertNotIn("changed_since_closing", s)
        self.booking(100)
        self.assertEqual(self.summary()["total"]["total"], 600)

    def test_older_closing_without_breakdown_or_with_a_bad_one(self):
        self.booking(500)
        for breakdown in (None, "not json", json.dumps({"x": 1}), json.dumps([{"cash": 5}])):
            self.db.query(DailyClosing).delete()
            self.db.add(DailyClosing(closing_date=DAY, total_amount=Decimal("158589"), cash_amount=Decimal("67784"),
                                     upi_amount=Decimal("90805"), txn_count=120, opening_cash=Decimal("0"),
                                     refunds=Decimal("0"), expected_cash=Decimal("67784"), actual_cash=Decimal("67784"),
                                     difference=Decimal("0"), breakdown=breakdown, closed_by="admin"))
            self.db.commit()
            s = self.summary()
            self.assertEqual((s["total"]["total"], s["expected_cash"], s["actual_cash"], s["difference"]),
                             (158589, 67784, 67784, 0), breakdown)
            self.assertFalse(s["breakdown_saved"])
            # AUD-7.01 (2026-12-15, rule changed): no live heads under the signed totals — none, and the
            # screen says the heads were not saved; never a crash
            self.assertEqual(s["modules"], [])
            self.assertEqual((s["total"]["count"], s["cash_txns"], s["upi_txns"]), (120, None, None))
            self.assertTrue(s["changed_since_closing"])         # live ₹500 against the signed ₹1,58,589

    def test_a_partial_head_is_filled_in(self):
        self.db.add(DailyClosing(closing_date=DAY, total_amount=Decimal("700"), cash_amount=Decimal("700"),
                                 upi_amount=Decimal("0"), txn_count=2, opening_cash=Decimal("1000"),
                                 refunds=Decimal("100"), expected_cash=Decimal("1600"), actual_cash=Decimal("1650"),
                                 difference=Decimal("50"),
                                 breakdown=json.dumps([{"name": "Pooja Bookings", "cash": 700}]), closed_by="admin"))
        self.db.commit()
        s = self.summary()
        # counts never saved stay unknown (None → "—"), not 0 (AUD-7.01)
        self.assertEqual(s["modules"], [{"name": "Pooja Bookings", "cash": 700, "upi": 0, "total": 700, "count": None,
                                         "cash_cnt": None, "upi_cnt": None}])
        self.assertEqual((s["difference"], s["cash_refunds"], s["net_collections"]), (50, 100, 600))


    # ── AUD-7.01: the shapes older closings were saved in ──
    def old_row(self, breakdown, **kw):
        row = dict(closing_date=DAY, total_amount=Decimal("17596.20"), cash_amount=Decimal("1005.20"),
                   upi_amount=Decimal("16591.00"), txn_count=6, opening_cash=Decimal("0"), refunds=Decimal("0"),
                   expected_cash=Decimal("0"), actual_cash=Decimal("0"), difference=Decimal("0"),
                   breakdown=json.dumps(breakdown), closed_by="admin")
        row.update(kw)
        self.db.add(DailyClosing(**row)); self.db.commit()

    def test_head_amount_count_shape_is_read_and_no_cash_refund_is_invented(self):
        self.booking(2246)                                       # today's live figures differ from the signed ones
        self.old_row([{"head": "Pooja Bookings", "count": 1, "amount": 200.0, "cash": 0.0, "upi": 200.0},
                      {"head": "Donations", "count": 1, "amount": 15000.0, "cash": 0.0, "upi": 15000.0},
                      {"head": "Annadanam", "count": 2, "amount": 1900.0, "cash": 509.0, "upi": 1391.0},
                      {"head": "Waste Sales", "count": 2, "amount": 496.2, "cash": 496.2, "upi": 0.0}])
        s = self.summary()
        self.assertTrue(s["breakdown_saved"])
        self.assertEqual([(m["name"], m["total"], m["count"]) for m in s["modules"]],
                         [("Pooja Bookings", 200, 1), ("Donations", 15000, 1), ("Annadanam", 1900, 2), ("Waste Sales", 496.2, 2)])
        self.assertAlmostEqual(sum(m["total"] for m in s["modules"]), s["total"]["total"])   # heads add up to the signed total
        self.assertEqual(s["cash_refunds"], 0)                    # refunds were ₹0 — was "₹1,005.20"
        self.assertEqual((s["total"]["count"], s["cash_txns"], s["upi_txns"]), (6, None, None))   # no 3 + 6 against 6

    def test_heads_without_counts_show_unknown_counts(self):
        self.old_row([{"name": "Pooja Bookings", "total": 102567.0, "cash": 49889.0, "upi": 52678.0}],
                     total_amount=Decimal("102567"), cash_amount=Decimal("49889"), upi_amount=Decimal("52678"),
                     txn_count=89, opening_cash=Decimal("25000"), expected_cash=Decimal("74889"), actual_cash=Decimal("74889"))
        s = self.summary()
        self.assertEqual((s["modules"][0]["count"], s["total"]["count"], s["cash_txns"]), (None, 89, None))
        self.assertTrue(s["heads_match_total"])

    def test_heads_that_do_not_add_up_are_flagged(self):
        self.old_row([{"name": "Pooja Bookings", "total": 96134.0, "cash": 49889.0, "upi": 46245.0}],
                     total_amount=Decimal("102567"), cash_amount=Decimal("49889"), upi_amount=Decimal("52678"))
        s = self.summary()
        self.assertEqual((s["total"]["total"], s["heads_match_total"]), (102567, False))   # signed total kept
        self.assertEqual(s["cash_refunds"], 0)

    def test_cash_refunds_still_come_from_a_real_closing(self):
        self.old_row([{"name": "Pooja Bookings", "cash": 700, "upi": 0, "total": 700, "count": 1, "cash_cnt": 1, "upi_cnt": 0}],
                     total_amount=Decimal("700"), cash_amount=Decimal("700"), upi_amount=Decimal("0"), txn_count=1,
                     opening_cash=Decimal("1000"), refunds=Decimal("100"), expected_cash=Decimal("1600"),
                     actual_cash=Decimal("1600"))
        s = self.summary()
        self.assertEqual((s["cash_refunds"], s["cash_txns"], s["upi_txns"]), (100, 1, 0))

class ZeroCount(Base_):
    def test_all_zero_notes_close_a_day_with_no_cash_expected(self):
        self.db.query(Setting).filter(Setting.skey == "opening_cash").update({"svalue": "0"})
        self.db.commit()
        self.assertEqual(DailyClosingCloseIn(denominations={"500": 0}).denominations, {})
        self.close(denominations={"500": 0, "c1": 0})
        row = self.db.query(DailyClosing).one()
        self.assertEqual((row.actual_cash, row.difference, row.denominations), (0, 0, "{}"))
        s = self.summary()
        self.assertEqual((s["actual_cash"], s["denominations"]), (0, {}))

    def test_all_zero_notes_against_expected_cash_need_a_note(self):
        self.booking(500)
        self.assertIn("closing note", self.refused(422, lambda: self.close(denominations={"500": 0})))
        self.close(denominations={"500": 0}, notes="Drawer handed to the bank early")
        self.assertEqual(float(self.db.query(DailyClosing).one().difference), -1500)

    def test_nothing_counted_is_still_refused(self):
        self.assertIn("Enter the actual cash", self.refused(422, lambda: self.close()))
        with self.assertRaises(ValidationError):
            DailyClosingCloseIn(denominations={"500": -1})


if __name__ == "__main__":
    unittest.main()
