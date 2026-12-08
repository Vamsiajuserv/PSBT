"""Dashboard "Important Alerts" (2026-12-08): the upcoming-festival line ("confirm committee
prices in the Festival Master") is only for the Administrator, who alone enters those prices,
and it links to the Festival Master. Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Base, Festival
from app.routers import dashboard as dash


def login(role, modules="Hundi,Auction,Reports"):
    return SimpleNamespace(id=1, username=role.lower(), name=role, role=role, modules=modules)


class DashboardFestivalAlert(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(Festival(code="FEST-0001", name="Ugadi", start_date=ist_today() + timedelta(days=10),
                             status="Active"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def festival_alerts(self, user):
        out = dash.dashboard(start="", end="", day="", db=self.db, user=user)
        return [a for a in out["alerts"] if a["key"] == "festival_upcoming"]

    def test_administrator_sees_it_with_the_festival_master_link(self):
        got = self.festival_alerts(login("Administrator", ""))
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["link"], got[0]["params"]["festival"]), ("/admin/festivals", "Ugadi"))

    def test_other_roles_do_not(self):
        for role in ("Committee", "Accountant"):
            self.assertEqual(self.festival_alerts(login(role)), [], role)


if __name__ == "__main__":
    unittest.main()
