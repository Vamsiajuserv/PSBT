"""Master forms (FORM-RULES 2026-12-09). (The Committee Member Master form was removed on 2026-12-11 —
committee members are Committee users: tests/test_committee_users.py.) Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Base, CommitteeMember, Festival, Pooja
from app.routers import masters as m
from app.routers import poojas as pj
from app.security import require_admin

ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Hundi")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class FestivalPoojaForm(unittest.TestCase):
    """A Festival pooja in Pooja Master (2026-12-10, replaces the Festival Master form): an Active one needs
    both season dates and a fixed price on every plan; Season to not before Season from (422)."""
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(pj, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, body):
        body = {"name": "Deepavali Pooja", "category": "Festival", "active": True,
                "plans": [{"plan_name": "1-Day", "fee": 200}], **body}
        with self.assertRaises(HTTPException) as cm:
            pj.create_pooja(body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(cm.exception.status_code, 422, cm.exception.detail)
        return cm.exception.detail

    def test_required_fields_and_date_order(self):
        later = str(ist_today() + timedelta(days=30))
        self.assertIn("season dates", self.refused({}))
        self.assertIn("both season dates", self.refused({"season_from": later}))
        self.assertIn("cannot be before", self.refused({"season_from": later, "season_to": str(ist_today())}))
        self.assertIn("price", self.refused({"season_from": later, "season_to": later,
                                             "plans": [{"plan_name": "1-Day", "fee": None, "committee_decided": True}]}))
        self.assertEqual((self.db.query(Festival).count(), self.db.query(Pooja).count()), (0, 0))
        r = pj.create_pooja({"name": "Deepavali Pooja", "category": "Festival", "active": True,
                             "season_from": later, "season_to": later,
                             "plans": [{"plan_name": "1-Day", "fee": 200}]}, REQ, db=self.db, user=ADMIN)
        self.assertEqual(r["season"]["from"], later)


if __name__ == "__main__":
    unittest.main()
