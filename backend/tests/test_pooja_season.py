"""A festival pooja's season is set in Pooja Master (client, 2026-12-10 — Festival Master removed).

* A Festival-category pooja has "Season from" / "Season to"; the list returns its current season.
* It is Active only with season dates that are not over and a fixed price on every plan (422 otherwise),
  on the one-click switch and on a save; Season to >= Season from; both dates or none.
* Behind the scenes each season is a Festival row: editing a running / coming season moves that row;
  a new season after the old one ended is a new row (history kept); a row shared by several poojas
  (old data) is split when one pooja's season changes — the others' dates never move.
* The season row follows the pooja's Active / Inactive (a shared row is never switched off for one).
* One-time data fix: a "Committee Decided" festival plan takes the committee's last known fee.
* Only the Administrator edits Pooja Master.
Run from backend/:  .venv/bin/python -m unittest tests.test_pooja_season
"""
import inspect
import json
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import festival_expiry as fx
from app import pooja_seasons as ps
from app.models import AuditLog, Base, Festival, Pooja, PoojaPlan
from app.routers import poojas as pr
from app.security import require_admin

TODAY = date(2026, 12, 10)
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(client=None, headers={})


class PoojaSeason(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:     # the code-number allocator (created by migrate.py on PostgreSQL)
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            Pooja(id=3, code="P3", name="Abhishekam", category="Daily", active=True),
            Pooja(id=9, code="P9", name="Devi Navaratri Pooja", category="Festival", active=False),
            Pooja(id=10, code="P10", name="Vinayaka Chavithi Pooja", category="Festival", active=False),
            Pooja(id=11, code="P11", name="Karthika Masam Pooja", category="Festival", active=True),
            Pooja(id=14, code="P14", name="Bhogi Pooja", category="Festival", active=True),
            Pooja(id=15, code="P15", name="Sankranti Pooja", category="Festival", active=True),
            PoojaPlan(id=3, pooja_id=3, plan_name="Daily", fee=100),
            PoojaPlan(id=9, pooja_id=9, plan_name="9-Day", fee=2516),
            PoojaPlan(id=10, pooja_id=10, plan_name="1-Day", committee_decided=True, fee=None),
            PoojaPlan(id=11, pooja_id=11, plan_name="1-Day", fee=300),
            PoojaPlan(id=14, pooja_id=14, plan_name="1-Day", fee=200),
            PoojaPlan(id=15, pooja_id=15, plan_name="1-Day", fee=200),
            Festival(id=1, code="FEST-0001", name="Devi Navaratri", status="Inactive",
                     start_date=date(2026, 10, 11), end_date=date(2026, 10, 19), pooja_ids="9"),
            Festival(id=4, code="FEST-0004", name="Karthika Masam", status="Active",
                     start_date=date(2026, 11, 10), end_date=date(2026, 12, 12), pooja_ids="11"),
            # old data: one festival row linking two poojas
            Festival(id=8, code="FEST-0008", name="Sankranti", status="Active",
                     start_date=date(2027, 1, 13), end_date=date(2027, 1, 16), pooja_ids="14,15"),
        ])
        self.db.commit()
        for mod in (ps, pr, fx):
            p = mock.patch.object(mod, "ist_today", return_value=TODAY); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(pr, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    # helpers
    def seasons(self):
        return {r["id"]: r.get("season", "—") for r in pr.list_admin(db=self.db, user=ADMIN)["items"]}

    def fest(self, fid):
        self.db.expire_all()
        return self.db.get(Festival, fid)

    def pooja(self, pid):
        self.db.expire_all()
        return self.db.get(Pooja, pid)

    def update(self, pid, body):
        return pr.update_pooja(pid, body, REQ, db=self.db, user=ADMIN)

    def switch(self, pid, on):
        return pr.set_active(pid, {"active": on}, REQ, db=self.db, user=ADMIN)

    def listed(self):
        return {p["id"] for p in pr.list_poojas(db=self.db)["items"]}   # Counter / Advance Booking

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    # ── the form shows each festival pooja's current season ──
    def test_list_returns_the_current_season(self):
        s = self.seasons()
        self.assertEqual((s[11]["from"], s[11]["to"], s[11]["running"], s[11]["over"]),
                         ("2026-11-10", "2026-12-12", True, False))          # the seeded Karthika Masam row
        self.assertTrue(s[9]["over"])
        self.assertIsNone(s[10])                                           # no season yet
        self.assertEqual(s[14]["from"], "2027-01-13")                      # a shared row shows for each pooja
        self.assertEqual(s[15]["from"], "2027-01-13")
        self.assertEqual(s[3], "—")                                        # not a festival pooja

    def test_current_season_prefers_running_or_coming_over_the_last_one(self):
        self.db.add(Festival(id=20, code="F20", name="Karthika 2027", status="Active", pooja_ids="11",
                             start_date=date(2027, 10, 30), end_date=date(2027, 11, 28)))
        self.db.commit()
        self.assertEqual(ps.current_season(self.db, 11).id, 4)              # running beats a later one
        self.assertEqual(ps.current_season(self.db, 11, date(2026, 12, 20)).id, 20)
        self.assertEqual(ps.current_season(self.db, 9).id, 1)               # only an ended one: the latest

    # ── changing dates ──
    def test_editing_a_running_season_moves_that_row(self):
        n = self.db.query(Festival).count()
        r = self.update(11, {"season_from": "2026-11-10", "season_to": "2026-12-15"})
        self.assertEqual((r["season"]["from"], r["season"]["to"]), ("2026-11-10", "2026-12-15"))
        self.assertEqual(self.db.query(Festival).count(), n)
        self.assertEqual(self.fest(4).end_date, date(2026, 12, 15))
        self.assertEqual(self.fest(4).status, "Active")
        self.assertTrue(self.db.query(AuditLog).filter(AuditLog.entity == "Festival").count())

    def test_unchanged_dates_change_nothing(self):
        n = self.db.query(Festival).count()
        self.update(11, {"description": "lamps", "season_from": "2026-11-10", "season_to": "2026-12-12"})
        self.update(11, {"description": "lamps"})                          # no season keys at all
        self.assertEqual(self.db.query(Festival).count(), n)
        self.assertEqual(self.fest(4).end_date, date(2026, 12, 12))

    def test_a_new_season_after_the_old_one_is_a_new_row(self):
        r = self.update(9, {"active": True, "season_from": "2027-10-01", "season_to": "2027-10-09"})
        self.assertTrue(r["active"])
        new = self.fest(r["season"]["id"])
        self.assertNotEqual(new.id, 1)
        self.assertEqual((new.name, new.pooja_ids, new.status), ("Devi Navaratri Pooja", "9", "Active"))
        self.assertTrue(new.code.startswith("FEST-"))
        old = self.fest(1)                                                  # kept for the reports
        self.assertEqual((old.start_date, old.end_date), (date(2026, 10, 11), date(2026, 10, 19)))
        self.assertIn(9, self.listed())

    def test_a_shared_row_is_split_not_moved(self):
        r = self.update(14, {"season_from": "2027-01-12", "season_to": "2027-01-14"})
        self.assertEqual(self.fest(8).pooja_ids, "15")                      # the other pooja keeps its dates
        self.assertEqual((self.fest(8).start_date, self.fest(8).end_date), (date(2027, 1, 13), date(2027, 1, 16)))
        own = self.fest(r["season"]["id"])
        self.assertEqual((own.pooja_ids, own.start_date, own.status), ("14", date(2027, 1, 12), "Active"))
        s = self.seasons()
        self.assertEqual((s[14]["from"], s[15]["from"]), ("2027-01-12", "2027-01-13"))

    def test_season_date_checks(self):
        self.assertIn("cannot be before", self.refused(422, lambda: self.update(
            11, {"season_from": "2026-12-20", "season_to": "2026-12-19"})))
        self.assertIn("both season dates", self.refused(422, lambda: self.update(11, {"season_from": "2026-12-20"})))
        self.assertIn("both season dates", self.refused(422, lambda: self.update(11, {"season_from": "", "season_to": "2026-12-20"})))
        self.refused(422, lambda: self.update(11, {"season_from": "20/12/2026", "season_to": "2026-12-21"}))
        self.assertEqual(self.fest(4).end_date, date(2026, 12, 12))         # nothing changed

    # ── switching on ──
    def test_switching_on_with_the_season_over_is_refused(self):
        self.assertIn("season is over", self.refused(422, lambda: self.switch(9, True)))
        self.assertFalse(self.pooja(9).active)
        self.assertIn("season is over", self.refused(422, lambda: self.update(9, {"active": True})))
        self.assertIn("season is over", self.refused(422, lambda: self.update(
            9, {"active": True, "season_from": "2026-12-01", "season_to": "2026-12-09"})))
        self.assertFalse(self.pooja(9).active)
        self.assertEqual(self.db.query(Festival).count(), 3)

    def test_switching_on_without_dates_is_refused(self):
        self.update(10, {"plans": [{"plan_name": "1-Day", "fee": 300, "committee_decided": False}]})
        self.assertIn("Set the season dates", self.refused(422, lambda: self.switch(10, True)))
        self.assertIn("Set the season dates", self.refused(422, lambda: self.update(10, {"active": True})))
        self.assertFalse(self.pooja(10).active)
        # a new festival pooja made Active needs its season too — nothing is saved
        self.assertIn("Set the season dates", self.refused(422, lambda: pr.create_pooja(
            {"name": "Ugadi Pooja", "category": "Festival", "active": True,
             "plans": [{"plan_name": "1-Day", "fee": 100}]}, REQ, db=self.db, user=ADMIN)))
        self.assertIsNone(self.db.query(Pooja).filter(Pooja.name == "Ugadi Pooja").first())

    def test_switching_on_needs_a_price(self):
        self.update(10, {"season_from": "2027-09-04", "season_to": "2027-09-12"})       # Inactive: dates alone are fine
        self.assertIn("price", self.refused(422, lambda: self.switch(10, True)))         # still Committee Decided
        self.update(10, {"plans": [{"plan_name": "1-Day", "fee": 350, "committee_decided": False}]})
        r = self.switch(10, True)
        self.assertTrue(r["active"])
        self.assertEqual(r["season"]["from"], "2027-09-04")
        self.assertEqual(self.fest(r["season"]["id"]).status, "Active")

    def test_festival_plans_need_a_fixed_fee(self):
        for plan in ({"plan_name": "1-Day", "fee": None, "committee_decided": True}, {"plan_name": "1-Day", "fee": None}):
            self.assertIn("price", self.refused(422, lambda: self.update(11, {"plans": [plan]})))
        self.assertEqual(self.db.get(PoojaPlan, 11).fee, Decimal(300))
        self.assertIn("price", self.refused(422, lambda: pr.update_plan(11, {"committee_decided": True}, REQ, db=self.db, user=ADMIN)))
        self.assertFalse(self.db.get(PoojaPlan, 11).committee_decided)
        pr.update_plan(11, {"fee": 0}, REQ, db=self.db, user=ADMIN)               # free is a price
        # other categories may still keep a committee plan
        self.update(3, {"plans": [{"plan_name": "Daily", "fee": None, "committee_decided": True}]})

    def test_create_with_a_season(self):
        r = pr.create_pooja({"name": "Ugadi Pooja", "category": "Festival", "active": True,
                             "season_from": "2027-03-19", "season_to": "2027-03-19",
                             "plans": [{"plan_name": "1-Day", "fee": 100}]}, REQ, db=self.db, user=ADMIN)
        f = self.fest(r["season"]["id"])
        self.assertEqual((f.name, f.pooja_ids, f.status, f.start_date), ("Ugadi Pooja", str(r["id"]), "Active", date(2027, 3, 19)))
        # a non-festival pooja keeps no season
        n = self.db.query(Festival).count()
        r = pr.create_pooja({"name": "Archana", "category": "Daily", "season_from": "2027-03-19", "season_to": "2027-03-19",
                             "plans": [{"plan_name": "Daily", "fee": 50}]}, REQ, db=self.db, user=ADMIN)
        self.assertNotIn("season", r)
        self.assertEqual(self.db.query(Festival).count(), n)

    # ── switching off ──
    def test_switching_off_closes_its_season_row(self):
        self.switch(11, False)
        self.assertEqual(self.fest(4).status, "Inactive")
        self.assertNotIn(11, self.listed())
        self.switch(11, True)                                               # still in season: allowed
        self.assertEqual(self.fest(4).status, "Active")
        self.assertIn(11, self.listed())

    def test_a_shared_row_stays_on_for_the_other_pooja(self):
        self.switch(14, False)
        self.assertEqual(self.fest(8).status, "Active")
        self.assertIn(15, self.listed())
        self.assertNotIn(14, self.listed())

    def test_switch_needs_a_value_and_a_real_pooja(self):
        self.refused(422, lambda: pr.set_active(10, {}, REQ, db=self.db, user=ADMIN))
        self.refused(404, lambda: self.switch(999, False))
        self.switch(3, False)                                               # a Daily pooja: no season rules
        self.switch(3, True)

    # ── one-time data fix ──
    def test_committee_fees_copied_onto_the_plan(self):
        self.db.add_all([
            PoojaPlan(id=16, pooja_id=10, plan_name="3-Day", committee_decided=True, fee=None),
            PoojaPlan(id=17, pooja_id=3, plan_name="Special", committee_decided=True, fee=None),
            Festival(id=30, code="F30", name="Vinayaka 2025", start_date=date(2025, 8, 27), end_date=date(2025, 8, 27),
                     pooja_ids="10", plan_fees=json.dumps({"10": 250, "17": 99})),
            Festival(id=31, code="F31", name="Vinayaka 2026", start_date=date(2026, 9, 14), end_date=date(2026, 9, 14),
                     pooja_ids="10", plan_fees=json.dumps({"10": 300})),
        ])
        self.db.commit()
        self.assertEqual(ps.copy_committee_fees(self.db), 1)
        self.db.expire_all()
        pl = self.db.get(PoojaPlan, 10)
        self.assertEqual((pl.fee, pl.committee_decided), (Decimal(300), False))        # the newest season's fee
        self.assertTrue(self.db.get(PoojaPlan, 16).committee_decided)                   # no fee known: left as is
        self.assertTrue(self.db.get(PoojaPlan, 17).committee_decided)                   # not a festival pooja
        self.assertEqual(ps.copy_committee_fees(self.db), 0)                            # idempotent
        self.assertTrue(self.db.query(AuditLog).filter(AuditLog.username == "auto", AuditLog.entity == "PoojaPlan").count())

    # ── roles ──
    def test_only_the_administrator_edits_pooja_master(self):
        for fn in (pr.create_pooja, pr.update_pooja, pr.set_active, pr.update_plan):
            self.assertIs(inspect.signature(fn).parameters["user"].default.dependency, require_admin)
        for role in ("Temple Manager", "Counter Staff", "Accountant", "Poojari"):
            self.refused(403, lambda: require_admin(SimpleNamespace(username="x", role=role, modules="")))


if __name__ == "__main__":
    unittest.main()
