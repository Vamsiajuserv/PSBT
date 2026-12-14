"""The 8 date decisions (client, 2026-12-10 — docs/FORM-RULES.md "Date decisions"):
1. Other Sales: the Administrator's back-date has the donations limit (Settings "Days back").
2. Annadanam date: at most the Advance Booking window ahead (Settings, 90 days by default).
3. Festival dates: a festival pooja's season is set only in Pooja Master, by the Administrator; a season
   already over is saved only with the pooja Inactive (it cannot be switched on) — 2026-12-10, Festival
   Master removed.
4. A refund date is never before the original payment date.
5. Best-before on a material donation: today or later.
6. Receiving already-expired consumable stock at the store: allowed (written off afterwards).
7. A closed Stores day is locked: a consumable use dated on it is refused (409).
8. A consumable use date and a purchase bill date: at most 30 days back.
The clock is frozen, so these tests pass on any day and at any hour. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import inspect
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.waste_fixture import old_paper
from app import helpers
from app import pooja_seasons as ps
from app.models import (Base, Booking, Donation, DonationCategory, Festival, Pooja, PoojaPlan, Setting, StoreLocation,
                        StoresDayClosing, WasteSale)
from app.routers import consumables as c
from app.routers import donations as dn
from app.routers import poojas as pj
from app.routers import misc as m
from app.routers import refunds as rf
from app.routers import stores as s
from app.routers import stores_receive as sr
from app.routers import waste as w
from app.schemas import AnnadanamCreate
from app.security import require_admin
from tests.committee_fixture import approver

NOW = datetime(2026, 12, 10, 10, 0)
TODAY = NOW.date()
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


def login(username, role, modules=""):
    return SimpleNamespace(username=username, name=username.title(), role=role, modules=modules)


ADMIN = login("admin", "Administrator")
COUNTER = login("counter1", "Counter Staff", "Counter,Donations,Annadanam")
OFFICER = login("store1", "Store Manager", "Stores")
MANAGER = login("manager1", "Temple Manager", "Bookings,Masters")       # any role other than the Administrator


class DateDecisions(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        for mod in (helpers, m, w, rf, pj, ps, dn, c, s, sr):
            p = mock.patch.object(mod, "ist_now", return_value=NOW, create=True); p.start(); self.addCleanup(p.stop)
            p = mock.patch.object(mod, "ist_today", return_value=TODAY, create=True); p.start(); self.addCleanup(p.stop)
        for target in ("app.notifications.notify", "app.staff_alerts.annadanam_alert", "app.staff_alerts.other_sale_alert",
                       "app.staff_alerts.manual_entry_alert", "app.routers.misc.log_action", "app.routers.waste.log_action",
                       "app.routers.refunds.log_action", "app.routers.poojas.log_action",
                       "app.routers.consumables.log_action", "app.routers.stores.log_action",
                       "app.routers.stores_receive.log_action"):
            p = mock.patch(target, create=True); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def setting(self, key, value):
        self.db.add(Setting(skey=key, svalue=str(value))); self.db.commit()

    # ── 1. Other Sales: the Administrator's back-date limit is the donations one ──
    def sell(self, paid_at, user=ADMIN):
        body = {"material": old_paper(self.db), "weight_kg": 10, "rate": 20, "buyer_name": "Raju Scrap", "mode": "Cash",
                "paid_at": paid_at, "committee_member_id": approver(self.db)}
        return w.create_sale(body, REQ, self.db, user)

    def test_other_sale_back_date_within_the_donation_days_back(self):
        # default 7 days back
        self.assertEqual(self.sell("2026-12-03T09:00")["paid_at"], "2026-12-03T09:00:00")
        detail = self.refused(422, lambda: self.sell("2026-12-02T09:00"))
        self.assertIn("at most 7 days back", detail)
        self.assertIn("Settings › Donations & Payments", detail)
        # the same setting as donations
        self.setting("donation_backdate_days", 2)
        self.assertIn("at most 2 days back", self.refused(422, lambda: self.sell("2026-12-07T09:00")))
        self.assertEqual(self.sell("2026-12-08T09:00")["paid_at"], "2026-12-08T09:00:00")
        self.assertEqual(self.db.query(WasteSale).count(), 2)
        # Counter Staff never back-date: the sale is recorded now, whatever is sent
        self.assertEqual(self.sell("2026-11-01T09:00", user=COUNTER)["paid_at"], "2026-12-10T10:00:00")

    # ── 2. Annadanam date: at most the Advance Booking window ahead ──
    def annadanam(self, on, user=COUNTER):
        body = dict(donor="Lakshmi", plates=2, rate=Decimal(50), amount=Decimal(100), mode="Cash", scheduled_on=on)
        return m.create_annadanam(AnnadanamCreate(**body), REQ, db=self.db, user=user)

    def test_annadanam_at_most_the_advance_booking_window_ahead(self):
        for user in (COUNTER, ADMIN):
            self.assertEqual(self.annadanam(TODAY + timedelta(days=90), user).scheduled_on, TODAY + timedelta(days=90))
            self.assertIn("at most 90 days ahead", self.refused(422, lambda: self.annadanam(TODAY + timedelta(days=91), user)))
        self.setting("advance_booking_max_days", 10)
        self.assertIn("at most 10 days ahead", self.refused(422, lambda: self.annadanam(TODAY + timedelta(days=11))))
        self.assertEqual(self.annadanam(TODAY + timedelta(days=10)).scheduled_on, TODAY + timedelta(days=10))
        self.assertIsNone(self.annadanam(None).scheduled_on)               # no date: still fine

    # ── 3. Festival dates: set in Pooja Master by the Administrator; a past season only while Inactive ──
    def test_festival_season_is_for_the_administrator(self):
        for fn in (pj.create_pooja, pj.update_pooja, pj.set_active):
            self.assertIs(inspect.signature(fn).parameters["user"].default.dependency, require_admin)
        require_admin(ADMIN)
        for user in (MANAGER, COUNTER, OFFICER):
            self.refused(403, lambda: require_admin(user))

    def test_festival_past_season_only_while_inactive(self):
        self.db.add_all([Pooja(id=1, code="P1", name="Ugadi Pooja", category="Festival", active=False),
                         PoojaPlan(id=1, pooja_id=1, plan_name="1-Day", fee=100)])
        self.db.commit()
        past = dict(season_from=str(TODAY - timedelta(days=30)), season_to=str(TODAY - timedelta(days=25)))
        upd = lambda body: pj.update_pooja(1, body, REQ, db=self.db, user=ADMIN)
        # a season already over is a record: kept while the pooja is Inactive …
        self.assertTrue(upd(past)["season"]["over"])
        # … and it cannot be switched on with it
        self.assertIn("season is over", self.refused(422, lambda: upd({"active": True, **past})))
        self.assertIn("season is over", self.refused(422, lambda: pj.set_active(1, {"active": True}, REQ, db=self.db, user=ADMIN)))
        # a season that started in the past and runs on is fine
        r = upd({"active": True, "season_from": str(TODAY - timedelta(days=3)), "season_to": str(TODAY + timedelta(days=3))})
        self.assertTrue(r["active"] and r["season"]["running"])
        self.assertEqual(self.db.query(Festival).count(), 2)        # the past season stays as history

    # ── 4. A refund date is never before the payment date ──
    def test_refund_not_before_the_payment_date(self):
        self.db.add(Booking(id=1, booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-1", devotee_name="Ravi",
                            seva_name="Archana", plan_name="Daily", amount=1000, scheduled_date=TODAY,
                            status="Confirmed", payment_status="Paid", payment_method="Cash",
                            created_at=datetime(2026, 12, 7, 20, 0)))           # 01:30 IST on 8 Dec
        self.db.add(Donation(id=1, receipt_no="RCPT-D1", donor_name="Anitha", fund="General Donation", amount=500,
                             mode="Cash", donation_type="Cash", donated_on=TODAY - timedelta(days=1)))
        self.db.commit()
        body = lambda kind, d: rf.RefundIn(entity_type=kind, entity_id=1, amount=100, reason="part returned", refund_date=d)
        detail = self.refused(422, lambda: rf.create_refund(body("Booking", "2026-12-07"), REQ, self.db, ADMIN))
        self.assertIn("before the payment date (08 Dec 2026)", detail)
        self.assertEqual(rf.create_refund(body("Booking", "2026-12-08"), REQ, self.db, ADMIN)["refund_date"], "2026-12-08")
        self.refused(422, lambda: rf.create_refund(body("Donation", "2026-12-08"), REQ, self.db, ADMIN))
        self.assertEqual(rf.create_refund(body("Donation", "2026-12-09"), REQ, self.db, ADMIN)["refund_date"], "2026-12-09")
        self.assertEqual(rf.create_refund(body("Donation", None), REQ, self.db, ADMIN)["refund_date"], "2026-12-10")

    # ── 5. Best-before on a material donation: today or later ──
    def test_material_donation_best_before_today_or_later(self):
        self.db.add_all([DonationCategory(id=1, code="C1", name="Ghee", type="Material", unit="Kg", tracking="Quantity"),
                         DonationCategory(id=2, code="C2", name="Saree", type="Material", unit="Nos", tracking="Tagged")])
        self.db.commit()
        check = lambda fund, exp, on=TODAY: dn._check_expiry(self.db, data := {"fund": fund, "expiry_date": exp, "donated_on": on}) or data
        self.assertIn("before today", self.refused(422, lambda: check("Ghee", TODAY - timedelta(days=1))))
        # an Administrator's back-dated donation too: the goods must not already be past it
        self.refused(422, lambda: check("Ghee", TODAY - timedelta(days=1), TODAY - timedelta(days=3)))
        self.assertEqual(check("Ghee", TODAY)["expiry_date"], TODAY)
        self.assertEqual(check("Ghee", TODAY + timedelta(days=60))["expiry_date"], TODAY + timedelta(days=60))
        self.assertIsNone(check("Saree", TODAY - timedelta(days=1))["expiry_date"])     # not a consumable: dropped

    # ── consumables fixture (6–8) ──
    def stock(self):
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Oil", type="Material", unit="Liters", tracking="Quantity"),
            StoreLocation(id=1, code="LOC-1", name="Oil Room", active=True),
            Setting(skey=c.START_KEY, svalue=str(TODAY - timedelta(days=60))),
            Donation(id=1, receipt_no="R-1", donor_name="Vamsi T", donation_type="Material", fund="Oil", amount=0,
                     quantity=500, unit="Liters", mode="-", donated_on=TODAY - timedelta(days=45)),
            Setting(skey=s.CONSUMABLES_RECEIVE_KEY, svalue="1"),     # donations after R-1 wait to be received
        ])
        self.db.commit()

    def use(self, on, user=OFFICER):
        return c.record_use(c.UseIn(category_id=1, quantity=1, purpose="Nithya Pooja", used_on=on), REQ, self.db, user)

    # ── 6. Expired consumable stock is still received ──
    def test_receiving_already_expired_stock_is_allowed(self):
        self.stock()
        d = Donation(id=2, receipt_no="R-2", donor_name="Ramesh", donation_type="Material", fund="Oil", amount=0,
                     quantity=10, unit="Liters", mode="-", donated_on=TODAY - timedelta(days=5), created_by="counter1")
        self.db.add(d); self.db.commit()
        out = sr.receive(d.id, sr.ReceiveIn(quantity=10, location_id=1, expiry_date=TODAY - timedelta(days=1)),
                         REQ, self.db, OFFICER)
        self.assertEqual(out["status"], "Received")
        self.db.refresh(d)
        self.assertEqual(d.expiry_date, TODAY - timedelta(days=1))
        # …and it is then counted as expired, ready to be written off
        oil = next(i for i in c.balances(self.db, OFFICER)["items"] if i["name"] == "Oil")
        self.assertEqual(oil["expired_left"], 10)

    # ── 7. A closed Stores day is locked for a consumable use ──
    def test_use_on_a_closed_stores_day_is_refused(self):
        self.stock()
        yday = TODAY - timedelta(days=1)
        self.db.add(StoresDayClosing(closing_date=yday, snapshot="{}", closed_by="Store1", status="Closed"))
        self.db.commit()
        for user in (OFFICER, ADMIN):
            detail = self.refused(409, lambda: self.use(yday, user))
            self.assertIn("09 Dec 2026 is closed in Stores Day Closing", detail)
            self.assertIn("reopen it", detail)
        self.assertEqual(self.use(TODAY - timedelta(days=2))["code"], "USE-0001")     # an open day is fine
        # once the Administrator reopens it, a use can be dated on it
        self.db.query(StoresDayClosing).update({"status": "Reopened"}); self.db.commit()
        self.assertTrue(self.use(yday)["code"])
        # today, once closed, is locked too
        self.db.add(StoresDayClosing(closing_date=TODAY, snapshot="{}", closed_by="Store1", status="Closed")); self.db.commit()
        self.refused(409, lambda: self.use(TODAY))

    # ── 8. 30 days back at most: a consumable use and a purchase bill ──
    def test_use_date_at_most_30_days_back(self):
        self.stock()
        for user in (OFFICER, ADMIN):
            self.assertIn("at most 30 days back", self.refused(422, lambda: self.use(TODAY - timedelta(days=31), user)))
        self.assertTrue(self.use(TODAY - timedelta(days=30))["code"])
        self.assertTrue(self.use(TODAY)["code"])
        self.assertIn("future", self.refused(422, lambda: self.use(TODAY + timedelta(days=1))))

    def test_purchase_bill_date_at_most_30_days_back(self):
        self.stock()
        buy = lambda on, user=OFFICER, bill="B-1": s.create_manual(
            s.ManualIn(category_id=1, quantity=Decimal(5), source=s.BOUGHT_SOURCE, shop_name="Sri Rama Stores",
                       bill_no=bill, bill_date=on, bill_amount=Decimal(900), location_id=1), REQ, self.db, user)
        for user in (OFFICER, ADMIN):
            self.assertIn("at most 30 days back", self.refused(422, lambda: buy(TODAY - timedelta(days=31), user)))
        self.assertEqual(buy(TODAY - timedelta(days=30))["bill_date"], str(TODAY - timedelta(days=30)))
        self.assertIn("future", self.refused(422, lambda: buy(TODAY + timedelta(days=1), bill="B-2")))
        # not bought: no bill date is kept, so nothing to refuse
        out = s.create_manual(s.ManualIn(category_id=1, quantity=Decimal(5), source="Old stock in store", reason="Found in store",
                                         bill_date=TODAY - timedelta(days=90), location_id=1,
                                         committee_member_id=approver(self.db)), REQ, self.db, OFFICER)
        self.assertIsNone(out["bill_date"])


if __name__ == "__main__":
    unittest.main()
