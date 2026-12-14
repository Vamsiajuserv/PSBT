"""Stores approvals in the bell (client decision 2026-11-15; changed 2026-12-10): a write-off, a gold /
silver change, a stock-count shortage, a stock entry without a bill and fewer arrived at the store go to
the ONE committee member chosen on the request (their login) + the Administrator — not to other
members; the decision clears it; a rejection tells the Store Manager + Administrator with the reason.
A request saved before 2026-12-10 (no member) still alerts the whole Committee. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import staff_alerts as sa
from fastapi import HTTPException

from app.models import (Base, CommitteeMember, Donation, DonationCategory, MissingCase, Setting, StockItem, StockMovement,
                        StoreLocation, User)
from app.routers import consumables as c
from app.routers import stores as r
from app.routers import stores_issue as si


class StoresAlerts(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.u = {}
        for i, (uname, role) in enumerate([("admin", "Administrator"), ("store1", "Store Manager"), ("c1", "Committee"),
                                           ("c2", "Committee"), ("counter1", "Counter Staff"), ("acc", "Accountant")], start=1):
            self.u[uname] = User(id=i, employee_id=f"E{i}", username=uname, name=uname.upper(), role=role,
                                 modules="Stores", password_hash="x", is_active=True)
            self.db.add(self.u[uname])
        # c1 is the login of member 1 (chosen on every request below), c2 of member 2 (2026-12-10)
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Sastry Garu", active=True)])
        self.u["c1"].committee_member_id, self.u["c2"].committee_member_id = 1, 2
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Silver", type="Material", unit="Grams", tracking="Tagged", id_prefix="SLV"),
            DonationCategory(id=2, code="C2", name="Oil", type="Material", unit="Liters", tracking="Quantity"),
            StoreLocation(id=1, code="LOC-0001", name="Main Vault", active=True),
            Setting(skey=c.START_KEY, svalue=str(date.today() - timedelta(days=10))),
            Donation(receipt_no="R-1", donor_name="X", donation_type="Material", fund="Oil", amount=0, quantity=20,
                     unit="Liters", mode="-", donated_on=date.today() - timedelta(days=1)),
        ])
        for n in (1, 2):
            self.db.add(StockItem(id=n, tag_id=f"SLV-0000{n}", category_id=1, item_name="Silver", weight_g=Decimal("25"),
                                  status="In Store", location_id=1, source_type="Manual", unsold_count=0, deity_used=False))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def alerts(self, uname):
        return [a for a in sa.fetch(self.db, self.u[uname]) if a["event"] == "stores_approval"]

    def unread(self, uname):
        return [a for a in self.alerts(uname) if not a.get("read")]

    def ask(self, member=1):
        return r.write_off(1, r.WriteOffIn(reason="Cracked at the base", committee_member_id=member), self.req, self.db,
                           self.u["store1"])

    def test_write_off_asks_the_chosen_member_and_the_decision_clears_it(self):
        self.ask()
        for who in ("c1", "admin"):                                             # the member + the Administrator
            a = self.alerts(who)
            self.assertEqual(len(a), 1, who)
            self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["tag"], a[0]["params"]["what"], a[0]["params"]["member"],
                              a[0]["link"]),
                             ("write_off", "SLV-00001", "Damaged", "Rao Garu", "/admin/stores/missing?q=SLV-00001&focus=SLV-00001"))
        for other in ("c2", "store1", "counter1", "acc"):                       # not the other member (2026-12-10)
            self.assertEqual(self.alerts(other), [], other)
        case = self.db.query(MissingCase).one()
        with self.assertRaises(HTTPException) as cm:                            # another member cannot decide it
            si.approve_lost(case.id, self.req, self.db, self.u["c2"])
        self.assertEqual(cm.exception.status_code, 403)
        si.approve_lost(case.id, self.req, self.db, self.u["c1"])
        self.assertEqual((self.unread("c1"), self.unread("admin")), ([], []))
        self.assertEqual(self.alerts("store1"), [])                             # approved: nobody else is told

    def test_an_older_request_without_a_member_still_alerts_the_whole_committee(self):
        from app.staff_alerts import stores_alert
        self.db.add(MissingCase(id=50, stock_item_id=2, tag_id="SLV-00002", kind="Damaged", status="Write-off requested",
                                reported_by_user="store1", report_reason="Old request"))
        self.db.commit()
        stores_alert(self.db, "write_off", entity="MissingCase", entity_id=50, params={"tag": "SLV-00002"})
        self.assertEqual([len(self.alerts(u)) for u in ("c1", "c2", "admin")], [1, 1, 0])
        si.approve_lost(50, self.req, self.db, self.u["c2"])                    # any member may decide it
        self.assertEqual((self.unread("c1"), self.unread("c2")), ([], []))

    def test_rejection_tells_the_stores_officer_and_admin(self):
        self.ask()
        case = self.db.query(MissingCase).one()
        si.reject_lost(case.id, si.ReasonIn(reason="Can be repaired"), self.req, self.db, self.u["c1"])
        for who in ("store1", "admin"):
            a = [x for x in self.alerts(who) if x["params"]["stage"] == "rejected"]
            self.assertEqual(len(a), 1, who)
            self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["reason"]), ("rejected", "Can be repaired"))
            self.assertEqual(a[0]["link"], "/admin/stores/item/SLV-00001")    # the piece's own history (2026-12-10)
        self.assertEqual(self.alerts("store1")[0]["params"]["stage"], "rejected")
        self.assertEqual((self.unread("c1"), [x for x in self.unread("admin") if x["params"]["stage"] != "rejected"]), ([], []))

    def test_gold_silver_change_on_return_tells_the_chosen_member(self):
        slip = si.issue_items(si.IssueIn(ids=[2], issued_to="Venkatesh", purpose="Abhishekam"), self.req, self.db, self.u["store1"])
        back = lambda **kw: si.return_items(slip["id"], si.ReturnIn(lines=[{"line_id": slip["lines"][0]["id"], "weight_g": 24}], **kw),
                                            self.req, self.db, self.u["store1"])
        with self.assertRaises(HTTPException) as cm:                            # another weight: the member is required
            back()
        self.assertEqual(cm.exception.status_code, 422)
        back(committee_member_id=1)
        a = self.alerts("c1")
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["kind"]), ("change", "Weight"))
        self.assertIn("25 g → 24 g", a[0]["params"]["what"])
        self.assertEqual(self.alerts("c2"), [])

    def count(self, n, member=1):
        return c.count_stock(2, c.CountIn(counted=Decimal(n), committee_member_id=member), self.req, self.db, self.u["store1"])

    def test_count_shortage_tells_the_chosen_member(self):
        out = self.count("18", member=2)
        a = self.alerts("c2")
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["code"], a[0]["params"]["qty"], a[0]["link"]),
                         # approved with the rest (2026-12-07); `item` lets an already-decided one open the item (QA 2026-12-13, 7-24)
                         ("count", out["code"], "2", f"/admin/stores/missing?focus={out['code']}&item=2"))
        self.assertEqual(self.alerts("c1"), [])
        c.approve_shortage(out["id"], self.req, self.db, self.u["c2"])
        self.assertEqual((self.unread("c2"), self.unread("admin")), ([], []))

    def test_rejected_count_sends_the_officer_back_to_consumables(self):
        out = self.count("18", member=2)
        c.reject_shortage(out["id"], c.ReasonIn(reason="Recount the cans"), self.req, self.db, self.u["c2"])
        for who in ("store1", "admin"):
            a = [x for x in self.alerts(who) if x["params"]["stage"] == "rejected"]
            # the item's ledger, on this count (2026-12-10)
            self.assertEqual((a[0]["params"]["stage"], a[0]["link"]),
                             ("rejected", f"/admin/stores/consumables?item=2&q={out['code']}&focus={out['code']}"))
        self.assertEqual(self.unread("c2"), [])

    def test_matching_count_and_extra_stock_alert_nobody_here(self):
        self.count("20", member=None)                                           # matches: no member needed
        self.assertEqual(self.alerts("c1"), [])


class MoreStoresAlerts(unittest.TestCase):
    """2026-12-08 (user: "do A, B, C alerts"): (A) a stock entry with no bill waits for the Committee,
    (B) pieces put on Open Sale tell the Counter Staff, (C) fewer arrived at the store tells the
    Committee + Administrator until the rest arrives or a member closes it."""
    setUp, tearDown, alerts, unread = StoresAlerts.setUp, StoresAlerts.tearDown, StoresAlerts.alerts, StoresAlerts.unread

    def manual(self, **kw):
        body = dict(category_id=1, quantity=Decimal("2"), source="Old stock in store", reason="Found in the back room",
                    location_id=1, committee_member_id=1)
        body.update(kw)
        return r.create_manual(r.ManualIn(**body), self.req, self.db, self.u["store1"])

    def test_a_stock_entry_without_a_bill_asks_the_chosen_member(self):
        m = self.manual()
        for who in ("c1", "admin"):
            a = self.alerts(who)
            self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["code"], a[0]["link"]), ("manual", m["code"], f"/admin/stores/manual?q={m['code']}&focus={m['code']}"))
        self.assertEqual((self.alerts("c2"), self.alerts("store1"), self.alerts("counter1")), ([], [], []))
        r.verify_manual(m["id"], self.req, self.db, self.u["c1"])
        self.assertEqual((self.unread("c1"), self.unread("admin")), ([], []))    # the member's decision clears it

    def test_a_rejected_stock_entry_goes_back_to_the_officer(self):
        m = self.manual()
        r.reject_manual(m["id"], r.ReasonIn(reason="No such stock in the room"), self.req, self.db, self.u["c1"])
        for who in ("store1", "admin"):
            a = [x for x in self.alerts(who) if x["params"]["stage"] == "rejected"][0]
            self.assertEqual((a["params"]["stage"], a["params"]["reason"], a["link"]),
                             ("rejected", "No such stock in the room", f"/admin/stores/manual?q={m['code']}&focus={m['code']}"))
        self.assertEqual(self.unread("c1"), [])

    def test_a_bought_entry_with_a_bill_alerts_nobody(self):
        self.manual(source=r.BOUGHT_SOURCE, shop_name="Lakshmi Traders", bill_no="B-1", reason=None)
        self.assertEqual([self.alerts(u) for u in ("c1", "admin", "store1")], [[], [], []])

    def test_open_sale_tells_the_counter(self):
        from app.routers import open_sale as osr
        self.db.get(StockItem, 2).unsold_count = 1
        self.db.commit()
        osr.move_to_open_sale(osr.MoveIn(piece_ids=[2], price=Decimal("750")), self.req, self.db, self.u["c1"])
        a = [x for x in sa.fetch(self.db, self.u["counter1"]) if x["event"] == "open_sale"]
        self.assertEqual(len(a), 1)
        self.assertEqual((a[0]["params"]["n"], a[0]["params"]["tags"], a[0]["params"]["price"], a[0]["link"]),
                         (1, "SLV-00002", "750", "/admin/stores/open-sale?focus=SLV-00002"))
        for who in ("store1", "c2", "acc"):
            self.assertEqual([x for x in sa.fetch(self.db, self.u[who]) if x["event"] == "open_sale"], [])

    def test_open_sale_alert_counts_pieces_not_records(self):
        """A bundle part of 3 pieces + a single piece on sale = "4 pieces", not 2 (2026-12-09)."""
        from types import SimpleNamespace as NS
        sa.open_sale_alert(self.db, [NS(id=1, tag_id="PAN-00001/1", item_name="Pancha", pieces=3),
                                     NS(id=2, tag_id="PAN-00002", item_name="Pancha", pieces=None)], Decimal("100"), actor=self.u["c1"])
        a = [x for x in sa.fetch(self.db, self.u["counter1"]) if x["event"] == "open_sale"]
        self.assertEqual(a[0]["params"]["n"], 4)

    def short_receipt(self):
        from app.routers import stores_receive as srv
        last = self.db.query(Donation).order_by(Donation.id.desc()).first().id
        self.db.add(Setting(skey=r.CONSUMABLES_RECEIVE_KEY, svalue=str(last)))
        d = Donation(receipt_no="R-2", donor_name="Ramesh", donation_type="Material", fund="Oil", amount=0, quantity=10,
                     unit="Liters", mode="-", donated_on=date.today(), created_by="counter1")
        self.db.add(d); self.db.commit()
        rec = srv.receive(d.id, srv.ReceiveIn(quantity=Decimal("8"), location_id=1, reason="Not handed over yet by counter",
                                              committee_member_id=1), self.req, self.db, self.u["store1"])
        return srv, d, rec

    def test_fewer_arrived_tells_the_chosen_member_and_admin_until_closed(self):
        srv, d, rec = self.short_receipt()
        for who in ("c1", "admin"):
            a = self.alerts(who)
            self.assertEqual((a[0]["params"]["stage"], a[0]["params"]["code"], a[0]["link"]),
                             ("shortage", "SHT-0001", "/admin/stores/pending?tab=short&focus=SHT-0001"))
            self.assertIn("R-2: 8 of 10", a[0]["params"]["what"])
        self.assertEqual((self.alerts("c2"), self.alerts("store1"), self.alerts("counter1")), ([], [], []))
        srv.close_receipt_shortage(rec["id"], srv.CloseIn(note="Counter confirmed only 8 L came"), self.req, self.db, self.u["c1"])
        self.assertEqual([self.unread(u) for u in ("c1", "c2", "admin")], [[], [], []])

    def test_the_rest_arriving_clears_it(self):
        srv, d, rec = self.short_receipt()
        srv.receive_rest(d.id, srv.RestIn(quantity=Decimal("2")), self.req, self.db, self.u["store1"])
        self.assertEqual([self.unread(u) for u in ("c1", "c2", "admin")], [[], [], []])


if __name__ == "__main__":
    unittest.main()
