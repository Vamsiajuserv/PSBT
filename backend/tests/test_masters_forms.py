"""Master forms (FORM-RULES 2026-12-09). Committee Member Master: the server refuses what the screen refuses —
a blank / numeric / one-letter name, a bad phone or email, over-long fields — with 422; the Telugu
name is saved; only the Administrator edits. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, CommitteeMember, Festival
from app.routers import masters as m
from app.security import require_admin

ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Hundi")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class CommitteeMasterForm(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(m, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, 422, cm.exception.detail)
        return cm.exception.detail

    def add(self, **kw):
        return m.cm_create({"name": "Ravi Kumar", **kw}, REQ, db=self.db, user=ADMIN)

    def test_name_rules(self):
        self.assertIn("required", self.refused(lambda: self.add(name="  ")))
        self.assertIn("numbers", self.refused(lambda: self.add(name="Ravi 2")))
        self.assertIn("2 characters", self.refused(lambda: self.add(name="R")))
        self.assertIn("120", self.refused(lambda: self.add(name="R" * 121)))
        self.assertEqual(self.db.query(CommitteeMember).count(), 0)

    def test_phone_and_email_checked(self):
        self.refused(lambda: self.add(phone="12345"))
        self.refused(lambda: self.add(email="not-an-email"))
        self.assertEqual(self.add(phone="9000000101", email="ravi@example.com")["phone"], "9000000101")

    def test_telugu_name_is_saved_and_edited(self):
        x = self.add(name_te="రవి")
        self.assertEqual(x["name_te"], "రవి")
        y = m.cm_update(x["id"], {"name": "Ravi K", "name_te": "రవి కుమార్"}, REQ, db=self.db, user=ADMIN)
        self.assertEqual((y["name"], y["name_te"]), ("Ravi K", "రవి కుమార్"))
        self.assertIn("numbers", self.refused(lambda: m.cm_update(x["id"], {"name": "R2D2"}, REQ, db=self.db, user=ADMIN)))

    def test_only_the_administrator_edits(self):
        with self.assertRaises(HTTPException) as cm:
            require_admin(COUNTER)
        self.assertEqual(cm.exception.status_code, 403)
        self.assertIs(require_admin(ADMIN), ADMIN)


class FestivalForm(unittest.TestCase):
    """Festival Master: name and start date required, end date not before the start (422)."""
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(m, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, body):
        with self.assertRaises(HTTPException) as cm:
            m.fe_create(body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(cm.exception.status_code, 422, cm.exception.detail)
        return cm.exception.detail

    def test_required_fields_and_date_order(self):
        self.assertIn("name", self.refused({"name": "  ", "start_date": "2026-12-20"}))
        self.assertIn("start date", self.refused({"name": "Deepavali"}))
        self.assertIn("after end date", self.refused({"name": "Deepavali", "start_date": "2026-12-20", "end_date": "2026-12-19"}))
        self.assertEqual(self.db.query(Festival).count(), 0)


if __name__ == "__main__":
    unittest.main()
