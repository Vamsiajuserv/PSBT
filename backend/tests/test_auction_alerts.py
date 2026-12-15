"""Auction result alerts (staff bell / Alerts page, client 2026-12-10): creating an auction alerts nobody
(no approval before it); recording / correcting the result asks ONLY the login of the committee member
chosen as present (+ the Administrator) — never the other members; with no login, only the Administrator.
Approved / rejected → Counter Staff + Administrator, and the "waiting" alert is settled. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import staff_alerts as sa
from app.models import Base, CommitteeMember, User, Auction
from app.routers import misc as r
from app.schemas import AuctionRejectIn, AuctionResultIn


class AuctionAlerts(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", name_te="రావు గారు", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Sharma Garu", active=True),
                         CommitteeMember(id=3, code="CM-0003", name="No Login Garu", active=True)])
        self.u = {}
        for i, (uname, role, member) in enumerate([("admin", "Administrator", None), ("counter1", "Counter Staff", None),
                                                   ("c1", "Committee", 1), ("c2", "Committee", 2),
                                                   ("acc", "Accountant", None), ("store", "Store Manager", None)], start=1):
            self.u[uname] = User(id=i, employee_id=f"E{i}", username=uname, name=uname.upper(), role=role,
                                 modules="Auction", password_hash="x", is_active=True, committee_member_id=member)
            self.db.add(self.u[uname])
        self.db.commit()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))

    def tearDown(self):
        self.db.close()

    def create(self, member=1, base=5000):
        self.n = getattr(self, "n", 0) + 1
        au = Auction(code=f"AUC-2026-{self.n:04d}", item="Silver Lamp", base_amount=base, current_amount=base, bids=0,
                     status="Scheduled", auction_date=date.today(), start_time="11:59 PM", created_by="counter1",
                     committee_member_id=member)
        self.db.add(au); self.db.commit(); self.db.refresh(au)
        return au

    def sell(self, au, winner="Ravi"):
        return r.record_result(au.id, AuctionResultIn(status="Completed", current_amount=6000, winner=winner,
                                                      winner_mobile="9000000101"), self.req, self.db, self.u["counter1"])

    def alerts(self, uname):
        return sa.fetch(self.db, self.u[uname])

    def stages(self, uname):
        return [a["params"]["stage"] for a in self.alerts(uname)]

    def unread(self, uname):
        return sa.unread_count(self.db, self.u[uname])

    def test_creating_an_auction_alerts_nobody(self):
        self.create()
        self.assertEqual({u: self.alerts(u) for u in self.u}, {u: [] for u in self.u})

    def test_result_asks_only_the_member_present_and_the_admin(self):
        au = self.sell(self.create())
        for who in ("c1", "admin"):
            a = self.alerts(who)
            self.assertEqual([x["params"]["stage"] for x in a], ["result"], who)
            p = a[0]["params"]
            self.assertEqual((a[0]["event"], p["code"], p["member"], p["member_te"], p["amount"], p["winner"], p["by"]),
                             ("auction", au.code, "Rao Garu", "రావు గారు", "6,000", "Ravi", "COUNTER1"))
            # opens this auction itself, any date, and highlights its row (2026-12-10)
            self.assertEqual(a[0]["link"], f"/admin/auction?q={au.code}&focus={au.code}&start=&end=")
        for other in ("c2", "counter1", "acc", "store"):
            self.assertEqual(self.alerts(other), [], other)

    def test_member_with_no_login_only_the_admin_is_asked(self):
        self.sell(self.create(member=3))
        self.assertEqual(self.stages("admin"), ["result"])
        for other in ("c1", "c2", "counter1"):
            self.assertEqual(self.alerts(other), [], other)

    # AUD-4.03 (2026-12-15, user decision): the member present may record the result, never approve it —
    # their own login is not asked; the Administrator is, and told why.
    def test_member_who_recorded_it_is_not_asked_the_administrator_is(self):
        au = self.create()
        r.record_result(au.id, AuctionResultIn(status="Completed", current_amount=6000, winner="Ravi",
                                               winner_mobile="9000000101"), self.req, self.db, self.u["c1"])
        self.assertEqual(self.alerts("c1"), [])
        a = self.alerts("admin")
        self.assertEqual([x["params"]["stage"] for x in a], ["result"])
        self.assertTrue(a[0]["params"]["admin_approves"])
        self.assertIn("the Administrator approves", a[0]["body"])
        self.db.refresh(au)
        self.assertTrue(r.AuctionOut.model_validate(au).result_by_member)
        # their chip / "Waiting Approval" list does not count it; the Administrator's does
        self.assertEqual(r.auction_stats(db=self.db, user=self.u["c1"])["result_pending"], 0)
        self.assertEqual(r.auction_stats(db=self.db, user=self.u["admin"])["result_pending"], 1)
        with self.assertRaises(r.HTTPException) as cm:                  # payment waits — for the Administrator
            r.assert_result_approved(au)
        self.assertEqual(cm.exception.detail, "The result is waiting for the Administrator's approval.")
        # maker-checker kept: the recorder still cannot approve; the Administrator can
        with self.assertRaises(r.HTTPException) as cm:
            r.verify_auction(au.id, self.req, self.db, self.u["c1"])
        self.assertEqual(cm.exception.status_code, 403)
        self.db.rollback()
        r.verify_auction(au.id, self.req, self.db, self.u["admin"])
        self.assertEqual(self.db.get(Auction, au.id).verification_status, "Verified")

    def test_counter_recorded_result_still_asks_the_member(self):
        au = self.sell(self.create())
        self.assertEqual(self.stages("c1"), ["result"])
        self.assertNotIn("admin_approves", self.alerts("admin")[0]["params"])
        self.assertFalse(r.AuctionOut.model_validate(self.db.get(Auction, au.id)).result_by_member)
        self.assertEqual(r.auction_stats(db=self.db, user=self.u["c1"])["result_pending"], 1)

    def test_approval_settles_the_waiting_alert_and_tells_counter_and_admin(self):
        au = self.sell(self.create())
        r.verify_auction(au.id, self.req, self.db, self.u["c1"])
        self.assertEqual(self.unread("c1"), 0)
        self.assertEqual(self.stages("admin"), ["result_approved", "result"])
        self.assertEqual(self.unread("admin"), 1)                          # only the new "approved" one
        a = self.alerts("counter1")[0]
        self.assertEqual((a["params"]["stage"], a["link"]), ("result_approved", f"/admin/auction?q={au.code}&focus={au.code}&start=&end="))
        self.assertEqual((self.alerts("acc"), self.alerts("c2")), ([], []))

    def test_rejection_tells_counter_and_admin_and_correction_asks_the_member_again(self):
        au = self.sell(self.create())
        r.reject_auction(au.id, AuctionRejectIn(reason="Winner was Ramesh"), self.req, self.db, self.u["c1"])
        a = self.alerts("counter1")[0]
        self.assertEqual((a["params"]["stage"], a["params"]["reason"]), ("result_rejected", "Winner was Ramesh"))
        self.assertEqual(self.unread("c1"), 0)
        self.sell(au, winner="Ramesh")                                       # corrected
        self.assertEqual(self.stages("c1"), ["result", "result"])
        self.assertTrue(self.alerts("c1")[0]["params"]["changed"])
        self.assertEqual(self.unread("c1"), 1)
        self.assertEqual(self.alerts("c2"), [])

    def test_admin_on_behalf_settles_the_members_alert(self):
        au = self.sell(self.create())
        r.verify_auction(au.id, self.req, self.db, self.u["admin"])
        self.assertEqual(self.unread("c1"), 0)
        self.assertIn("on behalf of Rao Garu", self.alerts("counter1")[0]["body"])

    def test_an_alert_failure_never_breaks_the_auction(self):
        au = self.create()
        with mock.patch.object(sa, "_auction_alert", side_effect=RuntimeError("boom")), \
                self.assertLogs("app.staff_alerts", "ERROR"):
            au = self.sell(au)
        self.assertEqual(au.verification_status, "Pending")

    def test_alerts_page_shows_the_auction_category(self):
        self.sell(self.create())
        page = sa.page(self.db, self.u["c1"])
        self.assertEqual(page["categories"], [{"key": "auction", "count": 1, "unread": 1}])


if __name__ == "__main__":
    unittest.main()
