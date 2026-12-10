"""ONE committee member approves (client rule 2026-12-10, app/committee.py): wherever a stores request waits
for the Committee, the person recording it picks one active member from the Committee Member Master
(422 if missing / unknown / inactive). Only that member's login decides it — never the recorder, never
another member (403); the Administrator may decide "on behalf of" the member (written on the record and
in the audit log). Requests saved before 2026-12-10 have no member: any Committee member or the
Administrator decides them. (Other Sales: tests/test_other_sale_alerts.py; Hundi officer:
tests/test_hundi_rules.py; Users link: tests/test_users_form.py.) Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from decimal import Decimal

from fastapi import HTTPException

from app import committee as cm
from app.models import AuditLog, CommitteeMember, ConsumableUse, Donation, ManualStockEntry, MissingCase, Setting, StockItem
from app.routers import consumables as c
from app.routers import masters
from app.routers import stores as r
from app.routers import stores_issue as si
from app.routers import stores_receive as srv
from tests.test_stores_alerts import StoresAlerts


class CommitteeApprovals(unittest.TestCase):
    setUp_ = StoresAlerts.setUp
    tearDown = StoresAlerts.tearDown
    alerts = StoresAlerts.alerts

    def setUp(self):
        self.setUp_()          # c1 = member 1's login, c2 = member 2's (tests/test_stores_alerts.py)
        self.db.add_all([CommitteeMember(id=3, code="CM-0003", name="Reddy Garu", active=True),       # no login
                         CommitteeMember(id=4, code="CM-0004", name="Retired Garu", active=False)])
        self.db.commit()
        self.store, self.admin, self.c1, self.c2 = (self.u[k] for k in ("store1", "admin", "c1", "c2"))

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as e:
            fn()
        self.assertEqual(e.exception.status_code, code, e.exception.detail)
        return e.exception.detail

    def bad_members(self, make):
        """make(member_id) records the request: missing, unknown and inactive members are refused."""
        self.assertIn("committee member", self.refused(422, lambda: make(None)))
        self.assertIn("Committee Member Master", self.refused(422, lambda: make(99)))
        self.assertIn("not active", self.refused(422, lambda: make(4)))

    def audit(self, text):
        return any(text in (a.detail or "") for a in self.db.query(AuditLog).all())

    # ── the shared helper ──
    def test_helper_rules(self):
        self.assertEqual(cm.pick_member(self.db, "1").name, "Rao Garu")
        for bad in (None, "", 0, "x"):
            self.refused(422, lambda: cm.pick_member(self.db, bad))
        self.assertEqual(cm.member_logins(self.db, 1), [self.c1.id])
        self.assertEqual(cm.member_logins(self.db, 3), [])
        self.assertIsNone(cm.check_approver(self.db, self.c1, 1, recorded_by="store1"))
        self.assertEqual(cm.check_approver(self.db, self.admin, 1, recorded_by="store1"), "Rao Garu")
        self.refused(403, lambda: cm.check_approver(self.db, self.c2, 1, recorded_by="store1"))
        self.refused(403, lambda: cm.check_approver(self.db, self.c1, 1, recorded_by="C1"))          # the recorder, any case
        self.refused(403, lambda: cm.check_approver(self.db, self.store, None, recorded_by="admin"))  # old row: Committee / Admin only
        self.assertIsNone(cm.check_approver(self.db, self.c2, None, recorded_by="store1"))
        self.assertEqual(cm.by_label(self.admin, "Rao Garu"), "ADMIN on behalf of Rao Garu")

    def test_the_picker_lists_active_members_and_who_has_a_login(self):
        items = masters.cm_approvers(self.db, self.store)["items"]
        self.assertEqual([(m["name"], m["has_login"]) for m in items],
                         [("Rao Garu", True), ("Reddy Garu", False), ("Sastry Garu", True)])

    # ── manual stock entry without a bill ──
    def manual(self, member=1, user=None):
        return r.create_manual(r.ManualIn(category_id=1, quantity=Decimal("2"), source="Old stock in store", location_id=1,
                                          reason="Found in the back room", committee_member_id=member),
                               self.req, self.db, user or self.store)

    def test_manual_entry(self):
        self.bad_members(self.manual)
        self.assertEqual(self.db.query(ManualStockEntry).count(), 0)
        m = self.manual()
        self.assertEqual((m["committee_member_id"], m["committee_member_name"], m["committee_member_has_login"]), (1, "Rao Garu", True))
        self.assertIn("Rao Garu", self.refused(403, lambda: r.verify_manual(m["id"], self.req, self.db, self.c2)))
        self.refused(403, lambda: r.reject_manual(m["id"], r.ReasonIn(reason="Not in the room"), self.req, self.db, self.c2))
        self.assertEqual(r.verify_manual(m["id"], self.req, self.db, self.c1)["verified_by"], "C1")
        own = self.manual(user=self.admin)                                       # the recorder never decides
        self.assertIn("made the entry", self.refused(403, lambda: r.verify_manual(own["id"], self.req, self.db, self.admin)))
        far = self.manual(member=3)                                              # no login: the Administrator, on behalf
        out = r.verify_manual(far["id"], self.req, self.db, self.admin)
        self.assertEqual(out["verified_by"], "ADMIN on behalf of Reddy Garu")
        self.assertTrue(self.audit(f"Verified {far['code']} on behalf of Reddy Garu"))
        old = self.manual()
        self.db.get(ManualStockEntry, old["id"]).committee_member_id = None; self.db.commit()   # saved before 2026-12-10
        self.assertEqual(r.reject_manual(old["id"], r.ReasonIn(reason="Not in the room"), self.req, self.db, self.c2)["status"], "Rejected")
        # a bought entry with its bill needs no member
        self.assertEqual(r.create_manual(r.ManualIn(category_id=2, quantity=Decimal("2"), source=r.BOUGHT_SOURCE,
                                                    shop_name="Lakshmi Traders", bill_no="B-9"), self.req, self.db, self.store)["status"],
                         "Verified")

    # ── damaged write-off and a missing piece reported lost ──
    def ask(self, member=1, iid=1, user=None):
        return r.write_off(iid, r.WriteOffIn(reason="Cracked at the base", committee_member_id=member), self.req, self.db,
                           user or self.store)

    def case(self):
        return self.db.query(MissingCase).order_by(MissingCase.id.desc()).first()

    def test_damaged_write_off(self):
        self.bad_members(self.ask)
        self.assertEqual((self.db.query(MissingCase).count(), self.db.get(StockItem, 1).status), (0, "In Store"))
        self.ask()
        case = self.case()
        self.assertEqual(si.list_missing("open", self.db, self.store)["items"][0]["committee_member_name"], "Rao Garu")
        self.refused(403, lambda: si.approve_lost(case.id, self.req, self.db, self.c2))
        self.refused(403, lambda: si.reject_lost(case.id, si.ReasonIn(reason="Can be repaired"), self.req, self.db, self.c2))
        si.reject_lost(case.id, si.ReasonIn(reason="Can be repaired"), self.req, self.db, self.c1)
        self.ask(user=self.admin)
        self.assertIn("asked for the write-off", self.refused(403, lambda: si.approve_lost(self.case().id, self.req, self.db, self.admin)))
        si.approve_lost(self.case().id, self.req, self.db, self.c1)
        self.assertEqual(self.db.get(StockItem, 1).status, "Written Off")
        self.ask(member=2, iid=2)                                                # the Administrator, on behalf of member 2
        out = si.approve_lost(self.case().id, self.req, self.db, self.admin)
        self.assertEqual(out["decided_by"], "ADMIN on behalf of Sastry Garu")
        self.assertTrue(self.audit("on behalf of Sastry Garu"))

    def test_report_lost(self):
        self.db.get(StockItem, 2).status = r.MISSING
        self.db.add(MissingCase(id=7, stock_item_id=2, tag_id="SLV-00002", kind="Missing", status="Missing", location_id=1))
        self.db.commit()
        report = lambda member: si.report_lost(7, si.LostIn(reason="Not found after 2 checks", committee_member_id=member),
                                               self.req, self.db, self.store)
        self.bad_members(report)
        self.assertEqual(self.db.get(MissingCase, 7).status, "Missing")
        report(2)
        self.refused(403, lambda: si.approve_lost(7, self.req, self.db, self.c1))
        self.assertEqual(si.approve_lost(7, self.req, self.db, self.c2)["status"], "Lost")

    # ── gold / silver: a lower weight ──
    def test_gold_silver_change(self):
        fix = lambda member, **kw: r.correct_item(1, r.CorrectIn(**{"description": None, "details": None, "weight_g": Decimal("25"),
                                                                    "reason": "Checked on the scale again",
                                                                    "committee_member_id": member, **kw}),
                                                  self.req, self.db, self.store)
        fix(None, description="lamp")                                            # not a lower weight: no member needed
        self.bad_members(lambda m: fix(m, weight_g=Decimal("24")))
        fix(1, weight_g=Decimal("24"))
        case = self.case()
        self.assertEqual((case.kind, case.committee_member_id), ("Correction", 1))
        self.refused(403, lambda: si.approve_lost(case.id, self.req, self.db, self.c2))
        out = si.approve_lost(case.id, self.req, self.db, self.admin)
        self.assertEqual((out["status"], out["decided_by"]), ("Approved", "ADMIN on behalf of Rao Garu"))
        self.assertEqual(float(self.db.get(StockItem, 1).weight_g), 24.0)

    # ── consumable count shortage ──
    def count(self, n, member=1):
        return c.count_stock(2, c.CountIn(counted=Decimal(n), committee_member_id=member), self.req, self.db, self.store)

    def test_count_shortage(self):
        self.assertEqual(self.count("20", member=None)["result"], "Matches")    # matches: no member needed
        self.bad_members(lambda m: self.count("18", member=m))
        self.bad_members(lambda m: self.count("22", member=m))                   # an extra is verified too
        out = self.count("18")
        self.assertEqual(c.count_pending(self.db, self.c1)["items"][0]["committee_member_name"], "Rao Garu")
        self.refused(403, lambda: c.approve_shortage(out["id"], self.req, self.db, self.c2))
        c.approve_shortage(out["id"], self.req, self.db, self.admin)
        u = self.db.get(ConsumableUse, out["id"])
        self.assertEqual(u.status, "Active")
        self.assertIn("approved by ADMIN on behalf of Rao Garu", u.notes)
        old = self.count("16")
        self.db.get(ConsumableUse, old["id"]).committee_member_id = None; self.db.commit()    # saved before 2026-12-10
        c.reject_shortage(old["id"], c.ReasonIn(reason="Recount the cans"), self.req, self.db, self.c2)
        extra = self.count("21")                                                 # an extra: a manual entry for member 1
        self.assertEqual(self.db.get(ManualStockEntry, extra["id"]).committee_member_id, 1)
        self.assertEqual([a["params"]["stage"] for a in self.alerts("c1")
                          if a["entity"] == "ManualStockEntry" and a["entity_id"] == extra["id"]], ["manual"])

    # ── fewer arrived at the store ──
    def test_receive_shortage(self):
        last = self.db.query(Donation).order_by(Donation.id.desc()).first().id
        self.db.add(Setting(skey=r.CONSUMABLES_RECEIVE_KEY, svalue=str(last)))
        ds = [Donation(receipt_no=f"R-{i}", donor_name="Ramesh", donation_type="Material", fund="Oil", amount=0, quantity=10,
                       unit="Liters", mode="-", donated_on=date.today(), created_by="counter1") for i in (2, 3, 4)]
        self.db.add_all(ds); self.db.commit()
        get = lambda d, qty, member: srv.receive(d.id, srv.ReceiveIn(quantity=Decimal(qty), location_id=1, committee_member_id=member,
                                                                    reason="Not handed over yet by counter"),
                                                 self.req, self.db, self.store)
        self.bad_members(lambda m: get(ds[0], "8", m))
        self.assertEqual(get(ds[0], "10", None)["status"], "Received")          # all arrived: no member needed
        rec = get(ds[1], "8", 2)
        self.assertEqual(rec["committee_member_name"], "Sastry Garu")
        close = lambda u: srv.close_receipt_shortage(rec["id"], srv.CloseIn(note="Counter confirmed only 8 L"), self.req, self.db, u)
        self.refused(403, lambda: close(self.c1))
        out = close(self.admin)
        self.assertEqual((out["status"], out["closed_by"]), ("Short closed", "ADMIN on behalf of Sastry Garu"))
        old = get(ds[2], "7", 1)
        from app.models import StoreReceipt
        self.db.get(StoreReceipt, old["id"]).committee_member_id = None; self.db.commit()    # saved before 2026-12-10
        self.assertEqual(srv.close_receipt_shortage(old["id"], srv.CloseIn(note="Counter confirmed only 7 L"), self.req, self.db,
                                                    self.c2)["status"], "Short closed")


if __name__ == "__main__":
    unittest.main()
