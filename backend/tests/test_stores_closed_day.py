"""A closed Stores day is locked for every consumable write that changes its figures (QA 2026-12-13, 6-3).
Record use was already refused on a closed day (test_date_decisions, decision 7); now a write-off, a count
shortage, its approval, a cancelled use and a move are refused too — each dated by the entry's own day —
until the Administrator reopens the day. A shortage counted on a day closed since is entered on the
approval day instead. The clock is frozen. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import helpers
from app.models import (Base, ConsumableMove, ConsumableUse, Donation, DonationCategory, Setting, StoreLocation,
                        StoresDayClosing)
from app.routers import consumables as c
from app.routers import stores as s
from tests.committee_fixture import approver

NOW = datetime(2026, 12, 10, 10, 0)
TODAY = NOW.date()
YDAY = TODAY - timedelta(days=1)
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role, modules="Stores")


OFFICER = login("store1", "Store Manager")
ADMIN = login("admin", "Administrator")
COMMITTEE = login("committee1", "Committee")


class StoresClosedDay(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        for mod in (helpers, c, s):
            p = mock.patch.object(mod, "ist_today", return_value=TODAY, create=True); p.start(); self.addCleanup(p.stop)
            p = mock.patch.object(mod, "ist_now", return_value=NOW, create=True); p.start(); self.addCleanup(p.stop)
        for target in ("app.routers.consumables.log_action", "app.routers.stores.log_action",
                       "app.staff_alerts.stores_alert", "app.staff_alerts.manual_entry_alert"):
            p = mock.patch(target, create=True); p.start(); self.addCleanup(p.stop)
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Oil", type="Material", unit="Liters", tracking="Quantity"),
            StoreLocation(id=1, code="LOC-1", name="Oil Room", active=True),
            StoreLocation(id=2, code="LOC-2", name="Kitchen", active=True),
            Setting(skey=c.START_KEY, svalue=str(TODAY - timedelta(days=60))),
            Donation(id=1, receipt_no="R-1", donor_name="Vamsi T", donation_type="Material", fund="Oil", amount=0,
                     quantity=50, unit="Liters", mode="-", donated_on=TODAY - timedelta(days=45)),
            # 5 L already past its best-before date — can be written off
            Donation(id=2, receipt_no="R-2", donor_name="Sita", donation_type="Material", fund="Oil", amount=0,
                     quantity=5, unit="Liters", mode="-", donated_on=TODAY - timedelta(days=40),
                     expiry_date=TODAY - timedelta(days=3)),
        ])
        self.db.commit()
        self.mid = approver(self.db, COMMITTEE)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def close(self, day):
        self.db.add(StoresDayClosing(closing_date=day, snapshot="{}", closed_by="Store1", status="Closed"))
        self.db.commit()

    def reopen(self, day):
        self.db.query(StoresDayClosing).filter(StoresDayClosing.closing_date == day).update({"status": "Reopened"})
        self.db.commit()

    def write_off(self, user=OFFICER):
        return c.write_off_expired(1, c.WriteOffIn(quantity=Decimal(2), reason="Past its best-before"), REQ, self.db, user)

    def move(self, user=OFFICER):
        return c.move_stock(c.MoveIn(category_id=1, quantity=Decimal(1), from_location_id=None, to_location_id=2),
                            REQ, self.db, user)

    def count(self, n, user=OFFICER):
        return c.count_stock(1, c.CountIn(counted=Decimal(str(n)), note="Monthly", committee_member_id=self.mid),
                             REQ, self.db, user)

    def use(self, on):
        return c.record_use(c.UseIn(category_id=1, quantity=Decimal(1), purpose="Nithya Pooja", used_on=on), REQ, self.db, OFFICER)

    def remaining(self):
        return next(i for i in c.balances(self.db, OFFICER)["items"] if i["name"] == "Oil")["remaining"]

    def test_write_off_on_a_closed_day_is_refused(self):
        self.close(TODAY)
        for user in (OFFICER, ADMIN):
            detail = self.refused(409, lambda: self.write_off(user))
            self.assertIn("10 Dec 2026 is closed in Stores Day Closing", detail)
        self.assertEqual(self.db.query(ConsumableUse).count(), 0)
        self.reopen(TODAY)
        self.assertTrue(self.write_off()["code"])

    def test_move_on_a_closed_day_is_refused(self):
        self.close(TODAY)
        for user in (OFFICER, ADMIN):
            self.refused(409, lambda: self.move(user))
        self.assertEqual(self.db.query(ConsumableMove).count(), 0)
        self.reopen(TODAY)
        self.assertTrue(self.move()["code"])

    def test_count_shortage_on_a_closed_day_is_refused_but_a_match_or_extra_is_not(self):
        book = self.remaining()
        self.close(TODAY)
        self.assertIn("is closed in Stores Day Closing", self.refused(409, lambda: self.count(book - 3)))
        self.assertEqual(self.db.query(ConsumableUse).count(), 0)
        self.assertEqual(self.count(book)["result"], "Matches")                # changes nothing
        self.assertEqual(self.count(book + 2)["result"], "Extra")              # waits for verification, counted then
        self.reopen(TODAY)

    def test_count_shortage_works_on_an_open_day(self):
        book = self.remaining()
        self.assertEqual(self.count(book - 3)["result"], "Short")

    def test_approval_of_a_shortage_counted_on_a_day_closed_since(self):
        book = self.remaining()
        with mock.patch.object(c, "ist_today", return_value=YDAY):           # counted yesterday
            short = self.count(book - 3)
        self.close(YDAY)
        c.approve_shortage(short["id"], REQ, self.db, COMMITTEE)
        u = self.db.get(ConsumableUse, short["id"])
        # entered on the approval day: the signed-off day does not change
        self.assertEqual((u.status, u.used_on), ("Active", TODAY))
        self.assertIn("counted on 09 Dec 2026 (closed)", u.notes)
        self.assertEqual(self.remaining(), book - 3)

    def test_approval_refused_when_today_is_closed_too(self):
        book = self.remaining()
        with mock.patch.object(c, "ist_today", return_value=YDAY):
            short = self.count(book - 3)
        self.close(YDAY)
        self.close(TODAY)
        for user in (COMMITTEE, ADMIN):
            self.refused(409, lambda: c.approve_shortage(short["id"], REQ, self.db, user))
        u = self.db.get(ConsumableUse, short["id"])
        self.assertEqual((u.status, u.used_on), (c.PENDING, YDAY))
        # once the Administrator reopens today, the approval goes through
        self.reopen(TODAY)
        c.approve_shortage(short["id"], REQ, self.db, COMMITTEE)
        self.assertEqual(self.db.get(ConsumableUse, short["id"]).used_on, TODAY)

    def test_approval_on_an_open_day_keeps_the_count_day(self):
        book = self.remaining()
        with mock.patch.object(c, "ist_today", return_value=YDAY):
            short = self.count(book - 3)
        c.approve_shortage(short["id"], REQ, self.db, COMMITTEE)
        self.assertEqual(self.db.get(ConsumableUse, short["id"]).used_on, YDAY)

    def test_cancel_of_a_use_on_a_closed_day_is_refused(self):
        used = self.use(YDAY)
        self.close(YDAY)
        for user in (OFFICER, ADMIN):
            detail = self.refused(409, lambda: c.cancel_use(used["id"], s.ReasonIn(reason="Entered twice"), REQ, self.db, user))
            self.assertIn("09 Dec 2026 is closed", detail)
        self.assertEqual(self.db.get(ConsumableUse, used["id"]).status, "Active")
        # a use on an open day can still be cancelled; so can this one once the day is reopened
        other = self.use(TODAY)
        self.assertEqual(c.cancel_use(other["id"], s.ReasonIn(reason="Entered twice"), REQ, self.db, OFFICER)["status"], "Cancelled")
        self.reopen(YDAY)
        self.assertEqual(c.cancel_use(used["id"], s.ReasonIn(reason="Entered twice"), REQ, self.db, OFFICER)["status"], "Cancelled")


if __name__ == "__main__":
    unittest.main()
