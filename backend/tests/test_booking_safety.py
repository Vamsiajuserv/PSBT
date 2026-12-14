"""Booking safety fixes (2026-12-09):
- POST /bookings takes no payment, so it never creates a Paid / Confirmed booking (422);
- Verify Ticket says "not today" (with the next day) when the pooja is not performed today;
- a Bill No.'s total leaves out cancelled lines;
- a payment order / sandbox verify is refused for a cancelled or not-pending booking (409);
- /api/payments is not served any more (QA 2026-12-13) — the service is only used inside counter billing;
- Pooja History's "active long-term" counts only paid, running, unexpired plans.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import payments as pay
from app.models import Base, Booking, PaymentOrder, Pooja, PoojaPlan
from app.routers import bookings as rb
from app.routers import pooja_history as ph
from app.schemas import BookingCreate

DAY = date(2026, 11, 14)
REQ = SimpleNamespace(client=None, headers={})


def login(role, modules):
    return SimpleNamespace(username=role.lower().replace(" ", ""), name=f"{role} User", role=role,
                           modules=modules, poojari_id=None)


COUNTER = login("Counter Staff", "Devotees,Sevas,Bookings,Donations,Hundi,Auction,Annadanam,Counter,Stores")
POOJARI = login("Poojari", "Sevas,Bookings")
COMMITTEE = login("Committee", "Hundi,Auction,Reports,Counter,Stores")


def status_of(fn):
    with unittest.TestCase().assertRaises(HTTPException) as cm:
        fn()
    return cm.exception.status_code


class Base_(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            Pooja(id=1, code="P1", name="Ashtotharam / Archana", category="Daily"),
            PoojaPlan(id=1, pooja_id=1, plan_name="Daily", time_slots="11:30 AM", fee=20),
        ])
        self.db.commit()
        for target in ("app.routers.bookings.ist_today", "app.routers.pooja_history.ist_today"):
            p = mock.patch(target, return_value=DAY); p.start(); self.addCleanup(p.stop)
        for target in ("app.routers.bookings.ist_now", "app.pooja_batches.ist_now"):
            p = mock.patch(target, return_value=datetime.combine(DAY, time(9, 0)), create=True)
            p.start(); self.addCleanup(p.stop)
        for name in ("enforce_rate_limit", "_booking_notify", "log_action"):
            p = mock.patch.object(rb, name); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def add(self, id, **kw):
        base = dict(id=id, booking_code=f"BK{id:06d}", devotee_name="Ravi", seva_name="Archana", amount=20,
                    status="Confirmed", payment_status="Paid", scheduled_date=DAY, ticket_no=f"TKT-{id}")
        base.update(kw)
        self.db.add(Booking(**base)); self.db.commit()
        return self.db.get(Booking, id)


class CreateBooking(Base_):
    def body(self, **kw):
        base = dict(devotee_name="Ravi", mobile="9000000101", pooja_id=1, plan_id=1, plan_name="Daily",
                    seva_name="Ashtotharam / Archana", amount=20, scheduled_date=DAY, time_slot="11:30 AM")
        base.update(kw)
        return BookingCreate(**base)

    def test_paid_or_confirmed_from_the_client_is_refused(self):
        for kw in ({"payment_status": "Paid"}, {"status": "Confirmed"}, {"status": "Completed"},
                   {"payment_status": "Paid", "status": "Confirmed"}):
            self.assertEqual(status_of(lambda: rb.create_booking(self.body(**kw), REQ, db=self.db, user=COUNTER)), 422, kw)
        self.assertEqual(self.db.query(Booking).count(), 0)

    def test_created_unpaid_without_ticket(self):
        b = rb.create_booking(self.body(), REQ, db=self.db, user=COUNTER)
        self.assertEqual((b.status, b.payment_status, b.ticket_no, b.receipt_no), ("Pending", "Pending", None, None))

    def test_role_without_counter_billing_is_refused(self):
        self.assertEqual(status_of(lambda: rb.bill(POOJARI)), 403)


class VerifyTicket(Base_):
    def test_yearly_off_its_booked_dates_is_not_today(self):
        nxt = DAY + timedelta(days=30)
        self.add(1, plan_name="Yearly Thrice", performances_allowed=3, valid_until=DAY + timedelta(days=365),
                 perform_dates=f"{DAY - timedelta(days=10)},{nxt}")
        r = rb.lookup_ticket("TKT-1", db=self.db, user=POOJARI)
        self.assertFalse(r["valid"])
        self.assertEqual((r["verdict_code"], r["verdict_date"]), ("not_today", str(nxt)))
        self.assertIn("booked dates", r["verdict"])

    def test_on_a_booked_date_it_is_valid(self):
        self.add(1, plan_name="Yearly Thrice", performances_allowed=3, valid_until=DAY + timedelta(days=365),
                 perform_dates=f"{DAY},{DAY + timedelta(days=30)}")
        r = rb.lookup_ticket("TKT-1", db=self.db, user=POOJARI)
        self.assertEqual((r["valid"], r["verdict_code"]), (True, "valid"))

    def test_plain_daily_ticket_is_still_valid(self):
        self.add(1, plan_name="Daily", performances_allowed=1)
        self.assertEqual(rb.lookup_ticket("TKT-1", db=self.db, user=POOJARI)["verdict_code"], "valid")

    def test_bill_total_leaves_out_cancelled_lines(self):
        self.add(1, bill_no="BILL-1", amount=100)
        self.add(2, bill_no="BILL-1", amount=50, status="Cancelled")
        r = rb.lookup_ticket("BILL-1", db=self.db, user=POOJARI)
        self.assertEqual((r["total"], r["valid_count"], len(r["items"])), (100.0, 1, 2))


class Payments(Base_):
    """The payment service (app/payments.py) is used only inside counter billing now; its old HTTP
    endpoints were removed (QA 2026-12-13): no screen used them and they let Counter Staff change a
    saved cash donation to UPI or mark a booking Paid with mode "Free" and no money."""
    def order(self, bid):
        po, _ = pay.create_order(self.db, purpose="SEVA_BOOKING", reference_id=bid, method="UPI", created_by="counter")
        self.db.commit()
        return po

    def test_pending_booking_can_be_paid(self):
        self.add(1, status="Pending", payment_status="Pending", ticket_no=None)
        po = pay.verify_and_confirm(self.db, po=self.order(1))
        self.db.commit()
        self.assertEqual(po.status, "PAID")
        b = self.db.get(Booking, 1)
        self.assertEqual((b.status, b.payment_status), ("Confirmed", "Paid"))

    def test_order_refused_for_cancelled_or_settled_booking(self):
        self.add(1, status="Cancelled", payment_status="Pending")
        self.add(2)                                                       # already paid
        self.add(3, status="Completed", payment_status="Pending")
        self.add(4, status="Pending", payment_status="Failed")
        for bid in (1, 2, 3, 4):
            self.assertEqual(status_of(lambda: self.order(bid)), 409, bid)
        self.assertEqual(self.db.query(PaymentOrder).count(), 0)

    def test_verify_refused_when_cancelled_after_the_order(self):
        self.add(1, status="Pending", payment_status="Pending", ticket_no=None)
        po = self.order(1)
        b = self.db.get(Booking, 1); b.status = "Cancelled"; self.db.commit()
        self.assertEqual(status_of(lambda: pay.verify_and_confirm(self.db, po=po)), 409)
        b = self.db.get(Booking, 1)
        self.assertEqual((b.status, b.payment_status, b.ticket_no), ("Cancelled", "Pending", None))
        self.assertNotEqual(self.db.query(PaymentOrder).one().status, "PAID")

    def test_payment_refused_when_the_booking_day_is_closed(self):
        """QA 2026-12-13, 7-16: Daily Closing counts a paid booking on the day it was made, so paying a
        booking whose day is closed would change that signed-off day — refused (409) until reopened."""
        from app.models import DailyClosing
        made = datetime.combine(DAY - timedelta(days=1), time(6, 0))         # 13 Nov 11:30 IST
        self.add(1, status="Pending", payment_status="Pending", ticket_no=None, created_at=made)
        self.add(2, status="Pending", payment_status="Pending", ticket_no=None, created_at=made)
        po = self.order(2)                                                   # ordered while the day was open
        self.db.add(DailyClosing(closing_date=DAY - timedelta(days=1), total_amount=0, cash_amount=0, upi_amount=0))
        self.db.commit()
        self.assertEqual(status_of(lambda: self.order(1)), 409)
        self.assertEqual(status_of(lambda: pay.verify_and_confirm(self.db, po=po)), 409)
        b = self.db.get(Booking, 2)
        self.assertEqual((b.status, b.payment_status, b.ticket_no), ("Pending", "Pending", None))
        self.assertNotEqual(self.db.query(PaymentOrder).one().status, "PAID")
        # reopened: it can be paid, and counts on its own (now open) day
        self.db.query(DailyClosing).delete(); self.db.commit()
        self.assertEqual(pay.verify_and_confirm(self.db, po=po).status, "PAID")

    def test_payments_api_is_not_served(self):
        from app.main import app
        paths = [getattr(r, "path", "") for r in app.routes]
        self.assertFalse([p for p in paths if p.startswith("/api/payments")], paths)
        import importlib.util
        self.assertIsNone(importlib.util.find_spec("app.routers.payments"))


class ActiveLongTerm(Base_):
    def test_only_paid_running_unexpired_plans_count(self):
        self.add(1, plan_name="Monthly", valid_until=DAY + timedelta(days=10))                 # active
        self.add(2, plan_name="Life Long", valid_until=None)                                   # active
        self.add(3, plan_name="Monthly", status="Completed", valid_until=DAY + timedelta(days=5))
        self.add(4, plan_name="Monthly", valid_until=DAY - timedelta(days=1))                  # expired
        self.add(5, plan_name="Monthly", status="Cancelled", valid_until=DAY + timedelta(days=5))
        self.add(6, plan_name="Monthly", status="Pending", payment_status="Pending", valid_until=DAY + timedelta(days=5))
        self.assertEqual(ph.stats(db=self.db, user=COUNTER)["active_long_term"], 2)


if __name__ == "__main__":
    unittest.main()
