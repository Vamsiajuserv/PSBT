"""Open Sale: only the Committee moves unsold pieces to Open Sale and fixes the price;
Counter Staff / Administrator sell at exactly that price (OSR receipt); unbought pieces stay
in stock; damaged pieces are written off by Counter Staff / Administrator with a reason.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest

from app.helpers import ist_date_of
from datetime import date
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Base, DonationCategory, OpenSale, StockItem, StockMovement, StoreLocation
from app.routers import daily_closing as dc
from app.routers import open_sale as osr
from app.routers import stock_report as rep
from app.routers import stores as st
from tests.committee_fixture import approver

TODAY = ist_today()             # the temple's day, as the server uses (CI runs on UTC)


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role)



def approve_write_off(db, req, item_id, user=None):
    """2026-11-15: a write-off is a request a Committee member approves (never the requester)."""
    from types import SimpleNamespace as _NS
    from app.models import MissingCase
    from app.routers import stores_issue
    case = db.query(MissingCase).filter(MissingCase.stock_item_id == item_id, MissingCase.status == "Write-off requested").one()
    # 2026-12-10: the member chosen on the request approves it — this login is that member
    user = user or _NS(username="committee9", name="Committee9", role="Committee")
    user.committee_member_id = case.committee_member_id
    return stores_issue.approve_lost(case.id, req, db, user)

class OpenSaleTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.counter, self.committee, self.admin = (login("counter1", "Counter Staff"), login("committee1", "Committee"),
                                                    login("admin", "Administrator"))
        self.db.add_all([DonationCategory(id=1, code="C1", name="Cloth / Vastram", type="Material", unit="Nos",
                                          tracking="Tagged", id_prefix="PAN"),
                         StoreLocation(id=1, code="L1", name="Store Room", active=True)])
        for n, unsold in ((1, 1), (2, 2), (3, 0), (4, 1)):
            self.db.add(StockItem(id=n, tag_id=f"PAN-{n:05d}", category_id=1, item_name="Cloth / Vastram", location_id=1,
                                  status="In Store", source_type="Manual", unsold_count=unsold, est_value=500))
            self.db.add(StockMovement(item_id=n, action="Tagged", detail="test"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def item(self, n):
        self.db.expire_all()
        return self.db.get(StockItem, n)

    def move(self, ids, price=200, user=None):
        return osr.move_to_open_sale(osr.MoveIn(piece_ids=ids, price=price), self.req, self.db, user or self.committee)

    def test_only_committee_sets_price(self):
        for u in (self.counter, self.admin, login("accounts", "Accountant")):
            self.status(403, lambda: osr.committee_only(u))
        self.assertIs(osr.committee_only(self.committee), self.committee)
        self.status(403, lambda: osr.seller(self.committee))                         # the committee never sells
        self.assertIs(osr.seller(self.counter), self.counter)
        self.assertIs(osr.seller(self.admin), self.admin)

    def test_back_to_store_and_price_wait_for_a_sale(self):
        """QA 2026-12-13 (4-4): "back to store" / a new price lock the piece like a sale does, so a piece
        sold at the same moment is never also put back in store."""
        from tests.lock_spy import locked_tables
        self.move([1, 2], 200)
        osr.sell(1, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter)
        with locked_tables() as seen:
            self.status(409, lambda: osr.back_to_store(1, self.req, self.db, self.committee))
        self.assertEqual(seen, ["stock_items"])
        with locked_tables() as seen:
            self.status(409, lambda: osr.change_price(1, osr.PriceIn(price=300), self.req, self.db, self.committee))
        self.assertEqual(seen, ["stock_items"])
        self.assertEqual(self.item(1).status, "Sold")

    def test_only_unsold_pieces_in_store(self):
        self.assertIn("unsold", self.status(409, lambda: self.move([3])))           # never auctioned
        self.move([1, 2], 200)
        self.assertEqual((self.item(1).status, float(self.item(1).open_sale_price), self.item(1).open_sale_by),
                         ("In Open Sale", 200.0, "Committee1"))
        self.status(409, lambda: self.move([1]))                                     # already on sale

    def test_sell_at_fixed_price_with_receipt(self):
        self.move([1, 2], 200)
        osr.change_price(2, osr.PriceIn(price=150), self.req, self.db, self.committee)
        s = osr.sell(2, osr.SellIn(buyer_name="Raju", buyer_mobile="9876543210", mode="UPI/QR Code", txn_ref="UTR1234567890"),
                     self.req, self.db, self.counter)
        self.assertTrue(s["receipt_no"].startswith("OSR-"))
        self.assertEqual((s["amount"], s["price_set_by"]), (150.0, "Committee1"))   # the committee's price, not typed
        self.assertEqual((self.item(2).status, float(self.item(2).sold_amount)), ("Sold", 150.0))
        self.status(409, lambda: osr.sell(2, osr.SellIn(buyer_name="X"), self.req, self.db, self.counter))   # sold
        # online needs a UTR under the one rule (6–40 letters / digits, never on two bills) — 2026-11-15
        self.move([4], 300)
        self.assertIn("UTR", self.status(422, lambda: osr.sell(4, osr.SellIn(buyer_name="Raju", mode="UPI/QR Code"), self.req, self.db, self.counter)))
        self.status(422, lambda: osr.sell(4, osr.SellIn(buyer_name="Raju", mode="UPI/QR Code", txn_ref="12"), self.req, self.db, self.counter))
        self.assertIn("OSR-", self.status(409, lambda: osr.sell(4, osr.SellIn(buyer_name="Raju", mode="UPI/QR Code", txn_ref="utr1234567890"),
                                                                 self.req, self.db, self.counter)))
        with self.assertRaises(ValidationError):
            osr.SellIn(buyer_name="  ")
        # a mobile must be 10 digits starting 6–9, as the screen checks (form rules, 2026-12-09)
        for bad in ("12345", "5876543210", "98765432100"):
            with self.assertRaises(ValidationError) as cm:
                osr.SellIn(buyer_name="Raju", buyer_mobile=bad)
            self.assertIn("10-digit mobile", str(cm.exception))
        with self.assertRaises(ValidationError):                       # a bundle: whole pieces, at least 1
            osr.SellIn(buyer_name="Raju", pieces=0)
        # the unbought piece stays on sale at its location
        self.assertEqual((self.item(1).status, self.item(1).location_id), ("In Open Sale", 1))
        acts = [m.action for m in self.db.query(StockMovement).filter(StockMovement.item_id == 2).order_by(StockMovement.id)]
        self.assertEqual(acts, ["Tagged", "Moved to Open Sale", "Open Sale price", "Sold (Open Sale)"])

    def test_repeat_sale_within_seconds_refused(self):
        """Double-clicking Sell must not sell twice (2026-12-09): the same clerk, piece family and buyer
        within REPEAT_SECONDS is refused; another buyer, or after the window, is fine."""
        from datetime import datetime, timedelta, timezone
        self.move([1, 2], 200)
        osr.sell(1, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter)
        self.status(409, lambda: osr.sell(1, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter))   # sold already
        osr.sell(2, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter)       # another piece: allowed
        sale = self.db.query(OpenSale).filter(OpenSale.stock_item_id == 1).one()
        self.assertIsNotNone(sale.sold_at)
        # the guard itself: same piece, same clerk, same buyer just now → 409; else no error
        it = self.item(1)
        body = osr.SellIn(buyer_name="RAJU")
        self.assertIn("just sold", self.status(409, lambda: osr._refuse_repeat(self.db, it, body, self.counter)))
        osr._refuse_repeat(self.db, it, osr.SellIn(buyer_name="Sita"), self.counter)
        osr._refuse_repeat(self.db, it, body, self.admin)
        sale.sold_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=osr.REPEAT_SECONDS + 5)
        self.db.commit()
        osr._refuse_repeat(self.db, it, body, self.counter)

    def test_back_to_store_and_damaged(self):
        self.move([1, 4], 200)
        osr.back_to_store(4, self.req, self.db, self.committee)
        self.assertEqual((self.item(4).status, self.item(4).open_sale_price), ("In Store", None))
        # 2026-11-15: a priced Open Sale piece is never written off from Open Sale (no sale, no money) —
        # the Committee takes it back to the store, then a write-off is asked for and approved
        ask = lambda reason: st.WriteOffIn(reason=reason, committee_member_id=approver(self.db))   # 2026-12-10
        self.assertIn("in Open Sale", self.status(409, lambda: st.write_off(1, ask("Damaged by rain"), self.req, self.db, self.admin)))
        osr.back_to_store(1, self.req, self.db, self.committee)
        st.write_off(1, ask("Damaged by rain"), self.req, self.db, self.admin)
        self.status(409, lambda: osr.sell(1, osr.SellIn(buyer_name="X"), self.req, self.db, self.counter))
        approve_write_off(self.db, self.req, 1, self.committee)
        self.assertEqual(self.item(1).status, "Written Off")
        st.write_off(4, ask("Torn at the border"), self.req, self.db, self.admin)
        self.assertEqual(self.item(4).status, st.WRITEOFF_REQ)

    def test_report_and_daily_closing(self):
        self.move([1, 2], 200)
        osr.sell(1, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter)
        row = rep.stock_report(TODAY, TODAY, self.db, None)["tagged"][0]
        self.assertEqual((row["sold"], row["sold_open_sale"], row["in_open_sale"], row["in_store"], row["closing"], row["realised"]),
                         (1, 1, 1, 2, 3, 200.0))
        self.assertEqual(row["closing"], row["opening"] + row["received"] - row["sold"] - row["out"])
        d = rep.stock_report_detail(1, TODAY, TODAY, self.db, None)
        self.assertEqual([(x["tag_id"], x["auction"], x["buyer"], x["amount"]) for x in d["sold"]], [("PAN-00001", "Open Sale", "Raju", 200.0)])
        self.assertEqual(d["remaining"][0]["in_open_sale"], 1)
        head = next(h for h in dc._modules(self.db, ist_date_of(self.db.query(OpenSale).one().sold_at)) if h["name"] == "Open Sale (Stores)")
        self.assertEqual((head["cash"], head["count"]), (200.0, 1))


    def test_open_sale_piece_stays_at_its_location(self):
        self.move([1])
        # stock check still expects it on the shelf; the location cannot be deactivated under it
        self.assertIn("PAN-00001", [i["tag_id"] for i in rep.expected_pieces(1, self.db, self.counter)["items"]])
        self.assertEqual({l["id"]: l["pieces"] for l in st.list_locations(self.db, self.counter)["items"]}[1], 4)   # 3 in store + 1 on Open Sale
        self.status(409, lambda: st.update_location(1, st.LocationIn(name="Store Room", active=False), self.req, self.db, self.admin))
        self.db.add(StoreLocation(id=2, code="L2", name="Shelf B", active=True)); self.db.commit()
        st.move_item(1, st.MoveIn(location_id=2), self.req, self.db, self.counter)   # moved, still on sale
        self.assertEqual((self.item(1).status, self.item(1).location_id), ("In Open Sale", 2))

    def test_reports_include_open_sale(self):
        from app.routers import reports
        self.move([1, 2], price=200)
        osr.sell(1, osr.SellIn(buyer_name="Raju"), self.req, self.db, self.counter)
        osr.sell(2, osr.SellIn(buyer_name="Sita", mode="UPI/QR Code", txn_ref="UTR000111"), self.req, self.db, self.admin)
        cons = {r["head"]: r for r in reports.generate("Consolidated Summary", TODAY, TODAY, self.db)["rows"]}
        self.assertEqual((cons["Open Sale (Stores)"]["count"], cons["Open Sale (Stores)"]["amount"]), (2, 400.0))
        cash = reports.generate("Daily Cash Collection", TODAY, TODAY, self.db)
        self.assertEqual((cash["total"]["cash"], cash["total"]["online"]), (200.0, 200.0))
        reg = reports.generate("Receipt Register", TODAY, TODAY, self.db)["rows"]
        self.assertEqual(sorted(r["receipt"] for r in reg if r["type"] == "Open Sale (Stores)"), ["OSR-%d-0001" % TODAY.year, "OSR-%d-0002" % TODAY.year])
        self.assertEqual(reports.generate("Monthly Trends", TODAY, TODAY, self.db)["total"]["open_sale"], 400.0)
        modes = {r["mode"]: r["amount"] for r in reports.generate("Payment Mode Analysis", TODAY, TODAY, self.db)["rows"]}
        self.assertEqual((modes["Cash"], modes["Online"]), (200.0, 200.0))


    def test_tracked_only_items_never_auctioned_or_sold(self):
        from datetime import date as _d
        from decimal import Decimal
        from app.routers import auction_lots as al
        from app.routers import donation_master as dm
        self.db.add(DonationCategory(id=2, code="C2", name="Silver", type="Material", unit="Grams",
                                     tracking="Tagged", id_prefix="SLV", auctionable=False))
        self.db.add(StockItem(id=9, tag_id="SLV-00001", category_id=2, item_name="Silver", location_id=1, weight_g=2,
                              status="In Store", source_type="Hundi", unsold_count=1)); self.db.commit()
        self.assertFalse(dm._dict(self.db.get(DonationCategory, 2))["auctionable"])
        self.assertTrue(dm._dict(self.db.get(DonationCategory, 1))["auctionable"])
        # a new tagged category: gold / silver default to tracked only, others to auctionable
        c = DonationCategory(name="Gold Coins", type="Material", unit="Grams"); dm._apply_tracking(c, {"tracking": "Tagged", "id_prefix": "GLC"})
        self.assertIs(c.auctionable, False)
        c = DonationCategory(name="Brass Lamps", type="Material", unit="Nos"); dm._apply_tracking(c, {"tracking": "Tagged", "id_prefix": "BRL"})
        self.assertIs(c.auctionable, True)
        c = DonationCategory(name="Silver Plate", type="Material", unit="Nos"); dm._apply_tracking(c, {"tracking": "Tagged", "id_prefix": "SPL", "auctionable": True})
        self.assertIs(c.auctionable, True)                                           # the admin's choice wins
        self.assertIn("tracked only", self.status(422, lambda: al.create_lot(
            self.db, self.counter, 2, [9], {9: Decimal("100")}, _d.today(), "10:00", None, None)))
        self.status(422, lambda: self.move([9]))
        self.assertEqual(self.item(9).status, "In Store")


if __name__ == "__main__":
    unittest.main()
