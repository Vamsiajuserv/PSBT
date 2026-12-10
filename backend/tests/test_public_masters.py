"""Public site counters and master-screen edit checks (2026-12-09).
- The public annadanam counters leave voided receipts out.
- A festival pooja's season (Pooja Master, 2026-12-10 — Festival Master removed): Season to before
  Season from is refused (422) on create and edit.
- Auction / Hundi / Committee master edits run the same checks as create: an empty name
  or a text / negative price is a 422 (it used to reach the database and 500), and a
  duplicate Auction / Hundi item name is a 409.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Annadanam, AuctionItem, Base, CommitteeMember, Festival, HundiItem, Pooja
from app.routers import masters as ms
from app.routers import poojas as pj
from app.routers import public as pub

REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="EO", role="Administrator")


def status(fn):
    try:
        fn()
    except HTTPException as e:
        return e.status_code
    return None


class DB(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()


class PublicAnnadanam(DB):
    def test_voided_receipts_not_counted(self):
        now = datetime.utcnow()
        self.db.add_all([
            Annadanam(code="ANND-1", donor="Ravi", plates=10, amount=500, mode="Cash", voided=False, created_at=now),
            Annadanam(code="ANND-2", donor="Sita", plates=99, amount=4950, mode="Cash", voided=True, created_at=now),
        ])
        self.db.commit()
        ann = pub.site(self.db)["annadanam"]
        self.assertEqual((ann["total_plates"], ann["total_sponsorships"], ann["month_plates"]), (10, 1, 10))


class FestivalSeasonDates(DB):
    """Season from / Season to of a Festival pooja in Pooja Master (they replaced Festival Master's dates)."""
    def setUp(self):
        super().setUp()
        p = mock.patch.object(pj, "log_action"); p.start(); self.addCleanup(p.stop)
        self.day = lambda n: str(ist_today() + timedelta(days=n))

    def create(self, **kw):
        return pj.create_pooja({"name": "Guru Pournami Pooja", "category": "Festival", "active": False,
                                "plans": [{"plan_name": "1-Day", "fee": 100}], **kw}, REQ, db=self.db, user=ADMIN)

    def test_create_end_before_start_422(self):
        self.assertEqual(status(lambda: self.create(season_from=self.day(10), season_to=self.day(9))), 422)
        self.assertEqual(self.db.query(Festival).count(), 0)
        self.assertEqual(self.db.query(Pooja).count(), 0)

    def test_create_same_day_and_later_ok(self):
        self.assertEqual(self.create(season_from=self.day(10), season_to=self.day(10))["season"]["to"], self.day(10))
        self.assertEqual(self.create(name="Datta Jayanti Pooja", season_from=self.day(10), season_to=self.day(12))["season"]["to"], self.day(12))

    def test_bad_date_422(self):
        self.assertEqual(status(lambda: self.create(season_from="10/07/2026", season_to=self.day(3))), 422)

    def test_update_checks_the_dates(self):
        x = self.create(season_from=self.day(10), season_to=self.day(12))
        upd = lambda body: pj.update_pooja(x["id"], body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(status(lambda: upd({"season_from": self.day(10), "season_to": self.day(1)})), 422)
        self.assertEqual(status(lambda: upd({"season_from": self.day(20), "season_to": self.day(12)})), 422)
        self.assertEqual(status(lambda: upd({"season_to": self.day(12)})), 422)      # one date without the other
        f = self.db.get(Festival, x["season"]["id"])
        self.assertEqual((str(f.start_date), str(f.end_date), f.name), (self.day(10), self.day(12), "Guru Pournami Pooja"))
        self.assertEqual(upd({"season_from": self.day(11), "season_to": self.day(11)})["season"]["to"], self.day(11))


class MasterEdits(DB):
    def test_auction_item_checks(self):
        create = lambda body: ms.ai_create(body, REQ, db=self.db, user=ADMIN)
        x = create({"name": "Silk Saree", "base_price": "1500"})
        self.assertEqual(status(lambda: create({"name": "", "base_price": 10})), 422)
        self.assertEqual(status(lambda: create({"name": "Lamp", "base_price": "abc"})), 422)
        self.assertEqual(status(lambda: create({"name": "Lamp", "base_price": -5})), 422)
        self.assertEqual(status(lambda: create({"name": "silk saree "})), 409)
        upd = lambda body: ms.ai_update(x["id"], body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(status(lambda: upd({"name": "  "})), 422)
        self.assertEqual(status(lambda: upd({"base_price": "abc"})), 422)
        self.assertEqual(status(lambda: upd({"base_price": -1})), 422)
        create({"name": "Brass Lamp"})
        self.assertEqual(status(lambda: upd({"name": "BRASS LAMP"})), 409)
        self.assertEqual(upd({"name": "Silk saree", "base_price": "1,600"})["base_price"], 1600.0)   # own name, case fix
        self.assertEqual(self.db.get(AuctionItem, x["id"]).name, "Silk saree")

    def test_existing_duplicates_stay_editable(self):
        self.db.add_all([AuctionItem(code="AITM-0001", name="Bell", base_price=0, active=True),
                         AuctionItem(code="AITM-0002", name="Bell", base_price=0, active=True)])
        self.db.commit()
        out = ms.ai_update(2, {"name": "Bell", "description": "small"}, REQ, db=self.db, user=ADMIN)
        self.assertEqual(out["description"], "small")

    def test_hundi_item_checks(self):
        create = lambda body: ms.hi_create(body, REQ, db=self.db, user=ADMIN)
        x = create({"name": "Notes", "item_type": "Cash", "unit": "Amount"})
        self.assertEqual(status(lambda: create({"name": "notes"})), 409)
        upd = lambda body: ms.hi_update(x["id"], body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(status(lambda: upd({"name": ""})), 422)
        self.assertEqual(status(lambda: upd({"name": None})), 422)
        create({"name": "Coins"})
        self.assertEqual(status(lambda: upd({"name": "Coins"})), 409)
        self.assertEqual(upd({"name": "Currency Notes", "active": False})["active"], False)
        self.assertEqual(self.db.get(HundiItem, x["id"]).name, "Currency Notes")

    def test_committee_member_name_required_on_edit(self):
        x = ms.cm_create({"name": "Rao"}, REQ, db=self.db, user=ADMIN)
        upd = lambda body: ms.cm_update(x["id"], body, REQ, db=self.db, user=ADMIN)
        self.assertEqual(status(lambda: upd({"name": " "})), 422)
        self.assertEqual(status(lambda: upd({"name": "x" * 121})), 422)
        self.assertEqual(upd({"name": "Rao Garu", "designation": "Treasurer"})["name"], "Rao Garu")
        self.assertEqual(self.db.get(CommitteeMember, x["id"]).designation, "Treasurer")

    def test_waste_rate_text_is_422(self):
        self.assertEqual(status(lambda: ms.wm_create({"name": "Coconut shells", "default_rate": "abc"},
                                                     REQ, db=self.db, user=ADMIN)), 422)
        self.assertEqual(status(lambda: ms.wm_create({"name": "Coconut shells", "default_rate": -2},
                                                     REQ, db=self.db, user=ADMIN)), 422)


if __name__ == "__main__":
    unittest.main()


class ContactMobile(DB):
    """2026-12-09: the Contact form's mobile must be a real Indian one, or a foreign one with its "+code"."""
    def test_bad_mobile_is_refused_and_nothing_saved(self):
        from app.models import ContactMessage
        for bad in ("1234567890", "4155550123"):
            body = pub.ContactIn(name="Ravi", mobile=bad, message="Please call me back")
            self.assertEqual(status(lambda: pub.contact(body, db=self.db)), 422, bad)
        self.assertEqual(self.db.query(ContactMessage).count(), 0)
