"""Stock Reports in the Reports style (client, 2026-12-12, app/stock_reports.py): Stores → Stock Reports
and the "Stores Reports" group on the Reports screen. Each report is one table ({title, subtitle,
columns, rows, total}); the summaries match the old Stock Report's figures exactly.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import stock_reports as srs
from app.models import (Base, ConsumableUse, Donation, DonationCategory, IssueLine, IssueSlip, ManualStockEntry,
                        Setting, StockItem, StockMovement, StoreLocation, User)
from app.routers import reports as rr
from app.routers import stock_report as rep
from app.security import RequireModule

D = date(2026, 10, 1)
END = D + timedelta(10)


def at(d):   # an IST date → the UTC timestamp stored for it (noon IST)
    return datetime(d.year, d.month, d.day, 6, 30)


class StockReports(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Cloth / Vastram", type="Material", unit="Nos", tracking="Tagged", id_prefix="PAN"),
            DonationCategory(id=3, code="C3", name="Silver", type="Material", unit="Nos", tracking="Tagged", id_prefix="SLV"),
            DonationCategory(id=2, code="C2", name="Oil", type="Material", unit="Liters", tracking="Quantity", low_stock_level=15),
            DonationCategory(id=4, code="C4", name="Ghee", type="Material", unit="Kg", tracking="Quantity"),
            StoreLocation(id=1, code="L1", name="Rack 2", active=True),
            StoreLocation(id=2, code="L2", name="Locker 1", active=True),
            Setting(skey="consumables_start_date", svalue=str(D)),
            User(id=1, employee_id="E1", username="store1", name="S. Officer", role="Store Manager", password_hash="x"),
        ])
        # Cloth: 1 tagged before and sold in the period, 2 written off before, 3 sold then back to store,
        # 4 written off in the period, 5 tagged in the period and in store. Silver 6: in store on Locker 1.
        plan = {1: [(D - timedelta(5), "Tagged"), (D + timedelta(3), "Put in auction"), (D + timedelta(4), "Sold")],
                2: [(D - timedelta(5), "Tagged"), (D - timedelta(2), "Written off")],
                3: [(D + timedelta(1), "Tagged"), (D + timedelta(3), "Sold"), (D + timedelta(4), "Back to store"),
                    (D + timedelta(8), "Issued")],
                4: [(D + timedelta(1), "Tagged"), (D + timedelta(6), "Written off")],
                5: [(D + timedelta(2), "Tagged"), (D + timedelta(3), "Issued"), (D + timedelta(5), "Returned")],
                6: [(D + timedelta(2), "Tagged")]}
        status = {1: "Sold", 2: "Written Off", 3: "In Store", 4: "Written Off", 5: "In Store", 6: "In Store"}
        for n, evs in plan.items():
            self.db.add(StockItem(id=n, tag_id=f"{'SLV' if n == 6 else 'PAN'}-{n:05d}", category_id=3 if n == 6 else 1,
                                  item_name="x", location_id=2 if n == 6 else 1, status=status[n],
                                  source_type="Donation" if n in (5, 6) else "Manual", source_ref="RCPT-9" if n == 5 else None,
                                  donor_name="Lakshmi" if n == 5 else None, est_value=500, sold_amount=700 if n == 1 else None))
            for d, a in evs:
                self.db.add(StockMovement(item_id=n, action=a, at=at(d), by="S. Officer",
                                          detail="torn in store" if a == "Written off" else None))
        # Piece 5 lent out on D+3, back on D+5; piece 3 lent out on D+8, still out (due D+9 → overdue on END)
        self.db.add_all([
            IssueSlip(id=1, code="ISS-0001", issued_to="Sri Sarma", purpose="Alankaram", status="Returned", issued_at=at(D + timedelta(3))),
            IssueLine(slip_id=1, stock_item_id=5, tag_id="PAN-00005", returned_at=at(D + timedelta(5)), condition="Good"),
            IssueSlip(id=2, code="ISS-0002", issued_to="Sri Rao", purpose="Abhishekam", status="Open",
                      return_by=D + timedelta(9), issued_at=at(D + timedelta(8))),
            IssueLine(slip_id=2, stock_item_id=3, tag_id="PAN-00003"),
            IssueSlip(id=3, code="ISS-0003", issued_to="Old", purpose="x", status="Returned", issued_at=at(D - timedelta(9))),
            IssueLine(slip_id=3, stock_item_id=3, tag_id="PAN-00003", returned_at=at(D - timedelta(8))),   # back before
        ])
        # Oil: 20 donated (D+1), 4 bought (D+2), used 5 (D+2), 2 written off expired (D+6) → 17 left, level 15
        # Ghee: 3 donated, 3 used → 0, no level
        self.db.add_all([
            Donation(receipt_no="R1", donor_name="Deepa", donation_type="Material", fund="Oil", amount=0, quantity=20, unit="L",
                     mode="-", donated_on=D + timedelta(1), expiry_date=D + timedelta(60)),
            Donation(receipt_no="R2", donor_name="Ravi", donation_type="Material", fund="Ghee", amount=0, quantity=3, unit="Kg",
                     mode="-", donated_on=D + timedelta(1)),
            ManualStockEntry(code="MSE-1", category_id=2, item_name="Oil", quantity=4, source="Temple purchase", reason="bought",
                             status="Verified", verified_at=at(D + timedelta(2)), shop_name="Sri Stores"),
            ConsumableUse(code="U1", category_id=2, quantity=5, purpose="Deepam", used_on=D + timedelta(2), created_by="store1"),
            ConsumableUse(code="U2", category_id=2, quantity=2, purpose="Expired — written off", used_on=D + timedelta(6), created_by="store1"),
            ConsumableUse(code="U3", category_id=2, quantity=9, purpose="x", used_on=D + timedelta(3), status="Cancelled"),
            ConsumableUse(code="U4", category_id=4, quantity=3, purpose="Prasadam", used_on=D + timedelta(4)),
        ])
        self.db.commit()
        # the consumables "receive at store" rule: these donations count on their day (as before the cutoff)
        p = mock.patch("app.routers.consumables.consumable_needs_receiving", return_value=False); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def gen(self, report, start=D, end=END, **kw):
        return srs.generate(self.db, report, start, end, **kw)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return str(cm.exception.detail)

    def test_groups_use_the_menu_names(self):
        """Tagged Items became General Stock and Consumables Consumable Stock in the menu (2026-12-10)."""
        self.assertEqual([g["label"] for g in srs.catalog()["categories"]], ["General Stock", "Consumable Stock"])

    def test_plain_column_names(self):
        """The screens' words (2026-12-12): Value in hand; the consumables' opening stock entries are a
        "Received:" column, not a second "Opening"."""
        labels = lambda rep: [c["label"] for c in self.gen(rep)["columns"]]     # noqa: E731
        self.assertIn("Value in hand (₹)", labels("Stock Summary"))
        cons = labels("Consumable Summary")
        # QA 2026-12-13 (6-7): stock found in a count is in this column too, so it says so
        self.assertIn("Received: Opening / found in count", cons)
        self.assertEqual(cons.count("Opening"), 1)
        # QA 2026-12-13 (6-17): the sum and Closing / Status come first, the source split after — no sideways
        # scroll for the key columns at 1366
        self.assertEqual(cons[:8], ["Item", "Unit", "Opening", "Received", "Used", "Expired / Written off", "Closing", "Status"])
        for r in self.gen("Consumable Summary")["rows"]:
            self.assertAlmostEqual(r["received"], r["received_donated"] + r["received_purchased"] + r["received_other"], places=3)
            self.assertAlmostEqual(r["closing"], r["opening"] + r["received"] - r["used"] - r["written_off"], places=3)

    def test_use_register_batch_in_plain_words(self):
        self.db.query(ConsumableUse).filter(ConsumableUse.code == "U1").one().batch_note = "Taken from MSE-1 4 (best before 2026-12-30), R1 1"
        self.db.commit()
        row = next(r for r in self.gen("Consumables Used Register")["rows"] if r["code"] == "U1")
        self.assertEqual(row["batch"], "MSE-1: 4 Liters, best before 30 Dec 2026; R1: 1 Liters")
        self.assertEqual(next(r for r in self.gen("Consumables Used Register")["rows"] if r["code"] == "U4")["batch"], "-")

    def test_catalog_lists_seven_reports_in_two_groups_with_their_filters(self):
        """7 reports (user, 2026-12-12: "too many options"); no Source filter any more."""
        c = srs.catalog()
        self.assertEqual([g["key"] for g in c["categories"]], ["tagged", "consumables"])
        self.assertEqual([g["reports"] for g in c["categories"]],
                         [["Stock Summary", "Pieces Received Register", "Pieces Sold Register", "Pieces Written Off Register"],
                          ["Consumable Summary", "Consumables Received Register", "Consumables Used Register"]])
        self.assertEqual(set(c["filters"]), set(srs.ALL_REPORTS))
        self.assertFalse(any("source" in f for f in c["filters"].values()))
        self.assertEqual(c["filters"]["Pieces Sold Register"], ["tagged_type", "location"])
        self.assertNotIn("location", c["filters"]["Consumable Summary"])     # consumables have no location
        self.assertEqual(rep.stock_reports_catalog(user=None), c)

    def test_removed_reports_are_gone_here_and_on_the_reports_screen(self):
        from app.routers import reports as main_reports
        stores = next(g for g in main_reports.CATALOG if g["key"] == "stores")["reports"] if hasattr(main_reports, "CATALOG") else None
        for name in ("Where the Pieces Are", "Items Lent Out Register", "Stock Value by Location", "Low Stock Report",
                     "Expiry & Write-off Register", "Consumable Use Register", "Write-off Register"):
            self.assertIn("Report not found", self.refused(404, lambda: self.gen(name)))
            if stores is not None:
                self.assertNotIn(name, stores)
        if stores is not None:
            self.assertEqual(stores, srs.ALL_REPORTS)

    def test_every_report_is_one_table_with_its_columns(self):
        for name in srs.ALL_REPORTS:
            out = self.gen(name)
            self.assertEqual(out["title"], name)
            self.assertTrue(out["subtitle"])
            keys = [col["key"] for col in out["columns"]]
            for row in out["rows"]:
                self.assertEqual(set(row), set(keys), name)
            if out["total"]:
                self.assertEqual(out["total"][keys[0]], "Total")

    def test_stock_summary_matches_the_stock_report(self):
        old = rep.stock_report(D, END, self.db, None)["tagged"]
        out = self.gen("Stock Summary")
        cloth = next(r for r in out["rows"] if r["item"] == "Cloth / Vastram")
        o = next(r for r in old if r["name"] == "Cloth / Vastram")
        self.assertEqual((cloth["opening"], cloth["received"], cloth["sold"], cloth["written_off"], cloth["closing"]),
                         (o["opening"], o["received"], o["sold"], o["out"], o["closing"]))
        self.assertEqual((cloth["opening"], cloth["received"], cloth["sold"], cloth["written_off"], cloth["closing"]), (1, 3, 1, 1, 2))
        self.assertEqual((cloth["value"], cloth["realised"]), (1000.0, 700.0))
        self.assertEqual(out["total"]["closing"], 3)                         # 2 cloth + 1 silver

    def test_registers_of_received_sold_and_written_off_pieces(self):
        rec = self.gen("Pieces Received Register")
        self.assertEqual([r["tag"] for r in rec["rows"]], ["PAN-00003", "PAN-00004", "PAN-00005", "SLV-00006"])
        p5 = rec["rows"][2]
        self.assertEqual((p5["source"], p5["ref"], p5["donor"], p5["location"], p5["by"]),
                         ("Donated", "RCPT-9", "Lakshmi", "Rack 2", "S. Officer"))
        self.assertEqual(rec["rows"][0]["source"], "Opening stock")
        self.assertEqual(rec["total"]["pieces"], 4)
        sold = self.gen("Pieces Sold Register")
        self.assertEqual([(r["tag"], r["via"], r["amount"]) for r in sold["rows"]], [("PAN-00001", "Auction", 700.0)])
        self.assertEqual(sold["rows"][0]["date"], (D + timedelta(4)).strftime("%d %b %Y"))
        wo = self.gen("Pieces Written Off Register")
        self.assertEqual([(r["tag"], r["reason"], r["by"]) for r in wo["rows"]], [("PAN-00004", "torn in store", "S. Officer")])

    def test_consumable_reports(self):
        summ = {r["item"]: r for r in self.gen("Consumable Summary")["rows"]}
        oil = summ["Oil"]
        self.assertEqual((oil["received_donated"], oil["received_purchased"], oil["used"], oil["written_off"], oil["closing"]),
                         (20.0, 4.0, 5.0, 2.0, 17.0))
        self.assertEqual(oil["status"], "OK")
        # uses and write-offs in one list (2026-12-12), cancelled left out
        uses = self.gen("Consumables Used Register")["rows"]
        self.assertEqual([(r["code"], r["what"], r["quantity"], r["by"]) for r in uses],
                         [("U1", "Used", 5.0, "S. Officer"), ("U4", "Used", 3.0, "-"), ("U2", "Written off", 2.0, "S. Officer")])
        rec = self.gen("Consumables Received Register")["rows"]
        self.assertEqual([(r["item"], r["quantity"], r["source"], r["ref"], r["donor"]) for r in rec],
                         [("Ghee", 3.0, "Donated", "R2", "Ravi"), ("Oil", 20.0, "Donated", "R1", "Deepa"),
                          ("Oil", 4.0, "Purchased", "MSE-1", "Sri Stores")])
        self.assertEqual(rec[1]["best_before"], (D + timedelta(60)).strftime("%d %b %Y"))

    def test_filters(self):
        rows = self.gen("Stock Summary", category_id=3)["rows"]
        self.assertEqual([r["item"] for r in rows], ["Silver"])
        rows = self.gen("Pieces Received Register", location_id=2)["rows"]
        self.assertEqual([r["tag"] for r in rows], ["SLV-00006"])

    def test_bad_requests_are_refused(self):
        self.assertIn("Report not found", self.refused(404, lambda: self.gen("Nope")))
        self.refused(422, lambda: self.gen("Stock Summary", start=END, end=D))
        self.refused(422, lambda: self.gen("Stock Summary", source="Stolen"))
        self.refused(404, lambda: self.gen("Stock Summary", location_id=99))
        self.refused(404, lambda: self.gen("Stock Summary", category_id=99))
        self.refused(422, lambda: rep.stock_reports_generate("Stock Summary", D - timedelta(4000), END, self.db, None))

    def test_endpoint_adds_the_range(self):
        out = rep.stock_reports_generate("Consumable Summary", D, END, self.db, None)
        self.assertEqual(out["range"], {"start": str(D), "end": str(END)})

    def test_who_may_open_them(self):
        # Stores module, read only — and never Counter Staff, whose screen hides Stock Reports
        # (QA 2026-12-13, 6-8 / 7-12; this test used to let any Stores holder in)
        self.assertEqual(rep.read.modules, ("Stores",))
        self.assertFalse(rep.read.write)
        for fn in (rep.stock_reports_catalog, rep.stock_reports_generate, rep.stock_report, rep.stock_report_detail):
            guard = next(d.dependency for d in fn.__defaults__ if getattr(d, "dependency", None) is rep.report_read)
            for who in (SimpleNamespace(role="Poojari", modules="Bookings"),
                        SimpleNamespace(role="Counter Staff", modules="Devotees,Counter,Stores")):
                with self.assertRaises(HTTPException) as cm:
                    guard(who)
                self.assertEqual(cm.exception.status_code, 403, who.role)
            for role in ("Store Manager", "Committee", "Accountant"):
                self.assertIs(guard(SimpleNamespace(role=role, modules="Stores")).role, role)
            self.assertEqual(guard(SimpleNamespace(role="Administrator", modules="")).role, "Administrator")

    def test_counter_staff_refused_on_the_reports_screen_group_too(self):
        req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        with mock.patch("app.routers.reports.enforce_rate_limit"):
            with self.assertRaises(HTTPException) as cm:
                rr.generate_report("Stock Summary", req, D, END, self.db, SimpleNamespace(username="c", role="Counter Staff"))
            self.assertEqual(cm.exception.status_code, 403)
            out = rr.generate_report("Stock Summary", req, D, END, self.db, SimpleNamespace(username="a", role="Accountant"))
        self.assertEqual(out["title"], "Stock Summary")

    def test_they_are_also_a_group_on_the_reports_screen(self):
        group = next(c for c in rr.CATALOG if c["key"] == "stores")
        self.assertEqual(group["reports"], srs.ALL_REPORTS)
        req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        with mock.patch("app.routers.reports.enforce_rate_limit"):
            out = rr.generate_report("Stock Summary", req, D, END, self.db, SimpleNamespace(username="acc"))
        self.assertEqual(out["title"], "Stock Summary")
        self.assertEqual(out["total"]["closing"], 3)
        self.assertEqual(out["range"], {"start": str(D), "end": str(END)})


if __name__ == "__main__":
    unittest.main()
