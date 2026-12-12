"""Stock Register clean-up (2026-12-12): "Count by item type" takes the same filters as the list of pieces
(search, item type, location, source, used for the deity), and the consumable History / item history say who
did it by name, not by login. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from decimal import Decimal

from app.helpers import ist_today
from app.models import StockItem, StoreLocation
from app.routers import consumables as c, stores as r
from tests.test_store_extras import Store


class CountByItemType(Store):
    def setUp(self):
        super().setUp()
        self.db.add(StoreLocation(id=2, code="LOC-0002", name="Side Room", active=True)); self.db.commit()
        silver = r.create_manual(r.ManualIn(category_id=2, quantity=Decimal("30"), source="Temple purchase", shop_name="Venkatesa Stores",
                                            bill_no="VS-9", bill_date=ist_today(), location_id=1,
                                            committee_member_id=self.mid), self.req, self.db, self.officer)
        r.tag_items(r.TagIn(source_type="Manual", source_id=silver["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("20")),
                                                                                 r.TagRow(location_id=2, weight_g=Decimal("10"))]),
                    self.req, self.db, self.officer)
        old = r.create_manual(r.ManualIn(category_id=3, quantity=Decimal("5"), source="Old stock in store", reason="Found in back room",
                                         location_id=1, committee_member_id=self.mid), self.req, self.db, self.officer)
        r.verify_manual(old["id"], self.req, self.db, self.committee)
        r.tag_items(r.TagIn(source_type="Manual", source_id=old["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("5"))]),
                    self.req, self.db, self.officer)
        self.slv = sorted(self.db.query(StockItem).filter(StockItem.category_id == 2).all(), key=lambda i: i.id)
        self.slv[0].deity_used = True
        self.db.commit()

    def by(self, **kw):
        return {x["name"]: x["in_hand"] for x in r.items_by_type(db=self.db, user=self.officer, **kw)["items"]}

    def test_no_filter_counts_every_type(self):
        self.assertEqual(self.by(), {"Silver": 2, "Gold": 1})

    def test_item_type_filter(self):
        self.assertEqual(self.by(category_id=3), {"Gold": 1})

    def test_location_and_source_filters(self):
        self.assertEqual(self.by(location_id=2), {"Silver": 1})
        self.assertEqual(self.by(origin="Bought"), {"Silver": 2})
        self.assertEqual(self.by(origin="Other"), {"Gold": 1})
        self.assertEqual(self.by(origin="Donated"), {})

    def test_used_for_the_deity_filter(self):
        self.assertEqual(self.by(deity_used=True), {"Silver": 1})
        self.assertEqual(self.by(deity_used=False), {"Silver": 1, "Gold": 1})

    def test_search_matches_the_list_of_pieces(self):
        """The same search as the list: a piece's ID, the bill no., the shop."""
        self.assertEqual(self.by(q=self.slv[1].tag_id), {"Silver": 1})
        self.assertEqual(self.by(q="vs-9"), {"Silver": 2})
        self.assertEqual(self.by(q="nothing-like-this"), {})
        listed = r.list_items(q="vs-9", category_id=None, status="", location_id=None, source_ref="", ids="", page=1, size=50,
                              db=self.db, user=self.officer)["total"]
        self.assertEqual(listed, sum(self.by(q="vs-9").values()))

    def test_counter_staff_may_read_it(self):
        counter = type(self.officer)(username="counter1", name="Counter1", role="Counter Staff", modules="Stores")
        self.assertEqual({x["name"] for x in r.items_by_type(db=self.db, user=counter, category_id=2)["items"]}, {"Silver"})


class HistoryByName(Store):
    def test_history_and_item_history_show_the_persons_name(self):
        self.ghee(10, 3)
        self.use(2)
        rows = c.history(db=self.db, user=self.officer)["items"]
        use = next(e for e in rows if e["what"] == "Used")
        self.assertEqual((use["by"], use["by_name"]), ("store1", "Store1"))
        led = c.ledger(1, db=self.db, user=self.officer)["entries"]
        self.assertEqual(next(e for e in led if e["kind"] == "Use")["by_name"], "Store1")

    def test_a_login_that_is_not_a_user_is_shown_as_it_is(self):
        self.ghee(10, 3)
        rows = c.history(db=self.db, user=self.officer)["items"]
        self.assertTrue(all(e["by_name"] == e["by"] for e in rows if e["by"] not in ("store1", "store2", "committee1", "admin")))

    def test_search_finds_the_persons_name(self):
        self.ghee(10, 3)
        self.use(2)
        self.use(1, user=self.officer2)
        found = c.history(db=self.db, user=self.officer, q="Store2")["items"]
        self.assertEqual([(e["what"], e["by"]) for e in found], [("Used", "store2")])


class SoldThrough(CountByItemType):
    """A sold piece says which sale sold it (2026-12-12): one left unsold at an auction and then sold in
    Open Sale still carries that auction's code — the register said "Sold in AUC-…" for it."""
    def test_open_sale_and_auction_sales_are_told_apart(self):
        from app.models import OpenSale
        a, b = self.slv
        a.status, a.last_auction_code, a.sold_amount = "Sold", "AUC-2026-0001", 900
        b.status, b.last_auction_code, b.unsold_count, b.sold_amount = "Sold", "AUC-2026-0001", 1, 400
        self.db.add(OpenSale(receipt_no="OSR-2026-0007", stock_item_id=b.id, tag_id=b.tag_id, item_name="Silver",
                             buyer_name="Ravi", amount=400, payment_mode="Cash"))
        self.db.commit()
        rows = {x["tag_id"]: x for x in r.list_items(q="", category_id=None, status="Sold", location_id=None, source_ref="", ids="",
                                                     page=1, size=50, db=self.db, user=self.officer)["items"]}
        self.assertEqual((rows[a.tag_id]["sold_via"], rows[a.tag_id]["open_sale_receipt"]), ("Auction", None))
        self.assertEqual((rows[b.tag_id]["sold_via"], rows[b.tag_id]["open_sale_receipt"]), ("Open Sale", "OSR-2026-0007"))

    def test_pieces_not_sold_have_no_sale(self):
        rows = r.list_items(q="", category_id=None, status="", location_id=None, source_ref="", ids="", page=1, size=50,
                            db=self.db, user=self.officer)["items"]
        self.assertTrue(rows and all("sold_via" not in x for x in rows))


class BatchText(unittest.TestCase):
    """The batch a use was taken from, in plain words (Stock Reports, item history, the slip): the stored note
    "Taken from MSE-0002 1 (best before 2026-10-23)" had no unit and a raw date."""
    def test_one_lot_with_a_date(self):
        self.assertEqual(c.batch_text("Taken from MSE-0002 1 (best before 2026-10-23)", "Liters"),
                         "MSE-0002: 1 Liters, best before 23 Oct 2026")

    def test_several_lots_and_no_date(self):
        self.assertEqual(c.batch_text("Taken from SOON 5 (best before 2026-12-15), LATE 2", "Kg"),
                         "SOON: 5 Kg, best before 15 Dec 2026; LATE: 2 Kg")

    def test_no_note_and_an_odd_note(self):
        self.assertEqual(c.batch_text(None, "Kg"), "-")
        self.assertEqual(c.batch_text("kept aside by hand", "Kg"), "kept aside by hand")   # shown as it is

    def test_item_history_shows_it(self):
        st = Store(); st.setUp(); self.addCleanup(st.tearDown)
        st.ghee(10, 3, expiry_in=5, ref="LOT1")
        st.use(2)
        led = c.ledger(1, db=st.db, user=st.officer)["entries"]
        use = next(e for e in led if e["kind"] == "Use")
        self.assertIn("Taken from LOT1: 2 Kg, best before", use["detail"])


if __name__ == "__main__":
    unittest.main()
