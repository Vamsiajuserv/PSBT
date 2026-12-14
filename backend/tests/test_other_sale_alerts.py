"""Other Sales (waste / scrap material) alerts: a recorded sale asks the ONE committee member chosen on
it (their login) + the Administrator to verify it (2026-12-10 — not the other members); the decision
clears it; a rejection tells Counter Staff + Administrator with the reason; verifying alerts nobody.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.waste_fixture import old_paper
from app import staff_alerts as sa
from app.models import Base, CommitteeMember, User
from app.routers import waste as w


class OtherSaleAlerts(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.u = {}
        for i, (uname, role) in enumerate([("admin", "Administrator"), ("counter1", "Counter Staff"),
                                           ("c1", "Committee"), ("c2", "Committee"), ("acc", "Accountant"),
                                           ("store", "Store Manager")], start=1):
            self.u[uname] = User(id=i, employee_id=f"E{i}", username=uname, name=uname.upper(), role=role,
                                 modules="Counter", password_hash="x", is_active=True)
            self.db.add(self.u[uname])
        # c1 = member 1's login, c2 = member 2's; member 3 has no login (2026-12-10)
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Sastry Garu", active=True),
                         CommitteeMember(id=3, code="CM-0003", name="Reddy Garu", active=True)])
        self.u["c1"].committee_member_id, self.u["c2"].committee_member_id = 1, 2
        self.db.commit()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        p = mock.patch.object(w, "assert_txn_date_open")
        p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def sell(self, member=1):
        body = {"material": old_paper(self.db), "weight_kg": 40, "rate": 12.5, "buyer_name": "Raju Scrap", "mode": "Cash",
                "committee_member_id": member}
        return w.create_sale(body, self.req, self.db, self.u["counter1"])

    def alerts(self, uname):
        return sa.fetch(self.db, self.u[uname])

    def unread(self, uname):
        return sa.unread_count(self.db, self.u[uname])

    def test_recorded_sale_asks_the_chosen_member_and_admin_only(self):
        s = self.sell()
        for c in ("c1", "admin"):
            a = self.alerts(c)
            self.assertEqual(len(a), 1)
            p = a[0]["params"]
            self.assertEqual((a[0]["event"], p["stage"], p["code"], p["amount"], p["qty"], p["unit"], p["buyer"], p["member"], a[0]["link"]),
                             ("other_sale", "verify", s["code"], "500", "40", "Kilogram (kg)", "Raju Scrap", "Rao Garu",
                              f"/admin/waste-sales?q={s['code']}&focus={s['code']}&start=&end="))   # this sale, any date (2026-12-10)
        for other in ("c2", "counter1", "acc", "store"):                       # not the other member (2026-12-10)
            self.assertEqual(self.alerts(other), [], other)
        self.assertEqual((s["committee_member_id"], s["committee_member_name"]), (1, "Rao Garu"))

    def test_a_member_without_a_login_alerts_only_the_administrator(self):
        self.sell(member=3)
        self.assertEqual([len(self.alerts(u)) for u in ("admin", "c1", "c2")], [1, 0, 0])

    def test_verifying_clears_it_and_alerts_nobody(self):
        s = self.sell()
        w.verify_sale(s["id"], {}, self.req, self.db, self.u["c1"])
        self.assertEqual((self.unread("c1"), self.unread("admin")), (0, 0))
        for other in ("c2", "counter1", "acc"):
            self.assertEqual(self.alerts(other), [], other)

    def test_rejection_tells_counter_and_admin_with_the_reason(self):
        s = self.sell(member=2)
        w.reject_sale(s["id"], {"reason": "Weight looks wrong"}, self.req, self.db, self.u["c2"])
        self.assertEqual(self.unread("c2"), 0)
        for who in ("counter1", "admin"):
            a = [x for x in self.alerts(who) if x["params"]["stage"] == "rejected"]
            p = a[0]["params"]
            self.assertEqual((p["stage"], p["reason"], p["by"]), ("rejected", "Weight looks wrong", "C2"), who)
            self.assertEqual(a[0]["link"], f"/admin/waste-sales?q={s['code']}&focus={s['code']}&start=&end=", who)
        self.assertEqual(self.alerts("acc"), [])

    def test_an_already_decided_sale_cannot_be_rejected_again(self):
        # (2026-12-08) re-rejecting re-alerted Counter Staff + Administrator
        s = self.sell()
        w.reject_sale(s["id"], {"reason": "Weight looks wrong"}, self.req, self.db, self.u["c1"])
        with self.assertRaises(HTTPException) as cm:
            w.reject_sale(s["id"], {"reason": "Again"}, self.req, self.db, self.u["c1"])
        self.assertEqual(cm.exception.status_code, 409)
        self.assertEqual(len(self.alerts("counter1")), 1)
        v = self.sell()
        w.verify_sale(v["id"], {}, self.req, self.db, self.u["c1"])
        with self.assertRaises(HTTPException) as cm:
            w.reject_sale(v["id"], {"reason": "Late"}, self.req, self.db, self.u["c1"])
        self.assertEqual(cm.exception.status_code, 409)

    def test_a_rejected_sale_is_not_verified_later_and_decisions_lock_the_row(self):
        """QA 2026-12-13 (4-10 / 4-14): decided once; verify / reject lock the sale first."""
        from tests.lock_spy import locked_tables
        s = self.sell()
        w.reject_sale(s["id"], {"reason": "Weight looks wrong"}, self.req, self.db, self.u["c1"])
        with locked_tables() as seen:
            with self.assertRaises(HTTPException) as cm:
                w.verify_sale(s["id"], {}, self.req, self.db, self.u["c1"])
        self.assertEqual((cm.exception.status_code, seen), (409, ["waste_sales"]))
        self.assertIn("already rejected", cm.exception.detail)
        v = self.sell()
        w.verify_sale(v["id"], {}, self.req, self.db, self.u["c1"])
        with self.assertRaises(HTTPException) as cm:
            w.verify_sale(v["id"], {}, self.req, self.db, self.u["c1"])
        self.assertEqual(cm.exception.status_code, 409)

    # ── only the member chosen (or the Administrator on their behalf) decides — 2026-12-10 ──
    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_the_member_is_required_active_and_from_the_master(self):
        self.db.add(CommitteeMember(id=4, code="CM-0004", name="Retired", active=False)); self.db.commit()
        self.assertIn("committee member who will verify", self.refused(422, lambda: self.sell(member=None)))
        self.assertIn("from the list", self.refused(422, lambda: self.sell(member=99)))
        self.assertIn("not active", self.refused(422, lambda: self.sell(member=4)))
        from app.models import WasteSale
        self.assertEqual(self.db.query(WasteSale).count(), 0)

    def test_another_member_and_the_recorder_cannot_decide(self):
        s = self.sell()
        self.assertIn("Rao Garu", self.refused(403, lambda: w.verify_sale(s["id"], {}, self.req, self.db, self.u["c2"])))
        self.refused(403, lambda: w.reject_sale(s["id"], {"reason": "No"}, self.req, self.db, self.u["c2"]))
        # the recorder never — even when they are the member chosen
        self.u["counter1"].committee_member_id = 1
        self.assertIn("recorded the sale", self.refused(403, lambda: w.verify_sale(s["id"], {}, self.req, self.db, self.u["counter1"])))

    def test_administrator_approves_on_behalf_of_the_member(self):
        from app.models import AuditLog
        s = self.sell(member=3)                                                    # no login: only the Administrator
        out = w.verify_sale(s["id"], {}, self.req, self.db, self.u["admin"])
        self.assertEqual((out["verification_status"], out["verified_by"]), ("Verified", "admin on behalf of Reddy Garu"))
        self.assertTrue(any("on behalf of Reddy Garu" in (a.detail or "") for a in self.db.query(AuditLog).all()))
        self.assertEqual(self.unread("admin"), 0)

    def test_an_older_sale_without_a_member_any_committee_member_decides(self):
        from app.models import WasteSale
        s = self.sell()
        self.db.get(WasteSale, s["id"]).committee_member_id = None; self.db.commit()
        out = w.verify_sale(s["id"], {}, self.req, self.db, self.u["c2"])
        self.assertEqual((out["verification_status"], out["verified_by"]), ("Verified", "c2"))

    def test_refused_rejection_sends_nothing(self):
        s = self.sell()
        with self.assertRaises(HTTPException) as cm:
            w.reject_sale(s["id"], {"reason": "  "}, self.req, self.db, self.u["c1"])
        self.assertEqual(cm.exception.status_code, 422)
        self.assertEqual(self.alerts("counter1"), [])
        self.assertEqual(self.unread("c1"), 1)

    def test_voiding_clears_the_committee_alert(self):
        s = self.sell()
        from app.schemas import DonationVoidIn
        w.delete_sale(s["id"], DonationVoidIn(reason="Entered twice by mistake"), self.req, self.db, self.u["admin"])
        self.assertEqual((self.unread("c1"), self.unread("admin")), (0, 0))

    def test_an_alert_failure_never_breaks_the_sale(self):
        with mock.patch.object(sa, "push_alert", side_effect=RuntimeError("boom")), \
                self.assertLogs("app.staff_alerts", "ERROR"):
            s = self.sell()
        self.assertEqual(s["verification_status"], "Pending")

    # ── who may open Other Sales and decide ──
    def guard(self, g, role, modules=""):
        return g(SimpleNamespace(username="x", role=role, modules=modules))

    def test_committee_reads_other_sales_without_the_counter_module(self):
        from app.routers import masters
        for g in (w.read, masters.wm_read):
            self.assertEqual(self.guard(g, "Committee", "Hundi,Auction").role, "Committee")
            self.assertEqual(self.guard(g, "Counter Staff", "Counter").role, "Counter Staff")
            for role, mods in (("Poojari", "Bookings"), ("Store Manager", "Stores")):
                with self.assertRaises(HTTPException) as cm:
                    self.guard(g, role, mods)
                self.assertEqual(cm.exception.status_code, 403)

    def test_committee_never_records_a_sale(self):
        for mods in ("Hundi,Auction", "Hundi,Counter"):
            with self.assertRaises(HTTPException) as cm:
                self.guard(w.write, "Committee", mods)
            self.assertEqual(cm.exception.status_code, 403)

    def test_administrator_can_verify_and_reject(self):
        a, b = self.sell(), self.sell()
        self.assertEqual(w.verify_sale(a["id"], {}, self.req, self.db, self.u["admin"])["verification_status"], "Verified")
        out = w.reject_sale(b["id"], {"reason": "Wrong rate"}, self.req, self.db, self.u["admin"])
        self.assertEqual((out["verification_status"], out["verified_by"]), ("Rejected", "admin on behalf of Rao Garu"))
        self.assertEqual((self.unread("c1"), self.unread("c2")), (0, 0))

    def test_alerts_page_shows_the_other_sales_category(self):
        self.sell()
        self.assertEqual(sa.page(self.db, self.u["c1"])["categories"], [{"key": "other_sale", "count": 1, "unread": 1}])


if __name__ == "__main__":
    unittest.main()
