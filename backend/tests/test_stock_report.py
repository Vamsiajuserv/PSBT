"""Stock Report (opening / received / sold / out / closing per item type, replayed from
piece history and the consumables ledger) and Physical Stock Check. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import (Base, ConsumableUse, Donation, DonationCategory, Setting, StockItem, StockMovement,
                        StoreLocation)
from app.routers import stock_report as rep

D = date(2026, 10, 1)


def at(d):   # an IST date → the UTC timestamp stored for it (noon IST)
    return datetime(d.year, d.month, d.day, 6, 30)


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role)


class Report(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Cloth / Vastram", type="Material", unit="Nos", tracking="Tagged", id_prefix="PAN"),
            DonationCategory(id=2, code="C2", name="Oil", type="Material", unit="Liters", tracking="Quantity"),
            StoreLocation(id=1, code="L1", name="Rack 2", active=True),
            StoreLocation(id=2, code="L2", name="Locker 1", active=True),
            Setting(skey="consumables_start_date", svalue=str(D)),
        ])
        # 5 panchas: 1,2 tagged before the period; 3,4,5 during. 1 sold in period, 2 written off before,
        # 3 sold then the sale voided (back to store), 4 written off in period, 5 just in store.
        plan = {1: [(D - timedelta(5), "Tagged"), (D + timedelta(3), "Put in auction"), (D + timedelta(4), "Sold")],
                2: [(D - timedelta(5), "Tagged"), (D - timedelta(2), "Written off")],
                3: [(D + timedelta(1), "Tagged"), (D + timedelta(3), "Sold"), (D + timedelta(4), "Back to store")],
                4: [(D + timedelta(1), "Tagged"), (D + timedelta(6), "Written off")],
                5: [(D + timedelta(2), "Tagged"), (D + timedelta(40), "Written off")]}   # after the period
        status = {1: "Sold", 2: "Written Off", 3: "In Store", 4: "Written Off", 5: "Written Off"}
        for n, evs in plan.items():
            self.db.add(StockItem(id=n, tag_id=f"PAN-{n:05d}", category_id=1, item_name="Cloth / Vastram", location_id=1,
                                  status=status[n], source_type="Manual", est_value=500,
                                  sold_amount=700 if n == 1 else None))
            for d, a in evs:
                self.db.add(StockMovement(item_id=n, action=a, at=at(d)))
        self.db.add_all([
            Donation(receipt_no="R0", donor_name="X", donation_type="Material", fund="Oil", amount=0, quantity=99, unit="L",
                     mode="-", donated_on=D - timedelta(10)),      # before the consumables start: never counted
            Donation(receipt_no="R1", donor_name="X", donation_type="Material", fund="Oil", amount=0, quantity=20, unit="L",
                     mode="-", donated_on=D + timedelta(1)),
            Donation(receipt_no="R2", donor_name="X", donation_type="Material", fund="Oil", amount=0, quantity=10, unit="L",
                     mode="-", donated_on=D + timedelta(20)),
            ConsumableUse(code="U1", category_id=2, quantity=5, purpose="Deepam", used_on=D + timedelta(2)),
            ConsumableUse(code="U2", category_id=2, quantity=3, purpose="Deepam", used_on=D + timedelta(25)),
            ConsumableUse(code="U3", category_id=2, quantity=9, purpose="x", used_on=D + timedelta(3), status="Cancelled"),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_tagged_period_balances(self):
        r = rep.stock_report(D, D + timedelta(10), self.db, None)["tagged"][0]
        # opening: 1 in (2 was written off before), received 3, sold 1 (3's sale undone), out 1 (4)
        self.assertEqual((r["opening"], r["received"], r["sold"], r["out"], r["closing"]), (1, 3, 1, 1, 2))
        self.assertEqual(r["closing"], r["opening"] + r["received"] - r["sold"] - r["out"])
        self.assertEqual((r["value_in_store"], r["realised"]), (1000.0, 700.0))   # 3 and 5 in store

    def test_sale_voided_in_a_later_period_is_received_back(self):
        r = rep.stock_report(D + timedelta(4), D + timedelta(4), self.db, None)["tagged"][0]
        # piece 3: sold on D+3 (earlier period), back to store on D+4 → received back, never "Sold −1"
        self.assertEqual((r["sold"], r["received"]), (1, 1))        # piece 1 sold on D+4; piece 3 returns
        self.assertEqual(r["closing"], r["opening"] + r["received"] - r["sold"] - r["out"])

    def test_corrected_auction_result_is_not_counted_as_sold(self):
        """auction_lots.undo_outcome writes "Result corrected" (piece back In Auction) before the new
        Sold / Unsold — the replay must follow it (2026-12-09)."""
        from app.routers import stores_day as sd
        self.db.add(DonationCategory(id=3, code="C3", name="Saree", type="Material", unit="Nos", tracking="Tagged", id_prefix="SAR"))
        plan = {11: [(D + timedelta(1), "Tagged"), (D + timedelta(2), "Put in auction"), (D + timedelta(3), "Sold"),
                     (D + timedelta(3), "Result corrected"), (D + timedelta(3), "Unsold")],          # Sold → corrected to Unsold
                12: [(D + timedelta(1), "Tagged"), (D + timedelta(2), "Put in auction"), (D + timedelta(3), "Unsold"),
                     (D + timedelta(4), "Result corrected"), (D + timedelta(4), "Sold")],            # Unsold → corrected to Sold
                13: [(D - timedelta(3), "Tagged"), (D - timedelta(2), "Put in auction"), (D - timedelta(1), "Sold"),
                     (D + timedelta(1), "Result corrected"), (D + timedelta(1), "Unsold")]}          # sold before the period
        status = {11: "In Store", 12: "Sold", 13: "In Store"}
        for n, evs in plan.items():
            self.db.add(StockItem(id=n, tag_id=f"SAR-{n:05d}", category_id=3, item_name="Saree", location_id=1,
                                  status=status[n], source_type="Manual", est_value=100))
            for d, a in evs:
                self.db.add(StockMovement(item_id=n, action=a, at=at(d)))
        self.db.commit()
        self.assertEqual(rep.next_state("sold", "Result corrected"), "auction")
        self.assertEqual(rep.next_state("store", "Result corrected"), "auction")
        r = next(x for x in rep.stock_report(D, D + timedelta(10), self.db, None)["tagged"] if x["category_id"] == 3)
        # opening 0 (13 was sold), received 2 + 13 back = 3, sold only 12, 11 and 13 in store
        self.assertEqual((r["opening"], r["received"], r["sold"], r["out"], r["closing"], r["in_store"], r["unsold_returned"]),
                         (0, 3, 1, 0, 2, 2, 2))      # unsold: 11 and 13 (12's Unsold was corrected)
        self.assertEqual(r["closing"], r["opening"] + r["received"] - r["sold"] - r["out"])
        d = rep.stock_report_detail(3, D, D + timedelta(10), self.db, None)
        self.assertEqual([x["tag_id"] for x in d["sold"]], ["SAR-00012"])
        # Day Closing on D+3: 11 was sold and corrected the same day → not a sale; only piece 3 (cat 1)
        self.assertEqual(sd.build_day(self.db, D + timedelta(3))["kpis"]["sold"], 1)
        self.assertEqual(sd.build_day(self.db, D + timedelta(4))["kpis"]["sold"], 2)    # 12 + piece 1 (cat 1)

    def test_detail_sections(self):
        d = rep.stock_report_detail(1, D, D + timedelta(10), self.db, None)
        self.assertEqual(d["remaining"], [{"location": "Rack 2", "awaiting_placement": 0, "in_store": 2, "issued": 0, "in_auction": 0, "in_open_sale": 0, "missing": 0, "unsold_before": []}])
        self.assertEqual([(x["tag_id"], x["amount"]) for x in d["sold"]], [("PAN-00001", 700.0)])
        self.assertEqual([x["tag_id"] for x in d["written_off"]], ["PAN-00004"])
        self.assertEqual(sum(x["count"] for x in d["received"]), 3)                 # 3, 4, 5 tagged in the period
        self.status(404, lambda: rep.stock_report_detail(2, D, D, self.db, None))   # Oil is not tagged

    def test_quantity_period(self):
        q = rep.stock_report(D + timedelta(5), D + timedelta(30), self.db, None)["quantity"][0]
        self.assertEqual((q["opening"], q["received"], q["out"], q["closing"]), (15, 10, 3, 22))

    def test_bad_range(self):
        self.status(422, lambda: rep.stock_report(D, D - timedelta(1), self.db, None))

    # ── Filters and the consumables used / written-off split (2026-12-10) ──
    KEYS = ("opening", "received", "sold", "out", "closing", "in_store", "value_in_store", "realised")

    def test_filter_by_item_type(self):
        both = rep.stock_report(D, D + timedelta(10), self.db, None)
        only1 = rep.stock_report(D, D + timedelta(10), self.db, None, category_id=1)
        self.assertEqual(only1["tagged"], both["tagged"])           # same figures, only that item type
        self.assertEqual(only1["quantity"], [])
        only2 = rep.stock_report(D, D + timedelta(10), self.db, None, category_id=2)
        self.assertEqual((only2["tagged"], only2["quantity"]), ([], both["quantity"]))
        self.assertEqual(only2["totals"], {"value_in_store": 0, "realised": 0})

    def test_filter_by_source_splits_the_tagged_figures(self):
        from app.models import ManualStockEntry
        self.db.add(ManualStockEntry(id=1, code="MSE-0001", category_id=1, item_name="Cloth / Vastram", quantity=1,
                                     source="Temple purchase", reason="Bought", status="Verified"))
        self.db.get(StockItem, 3).source_type = "Donation"
        it4 = self.db.get(StockItem, 4)
        it4.manual_entry_id = 1
        self.db.commit()
        rng = (D, D + timedelta(10), self.db, None)
        whole = rep.stock_report(*rng)["tagged"][0]
        rows = {s: rep.stock_report(*rng, source=s)["tagged"] for s in rep.SOURCES}
        pick = lambda r: tuple(r[k] for k in ("opening", "received", "sold", "out", "closing"))
        self.assertEqual(pick(rows["Donated"][0]), (0, 1, 0, 0, 1))         # piece 3
        self.assertEqual(pick(rows["Purchased"][0]), (0, 1, 0, 1, 0))       # piece 4, written off
        self.assertEqual(pick(rows["Opening & other"][0]), (1, 1, 1, 0, 1))  # pieces 1, 2, 5
        for k in self.KEYS:                                                 # the three add up to the whole
            self.assertEqual(sum(r[0][k] for r in rows.values()), whole[k], k)
        d = rep.stock_report_detail(1, *rng, source="Purchased")
        self.assertEqual(([x["tag_id"] for x in d["written_off"]], d["sold"], d["remaining"]), (["PAN-00004"], [], []))
        self.assertIn("source", self.status(422, lambda: rep.stock_report(*rng, source="Gift")))
        self.status(422, lambda: rep.stock_report_detail(1, *rng, source="Gift"))

    def test_filter_by_location_uses_the_shelf_on_the_end_date(self):
        # piece 3 moved to Locker 1 after the period: on the To date it was still on Rack 2
        self.db.get(StockItem, 3).location_id = 2
        self.db.add(StockMovement(item_id=3, action="Moved", detail="Rack 2 → Locker 1", at=at(D + timedelta(20))))
        # piece 6 tagged in the period but placed (Locker 1) only after it: no shelf on the To date
        self.db.add(StockItem(id=6, tag_id="PAN-00006", category_id=1, item_name="Cloth / Vastram", location_id=2,
                              status="In Store", source_type="Manual", est_value=500))
        self.db.add(StockMovement(item_id=6, action="Tagged — awaiting placement", at=at(D + timedelta(2))))
        self.db.add(StockMovement(item_id=6, action="Placed", detail="in Locker 1", at=at(D + timedelta(12))))
        self.db.commit()
        rng = (D, D + timedelta(10), self.db, None)
        whole = rep.stock_report(*rng)["tagged"][0]
        rack = rep.stock_report(*rng, location_id=1)["tagged"][0]
        self.assertEqual((whole["closing"], whole["awaiting_placement"]), (3, 1))
        self.assertEqual((rack["opening"], rack["received"], rack["sold"], rack["out"], rack["closing"], rack["in_store"]),
                         (1, 3, 1, 1, 2, 2))                         # 3 counts on Rack 2; 6 had no shelf
        self.assertEqual(rep.stock_report(*rng, location_id=2)["tagged"], [])
        later = rep.stock_report(D, D + timedelta(25), self.db, None, location_id=2)["tagged"][0]
        self.assertEqual((later["closing"], later["in_store"]), (2, 2))            # 3 (moved) and 6 (placed)
        d = rep.stock_report_detail(1, *rng)
        self.assertEqual([(x["location"], x["in_store"], x["awaiting_placement"]) for x in d["remaining"]],
                         [("Rack 2", 2, 0), ("—", 0, 1)])          # where they were on the To date, not now
        self.assertEqual(rep.stock_report_detail(1, *rng, location_id=2)["remaining"], [])
        self.status(404, lambda: rep.stock_report(*rng, location_id=99))
        self.status(404, lambda: rep.stock_report_detail(1, *rng, location_id=99))

    def test_consumables_used_and_written_off_add_up_to_out(self):
        from app.routers.consumables import COUNT_SHORT, EXPIRED_PURPOSE, PENDING
        rng = (D, D + timedelta(30), self.db, None)
        before = rep.stock_report(*rng)["quantity"][0]
        self.assertEqual((before["out"], before["used"], before["written_off"], before["closing"]), (8, 8, 0, 22))
        self.db.add_all([
            ConsumableUse(code="U4", category_id=2, quantity=2, purpose=EXPIRED_PURPOSE, used_on=D + timedelta(6)),
            ConsumableUse(code="U5", category_id=2, quantity=1, purpose=COUNT_SHORT, used_on=D + timedelta(7)),
            ConsumableUse(code="U6", category_id=2, quantity=4, purpose=COUNT_SHORT, used_on=D + timedelta(7), status=PENDING),
        ])
        self.db.get(DonationCategory, 2).low_stock_level = 20
        self.db.commit()
        q = rep.stock_report(*rng)["quantity"][0]
        # the pending shortage is not counted; the closing is the same formula as before
        self.assertEqual((q["out"], q["used"], q["written_off"], q["closing"]), (11, 8, 3, 19))
        self.assertEqual(q["used"] + q["written_off"], q["out"])
        self.assertEqual(q["closing"], q["opening"] + q["received"] - q["out"])
        self.assertEqual((q["low_stock_level"], q["low"]), (20.0, True))
        self.db.get(DonationCategory, 2).low_stock_level = None
        self.db.commit()
        self.assertFalse(rep.stock_report(*rng)["quantity"][0]["low"])

    def test_consumables_source_filter(self):
        rng = (D, D + timedelta(30), self.db, None)
        whole = rep.stock_report(*rng)["quantity"]
        self.assertEqual(rep.stock_report(*rng, source="Donated")["quantity"], whole)   # whole item's figures
        self.assertEqual(rep.stock_report(*rng, source="Purchased")["quantity"], [])    # nothing bought
        self.assertEqual(rep.stock_report(*rng, location_id=1)["quantity"], whole)     # no location split

    def test_stock_check(self):
        u = login("store1", "Stores Officer")
        exp = rep.expected_pieces(1, self.db, u)["items"]
        self.assertEqual([i["tag_id"] for i in exp], ["PAN-00003"])                # only In Store pieces
        self.status(422, lambda: rep.record_check(rep.CheckIn(location_id=1, found_ids=[1]), self.req, self.db, u))
        self.status(409, lambda: rep.record_check(rep.CheckIn(location_id=2), self.req, self.db, u))   # nothing expected
        self.assertIn("reload", self.status(409, lambda: rep.record_check(
            rep.CheckIn(location_id=1, listed_ids=[3, 5], found_ids=[3]), self.req, self.db, u)))   # list changed
        c = rep.record_check(rep.CheckIn(location_id=1, listed_ids=[3], found_ids=[], notes="Rack emptied?"), self.req, self.db, u)
        self.assertEqual((c["code"], c["expected"], c["found"], c["missing"]), ("CHK-0001", 1, 0, ["PAN-00003"]))
        last = self.db.query(StockMovement).filter(StockMovement.item_id == 3).order_by(StockMovement.id.desc()).first()
        self.assertEqual(last.action, "Missing")
        self.assertIn("MISSING", last.detail)
        self.assertEqual(self.db.get(StockItem, 3).status, "Missing")                 # followed up in Missing Items —
        # nothing is written off automatically
        self.assertEqual(len(rep.list_checks(1, self.db, u)["items"]), 1)
        for other in (login("accounts", "Accountant"), login("counter1", "Counter Staff"), login("committee1", "Committee")):
            self.status(403, lambda: rep.checker(other))
        rep.checker(login("admin", "Administrator"))


if __name__ == "__main__":
    unittest.main()
