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
        """The screens' words (2026-12-12): Not placed yet, Value in hand, Lent to; the consumables' opening
        stock entries are a "Received:" column, not a second "Opening"."""
        labels = lambda rep: [c["label"] for c in self.gen(rep)["columns"]]     # noqa: E731
        self.assertIn("Not placed yet", labels("Where the Pieces Are"))
        self.assertIn("Value in hand (₹)", labels("Stock Summary"))
        self.assertIn("Lent to", labels("Items Lent Out Register"))
        cons = labels("Consumable Summary")
        self.assertIn("Received: Opening stock", cons)
        self.assertEqual(cons.count("Opening"), 1)

    def test_use_register_batch_in_plain_words(self):
        self.db.query(ConsumableUse).filter(ConsumableUse.code == "U1").one().batch_note = "Taken from MSE-1 4 (best before 2026-12-30), R1 1"
        self.db.commit()
        row = next(r for r in self.gen("Consumable Use Register")["rows"] if r["code"] == "U1")
        self.assertEqual(row["batch"], "MSE-1: 4 Liters, best before 30 Dec 2026; R1: 1 Liters")
        self.assertEqual(next(r for r in self.gen("Consumable Use Register")["rows"] if r["code"] == "U4")["batch"], "-")

    def test_value_by_location_piece_with_no_location(self):
        self.db.get(StockItem, 5).location_id = None
        self.db.commit()
        rows = {r["location"]: r["pieces"] for r in self.gen("Stock Value by Location")["rows"]}
        self.assertIn("Location not set", rows)
        self.assertNotIn("No location", rows)

    def test_catalog_lists_twelve_reports_in_two_groups_with_their_filters(self):
        c = srs.catalog()
        self.assertEqual([g["key"] for g in c["categories"]], ["tagged", "consumables"])
        self.assertEqual(sum(len(g["reports"]) for g in c["categories"]), 12)
        self.assertEqual(set(c["filters"]), set(srs.ALL_REPORTS))
        self.assertEqual(c["filters"]["Items Lent Out Register"], ["tagged_type"])
        self.assertNotIn("location", c["filters"]["Consumable Summary"])     # consumables have no location
        self.assertEqual(rep.stock_reports_catalog(user=None), c)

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

    def test_where_the_pieces_are(self):
        out = self.gen("Where the Pieces Are")
        cloth = next(r for r in out["rows"] if r["item"] == "Cloth / Vastram")
        self.assertEqual((cloth["in_store"], cloth["lent_out"], cloth["total"]), (1, 1, 2))   # 3 is lent out on END
        self.assertEqual(out["total"]["total"], 3)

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
        wo = self.gen("Write-off Register")
        self.assertEqual([(r["tag"], r["reason"], r["by"]) for r in wo["rows"]], [("PAN-00004", "torn in store", "S. Officer")])

    def test_items_lent_out(self):
        rows = self.gen("Items Lent Out Register")["rows"]
        self.assertEqual([(r["code"], r["tag"], r["status"]) for r in rows],
                         [("ISS-0001", "PAN-00005", "Returned"), ("ISS-0002", "PAN-00003", "Overdue")])
        self.assertEqual(rows[0]["condition"], "Good")
        # on D+8 the second slip is out but not yet due
        self.assertEqual(self.gen("Items Lent Out Register", end=D + timedelta(8))["rows"][1]["status"], "Still out")
        self.assertEqual(self.gen("Items Lent Out Register", category_id=3)["rows"], [])

    def test_stock_value_by_location(self):
        out = self.gen("Stock Value by Location")
        self.assertEqual([(r["location"], r["pieces"], r["value"]) for r in out["rows"]],
                         [("Locker 1", 1, 500.0), ("Rack 2", 2, 1000.0)])          # the lent-out piece counts on its shelf
        self.assertEqual(out["total"]["value"], 1500.0)

    def test_consumable_reports(self):
        summ = {r["item"]: r for r in self.gen("Consumable Summary")["rows"]}
        oil = summ["Oil"]
        self.assertEqual((oil["received_donated"], oil["received_purchased"], oil["used"], oil["written_off"], oil["closing"]),
                         (20.0, 4.0, 5.0, 2.0, 17.0))
        self.assertEqual(oil["status"], "OK")
        uses = self.gen("Consumable Use Register")["rows"]
        self.assertEqual([(r["code"], r["by"]) for r in uses], [("U1", "S. Officer"), ("U4", "-")])   # no cancelled, no write-off
        wo = self.gen("Expiry & Write-off Register")["rows"]
        self.assertEqual([(r["code"], r["quantity"]) for r in wo], [("U2", 2.0)])
        rec = self.gen("Consumables Received Register")["rows"]
        self.assertEqual([(r["item"], r["quantity"], r["source"], r["ref"], r["donor"]) for r in rec],
                         [("Ghee", 3.0, "Donated", "R2", "Ravi"), ("Oil", 20.0, "Donated", "R1", "Deepa"),
                          ("Oil", 4.0, "Purchased", "MSE-1", "Sri Stores")])
        self.assertEqual(rec[1]["best_before"], (D + timedelta(60)).strftime("%d %b %Y"))
        self.assertEqual([r["ref"] for r in self.gen("Consumables Received Register", source="Purchased")["rows"]], ["MSE-1"])

    def test_low_stock_lists_items_at_or_below_their_level(self):
        self.assertEqual(self.gen("Low Stock Report")["rows"], [])               # oil 17 > 15
        self.db.add(ConsumableUse(code="U5", category_id=2, quantity=3, purpose="Deepam", used_on=D + timedelta(7)))
        self.db.commit()
        rows = self.gen("Low Stock Report")["rows"]
        self.assertEqual(rows, [{"item": "Oil", "unit": "Liters", "closing": 14.0, "level": 15.0, "short_by": 1.0}])
        self.assertEqual(self.gen("Low Stock Report", end=D + timedelta(6))["rows"], [])   # as on the To date

    def test_filters(self):
        rows = self.gen("Stock Summary", category_id=3)["rows"]
        self.assertEqual([r["item"] for r in rows], ["Silver"])
        rows = self.gen("Pieces Received Register", location_id=2)["rows"]
        self.assertEqual([r["tag"] for r in rows], ["SLV-00006"])
        rows = self.gen("Pieces Received Register", source="Donated")["rows"]
        self.assertEqual([r["tag"] for r in rows], ["PAN-00005", "SLV-00006"])

    def test_bad_requests_are_refused(self):
        self.assertIn("Report not found", self.refused(404, lambda: self.gen("Nope")))
        self.refused(422, lambda: self.gen("Stock Summary", start=END, end=D))
        self.refused(422, lambda: self.gen("Stock Summary", source="Stolen"))
        self.refused(404, lambda: self.gen("Stock Summary", location_id=99))
        self.refused(404, lambda: self.gen("Stock Summary", category_id=99))
        self.refused(422, lambda: rep.stock_reports_generate("Stock Summary", D - timedelta(4000), END, self.db, None))

    def test_endpoint_adds_the_range(self):
        out = rep.stock_reports_generate("Low Stock Report", D, END, self.db, None)
        self.assertEqual(out["range"], {"start": str(D), "end": str(END)})

    def test_who_may_open_them(self):
        for fn in (rep.stock_reports_catalog, rep.stock_reports_generate):
            guard = fn.__defaults__[[i for i, d in enumerate(fn.__defaults__) if hasattr(d, "dependency") and isinstance(d.dependency, RequireModule)][0]].dependency
            self.assertEqual(guard.modules, ("Stores",))
            self.assertFalse(guard.write)
            with self.assertRaises(HTTPException) as cm:
                guard(SimpleNamespace(role="Poojari", modules="Bookings"))
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIs(guard(SimpleNamespace(role="Store Manager", modules="Stores")).role, "Store Manager")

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
