"""Devotee profile (2026-12-09): the detail carries notes / DOB / PAN (masked) / rasi, so the profile
and its Edit form show them and an edit leaves untouched ones as they were; the "Pooja Bookings ₹"
total counts only paid, not-cancelled bookings, net of refunds.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Booking, Devotee, Donation, Refund
from app.routers import devotees as dv
from app.schemas import DevoteeUpdate

COUNTER = SimpleNamespace(username="counter", name="Counter", role="Counter Staff",
                          modules="Devotees,Sevas,Bookings,Donations,Hundi,Annadanam,Counter,Auction,Stores")
POOJARI = SimpleNamespace(username="poojari", name="Poojari", role="Poojari", modules="Sevas,Bookings")
REQ = SimpleNamespace(client=None, headers={})


class DevoteeProfile(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(Devotee(id=1, code="DEV-1", name="Ravi", mobile="9000000101", rasi="Mesha",
                            dob=date(1980, 5, 17), pan_number="ABCDE1234F", notes="Prefers Telugu sankalpam"))
        self.db.commit()
        p = mock.patch.object(dv, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def booking(self, id, amount, status="Confirmed", pay="Paid"):
        self.db.add(Booking(id=id, booking_code=f"BK{id}", devotee_id=1, devotee_name="Ravi", seva_name="Archana",
                            amount=amount, status=status, payment_status=pay))
        self.db.commit()

    def test_detail_has_notes_dob_rasi_and_masked_pan(self):
        dev = dv.devotee_detail(1, db=self.db, user=COUNTER)["devotee"]
        self.assertEqual(dev["notes"], "Prefers Telugu sankalpam")
        self.assertEqual(dev["dob"], "1980-05-17")
        self.assertEqual(dev["rasi"], "Mesha")
        self.assertEqual(dev["pan_number"], "XXXXXX234F")      # never the full PAN

    def test_edit_form_rules_are_kept_on_the_server(self):
        # FORM-RULES 2026-12-09: the server refuses what the Edit Devotee form refuses
        def refused(**kw):
            with self.assertRaises(HTTPException) as cm:
                dv.update_devotee(1, DevoteeUpdate(**kw), REQ, db=self.db, user=COUNTER)
            self.assertEqual(cm.exception.status_code, 422, cm.exception.detail)
            return cm.exception.detail
        self.assertIn("required", refused(name="   "))
        self.assertIn("numbers", refused(name="Ravi 2"))
        self.assertIn("120", refused(name="R" * 121))
        self.assertIn("Telugu", refused(name_te="Ravi"))
        self.assertIn("future", refused(dob=date(2999, 1, 1)))
        self.assertIn("year", refused(dob=date(199, 1, 1)))            # a typo year (2026-12-10)
        self.assertIn("500", refused(address="a" * 501))
        dv.update_devotee(1, DevoteeUpdate(name="  Ravi Kumar  "), REQ, db=self.db, user=COUNTER)
        self.assertEqual(self.db.get(Devotee, 1).name, "Ravi Kumar")

    def test_edit_with_untouched_fields_keeps_them(self):
        # The screen now sends only what changed; a masked PAN sent back still means "unchanged"
        dv.update_devotee(1, DevoteeUpdate(city="Hyderabad"), REQ, db=self.db, user=COUNTER)
        dv.update_devotee(1, DevoteeUpdate(pan_number="XXXXXX234F"), REQ, db=self.db, user=COUNTER)
        d = self.db.get(Devotee, 1)
        self.assertEqual((d.city, d.dob, d.rasi, d.notes), ("Hyderabad", date(1980, 5, 17), "Mesha", "Prefers Telugu sankalpam"))
        self.assertTrue(d.pan_number.endswith("234F") or d.pan_number.startswith("ENC:"))
        self.assertEqual(dv.devotee_detail(1, db=self.db, user=COUNTER)["devotee"]["pan_number"], "XXXXXX234F")

    def test_edit_guard_refuses_roles_without_devotees_write(self):
        with self.assertRaises(HTTPException) as cm:
            dv.write(POOJARI)
        self.assertEqual(cm.exception.status_code, 403)

    def test_booking_total_counts_only_paid_not_cancelled_net_of_refunds(self):
        self.booking(1, 500)                                 # paid
        self.booking(2, 300, status="Cancelled")             # cancelled → out
        self.booking(3, 200, status="Pending", pay="Pending")  # never paid → out
        self.booking(4, 1000)                                # paid, ₹400 refunded → 600
        self.db.add(Refund(refund_code="RF-1", entity_type="Booking", entity_id=4, amount=400))
        self.db.add(Donation(id=1, donation_code="DON-1", receipt_no="R-1", devotee_id=1, donor_name="Ravi",
                             fund="General", donation_type="Cash", amount=100, donated_on=date(2026, 11, 20)))
        self.db.commit()
        stats = dv.devotee_detail(1, db=self.db, user=COUNTER)["stats"]["bookings"]
        self.assertEqual(stats, {"count": 4, "amount": 1100.0})
        self.assertEqual(dv.devotee_summary(1, db=self.db, user=COUNTER)["total_spent"], 1200.0)


if __name__ == "__main__":
    unittest.main()
