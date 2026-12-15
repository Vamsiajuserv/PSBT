"""Lot auctions from stock (2026-12-10): pieces go In Auction, each with its own base price (the lot's base
is the sum) and the committee member who will be present is named — no approval before the auction. The
result per buyer (each buyer's amount ≥ the base of their pieces) waits for that member's approval; only
then sold pieces become Sold and unsold pieces go back to store, and buyers can pay. It can be corrected
until a buyer pays; each buyer pays separately; void returns pieces; re-auction of an approved unsold lot.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Base, CommitteeMember, DailyClosing, DonationCategory, StockItem, StockMovement, StoreLocation
from app.routers import auction_lots as lots
from app.routers import misc as r
from app.routers import stores as st
from app.routers import stock_report as rep
from pydantic import ValidationError
from app.schemas import (DonationVoidIn, AuctionEditIn, AuctionPaymentIn, AuctionReauctionIn, AuctionRejectIn, AuctionResultIn,
                         AuctionStockCreate, LotResultIn)
from tests.officer_fixture import OFFICER_ID, add_officer

TODAY = ist_today()


def login(username, role, member=None):
    return SimpleNamespace(username=username, name=username.title(), role=role, committee_member_id=member)


def stock(ids, base=450, when=TODAY, member=1, category=1, prices=None, officer=OFFICER_ID):
    """The create form: every picked piece with its own base price (one price for all unless `prices`)."""
    prices = prices or {}
    return AuctionStockCreate(officer_id=officer, category_id=category, items=[{"piece_id": i, "base_price": prices.get(i, base)} for i in ids],
                              committee_member_id=member, auction_date=when, start_time="11:59 PM")


class Lots(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        add_officer(self.db)
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.counter, self.committee, self.admin = (login("counter1", "Counter Staff"), login("committee1", "Committee", 1),
                                                    login("admin", "Administrator"))
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Old Member", active=False)])
        self.db.add_all([DonationCategory(id=1, code="C1", name="Cloth / Vastram", type="Material", unit="Nos",
                                          tracking="Tagged", id_prefix="PAN"),
                         DonationCategory(id=2, code="C2", name="Silver", type="Material", unit="Grams",
                                          tracking="Tagged", id_prefix="SLV"),
                         StoreLocation(id=1, code="L1", name="Rack 2", active=True)])
        for n in range(1, 11):
            self.db.add(StockItem(id=n, tag_id=f"PAN-{n:05d}", category_id=1, item_name="Cloth / Vastram",
                                  location_id=1, status="In Store", source_type="Manual", est_value=500))
        self.db.add(StockItem(id=11, tag_id="SLV-00001", category_id=2, item_name="Silver", location_id=1,
                              status="In Store", source_type="Manual"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def create(self, ids=range(1, 11), base=450, when=TODAY, prices=None):
        return lots.create_stock_auction(stock(list(ids), base, when, prices=prices), self.req, self.db, self.counter)

    def approve(self, au, user=None):
        return r.verify_auction(au.id, self.req, self.db, user or self.committee)

    def item(self, n):
        self.db.expire_all()
        return self.db.get(StockItem, n)

    def pid(self, au, *tags):
        return [p.id for p in au.pieces if p.tag_id in tags]

    def result(self, au, lines, user=None, approve=True):
        # every buyer gives a 10-digit mobile (2026-11-15) — a default when the test does not care
        lines = [{**l, "buyer_mobile": l.get("buyer_mobile") or "9000000101"} for l in lines]
        au = lots.record_lot_result(au.id, LotResultIn(lines=lines, bids=5), self.req, self.db, user or self.counter)
        return self.approve(au) if approve else au

    def test_create_puts_pieces_in_auction(self):
        self.status(409, lambda: lots.create_stock_auction(stock([1, 11]), self.req, self.db, self.counter))
        self.status(422, lambda: self.create(ids=[2], when=TODAY - timedelta(days=1)))   # past date
        au = self.create()
        self.assertEqual((au.item, float(au.base_amount), au.from_stock), ("Cloth / Vastram × 10", 4500, True))
        self.assertEqual((self.item(1).status, self.item(1).last_auction_code), ("In Auction", au.code))
        self.status(409, lambda: self.create(ids=[1]))                                   # already in auction
        # single-item endpoints refuse lot auctions
        self.status(409, lambda: r.record_result(au.id, AuctionResultIn(status="Unsold"), self.req, self.db, self.counter))

    def test_full_flow_sold_unsold_and_per_buyer_payment(self):
        au = self.create()
        ravi = self.pid(au, "PAN-00001", "PAN-00002", "PAN-00003", "PAN-00004")
        suresh = self.pid(au, "PAN-00005", "PAN-00006")
        self.assertIn("below the base", self.status(422, lambda: self.result(au, [{"buyer_name": "Ravi", "piece_ids": ravi, "amount": 1000}])))
        self.status(422, lambda: self.result(au, [{"buyer_name": "Ravi", "piece_ids": ravi, "amount": 2000},
                                                  {"buyer_name": "Suresh", "piece_ids": ravi[:1], "amount": 500}]))  # piece twice
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": ravi, "amount": 2001},
                              {"buyer_name": "Suresh", "buyer_mobile": "9030044556", "piece_ids": suresh, "amount": 1000}])
        self.assertEqual((au.status, float(au.current_amount), au.winner, au.verification_status),
                         ("Completed", 3001, "Ravi, Suresh", "Verified"))                 # approved by the member present
        shares = [p.sold_amount for p in au.pieces if p.id in ravi]
        self.assertEqual(sum(shares), Decimal("2001"))                                    # split keeps every paisa
        self.assertEqual((self.item(1).status, float(self.item(1).sold_amount)), ("Sold", 500.25))
        self.assertEqual((self.item(7).status, self.item(7).unsold_count), ("In Store", 1))   # back to store
        acts = [m.action for m in self.db.query(StockMovement).filter(StockMovement.item_id == 7).order_by(StockMovement.id)]
        self.assertEqual(acts, ["Put in auction", "Unsold"])
        self.status(409, lambda: r.verify_auction(au.id, self.req, self.db, self.committee))   # already approved
        # each buyer pays separately
        au = lots.collect_sale_payment(au.id, au.sales[0].id, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)
        self.assertEqual((au.sales[0].payment_status, au.payment_status), ("Paid", "Partially Paid"))
        self.assertTrue(au.sales[0].receipt_no.startswith("AUCR-"))
        self.status(409, lambda: lots.collect_sale_payment(au.id, au.sales[0].id, AuctionPaymentIn(), self.req, self.db, self.counter))
        self.status(403, lambda: lots.a_pay(self.committee))                               # committee never collects
        self.status(409, lambda: r.delete_auction(au.id, self.req, self.db, self.admin))   # locked once anyone paid
        au = lots.collect_sale_payment(au.id, au.sales[1].id, AuctionPaymentIn(mode="UPI/QR Code", txn_ref="UTR123456789012"),
                                       self.req, self.db, self.counter)
        self.assertEqual(au.payment_status, "Paid")
        self.assertNotEqual(au.sales[0].receipt_no, au.sales[1].receipt_no)
        s = st.summary(1, self.db, self.counter)
        self.assertEqual((s["by_status"]["Sold"]["count"], s["by_status"]["In Store"]["count"]), (6, 4))
        self.assertEqual(s["by_status"]["Sold"]["sold_amount"], 3001.0)
        self.assertTrue(s["balanced"])

    # ── two clicks at the same moment (QA 2026-12-13, 4-1 / 4-3) ──
    def test_paid_buyer_is_never_marked_not_paying_and_back(self):
        from tests.lock_spy import locked_tables
        au = self.create(ids=[1, 2])
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001"), "amount": 450},
                              {"buyer_name": "Sita", "piece_ids": self.pid(au, "PAN-00002"), "amount": 450}])
        ravi, sita = au.sales[0].id, au.sales[1].id
        lots.collect_sale_payment(au.id, ravi, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)
        with locked_tables() as seen:
            self.assertIn("already paid", self.status(409, lambda: lots.buyer_did_not_pay(
                au.id, ravi, DonationVoidIn(reason="did not come"), self.req, self.db, self.admin)))
        self.assertEqual(seen[:2], ["auctions", "auction_sales"])            # auction, then the buyer
        lots.buyer_did_not_pay(au.id, sita, DonationVoidIn(reason="did not come"), self.req, self.db, self.admin)
        self.assertIn("not paying", self.status(409, lambda: lots.collect_sale_payment(
            au.id, sita, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)))
        self.assertEqual((self.item(1).status, self.item(2).status), ("Sold", "In Store"))

    def test_every_auction_change_locks_the_row_first(self):
        from tests.lock_spy import locked_tables
        au = self.create(ids=[3])
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00003"), "amount": 450}], approve=False)
        with locked_tables() as seen:
            self.approve(au)
        self.assertEqual(seen[0], "auctions")
        with locked_tables() as seen:                                       # a second approval waits, then is refused
            self.status(409, lambda: self.approve(au))
        self.assertEqual(seen[0], "auctions")
        moves = self.db.query(StockMovement).filter(StockMovement.item_id == 3, StockMovement.action == "Sold").count()
        self.assertEqual(moves, 1)                                          # the outcome is applied once

    def test_buyer_payment_refused_once_today_is_closed(self):
        au = self.create(ids=[1, 2])
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": [p.id for p in au.pieces], "amount": 1000}])
        self.db.add(DailyClosing(closing_date=ist_today(), total_amount=0, cash_amount=0, upi_amount=0, status="Closed"))
        self.db.commit()
        self.assertIn("closed", self.status(409, lambda: lots.collect_sale_payment(
            au.id, au.sales[0].id, AuctionPaymentIn(), self.req, self.db, self.counter)))
        self.assertEqual(au.sales[0].payment_status, "Pending")

    def test_result_form_items_first_rules(self):
        """Record Result (2026-12-10): each buyer's items are ticked first — a buyer with no items is refused,
        the amount must cover the base of the ticked items only, and items nobody ticked stay unsold."""
        au = self.create(ids=[1, 2, 3, 4], prices={1: 300, 2: 700, 3: 450, 4: 450})
        one, two = self.pid(au, "PAN-00001"), self.pid(au, "PAN-00002")
        # a buyer with no items ticked: refused before it reaches the router
        with self.assertRaises(ValidationError):
            LotResultIn(lines=[{"buyer_name": "Ravi", "buyer_mobile": "9000000101", "piece_ids": [], "amount": 500}])
        # the amount is checked against the base of the ticked items only (₹300 + ₹700)
        msg = self.status(422, lambda: self.result(au, [{"buyer_name": "Ravi", "piece_ids": one + two, "amount": 999}]))
        self.assertIn("below the base of ₹1,000", msg)
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": one + two, "amount": 1000}], approve=False)
        # the two pieces nobody ticked are unsold; nothing moves until approval
        self.assertEqual(sorted(p.tag_id for p in au.pieces if p.result == "Unsold"), ["PAN-00003", "PAN-00004"])
        self.assertEqual((self.item(3).status, self.item(1).status), ("In Auction", "In Auction"))
        self.approve(au)
        self.assertEqual((self.item(1).status, self.item(2).status, self.item(3).status, self.item(4).status),
                         ("Sold", "Sold", "In Store", "In Store"))

    def test_each_piece_has_its_own_base_price_and_the_lot_base_is_the_sum(self):
        for bad in (0, -5):
            with self.assertRaises(ValidationError):
                stock([1, 2], prices={2: bad})
        au = self.create(ids=[1, 2, 3], prices={1: 300, 2: 700, 3: 1000})
        self.assertEqual(sorted((p.tag_id, float(p.base_price)) for p in au.pieces),
                         [("PAN-00001", 300), ("PAN-00002", 700), ("PAN-00003", 1000)])
        self.assertEqual((float(au.base_amount), au.approval_status, au.committee_member_id), (2000, "Approved", 1))
        p1, p2, p3 = (self.pid(au, t)[0] for t in ("PAN-00001", "PAN-00002", "PAN-00003"))
        # each buyer is checked against the base of the pieces they bought
        self.assertIn("below the base of ₹1,700", self.status(422, lambda: self.result(
            au, [{"buyer_name": "Ravi", "piece_ids": [p2, p3], "amount": 1600}])))
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": [p2, p3], "amount": 1700},
                              {"buyer_name": "Sita", "piece_ids": [p1], "amount": 300}], approve=False)
        self.assertEqual((au.status, float(au.current_amount)), ("Completed", 2000))

    def test_create_needs_an_active_member_and_a_date_today_or_later(self):
        for member, words in ((None, "committee member"), (99, "from the list"), (2, "not active")):
            self.assertIn(words, self.status(422, lambda: lots.create_stock_auction(stock([1], member=member), self.req,
                                                                                    self.db, self.counter)))
        self.assertIn("past", self.status(422, lambda: self.create(ids=[1], when=TODAY - timedelta(days=1))))
        self.assertEqual(self.item(1).status, "In Store")                                 # nothing taken
        au = self.create(ids=[1], when=TODAY + timedelta(days=1))
        self.assertEqual(r.AuctionOut.model_validate(au).committee_member_name, "Rao Garu")

    def test_stock_moves_only_when_the_result_is_approved(self):
        au = self.create(ids=[1, 2, 3])
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001"), "amount": 500}], approve=False)
        self.assertEqual((au.status, au.verification_status), ("Completed", "Pending"))
        self.assertEqual([self.item(n).status for n in (1, 2, 3)], ["In Auction"] * 3)    # nothing moved yet
        self.assertEqual([self.item(n).unsold_count for n in (2, 3)], [0, 0])
        # no payment, no receipt until approved
        self.assertIn("waiting for approval by Rao Garu", self.status(409, lambda: lots.collect_sale_payment(
            au.id, au.sales[0].id, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)))
        self.assertIsNone(au.sales[0].receipt_no)
        # a correction before approval stays pending and still moves nothing
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001", "PAN-00002"), "amount": 900}],
                         approve=False)
        self.assertEqual((au.verification_status, [self.item(n).status for n in (1, 2, 3)]), ("Pending", ["In Auction"] * 3))
        # rejected: still nothing moves; corrected → pending again
        au = r.reject_auction(au.id, AuctionRejectIn(reason="Ravi took only one"), self.req, self.db, self.committee)
        self.assertEqual([self.item(n).status for n in (1, 2, 3)], ["In Auction"] * 3)
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001"), "amount": 500}], approve=False)
        self.assertEqual(au.verification_status, "Pending")
        self.status(403, lambda: self.approve(au, user=login("committee2", "Committee", 2)))   # not the member present
        au = self.approve(au)
        self.assertEqual([self.item(n).status for n in (1, 2, 3)], ["Sold", "In Store", "In Store"])
        self.assertEqual([self.item(n).unsold_count for n in (2, 3)], [1, 1])
        acts = [m.action for m in self.db.query(StockMovement).filter(StockMovement.item_id == 2).order_by(StockMovement.id)]
        self.assertEqual(acts, ["Put in auction", "Unsold"])
        au = lots.collect_sale_payment(au.id, au.sales[0].id, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)
        self.assertTrue(au.sales[0].receipt_no.startswith("AUCR-"))

    def test_create_and_reauction_need_an_active_officer(self):
        """The officer who receives the items and conducts the auction (2026-12-11): required, an active
        officer from the list (Officer users, 2026-12-12); recorded by id and name. Nothing is taken from the store when refused."""
        add_officer(self.db, 9002, name="Retired Officer", active=False)
        for officer, words in ((None, "officer who will conduct"), (99, "Choose the officer from the list"), (9002, "switched off")):
            self.assertIn(words, self.status(422, lambda: lots.create_stock_auction(stock([1], officer=officer), self.req,
                                                                                     self.db, self.counter)))
        self.assertEqual(self.item(1).status, "In Store")
        au = self.create(ids=[1, 2])
        self.assertEqual((au.officer_id, au.officer), (OFFICER_ID, "Officer Rao"))
        self.assertIn("officer: Officer Rao", au.history)
        au = self.result(au, [])                                                          # unsold, approved
        no_officer = AuctionReauctionIn(auction_date=TODAY, start_time="11:59 PM", committee_member_id=1)
        self.assertIn("officer who will conduct", self.status(422, lambda: r.reauction(au.id, no_officer, self.req,
                                                                                       self.db, self.counter)))
        new = r.reauction(au.id, AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM",
                                                    committee_member_id=1), self.req, self.db, self.counter)
        self.assertEqual((new.officer_id, new.officer), (OFFICER_ID, "Officer Rao"))
        self.assertEqual([x["name"] for x in r.auction_officers(db=self.db, user=self.counter)["items"]], ["Officer Rao"])

    def test_unapproved_unsold_lot_cannot_be_re_auctioned(self):
        au = self.result(self.create(ids=[1, 2]), [], approve=False)
        again = AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", committee_member_id=1)
        self.assertIn("waiting for approval", self.status(409, lambda: r.reauction(au.id, again, self.req, self.db, self.counter)))
        self.assertEqual([self.item(n).status for n in (1, 2)], ["In Auction"] * 2)
        self.approve(au)
        new = r.reauction(au.id, again, self.req, self.db, self.counter)
        self.assertEqual((len(new.pieces), new.committee_member_id), (2, 1))

    def test_correct_a_result_before_payment(self):
        au = self.create(ids=[1, 2])
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": [au.pieces[0].id], "amount": 900}])
        self.assertEqual((self.item(1).status, self.item(2).status, self.item(2).unsold_count), ("Sold", "In Store", 1))
        # corrected after approval: the approved outcome is undone and it waits for the member again
        au = self.result(au, [{"buyer_name": "Ramesh", "piece_ids": [p.id for p in au.pieces], "amount": 900}], approve=False)
        self.assertEqual((au.verification_status, self.item(1).status, self.item(2).status, self.item(2).unsold_count),
                         ("Pending", "In Auction", "In Auction", 0))
        au = self.approve(au)
        self.assertEqual((au.verification_status, len(au.sales), au.sales[0].buyer_name), ("Verified", 1, "Ramesh"))
        self.assertEqual((self.item(1).status, self.item(2).status, self.item(2).unsold_count), ("Sold", "Sold", 0))
        au = lots.collect_sale_payment(au.id, au.sales[0].id, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)
        self.status(409, lambda: self.result(au, []))                                   # paid: locked

    # ── AUD-4.01 (2026-12-15): an approved result is never corrected once a piece has moved on ──
    def unsold_then(self, ids=(1, 2)):
        au = self.create(ids=list(ids))
        return self.result(au, [])                                   # approved Unsold: pieces back In Store

    def correct_to_sold(self, au, user=None):
        return self.result(au, [{"buyer_name": "Buyer C", "piece_ids": [au.pieces[0].id], "amount": 450}],
                           user=user, approve=False)

    def test_correction_refused_after_open_sale_move_and_sale(self):
        from app.routers import open_sale as os_
        au = self.unsold_then()
        os_.move_to_open_sale(os_.MoveIn(piece_ids=[1], price=150), self.req, self.db, self.committee)
        self.assertIn("PAN-00001 has left this auction (it is now In Open Sale)", self.status(409, lambda: self.correct_to_sold(au)))
        os_.sell(1, os_.SellIn(buyer_name="Walk-in"), self.req, self.db, self.counter)
        detail = self.status(409, lambda: self.correct_to_sold(au))
        self.assertIn("it was sold in Open Sale", detail)
        self.assertEqual((self.item(1).status, len(self.db.get(type(au), au.id).sales)), ("Sold", 0))   # one sale only

    def test_correction_refused_after_a_new_lot_or_a_write_off(self):
        au = self.unsold_then()
        self.create(ids=[1])                                           # piece 1 picked into a new lot
        self.assertIn("it is now in AUC-", self.status(409, lambda: self.correct_to_sold(au)))
        au2 = self.unsold_then(ids=[3, 4])
        st.write_off(3, st.WriteOffIn(reason="Torn by rats", committee_member_id=1), self.req, self.db, self.admin)
        self.assertIn("PAN-00003 has left this auction", self.status(409, lambda: self.correct_to_sold(au2)))

    def test_correction_still_allowed_while_every_piece_is_on_the_shelf(self):
        au = self.unsold_then()
        au = self.correct_to_sold(au)
        self.assertEqual((au.verification_status, self.item(1).status, self.item(2).status), ("Pending", "In Auction", "In Auction"))
        au = self.approve(au)
        self.assertEqual((self.item(1).status, self.item(2).status), ("Sold", "In Store"))

    def test_approval_refuses_a_piece_no_longer_in_the_auction(self):
        au = self.create(ids=[1, 2])
        au = self.result(au, [], approve=False)
        item = self.item(1); item.status = "In Store"; self.db.commit()     # moved by some other path
        self.assertIn("PAN-00001 is no longer in this auction", self.status(409, lambda: self.approve(au)))

    def test_unsold_lot_then_reauction(self):
        au = self.create(ids=[1, 2, 3])
        au = self.result(au, [])
        self.assertEqual(au.status, "Unsold")
        self.assertEqual([self.item(n).status for n in (1, 2, 3)], ["In Store"] * 3)
        un = st.unsold_items(None, self.db, self.counter)["items"]
        self.assertEqual([(x["tag_id"], x["unsold_count"], x["last_base_price"], x["last_auction_code"]) for x in un],
                         [(f"PAN-0000{n}", 1, 450.0, au.code) for n in (1, 2, 3)])
        self.assertEqual(st.unsold_count(self.db, self.counter)["total"], 3)
        self.assertEqual(st.unsold_items(2, self.db, self.counter)["items"], [])      # other item type
        self.assertIn("past", self.status(422, lambda: r.reauction(au.id, AuctionReauctionIn(officer_id=OFFICER_ID, 
            auction_date=TODAY - timedelta(days=1), start_time="11:59 PM", committee_member_id=1), self.req, self.db, self.counter)))
        new = r.reauction(au.id, AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", base_amount=300,
                                                    committee_member_id=1), self.req, self.db, self.counter)
        self.assertEqual((new.from_stock, new.reauction_of, len(new.pieces), float(new.pieces[0].base_price)),
                         (True, au.code, 3, 300))
        self.assertEqual((new.approval_status, float(new.base_amount)), ("Approved", 900))   # no approval before it
        self.assertEqual((self.item(1).status, self.item(1).last_auction_code, self.item(1).unsold_count),
                         ("In Auction", new.code, 1))
        self.assertEqual(st.unsold_count(self.db, self.counter)["total"], 0)          # in auction again: off the list

    def test_void_returns_pieces_and_edit_limits(self):
        au = self.create(ids=[1, 2])
        self.status(422, lambda: r.edit_auction(au.id, AuctionEditIn(base_amount=100, reason="Lower the base"),
                                                self.req, self.db, self.admin))
        r.edit_auction(au.id, AuctionEditIn(description="Silk border panchas", reason="Add description"),
                       self.req, self.db, self.admin)
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": [au.pieces[0].id], "amount": 450}])
        self.assertEqual((self.item(1).status, self.item(2).status), ("Sold", "In Store"))
        r.delete_auction(au.id, self.req, self.db, self.admin)        # approved but unpaid: still voidable
        self.assertEqual((self.item(1).status, self.item(1).sold_amount), ("In Store", None))

    def test_reauction_skips_pieces_no_longer_in_store_and_search_by_piece(self):
        au = self.create(ids=[1, 2, 3])
        self.result(au, [])
        st.write_off(2, st.WriteOffIn(reason="Torn by rats", committee_member_id=1), self.req, self.db, self.admin)
        new = r.reauction(au.id, AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", committee_member_id=1),
                          self.req, self.db, self.counter)
        self.assertEqual([float(p.base_price) for p in new.pieces], [450, 450])          # each keeps its earlier base
        self.assertEqual(sorted(p.tag_id for p in new.pieces), ["PAN-00001", "PAN-00003"])
        found = r.list_auctions(q="PAN-00003", db=self.db, user=self.counter)
        self.assertEqual(sorted(a["code"] for a in found["items"]), sorted([au.code, new.code]))

    def test_report_shows_auctions_buyers_and_unsold(self):
        for n in range(1, 11):   # the report reads piece history; give each piece its "Tagged" line
            self.db.add(StockMovement(item_id=n, action="Tagged", detail="test"))
        self.db.commit()
        au = self.create(ids=[1, 2, 3])
        row = rep.stock_report(TODAY, TODAY, self.db, None)["tagged"][0]
        self.assertEqual((row["in_auction"], row["in_store"], row["closing"]), (3, 7, 10))
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001"), "amount": 1000}])
        lots.collect_sale_payment(au.id, au.sales[0].id, AuctionPaymentIn(mode="Cash"), self.req, self.db, self.counter)
        row = rep.stock_report(TODAY, TODAY, self.db, None)["tagged"][0]
        self.assertEqual((row["sold"], row["unsold_returned"], row["in_auction"], row["closing"], row["realised"]),
                         (1, 2, 0, 9, 1000.0))
        d = rep.stock_report_detail(1, TODAY, TODAY, self.db, None)
        s = d["sold"][0]
        self.assertEqual((s["tag_id"], s["auction"], s["buyer"], s["amount"], s["payment"], s["payment_mode"]),
                         ("PAN-00001", au.code, "Ravi", 1000.0, "Paid", "Cash"))
        self.assertTrue(s["receipt_no"].startswith("AUCR-"))
        a = d["auctions"][0]
        self.assertEqual((a["code"], a["pieces"], a["sold"], a["unsold"], a["amount"], a["paid"]), (au.code, 3, 1, 2, 1000.0, "1/1"))
        self.assertEqual(d["remaining"][0]["unsold_before"], ["PAN-00002 (×1)", "PAN-00003 (×1)"])

    # ── QA 2026-12-13 group L ──
    def test_buyer_amount_split_in_proportion_to_each_base(self):
        """4-13: ₹333.33 for a base-100 and a base-150 piece is 133.33 / 200.00, not 166.66 / 166.67."""
        au = self.create(ids=[1, 2], prices={1: 100, 2: 150})
        au = self.result(au, [{"buyer_name": "Ravi", "piece_ids": self.pid(au, "PAN-00001", "PAN-00002"), "amount": "333.33"}])
        got = {p.tag_id: p.sold_amount for p in au.pieces}
        self.assertEqual(got, {"PAN-00001": Decimal("133.33"), "PAN-00002": Decimal("200.00")})
        self.assertEqual(sum(got.values()), Decimal("333.33"))                          # every paisa kept
        self.assertEqual(float(self.item(2).sold_amount), 200.0)
        # the movement and history keep the paise (4-15)
        moves = [m.detail for m in self.db.query(StockMovement).filter(StockMovement.item_id == 1, StockMovement.action == "Sold")]
        self.assertTrue(any("₹133.33" in d for d in moves), moves)
        self.assertIn("for \\u20b9333.33", au.history)                                  # JSON-escaped ₹

    def test_split_by_base_helper(self):
        P = lambda b: SimpleNamespace(base_price=b)
        self.assertEqual(lots.split_by_base(Decimal("100"), [P(1), P(1), P(1)]),
                         [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")])
        self.assertEqual(lots.split_by_base(Decimal("600"), [P(100), P(500)]), [Decimal("100.00"), Decimal("500.00")])
        self.assertEqual(lots.split_by_base(Decimal("10"), [P(0), P(0)]), [Decimal("5.00"), Decimal("5.00")])   # no base: equal
        self.assertEqual(lots.split_by_base(Decimal("10"), []), [])

    def test_money_text_keeps_paise_and_indian_grouping(self):
        """4-15: history / audit / movement text never rounds to whole rupees."""
        from app.helpers import inr_text
        self.assertEqual([inr_text(633.33), inr_text(150000), inr_text("166.665"), inr_text(None), inr_text(-12.5)],
                         ["₹633.33", "₹1,50,000", "₹166.67", "₹0", "-₹12.50"])
        self.assertEqual((lots._inr(Decimal("633.33")), r._inr(120)), ("₹633.33", "₹120"))

    def test_base_price_and_amount_have_at_most_two_decimals(self):
        """4-16: 100.555 used to be stored as 100.56."""
        with self.assertRaises(ValidationError) as cm:
            stock([1], base="100.555")
        self.assertIn("at most 2 digits", str(cm.exception))
        stock([1], base="100.55")                                                        # two decimals: fine
        with self.assertRaises(ValidationError):
            LotResultIn(lines=[{"buyer_name": "Ravi", "buyer_mobile": "9000000101", "piece_ids": [1], "amount": "450.001"}])
        from app.routers import open_sale as osr
        with self.assertRaises(ValidationError):
            osr.MoveIn(piece_ids=[1], price="10.555")
        with self.assertRaises(ValidationError):
            osr.PriceIn(price="10.555")
        self.assertEqual(osr.PriceIn(price="10.55").price, Decimal("10.55"))

    def test_all_list_leaves_out_voided_auctions_like_the_all_count(self):
        """4-17: a voided auction showed in "All" with its winner and amount; the All chip (stats.total) did not count it."""
        keep, gone = self.create(ids=[1]), self.create(ids=[2])
        r.delete_auction(gone.id, self.req, self.db, self.admin)
        listed = r.list_auctions(db=self.db, user=self.admin)
        self.assertEqual([a["code"] for a in listed["items"]], [keep.code])
        self.assertEqual(listed["total"], r.auction_stats(self.db, self.admin)["total"])
        voided = r.list_auctions(status="Void", db=self.db, user=self.admin)              # still findable on purpose
        self.assertEqual([a["code"] for a in voided["items"]], [gone.code])


if __name__ == "__main__":
    unittest.main()
