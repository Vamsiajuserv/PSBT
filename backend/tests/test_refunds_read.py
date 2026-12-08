"""Refunds list access (2026-12-08): whoever opens Daily Closing (Reports module — e.g. the
Committee) reads the day's refunds; recording a refund stays Administrator-only. Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Refund
from app.routers import refunds as r
from app.security import require_admin


def user(role, modules=""):
    return SimpleNamespace(username=role.lower(), role=role, modules=modules)


class RefundsRead(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(Refund(refund_code="REF-000001", entity_type="Booking", entity_id=1, entity_code="RCPT-1",
                           amount=500, mode="Cash", reason="Cancelled", refund_date=date(2026, 12, 8),
                           created_by="admin"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_daily_closing_roles_may_read(self):
        for role, modules in (("Committee", "Hundi,Auction,Reports"), ("Accountant", "Reports"),
                              ("Counter Staff", "Counter"), ("Administrator", "")):
            u = r.read(user(role, modules))
            got = r.list_refunds("2026-12-08", "2026-12-08", self.db, u)
            self.assertEqual([x["refund_code"] for x in got["items"]], ["REF-000001"], role)

    def test_roles_without_counter_or_reports_are_refused(self):
        for role, modules in (("Poojari", "Bookings"), ("Stores Officer", "Stores")):
            with self.assertRaises(HTTPException) as cm:
                r.read(user(role, modules))
            self.assertEqual(cm.exception.status_code, 403, role)

    def test_recording_a_refund_stays_admin_only(self):
        route = next(rt for rt in r.router.routes if rt.path == "/api/refunds" and "POST" in rt.methods)
        deps = [d.call for d in route.dependant.dependencies]
        self.assertIn(require_admin, deps)
        self.assertNotIn(r.read, deps)


if __name__ == "__main__":
    unittest.main()
