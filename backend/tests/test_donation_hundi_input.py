"""Donations, Annadanam, Donation Master and Hundi — bad input refused with a plain 422 / 409, never
saved, rounded or a 500 (QA 2026-12-13):
3-4  a Hundi item used in a count is not deleted (409) and no DELETE is written to the audit trail.
3-5  Annadanam donor of spaces only, long donor / occasion, huge persons; a donation above ₹99,999,999.
3-6  Donation Master: type from the list, unique name, no blank rename, the code is generated, long text,
     no type change once donations are recorded.
3-12 a hundi rejection reason of spaces only.
3-13 Hundi Item Master type / unit from the list (an unknown type used to count as cash).
3-18 money with more than 2 decimals, a hundi count / weight with more than 3, a donation quantity with
     more than 2 — refused, not rounded.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import (Annadanam, Base, CommitteeMember, Donation, DonationCategory, HundiCollection,
                        HundiCollectionItem, HundiItem)
from app.routers import donation_master as dm
from app.routers import donations as r
from app.routers import masters as ms
from app.routers import misc as m
from app.schemas import AnnadanamCreate, DonationCreate, HundiCreate, HundiRejectIn
from tests.officer_fixture import OFFICER_ID, add_officer

TODAY = date(2026, 11, 15)
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Donations,Annadanam,Devotees,Hundi")
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")


class _DB(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            DonationCategory(code="C1", name="General Donation", type="Cash", active=True),
            DonationCategory(code="C3", name="Rice Bags", type="Material", unit="Bags / Kg", tracking="Quantity", active=True),
        ])
        self.db.commit()
        for mod in (r, m):
            p = mock.patch.object(mod, "ist_today", return_value=TODAY); p.start(); self.addCleanup(p.stop)
        p = mock.patch("app.helpers.ist_today", return_value=TODAY); p.start(); self.addCleanup(p.stop)
        for target in ("enforce_rate_limit", "log_action"):
            p = mock.patch.object(r, target); p.start(); self.addCleanup(p.stop)
        for target in ("app.notifications.notify", "app.staff_alerts.donation_alert", "app.staff_alerts.annadanam_alert",
                       "app.routers.misc.log_action", "app.routers.donation_master.log_action"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(ms, "log_action"); self.ms_log = p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        self.db.rollback()
        return cm.exception.detail


class DonationAndAnnadanam(_DB):
    def give(self, **kw):
        body = dict(donor_name="Ravi", donation_type="Cash", fund="General Donation", amount=Decimal(500), mode="Cash")
        body.update(kw)
        return r.create_donation(DonationCreate(**body), REQ, db=self.db, user=COUNTER)

    def annadanam(self, **kw):
        body = dict(donor="Lakshmi", plates=10, rate=Decimal(50), amount=Decimal(500), mode="Cash")
        body.update(kw)
        return m.create_annadanam(AnnadanamCreate(**body), REQ, db=self.db, user=COUNTER)

    def test_donation_amount_upper_bound_and_whole_rupees(self):
        # New donations are whole rupees (owner's rule, 15 Dec 2026, Q-VAL-3.A) — was "up to 2 decimals"
        self.assertIn("too large", self.refused(422, lambda: self.give(amount=Decimal("99999999999"))))
        self.assertIn("2 decimal", self.refused(422, lambda: self.give(amount=Decimal("10.555"))))
        self.assertIn("Whole rupees", self.refused(422, lambda: self.give(amount=Decimal("10.55"))))
        self.assertEqual(self.db.query(Donation).count(), 0)
        self.assertEqual(float(self.give(amount=Decimal("10.00")).amount), 10.0)

    def test_goods_quantity_more_than_two_decimals_refused(self):
        goods = lambda q: self.give(donation_type="Material", fund="Rice Bags", amount=Decimal(0), mode=None,
                                    quantity=Decimal(q), unit="Bags / Kg")
        self.assertIn("2 decimal", self.refused(422, lambda: goods("1.005")))
        self.assertEqual(float(goods("1.25").quantity), 1.25)

    def test_annadanam_donor_occasion_and_persons(self):
        for bad in ("   ", ""):
            self.assertIn("Donor name", self.refused(422, lambda: self.annadanam(donor=bad)))
        self.assertIn("120", self.refused(422, lambda: self.annadanam(donor="D" * 130)))
        self.assertIn("120", self.refused(422, lambda: self.annadanam(occasion="O" * 130)))
        self.assertIn("10,000", self.refused(422, lambda: self.annadanam(plates=999_999_999)))
        self.assertEqual(self.db.query(Annadanam).count(), 0)
        a = self.annadanam(donor="  Lakshmi  ", occasion="  Birthday ", plates=10_000)
        self.assertEqual((a.donor, a.occasion, a.plates), ("Lakshmi", "Birthday", 10_000))


class DonationMaster(_DB):
    def create(self, **kw):
        return dm.create_category({"name": "Temple Fund", "type": "Cash", **kw}, REQ, db=self.db, user=ADMIN)

    def update(self, cid, **kw):
        return dm.update_category(cid, dict(kw), REQ, db=self.db, user=ADMIN)

    def test_type_name_unit_and_code(self):
        self.assertIn("Cash, Material or Sponsorship", self.refused(422, lambda: self.create(type="Foo")))
        for bad in ("", "   ", None):
            self.refused(422, lambda: self.create(name=bad))
        self.assertIn("120", self.refused(422, lambda: self.create(name="N" * 130)))
        self.assertIn("20", self.refused(422, lambda: self.create(type="Material", unit="U" * 40)))
        self.assertIn("already exists", self.refused(409, lambda: self.create(name="general donation ")))
        self.assertEqual(self.db.query(DonationCategory).count(), 2)
        c = self.create(code="C1")                                   # a sent code is ignored, never a clash
        self.assertTrue(c["code"].startswith("CAT-"))
        self.refused(409, lambda: self.create())                     # the same name twice

    def test_rename_rules(self):
        c = self.create()
        for bad in ("   ", ""):
            self.refused(422, lambda: self.update(c["id"], name=bad))
        self.refused(409, lambda: self.update(c["id"], name="Rice Bags"))
        self.refused(422, lambda: self.update(c["id"], type="Foo"))
        self.assertEqual(self.update(c["id"], name="Temple Fund", description="x")["name"], "Temple Fund")
        self.assertEqual(self.update(c["id"], name="Temple Building Fund")["name"], "Temple Building Fund")

    def test_type_is_locked_once_donations_exist(self):
        c = self.create()
        self.assertEqual(self.update(c["id"], type="Sponsorship")["type"], "Sponsorship")   # none yet: allowed
        self.db.add(Donation(receipt_no="R-1", donor_name="X", fund="Temple Fund", amount=100, mode="Cash"))
        self.db.commit()
        self.assertIn("type cannot change", self.refused(409, lambda: self.update(c["id"], type="Cash")))
        self.assertEqual(self.db.get(DonationCategory, c["id"]).type, "Sponsorship")
        self.assertEqual(self.update(c["id"], type="Sponsorship", description="same type")["type"], "Sponsorship")


class HundiInput(_DB):
    def setUp(self):
        super().setUp()
        add_officer(self.db)
        self.db.add_all([CommitteeMember(id=i, code=f"CM-{i}", name=f"Member {i}", active=True) for i in (1, 2)])
        self.db.add_all([HundiItem(id=1, code="HITM-0001", name="Notes", item_type="Cash", unit="Amount", active=True),
                         HundiItem(id=2, code="HITM-0002", name="Gold", item_type="Gold", unit="Grams", active=True)])
        self.db.commit()

    def count(self, items):
        body = HundiCreate(collected_on=TODAY, committee_member_ids=[1, 2], officer_id=OFFICER_ID, items=items)
        return m.create_hundi(body, REQ, self.db, COUNTER)

    def test_item_master_type_and_unit_from_the_list(self):
        create = lambda **b: ms.hi_create({"name": "Weird", **b}, REQ, db=self.db, user=ADMIN)
        self.assertIn("type", self.refused(422, lambda: create(item_type="Foo", unit="Amount")))
        self.refused(422, lambda: create(unit="Amount"))                       # no type
        self.assertIn("unit", self.refused(422, lambda: create(item_type="Cash", unit="Bar")))
        x = create(item_type="Silver", unit="Grams")
        upd = lambda **b: ms.hi_update(x["id"], b, REQ, db=self.db, user=ADMIN)
        self.refused(422, lambda: upd(item_type="Foo"))
        self.refused(422, lambda: upd(item_type=""))
        self.refused(422, lambda: upd(unit="Bar"))
        self.assertEqual(upd(item_type="Coins", unit="Count")["item_type"], "Coins")

    def test_an_item_used_in_a_count_is_not_deleted(self):
        self.db.add(HundiCollection(id=1, code="HUN-1", counted_amount=100))
        self.db.add(HundiCollectionItem(collection_id=1, hundi_item_id=1, item_name="Notes", value=100))
        self.db.commit()
        self.ms_log.reset_mock()
        self.assertIn("Inactive", self.refused(409, lambda: ms.hi_delete(1, REQ, db=self.db, user=ADMIN)))
        self.ms_log.assert_not_called()                                         # no false DELETE in the trail
        self.assertIsNotNone(self.db.get(HundiItem, 1))
        ms.hi_delete(2, REQ, db=self.db, user=ADMIN)                             # never counted: deleted
        self.assertIsNone(self.db.get(HundiItem, 2))
        self.assertEqual(self.ms_log.call_args.kwargs["action"], "DELETE")

    def test_reject_reason_of_spaces_only(self):
        for bad in ("   ", "x", " ab  "):
            with self.assertRaises(ValidationError):
                HundiRejectIn(reason=bad)
        self.assertEqual(HundiRejectIn(reason="  Short by 500 ").reason, "Short by 500")

    def test_count_lines_decimals(self):
        self.assertIn("2 decimal", self.refused(422, lambda: self.count([{"hundi_item_id": 1, "item_name": "Notes",
                                                                         "value": "100.555"}])))
        self.assertIn("3 decimal", self.refused(422, lambda: self.count([{"hundi_item_id": 2, "item_name": "Gold",
                                                                         "quantity": "1.0005", "value": 0}])))
        self.assertEqual(self.db.query(HundiCollection).count(), 0)
        h = self.count([{"hundi_item_id": 1, "item_name": "Notes", "value": "100.55"},
                        {"hundi_item_id": 2, "item_name": "Gold", "quantity": "1.255", "value": 0}])
        self.assertEqual(float(h.counted_amount), 100.55)


if __name__ == "__main__":
    unittest.main()
