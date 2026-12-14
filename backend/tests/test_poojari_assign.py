"""Assigning a booking's poojari (QA 2026-12-13, 1-3 / 2-5): only the Administrator and Counter Staff may
assign or unassign (the screens: Bookings "Assign poojari" for Admin / Counter, Poojari Queue for the Admin);
the Poojari keeps Bookings write for the old complete endpoint but is refused here. An inactive or
removed poojari is refused (422); a cancelled or completed booking keeps its poojari (409 / skipped in bulk).
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import AuditLog, Base, Booking, Poojari
from app.routers import poojaris as pj

REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


def login(role, modules="Bookings,Counter"):
    return SimpleNamespace(username=role.lower().replace(" ", "_"), name=role, role=role, modules=modules)


class PoojariAssign(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[Booking.__table__, Poojari.__table__, AuditLog.__table__])
        self.db = sessionmaker(bind=engine)()
        later = ist_today() + timedelta(days=5)   # a future single pooja: never an expired slot, whatever the time
        self.db.add_all([
            Poojari(id=1, code="PJ1", name="Ramana", active=True, deleted=False),
            Poojari(id=2, code="PJ2", name="Old One", active=False, deleted=False),
            Poojari(id=3, code="PJ3", name="Gone", active=True, deleted=True),
        ])
        for i, st in ((1, "Confirmed"), (2, "Cancelled"), (3, "Completed"), (4, "Confirmed")):
            self.db.add(Booking(id=i, booking_code=f"BK-{i}", devotee_name="D", seva_name="Abhishekam", amount=100,
                                status=st, scheduled_date=later, performances_allowed=1))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def status(self, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        return cm.exception.status_code

    def assign(self, bid, pid, user=None):
        return pj.assign(pj.AssignIn(booking_id=bid, poojari_id=pid), REQ, self.db, user or login("Counter Staff"))

    def bulk(self, ids, pid, user=None):
        return pj.assign_bulk(pj.BulkAssignIn(booking_ids=ids, poojari_id=pid), REQ, self.db, user or login("Counter Staff"))

    # ── who ──
    def test_only_admin_and_counter_staff_may_assign(self):
        for fn in (pj.assign, pj.assign_bulk):
            guard = next(d.dependency for d in fn.__defaults__ if getattr(d, "dependency", None) is pj.assign_guard)
            for role in ("Counter Staff", "Administrator", "Admin"):
                self.assertEqual(guard(login(role)).role, role)
            for role in ("Poojari", "Accountant", "Committee", "Store Manager"):
                with self.assertRaises(HTTPException) as cm:
                    guard(login(role))
                self.assertEqual(cm.exception.status_code, 403, role)

    # ── happy path ──
    def test_counter_assigns_and_unassigns(self):
        self.assertEqual(self.assign(1, 1)["poojari_name"], "Ramana")
        self.assertEqual(self.db.get(Booking, 1).poojari_id, 1)
        self.assertIsNone(self.assign(1, None, login("Administrator"))["poojari_name"])
        self.assertIsNone(self.db.get(Booking, 1).poojari_id)

    def test_bulk_assigns_open_bookings_and_skips_cancelled_or_completed(self):
        out = self.bulk([1, 2, 3, 4], 1)
        self.assertEqual((out["assigned"], out["skipped_closed"]), (2, 2))
        self.assertEqual([self.db.get(Booking, i).poojari_id for i in (1, 2, 3, 4)], [1, None, None, 1])

    # ── refusals ──
    def test_inactive_or_removed_poojari_refused(self):
        for pid in (2, 3):
            self.assertEqual(self.status(lambda: self.assign(1, pid)), 422)
            self.assertEqual(self.status(lambda: self.bulk([1, 4], pid)), 422)
        self.assertIsNone(self.db.get(Booking, 1).poojari_id)
        self.assertEqual(self.status(lambda: self.assign(1, 99)), 404)

    def test_cancelled_or_completed_booking_refused(self):
        for bid in (2, 3):
            self.assertEqual(self.status(lambda: self.assign(bid, 1)), 409)
            self.assertEqual(self.status(lambda: self.assign(bid, None)), 409)   # nor unassigned
            self.assertIsNone(self.db.get(Booking, bid).poojari_id)


if __name__ == "__main__":
    unittest.main()
