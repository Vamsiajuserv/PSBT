"""Festival poojas switch off after the festival (client, 2026-12-10).

* The day after a festival's last day (IST) it goes Inactive and its Festival poojas go inactive,
  with audit rows by "auto" — not before, not on the last day.
* A pooja another Active festival (running or still to come) links stays on.
* Festival Master was removed (2026-12-10): a festival pooja's season is set in Pooja Master. Switching
  the pooja off there closes its season row; switching it on again needs new season dates (422 while
  the season is over), which make a new season row that expires the same way.
* Only Festival-category poojas are switched; only the Administrator edits Pooja Master.
Run from backend/:  .venv/bin/python -m unittest tests.test_festival_expiry
"""
import inspect
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import festival_expiry as fx
from app import pooja_seasons as ps
from app.models import AuditLog, Base, Festival, Pooja, PoojaPlan
from app.routers import poojas as pr
from app.security import require_admin

TODAY = date(2026, 12, 10)
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class FestivalExpiry(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        for mod in (fx, ps, pr):
            p = mock.patch.object(mod, "ist_today", return_value=TODAY); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(pr, "log_action"); p.start(); self.addCleanup(p.stop)
        self.db.add_all([
            Pooja(id=1, code="P1", name="Karthika Masam Pooja", category="Festival", active=True),
            Pooja(id=2, code="P2", name="Vinayaka Chavithi Pooja", category="Festival", active=True),
            Pooja(id=3, code="P3", name="Abhishekam", category="Daily", active=True),
            Pooja(id=4, code="P4", name="Ugadi Pooja", category="Festival", active=True),
            PoojaPlan(id=1, pooja_id=1, plan_name="1-Day", fee=300),
            PoojaPlan(id=2, pooja_id=2, plan_name="1-Day", fee=300),
            PoojaPlan(id=3, pooja_id=3, plan_name="Daily", fee=100),
            PoojaPlan(id=4, pooja_id=4, plan_name="1-Day", fee=200),
            # Karthika ends today; a Daily pooja is linked to it for its price
            Festival(id=1, code="F1", name="Karthika Masam", status="Active", start_date=date(2026, 11, 10),
                     end_date=TODAY, pooja_ids="1,3"),
            # Vinayaka 2026 is over, 2027 is coming and links the same pooja
            Festival(id=2, code="F2", name="Vinayaka Chavithi", status="Active", start_date=date(2026, 9, 14),
                     end_date=date(2026, 9, 14), pooja_ids="2"),
            Festival(id=3, code="F3", name="Vinayaka Chavithi 2027", status="Active", start_date=date(2027, 9, 4),
                     end_date=date(2027, 9, 12), pooja_ids="2"),
            # Ugadi has no end date: its start day is its last day
            Festival(id=4, code="F4", name="Ugadi", status="Active", start_date=date(2026, 3, 19), pooja_ids="4"),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def pooja(self, pid):
        self.db.expire_all()
        return self.db.get(Pooja, pid)

    def fest(self, fid):
        self.db.expire_all()
        return self.db.get(Festival, fid)

    def listed(self):
        return {p["id"] for p in pr.list_poojas(db=self.db)["items"]}

    def update(self, pid, body, user=ADMIN):
        return pr.update_pooja(pid, body, REQ, db=self.db, user=user)

    def switch(self, pid, on, user=ADMIN):
        return pr.set_active(pid, {"active": on}, REQ, db=self.db, user=user)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    # ── the automatic switch-off ──
    def test_not_on_the_last_day_but_the_day_after(self):
        fx.expire_festivals(self.db, today=TODAY)
        self.assertEqual(self.fest(1).status, "Active")           # last day: still on
        self.assertTrue(self.pooja(1).active)
        self.assertIn(1, self.listed())
        n = fx.expire_festivals(self.db, today=TODAY + timedelta(days=1))
        self.assertEqual(n, 1)                                     # only Karthika closed now
        self.assertEqual(self.fest(1).status, "Inactive")
        self.assertFalse(self.pooja(1).active)
        self.assertNotIn(1, self.listed())                        # gone from /api/poojas
        self.assertTrue(self.pooja(3).active)                     # a Daily pooja is never switched off
        logs = self.db.query(AuditLog).filter(AuditLog.username == "auto").all()
        self.assertTrue(any(a.entity == "Festival" and "Karthika Masam" in a.detail for a in logs))
        self.assertTrue(any(a.entity == "Pooja" and "Karthika Masam Pooja → Inactive" in a.detail for a in logs))
        self.assertEqual(fx.expire_festivals(self.db, today=TODAY + timedelta(days=1)), 0)   # nothing twice

    def test_festivals_over_before_today_close_at_once(self):
        self.assertEqual(fx.expire_festivals(self.db), 2)          # Vinayaka 2026 and Ugadi (no end date)
        self.assertEqual(self.fest(2).status, "Inactive")
        self.assertEqual(self.fest(4).status, "Inactive")
        self.assertFalse(self.pooja(4).active)
        self.assertEqual(self.fest(3).status, "Active")            # 2027 untouched
        self.assertEqual(self.fest(1).status, "Active")

    def test_pooja_kept_on_by_another_coming_festival(self):
        fx.expire_festivals(self.db)
        self.assertTrue(self.pooja(2).active)                     # Vinayaka 2027 still links it
        self.assertIn(2, self.listed())
        self.assertEqual(fx.expire_festivals(self.db, today=date(2027, 9, 13)), 2)   # 2027 over too (and Karthika)
        self.assertFalse(self.pooja(2).active)
        self.assertNotIn(2, self.listed())

    def test_an_inactive_other_festival_does_not_keep_it_on(self):
        self.db.get(Festival, 3).status = "Inactive"; self.db.commit()
        fx.expire_festivals(self.db)
        self.assertFalse(self.pooja(2).active)

    # ── by hand in Pooja Master ──
    def test_switching_off_in_pooja_master_hides_it(self):
        self.assertIn(4, self.listed())
        fx.expire_festivals(self.db)                               # Ugadi (over) closed
        self.assertNotIn(4, self.listed())
        self.assertIn(1, self.listed())
        self.switch(1, False)
        self.assertNotIn(1, self.listed())
        self.assertTrue(self.pooja(3).active)                      # the Daily pooja on the same row stays
        self.switch(1, True)                                       # ends today: still allowed
        self.assertIn(1, self.listed())

    def test_reactivate_needs_a_new_season(self):
        tomorrow = TODAY + timedelta(days=1)
        fx.expire_festivals(self.db, today=tomorrow)
        self.assertFalse(self.pooja(1).active)
        with mock.patch.object(fx, "ist_today", return_value=tomorrow), \
                mock.patch.object(ps, "ist_today", return_value=tomorrow), \
                mock.patch.object(pr, "ist_today", return_value=tomorrow):
            # still the old season: refused, nothing changes
            self.assertIn("Set the new season dates", self.refused(422, lambda: self.switch(1, True)))
            self.assertIn("Set the new season dates", self.refused(422, lambda: self.update(1, {"active": True})))
            self.assertFalse(self.pooja(1).active)
            r = self.update(1, {"active": True, "season_from": "2027-10-30", "season_to": "2027-11-28",
                                "plans": [{"plan_name": "1-Day", "fee": 350, "committee_decided": False}]})
        self.assertTrue(r["active"])
        self.assertIn(1, self.listed())
        new = self.fest(r["season"]["id"])
        self.assertNotEqual(new.id, 1)                              # the 2026 season is kept for the reports
        self.assertEqual((new.status, new.pooja_ids), ("Active", "1"))
        self.assertEqual(self.fest(1).end_date, TODAY)
        # …and the new season expires the same way
        self.assertEqual(fx.expire_festivals(self.db, today=date(2027, 11, 29)), 2)  # with Vinayaka 2027
        self.assertFalse(self.pooja(1).active)
        self.assertEqual(self.fest(new.id).status, "Inactive")

    def test_an_active_season_cannot_be_moved_into_the_past(self):
        self.assertIn("season is over", self.refused(422, lambda: self.update(
            1, {"season_from": "2026-11-10", "season_to": str(TODAY - timedelta(days=1))})))
        self.assertEqual(self.fest(1).end_date, TODAY)
        self.assertTrue(self.pooja(1).active)
        # with the pooja switched off a past season may be recorded
        r = self.update(1, {"active": False, "season_from": "2026-11-10", "season_to": str(TODAY - timedelta(days=1))})
        self.assertFalse(r["active"])
        self.assertTrue(r["season"]["over"])

    # ── roles ──
    def test_only_the_administrator_edits_seasons(self):
        for fn in (pr.update_pooja, pr.set_active, pr.create_pooja):
            self.assertIs(inspect.signature(fn).parameters["user"].default.dependency, require_admin)
        require_admin(ADMIN)
        for role in ("Manager", "Counter Staff", "Accountant", "Poojari"):
            self.refused(403, lambda: require_admin(SimpleNamespace(username="x", role=role, modules="")))


if __name__ == "__main__":
    unittest.main()
