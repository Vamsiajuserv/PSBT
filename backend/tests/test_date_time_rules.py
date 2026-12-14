"""Date and time rules (2026-12-10): something that already happened (a payment) is never timed later
than now — today included, with a few minutes' slack for a counter PC clock running ahead; something
planned (an annadanam, a one-time poojari assignment) is never on a day already gone or at a time
already over today; custody of hundi valuables is never dated before the collection; a malformed date
is a 422, never a server error. The clock is frozen, so these tests pass at any hour.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.waste_fixture import old_paper
from app import helpers
from app.models import Annadanam, Base, Booking, CommitteeMember, HundiCollection, StoreLocation, WasteSale
from app.routers import misc as m
from app.routers import refunds as rf
from app.routers import schedules as sc
from app.routers import waste as w
from app.schemas import AnnadanamCreate, HundiStoreIn
from tests.committee_fixture import approver

NOW = datetime(2026, 12, 10, 10, 0)
TODAY = NOW.date()
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Counter,Donations,Annadanam")
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")


class DateTimeRules(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        # the clock everywhere it is read
        for mod in (helpers, m, w, rf, sc):
            p = mock.patch.object(mod, "ist_now", return_value=NOW, create=True); p.start(); self.addCleanup(p.stop)
            p = mock.patch.object(mod, "ist_today", return_value=TODAY, create=True); p.start(); self.addCleanup(p.stop)
        for target in ("app.notifications.notify", "app.staff_alerts.annadanam_alert", "app.staff_alerts.other_sale_alert",
                       "app.staff_alerts.hundi_alert", "app.routers.misc.log_action", "app.routers.waste.log_action",
                       "app.routers.refunds.log_action"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    # ── the shared check ──
    def test_not_after_now_allows_the_slack_and_moves_an_aware_time_to_ist(self):
        self.assertIsNone(helpers.assert_not_after_now(None))
        self.assertEqual(helpers.assert_not_after_now(NOW + timedelta(minutes=5)), NOW + timedelta(minutes=5))
        self.assertIn("later than now", self.refused(422, lambda: helpers.assert_not_after_now(NOW + timedelta(minutes=6))))
        # 04:00 UTC = 09:30 IST, before now
        aware = datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc)
        self.assertEqual(helpers.assert_not_after_now(aware), datetime(2026, 12, 10, 9, 30))
        self.refused(422, lambda: helpers.assert_not_after_now(datetime(2026, 12, 10, 5, 0, tzinfo=timezone.utc)))  # 10:30 IST

    # ── Annadanam: paid_at and scheduled_on ──
    def annadanam(self, user=COUNTER, **kw):
        body = dict(donor="Lakshmi", plates=2, rate=Decimal(50), amount=Decimal(100), mode="Cash")
        body.update(kw)
        return m.create_annadanam(AnnadanamCreate(**body), REQ, db=self.db, user=user)

    def test_annadanam_paid_time_cannot_be_later_than_now(self):
        for user in (ADMIN, COUNTER):
            self.assertIn("later than now", self.refused(422, lambda: self.annadanam(user=user, paid_at=NOW.replace(hour=12))))
        self.assertEqual(self.annadanam(user=ADMIN, paid_at=NOW.replace(hour=9)).paid_at, NOW.replace(hour=9))
        self.assertEqual(self.annadanam().paid_at, NOW)                    # none sent = now
        self.assertEqual(self.db.query(Annadanam).count(), 2)

    def test_annadanam_date_not_before_the_payment_day(self):
        yesterday = TODAY - timedelta(days=1)
        self.assertIn("before the payment date", self.refused(422, lambda: self.annadanam(scheduled_on=yesterday)))
        self.assertEqual(self.annadanam(scheduled_on=TODAY).scheduled_on, TODAY)
        self.assertEqual(self.annadanam(scheduled_on=TODAY + timedelta(days=30)).scheduled_on, TODAY + timedelta(days=30))
        # an Administrator's back-dated entry may name its own (past) payment day, not a day before it
        paid = NOW - timedelta(days=2)
        self.assertEqual(self.annadanam(user=ADMIN, paid_at=paid, scheduled_on=paid.date()).scheduled_on, paid.date())
        self.refused(422, lambda: self.annadanam(user=ADMIN, paid_at=paid, scheduled_on=paid.date() - timedelta(days=1)))

    # ── Other Sales: paid_at ──
    def sell(self, user=ADMIN, **kw):
        body = {"material": old_paper(self.db), "weight_kg": 10, "rate": 20, "buyer_name": "Raju Scrap", "mode": "Cash",
                "committee_member_id": approver(self.db), **kw}
        return w.create_sale(body, REQ, self.db, user)

    def test_other_sale_paid_time_cannot_be_later_than_now(self):
        self.assertIn("later than now", self.refused(422, lambda: self.sell(paid_at="2026-12-10T12:00")))
        self.assertIn("future", self.refused(422, lambda: self.sell(paid_at="2026-12-11T08:00")))
        self.refused(422, lambda: self.sell(paid_at="2026-12-10T05:00:00+00:00"))        # 10:30 IST
        self.assertEqual(self.db.query(WasteSale).count(), 0)
        self.assertEqual(self.sell(paid_at="2026-12-10T09:15")["paid_at"], "2026-12-10T09:15:00")
        self.assertEqual(self.sell(paid_at="2026-12-10T03:00:00+00:00")["paid_at"], "2026-12-10T08:30:00")   # stored as IST
        # Counter Staff: always now, whatever is sent
        self.assertEqual(self.sell(user=COUNTER, paid_at="2026-12-10T12:00")["paid_at"], "2026-12-10T10:00:00")

    # ── Hundi: custody date ──
    def test_custody_date_not_before_the_collection_date(self):
        self.db.add_all([StoreLocation(id=1, code="LOC-0001", name="Main Vault", active=True),
                         CommitteeMember(id=1, code="CM-0001", name="Member 1", active=True)])
        h = HundiCollection(code="HUN-2026-00001", counted_amount=Decimal(5000), collected_on=TODAY - timedelta(days=1),
                            verification_status="Verified", deposit_status="N/A", valuables_status="Pending Custody",
                            status="Verified")
        self.db.add(h); self.db.commit()
        store = lambda on: m.store_hundi_valuables(h.id, HundiStoreIn(store_location="Main Vault", custodian="Member 1",
                                                                       stored_on=on), REQ, self.db, COUNTER)
        self.assertIn("before the collection date", self.refused(422, lambda: store(TODAY - timedelta(days=2))))
        self.assertIn("future", self.refused(422, lambda: store(TODAY + timedelta(days=1))))
        self.assertEqual(store(TODAY - timedelta(days=1)).valuables_stored_on, TODAY - timedelta(days=1))

    # ── Refunds: a malformed date is a 422 ──
    def test_refund_dates_must_be_real_dates(self):
        self.db.add(Booking(id=1, booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-1", devotee_name="Ravi",
                            seva_name="Archana", plan_name="Daily", amount=1000, scheduled_date=TODAY,
                            status="Confirmed", payment_status="Paid", payment_method="Cash",
                            created_at=datetime(2026, 12, 10, 3, 0)))     # paid 08:30 IST today (UTC stored)
        self.db.commit()
        self.refused(422, lambda: rf.list_refunds(start="2026-13-01", db=self.db, user=ADMIN))
        self.refused(422, lambda: rf.list_refunds(end="yesterday", db=self.db, user=ADMIN))
        body = lambda d: rf.RefundIn(entity_type="Booking", entity_id=1, amount=100, reason="part returned", refund_date=d)
        self.refused(422, lambda: rf.create_refund(body("31-12-2026"), REQ, self.db, ADMIN))
        self.assertIn("future", self.refused(422, lambda: rf.create_refund(body("2026-12-11"), REQ, self.db, ADMIN)))
        self.assertEqual(rf.create_refund(body("2026-12-10"), REQ, self.db, ADMIN)["refund_date"], "2026-12-10")
        self.assertEqual(rf.list_refunds(start="2026-12-11", end="2026-12-01", db=self.db, user=ADMIN)["total"], 0)  # From after To: nothing, no error

    # ── Poojari Schedule: a one-time assignment (router had no tests) ──
    def test_one_time_assignment_not_in_the_past_nor_a_slot_already_over(self):
        self.assertIn("Select the date", self.refused(422, lambda: sc._check_one_time_date(self.db, None, None, None)))
        self.assertIn("past", self.refused(422, lambda: sc._check_one_time_date(self.db, TODAY - timedelta(days=1), None, None)))
        # 10:00 now: 9–10 AM is over (at its end), 10:30–11:30 is ahead, no time is fine
        self.assertIn("already over", self.refused(422, lambda: sc._check_one_time_date(self.db, TODAY, "09:00 AM", "10:00 AM")))
        self.assertEqual(sc._check_one_time_date(self.db, TODAY, "10:30 AM", "11:30 AM"), TODAY)
        self.assertEqual(sc._check_one_time_date(self.db, TODAY, None, None), TODAY)
        # a past time on a later day is fine
        self.assertEqual(sc._check_one_time_date(self.db, TODAY + timedelta(days=1), "06:00 AM", "07:00 AM"), TODAY + timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
