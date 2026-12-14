"""Bad input on the booking cancel, devotee edit and Poojari Master APIs (QA 2026-12-13):
2-12 cancel: refund_amount "abc" was a 500, "nan" cancelled a paid booking with no refund; the reason
     (≥ 5 letters) is required on the server too.
2-15 devotee edit: a cleared mobile / rasi over its column were 500s, any status was saved, family
     member names with digits were accepted.
2-16 Poojari Master: blank / digit names accepted, a name over 120 letters a 500, name_te dropped on create.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Booking, Devotee, FamilyMember, Poojari, Refund
from app.routers import bookings as bk
from app.routers import devotees as dv
from app.routers import poojaris as pr
from app.schemas import DevoteeCreate, DevoteeUpdate, PoojariCreate, PoojariUpdate

TODAY = date(2026, 12, 9)
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
COUNTER = SimpleNamespace(username="counter", name="Counter", role="Counter Staff", modules="Devotees")


class _DB(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        for target in ("app.routers.refunds.log_action", "app.routers.bookings.log_action",
                       "app.routers.devotees.log_action", "app.routers.poojaris.log_action"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)
        for target in ("app.routers.refunds.ist_today", "app.helpers.ist_today"):
            p = mock.patch(target, return_value=TODAY); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        self.db.rollback()
        return cm.exception.detail


class CancelBooking(_DB):
    def setUp(self):
        super().setUp()
        self.db.add(Booking(id=1, booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-1", devotee_name="Ravi",
                            seva_name="Archana", plan_name="Daily", amount=1000, scheduled_date=TODAY,
                            status="Confirmed", payment_status="Paid", payment_method="Cash",
                            created_at=datetime(2026, 12, 8, 4, 0)))
        self.db.commit()

    def cancel(self, **body):
        return bk.cancel_booking(1, body, REQ, self.db, ADMIN)

    def test_refund_amount_must_be_a_real_amount(self):
        for bad in ("abc", "nan", "NaN", "Infinity", "10.555", -5, True):
            self.refused(422, lambda: self.cancel(reason="Devotee asked", refund_amount=bad))
        self.assertEqual((self.db.get(Booking, 1).status, self.db.query(Refund).count()), ("Confirmed", 0))
        self.cancel(reason="Devotee asked", refund_amount="250.50")
        self.assertEqual([float(r.amount) for r in self.db.query(Refund)], [250.5])
        self.assertEqual(self.db.get(Booking, 1).status, "Cancelled")

    def test_reason_is_required_on_the_server(self):
        for body in ({}, {"reason": "   "}, {"reason": "abc"}, {"reason": 12345}):
            self.assertIn("reason", self.refused(422, lambda: self.cancel(**body)))
        self.refused(422, lambda: self.cancel(reason="x" * 301))
        self.assertEqual(self.db.get(Booking, 1).status, "Confirmed")
        self.cancel(reason="  Devotee   asked  ")
        self.assertEqual(self.db.query(Refund).one().reason, "Devotee asked")   # full refund, the reason kept

    def test_zero_refund_still_cancels(self):
        self.cancel(reason="Devotee asked", refund_amount=0)
        self.assertEqual((self.db.get(Booking, 1).status, self.db.query(Refund).count()), ("Cancelled", 0))


class DevoteeEdit(_DB):
    def setUp(self):
        super().setUp()
        self.db.add(Devotee(id=1, code="DEV-1", name="Ravi", mobile="9000000101"))
        self.db.commit()

    def edit(self, **kw):
        return dv.update_devotee(1, DevoteeUpdate(**kw), REQ, db=self.db, user=COUNTER)

    def test_mobile_cannot_be_cleared(self):
        self.assertIn("Mobile", self.refused(422, lambda: self.edit(mobile="")))
        self.refused(422, lambda: self.edit(mobile=None))
        self.assertEqual(self.db.get(Devotee, 1).mobile, "9000000101")

    def test_rasi_status_and_language(self):
        self.assertIn("Rasi", self.refused(422, lambda: self.edit(rasi="a" * 81)))
        self.assertIn("Active or Inactive", self.refused(422, lambda: self.edit(status="Hacked")))
        self.refused(422, lambda: self.edit(status=None))
        self.refused(422, lambda: self.edit(preferred_language="Klingon"))
        self.refused(422, lambda: self.edit(name_te="ర" * 161))
        d = self.edit(rasi="Mesha", status="Inactive", preferred_language="Telugu")
        self.assertEqual((d.rasi, d.status, d.preferred_language), ("Mesha", "Inactive", "Telugu"))

    def test_family_member_names_follow_the_name_rule(self):
        add = lambda **b: dv.add_family_member(1, b, REQ, db=self.db, user=COUNTER)
        for bad in ("1234567", "Ravi 2", "R", "   ", "R" * 121):
            self.refused(422, lambda: add(name=bad))
        self.refused(422, lambda: add(name="Sita", relation="r" * 41))
        self.assertEqual(self.db.query(FamilyMember).count(), 0)
        self.assertEqual(add(name="  Sita   Devi ", relation=" Wife ")["name"], "Sita Devi")
        # …and in the family list of a new devotee
        self.refused(422, lambda: dv.create_devotee(DevoteeCreate(name="Lakshmi", mobile="9000000102",
                                                                  family=[{"name": "Kid 1"}]), REQ, db=self.db, user=COUNTER))
        self.assertEqual(self.db.query(Devotee).count(), 1)


class PoojariMaster(_DB):
    def create(self, **kw):
        return pr.create_poojari(PoojariCreate(**{"name": "Sastry Garu", **kw}), REQ, db=self.db, user=ADMIN)

    def test_name_rules_on_create_and_edit(self):
        for bad in ("   ", "QATWO 12345", "S", "S" * 121):
            self.refused(422, lambda: self.create(name=bad))
        self.refused(422, lambda: self.create(name_te="ర" * 161))
        self.assertEqual(self.db.query(Poojari).count(), 0)
        p = self.create(name="  Sastry   Garu ", name_te="శాస్త్రి గారు")
        self.assertEqual((p["name"], p["name_te"]), ("Sastry Garu", "శాస్త్రి గారు"))   # name_te kept on create
        upd = lambda **kw: pr.update_poojari(p["id"], PoojariUpdate(**kw), REQ, db=self.db, user=ADMIN)
        for bad in ("  ", "Sastry 2", "S" * 121):
            self.refused(422, lambda: upd(name=bad))
        self.assertEqual(upd(active=None, specialization="Homam")["active"], True)   # null = no change
        self.assertEqual(self.db.get(Poojari, p["id"]).name, "Sastry Garu")


if __name__ == "__main__":
    unittest.main()
