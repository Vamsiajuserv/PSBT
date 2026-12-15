"""Refunds (2026-12-09): a refund is dated by the temple's (IST) day, never on a day already closed in
Daily Closing; a booking cancelled / voided after a partial refund pays back only what is left.
Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Booking, DailyClosing, Refund
from app.routers import bookings as bk
from app.routers import refunds as r

TODAY = date(2026, 12, 9)
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")


class Refunds(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add(Booking(id=1, booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-1", devotee_name="Ravi",
                            seva_name="Archana", plan_name="Daily", amount=1000, scheduled_date=TODAY,
                            status="Confirmed", payment_status="Paid", payment_method="Cash",
                            created_at=datetime(2026, 12, 8, 4, 0)))   # paid the day before (UTC stored) — the clock is frozen
        self.db.commit()
        for target in ("app.routers.refunds.ist_today", "app.helpers.ist_today"):
            p = mock.patch(target, return_value=TODAY); p.start(); self.addCleanup(p.stop)
        for target in ("app.routers.refunds.log_action", "app.routers.bookings.log_action"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def refund(self, amount, **kw):
        return r.create_refund(r.RefundIn(entity_type="Booking", entity_id=1, amount=amount,
                                          reason="part returned", **kw), REQ, self.db, ADMIN)

    def close_today(self):
        self.db.add(DailyClosing(closing_date=TODAY, total_amount=0, cash_amount=0, upi_amount=0, status="Closed"))
        self.db.commit()

    def refunded(self):
        return [float(x.amount) for x in self.db.query(Refund).order_by(Refund.id)]

    def test_a_refund_is_dated_by_the_ist_day(self):
        self.assertEqual(self.refund(100)["refund_date"], str(TODAY))
        row = r.record_refund(self.db, entity_type="Booking", entity_id=1, entity_code="RCPT-1", amount=50,
                              mode="Cash", reason="x", created_by="admin")
        self.assertEqual(row.refund_date, TODAY)

    def test_no_refund_on_a_closed_day(self):
        self.close_today()
        self.assertIn("closed", self.refused(409, lambda: self.refund(100)))
        self.assertIn("closed", self.refused(409, lambda: r.record_refund(
            self.db, entity_type="Booking", entity_id=1, entity_code="RCPT-1", amount=50, mode="Cash",
            reason="x", created_by="admin")))
        self.assertEqual(self.refunded(), [])

    def test_more_than_is_left_is_refused(self):
        self.refund(600)
        self.assertIn("can still be refunded", self.refused(422, lambda: self.refund(500)))

    def test_cancel_after_a_partial_refund_pays_back_only_the_rest(self):
        self.refund(300)
        bk.cancel_booking(1, {"reason": "Devotee asked"}, REQ, self.db, ADMIN)                       # full refund asked for
        self.assertEqual(self.refunded(), [300.0, 700.0])                  # ₹1,000 in all — never ₹1,300

    def test_cancel_after_a_full_refund_records_nothing_more(self):
        self.refund(1000)
        bk.cancel_booking(1, {"refund_amount": 500, "reason": "Devotee asked"}, REQ, self.db, ADMIN)
        self.assertEqual(self.refunded(), [1000.0])

    def test_void_after_a_partial_refund_pays_back_only_the_rest(self):
        self.refund(250)
        bk.delete_booking(1, REQ, self.db, ADMIN)
        self.assertEqual(self.refunded(), [250.0, 750.0])

    # AUD-2.01 (2026-12-15): two cancels / voids sent together recorded a refund each (₹30 booking → ₹120)
    def test_cancel_and_void_lock_the_booking_first(self):
        from tests.lock_spy import locked_tables
        with locked_tables() as seen:
            bk.cancel_booking(1, {"reason": "Devotee asked"}, REQ, self.db, ADMIN)
        self.assertEqual(seen[0], "bookings")
        with locked_tables() as seen:                       # the second one waits, then sees it Cancelled
            self.assertIn("already cancelled", self.refused(409, lambda: bk.cancel_booking(1, {"reason": "Devotee asked"}, REQ, self.db, ADMIN)))
        self.assertEqual(seen[0], "bookings")
        with locked_tables() as seen:
            bk.delete_booking(1, REQ, self.db, ADMIN)
        self.assertEqual(seen[0], "bookings")
        self.assertEqual(self.refunded(), [1000.0])         # one refund, never more than was paid

    def test_void_twice_refunds_once(self):
        bk.delete_booking(1, REQ, self.db, ADMIN)
        bk.delete_booking(1, REQ, self.db, ADMIN)
        self.assertEqual(self.refunded(), [1000.0])

    def test_cancel_and_void_of_a_missing_booking_is_404(self):
        self.refused(404, lambda: bk.cancel_booking(99, {"reason": "Devotee asked"}, REQ, self.db, ADMIN))
        self.refused(404, lambda: bk.delete_booking(99, REQ, self.db, ADMIN))

    def test_cancel_refused_when_today_is_closed(self):
        self.close_today()
        self.refused(409, lambda: bk.cancel_booking(1, {"reason": "Devotee asked"}, REQ, self.db, ADMIN))
        self.db.rollback()
        self.assertEqual(self.db.get(Booking, 1).status, "Confirmed")


if __name__ == "__main__":
    unittest.main()
