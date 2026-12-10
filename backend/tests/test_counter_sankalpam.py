"""Sankalpam on a paid booking and the devotee's saved details (client, 2026-12-10).
Counter Billing fills gothram / nakshatram / rasi from the devotee picked; what is typed on the bill is
saved back on the devotee for next time by the server (same transaction — the counter user may not
have the Devotees module). A blank never wipes a saved value; a refused line saves nothing.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest

from app.models import Booking, Devotee
from app.schemas import QuickCreateBookingIn
from tests import test_counter_billing as cb


class CounterSankalpam(unittest.TestCase):
    setUp_base, tearDown, item, bill, error = (cb.CounterBilling.setUp, cb.CounterBilling.tearDown,
                                               cb.CounterBilling.item, cb.CounterBilling.bill, cb.CounterBilling.error)

    def setUp(self):
        self.setUp_base()                                       # clock: 9:00 AM, poojas at 11:30 AM
        self.db.add(Devotee(id=1, code="DEV-0001", name="Ravi", mobile="9000000101",
                            gothram="Bharadwaja", nakshatram="Ashwini", rasi="Mesha"))
        self.db.commit()

    def dev(self):
        self.db.expire_all()
        return self.db.get(Devotee, 1)

    def test_typed_details_are_saved_on_the_devotee(self):
        out = self.bill(self.item(devotee_id=1, gothram="Kashyapa", nakshatram="Rohini", rasi="Vrishabha"))
        self.assertEqual(out["success_count"], 1, out)
        d = self.dev()
        self.assertEqual((d.gothram, d.nakshatram, d.rasi), ("Kashyapa", "Rohini", "Vrishabha"))
        b = self.db.query(Booking).one()
        self.assertEqual((b.gothram, b.nakshatram, b.rasi), ("Kashyapa", "Rohini", "Vrishabha"))

    def test_blanks_never_wipe_the_saved_details(self):
        out = self.bill(self.item(devotee_id=1, gothram="  ", rasi="Simha"))   # only rasi changed
        self.assertEqual(out["success_count"], 1, out)
        d = self.dev()
        self.assertEqual((d.gothram, d.nakshatram, d.rasi), ("Bharadwaja", "Ashwini", "Simha"))
        b = self.db.query(Booking).one()
        self.assertEqual((b.gothram, b.nakshatram), ("Bharadwaja", "Ashwini"))      # blank → saved one

    def test_devotee_found_by_mobile_gets_the_details_too(self):
        out = self.bill(self.item(gothram="Vasishta"))            # no devotee_id: linked by the mobile
        self.assertEqual(out["success_count"], 1, out)
        self.assertEqual(self.dev().gothram, "Vasishta")

    def test_first_time_devotee_is_registered_with_the_details(self):
        out = self.bill(self.item(mobile="9000000202", devotee_name="Sita", gothram="Atri", nakshatram="Revati"))
        self.assertEqual(out["success_count"], 1, out)
        d = self.db.query(Devotee).filter_by(mobile="9000000202").one()
        self.assertEqual((d.gothram, d.nakshatram, d.rasi), ("Atri", "Revati", None))

    def test_a_refused_line_saves_nothing(self):
        p = cb.mock.patch("app.routers.bookings.ist_now", return_value=cb.datetime.combine(cb.DAY, cb.time(12, 0)))
        p.start(); self.addCleanup(p.stop)
        out = self.bill(self.item(devotee_id=1, gothram="Kashyapa"))          # 11:30 AM is over
        self.error(out)
        self.assertEqual(self.dev().gothram, "Bharadwaja")

    def test_single_quick_create_saves_them_too(self):
        cb.rb.quick_create(QuickCreateBookingIn(**self.item(devotee_id=1, nakshatram="Magha")), cb.REQ,
                           db=self.db, user=cb.COUNTER)
        d = self.dev()
        self.assertEqual((d.gothram, d.nakshatram), ("Bharadwaja", "Magha"))

    def test_advance_booking_saves_them_too(self):
        out = self.bill(self.item(devotee_id=1, rasi="Kanya", scheduled_date=cb.DAY + cb.timedelta(days=2)),
                        source="Advance", atomic=True)
        self.assertEqual(out["success_count"], 1, out)
        self.assertEqual(self.dev().rasi, "Kanya")


if __name__ == "__main__":
    unittest.main()
