"""Stores extras: consumable batches & expiry, and items bought for the temple (Purchase Requests,
Festival Kits and the Valuables Statement were removed on 2026-11-15; Handover on 2026-11-11). Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import (Base, ConsumableUse, Donation, DonationCategory, IssueSlip, ManualStockEntry, MetalRate, Setting,
                        StockItem, StockMovement, StoreLocation, User)
from app.routers import consumables as c, donations as dn, stores as r
from tests.committee_fixture import approver

TODAY = ist_today()


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role, modules="Stores")


class Store(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.officer, self.officer2 = login("store1", "Store Manager"), login("store2", "Store Manager")
        self.committee, self.admin = login("committee1", "Committee"), login("admin", "Administrator")
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Ghee", type="Material", unit="Kg", tracking="Quantity",
                             low_stock_level=10, track_expiry=True),
            DonationCategory(id=2, code="C2", name="Silver", type="Material", unit="Grams", tracking="Tagged",
                             id_prefix="SLV", auctionable=False),
            DonationCategory(id=3, code="C3", name="Gold", type="Material", unit="Grams", tracking="Tagged",
                             id_prefix="GLD", auctionable=False),
            Setting(skey=c.START_KEY, svalue=str(TODAY - timedelta(days=30))),
            StoreLocation(id=1, code="LOC-0001", name="Main Vault", active=True),
        ])
        for u in (self.officer, self.officer2, self.committee, self.admin):
            self.db.add(User(employee_id=u.username, username=u.username, name=u.name, role=u.role, password_hash="x"))
        self.db.commit()
        self.mid = approver(self.db, self.committee)     # the member chosen on an entry without a bill (2026-12-10)

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def ghee(self, qty, days_ago, expiry_in=None, ref=None):
        d = Donation(receipt_no=ref or f"RCPT-{qty}-{days_ago}", donor_name="Ravi", donation_type="Material", fund="Ghee",
                     amount=0, quantity=qty, unit="Kg", mode="-", donated_on=TODAY - timedelta(days=days_ago),
                     expiry_date=(TODAY + timedelta(days=expiry_in)) if expiry_in is not None else None)
        self.db.add(d); self.db.commit()
        return d

    def use(self, qty, days_ago=0, user=None):
        return c.record_use(c.UseIn(category_id=1, quantity=Decimal(str(qty)), purpose="Deepam",
                                    used_on=TODAY - timedelta(days=days_ago)), self.req, self.db, user or self.officer)

    def left(self):
        return {b["ref"]: float(b["left"]) for b in c.batches(self.db, self.db.get(DonationCategory, 1))}


class Expiry(Store):
    def test_uses_take_the_earliest_expiry_first(self):
        self.ghee(10, 20, expiry_in=60, ref="LATE")
        self.ghee(5, 10, expiry_in=3, ref="SOON")
        self.ghee(8, 5, ref="UNDATED")
        out = self.use(7)
        self.assertEqual(self.left(), {"LATE": 8.0, "SOON": 0.0, "UNDATED": 8.0})
        self.assertIn("SOON: 5 Kg", out["slip"]["batch_note"])
        self.assertIn("LATE: 2 Kg", out["slip"]["batch_note"])
        # a use before SOON arrived could only take from LATE
        self.db.query(ConsumableUse).delete(); self.db.commit()
        self.use(4, days_ago=15)
        self.assertEqual(self.left(), {"LATE": 6.0, "SOON": 5.0, "UNDATED": 8.0})

    def test_cancelling_a_use_puts_it_back_and_counts(self):
        self.ghee(10, 20, expiry_in=-2, ref="OLD")
        self.ghee(5, 1, expiry_in=5, ref="NEW")
        n = c.expiry_counts(self.db)
        self.assertEqual((n["total"], n["expired"], n["first"]["name"]), (2, 1, "Ghee"))
        u = self.use(3)                                   # from NEW: an expired batch is never used (2026-12-11)
        self.assertEqual((self.left()["OLD"], self.left()["NEW"]), (10.0, 2.0))
        c.cancel_use(u["id"], r.ReasonIn(reason="Entered twice"), self.req, self.db, self.officer)
        self.assertEqual((self.left()["OLD"], self.left()["NEW"]), (10.0, 5.0))
        rows = c.list_batches("expiring", 30, self.db, self.officer)["items"]
        self.assertEqual([(x["ref"], x["status"]) for x in rows], [("OLD", "Expired"), ("NEW", "Soon")])
        bal = next(i for i in c.balances(self.db, self.officer)["items"] if i["name"] == "Ghee")
        self.assertEqual((bal["next_expiry"]["ref"], bal["expired_left"]), ("OLD", 10.0))

    def test_a_use_skips_expired_batches_and_refuses_expired_stock(self):
        """Client, 2026-12-11: a use takes only stock still within its best-before date; expired stock
        leaves only through "Write off expired"."""
        self.ghee(10, 20, expiry_in=-2, ref="OLD")
        self.ghee(5, 1, expiry_in=50, ref="NEW")
        self.ghee(2, 1, ref="UNDATED")
        out = self.use(4)
        self.assertEqual(self.left(), {"OLD": 10.0, "NEW": 1.0, "UNDATED": 2.0})
        self.assertIn("NEW: 4 Kg", out["slip"]["batch_note"])
        self.assertNotIn("OLD", out["slip"]["batch_note"])
        self.assertTrue(self.db.query(ConsumableUse).one().fresh_only)
        # 3 Kg is still usable (NEW 1 + UNDATED 2) though 13 Kg is in stock
        self.assertIn("Only 3 Kg of Ghee is within its best-before date", self.status(422, lambda: self.use(4)))
        self.use(3)
        self.assertIn("Only expired Ghee is left — write it off first", self.status(422, lambda: self.use(1)))
        # a use back-dated to before OLD expired may still take it
        self.use(2, days_ago=5)
        self.assertEqual(self.left()["OLD"], 8.0)
        # write-off takes the expired batch; nothing usable is touched
        c.write_off_expired(1, c.WriteOffIn(quantity=Decimal("8"), reason="Smells bad, expired"), self.req, self.db, self.officer)
        self.assertEqual(self.left(), {"OLD": 0.0, "NEW": 0.0, "UNDATED": 0.0})

    def test_older_uses_replay_as_before(self):
        """Entries made before the rule (fresh_only False) keep taking the earliest expiry, so past
        balances do not shift."""
        self.ghee(10, 20, expiry_in=-2, ref="OLD")
        self.ghee(5, 1, expiry_in=50, ref="NEW")
        self.db.add(ConsumableUse(code="USE-9001", category_id=1, quantity=Decimal("3"), purpose="Deepam",
                                  used_on=TODAY, status="Active", fresh_only=False))
        self.db.commit()
        self.assertEqual(self.left(), {"OLD": 7.0, "NEW": 5.0})

    def test_a_move_takes_unexpired_stock_first(self):
        self.ghee(10, 20, expiry_in=-2, ref="OLD")
        self.ghee(5, 1, expiry_in=50, ref="NEW")
        self.db.add(StoreLocation(id=2, code="LOC-0002", name="Kitchen", active=True)); self.db.commit()
        c.move_stock(c.MoveIn(category_id=1, quantity=Decimal("4"), to_location_id=2), self.req, self.db, self.officer)
        moved = [b for b in c.batches(self.db, self.db.get(DonationCategory, 1)) if b["location_id"] == 2]
        self.assertEqual([(b["ref"], float(b["left"])) for b in moved], [("NEW", 4.0)])

    def test_write_off_expired(self):
        self.ghee(10, 20, expiry_in=-2, ref="OLD")
        self.ghee(5, 1, expiry_in=50, ref="NEW")
        wo = lambda q, user=None: c.write_off_expired(1, c.WriteOffIn(quantity=Decimal(q), reason="Smells bad, expired"),
                                                      self.req, self.db, user or self.officer)
        self.assertIn("Only 10", self.status(422, lambda: wo("11")))
        out = wo("10")
        self.assertEqual((out["remaining"], self.left()), (5.0, {"OLD": 0.0, "NEW": 5.0}))
        self.assertEqual(self.db.query(ConsumableUse).one().purpose, c.EXPIRED_PURPOSE)
        self.status(409, lambda: wo("1"))
        with self.assertRaises(ValidationError):
            c.WriteOffIn(quantity=1, reason="no")

    def test_set_expiry_later_and_counter_rules(self):
        d = self.ghee(10, 2, ref="R1")
        c.set_expiry("Donation", d.id, c.ExpiryIn(expiry_date=TODAY + timedelta(days=4)), self.req, self.db, self.officer)
        self.assertEqual(c.expiry_counts(self.db)["total"], 1)
        self.status(422, lambda: c.set_expiry("Donation", d.id, c.ExpiryIn(expiry_date=TODAY - timedelta(days=5)),
                                              self.req, self.db, self.officer))
        data = {"fund": "Ghee", "expiry_date": TODAY - timedelta(days=1), "donated_on": TODAY}
        self.status(422, lambda: dn._check_expiry(self.db, dict(data)))
        silver = {"fund": "Silver", "expiry_date": TODAY}
        dn._check_expiry(self.db, silver)
        self.assertIsNone(silver["expiry_date"])                       # tagged goods keep no expiry
        m = r.create_manual(r.ManualIn(category_id=1, quantity=Decimal("4"), source="Old stock in store", reason="Found in store",
                                       expiry_date=TODAY + timedelta(days=9), committee_member_id=self.mid), self.req, self.db, self.officer)
        self.assertEqual(m["expiry_date"], str(TODAY + timedelta(days=9)))


class Bought(Store):
    """Bought from a shop is a Manual Entry since 2026-11-16 (Bought Items merged in). With a bill no.
    it counts at once — the bill is the proof; without a bill a Committee member verifies it."""
    def buy(self, cid=1, qty="10", bill="B-101", shop="Lakshmi Traders", user=None, **kw):
        return r.create_manual(r.ManualIn(category_id=cid, quantity=Decimal(qty), source="Temple purchase", shop_name=shop,
                                          bill_no=bill, bill_date=kw.pop("bill_date", TODAY),
                                          committee_member_id=kw.pop("committee_member_id", self.mid), **kw),
                               self.req, self.db, user or self.officer)

    def test_counts_at_once_with_its_bill(self):
        m = self.buy(bill_amount=Decimal("2400"))
        self.assertEqual((m["status"], m["source"], m["shop_name"], m["bill_no"], m["bill_amount"]),
                         ("Verified", "Temple purchase", "Lakshmi Traders", "B-101", 2400.0))
        ghee = next(i for i in c.balances(self.db, self.officer)["items"] if i["name"] == "Ghee")
        self.assertEqual((ghee["received_purchased"], ghee["remaining"], ghee["purchased_amount"]), (10, 10, 2400.0))

    def test_amount_is_optional_and_never_counter_cash(self):
        m = self.buy()
        self.assertIsNone(m["bill_amount"])
        ghee = next(i for i in c.balances(self.db, self.officer)["items"] if i["name"] == "Ghee")
        self.assertEqual(ghee["purchased_amount"], 0.0)

    def test_tagged_items_need_a_shelf_and_whole_pieces(self):
        self.assertIn("store location", self.status(422, lambda: self.buy(cid=2, qty="2")))
        m = self.buy(cid=2, qty="250.5", location_id=1)                      # silver lamp, grams
        self.assertEqual((m["location_id"], m["status"]), (1, "Verified"))

    def cloth(self):
        self.db.add(DonationCategory(id=5, code="C5", name="Cloth", type="Material", unit="Nos", tracking="Tagged",
                                     id_prefix="CLT", default_value=Decimal("500")))
        self.db.commit()

    def tag(self, mid, rows):
        return r.tag_items(r.TagIn(source_type="Manual", source_id=mid, rows=rows), self.req, self.db, self.officer)

    def test_a_bought_piece_is_valued_from_its_bill(self):
        # QA 2026-12-13, 5-5 (user 2026-12-14): bill ÷ quantity, not the category default (₹500)
        self.cloth()
        m = self.buy(cid=5, qty="10", bill_amount=Decimal("20000"), location_id=1)
        entry = self.db.get(ManualStockEntry, m["id"])
        self.assertEqual(r.piece_value(entry), Decimal("2000"))
        src = r._source_summary(self.db, "Manual", entry, self.db.get(DonationCategory, 5))
        self.assertEqual((src["piece_value"], src["bill_amount"]), (2000.0, 20000.0))
        out = self.tag(m["id"], [r.TagRow(location_id=1, pieces=4), r.TagRow(location_id=1)])
        self.assertEqual([i["est_value"] for i in out["items"]], [8000.0, 2000.0])     # a bundle: its pieces' share

    def test_a_different_value_needs_a_reason(self):
        self.cloth()
        m = self.buy(cid=5, qty="10", bill_amount=Decimal("20000"), location_id=1)
        msg = self.status(422, lambda: self.tag(m["id"], [r.TagRow(location_id=1, est_value=Decimal("1"))]))
        self.assertIn("receipt value ₹2000", msg)
        out = self.tag(m["id"], [r.TagRow(location_id=1, est_value=Decimal("1500"), value_note="Slightly torn at the edge")])
        self.assertEqual(out["items"][0]["est_value"], 1500.0)
        mv = self.db.query(StockMovement).filter(StockMovement.item_id == out["items"][0]["id"]).order_by(StockMovement.id.desc()).first()
        self.assertEqual(mv.detail, "₹1500 instead of ₹2000 (receipt value) — Slightly torn at the edge")
        self.tag(m["id"], [r.TagRow(location_id=1, est_value=Decimal("2000.50"))])     # under ₹1 off: no reason needed

    def test_no_bill_amount_or_weight_keeps_the_old_rule(self):
        self.cloth()
        m = self.buy(cid=5, qty="2", location_id=1)                                   # no amount on the bill
        self.assertIsNone(r.piece_value(self.db.get(ManualStockEntry, m["id"])))
        out = self.tag(m["id"], [r.TagRow(location_id=1, est_value=Decimal("1"))])     # any value, as before
        self.assertEqual(out["items"][0]["est_value"], 1.0)
        out = self.tag(m["id"], [r.TagRow(location_id=1)])                             # blank → category default
        self.assertEqual(out["items"][0]["est_value"], 500.0)
        silver = self.buy(cid=2, qty="250", bill="B-200", bill_amount=Decimal("25000"), location_id=1)
        self.assertIsNone(r.piece_value(self.db.get(ManualStockEntry, silver["id"])))  # grams: never ÷ weight
        old = r.create_manual(r.ManualIn(category_id=5, quantity=Decimal("3"), source="Old stock in store",
                                         reason="Found in back room", location_id=1, committee_member_id=self.mid),
                              self.req, self.db, self.officer)
        self.assertIsNone(r.piece_value(self.db.get(ManualStockEntry, old["id"])))     # not bought: no bill

    def test_same_item_on_the_same_bill_is_refused(self):
        self.buy()
        self.assertIn("already entered", self.status(409, lambda: self.buy(shop="lakshmi traders", bill="b-101")))
        self.buy(cid=2, qty="20", location_id=1)                             # another item on the same bill is fine
        self.buy(bill="B-102")                                                # another bill is fine

    def test_bill_date_and_who(self):
        self.assertIn("future", self.status(422, lambda: self.buy(bill_date=TODAY + timedelta(days=1))))
        # Manual Entries: Store Manager and Administrator only (2026-11-16)
        guard = next(d for rt in r.router.routes if rt.path == "/api/stores/manual" and "POST" in rt.methods
                     for d in rt.dependant.dependencies if d.name == "user").call
        for u in (login("counter1", "Counter Staff"), self.committee, login("acc", "Accountant")):
            self.status(403, lambda: guard(u))
        self.assertIs(guard(self.admin), self.admin)
        self.assertIs(guard(self.officer), self.officer)

    def test_bad_entries_are_refused_on_the_server(self):
        """Form rules (2026-12-09): the server refuses what the screen checks."""
        # a future bill date is refused even without a bill no.
        self.assertIn("future", self.status(422, lambda: self.buy(bill=None, bill_date=TODAY + timedelta(days=1))))
        with self.assertRaises(ValidationError):                               # quantity must be above zero
            self.buy(qty="0")
        self.db.add(DonationCategory(id=4, code="C4", name="Pancha", type="Material", unit="Count", tracking="Tagged", id_prefix="PAN"))
        self.db.commit()
        self.assertIn("whole number", self.status(422, lambda: r.create_manual(r.ManualIn(
            category_id=4, quantity=Decimal("2.5"), source="Old stock in store", reason="Found in back room", location_id=1),
            self.req, self.db, self.officer)))
        self.assertIn("best-before", self.status(422, lambda: self.buy(expiry_date=TODAY - timedelta(days=1))))
        self.assertIn("mobile", self.status(422, lambda: r.create_manual(r.ManualIn(
            category_id=1, quantity=Decimal("3"), source="Old stock in store", reason="Found in back room",
            donor_mobile="12345"), self.req, self.db, self.officer)))
        self.assertEqual(self.db.query(ManualStockEntry).count(), 0)

    def test_bought_without_a_bill_waits_for_the_committee(self):
        m = self.buy(bill=None, shop="Local shop")
        self.assertEqual((m["status"], m["reason"]), ("Pending Verification", "Bought from Local shop"))
        ghee = next(i for i in c.balances(self.db, self.officer)["items"] if i["name"] == "Ghee")
        self.assertEqual(ghee["remaining"], 0)                                   # not until verified
        self.status(403, lambda: r.verify_manual(m["id"], self.req, self.db, login("store1", "Committee")))
        r.verify_manual(m["id"], self.req, self.db, self.committee)
        ghee = next(i for i in c.balances(self.db, self.officer)["items"] if i["name"] == "Ghee")
        self.assertEqual((ghee["remaining"], ghee["received_purchased"]), (10, 10))

    def test_bill_fields_are_dropped_for_other_sources(self):
        m = r.create_manual(r.ManualIn(category_id=1, quantity=Decimal("3"), source="Old stock in store", reason="Found in back room",
                                       bill_no="X-1", shop_name="Shop", committee_member_id=self.mid), self.req, self.db, self.officer)
        self.assertEqual((m["status"], m["bill_no"], m["shop_name"]), ("Pending Verification", None, None))
        self.assertIn("reason", self.status(422, lambda: r.create_manual(
            r.ManualIn(category_id=1, quantity=Decimal("3"), source="Old stock in store"), self.req, self.db, self.officer)))

    def test_register_filters_by_origin(self):
        m = self.buy(cid=2, qty="40", location_id=1)                                   # silver lamp bought, 40 g
        r.tag_items(r.TagIn(source_type="Manual", source_id=m["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("40"))]),
                    self.req, self.db, self.officer)
        old = r.create_manual(r.ManualIn(category_id=2, quantity=Decimal("10"), source="Old stock in store", reason="Found in back room",
                                         location_id=1, committee_member_id=self.mid), self.req, self.db, self.officer)
        r.verify_manual(old["id"], self.req, self.db, self.committee)
        r.tag_items(r.TagIn(source_type="Manual", source_id=old["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("10"))]),
                    self.req, self.db, self.officer)
        L = lambda o="": r.list_items(q="", category_id=None, status="", location_id=None, source_ref="", ids="", page=1, size=50,
                                      db=self.db, user=self.officer, origin=o)["items"]
        self.assertEqual(sorted(i["origin"] for i in L()), ["Bought", "Other"])
        self.assertEqual([i["weight_g"] for i in L("Bought")], [40.0])
        self.assertEqual([i["weight_g"] for i in L("Other")], [10.0])
        self.assertEqual(L("Donated"), [])

    def test_register_in_hand_gone_out_came_from_and_by_item(self):
        """Stock Register (2026-11-16): In hand / Gone out tabs, "Came from" with its proof, By item summary."""
        m = self.buy(cid=2, qty="40", location_id=1, shop="Venkatesa Stores", bill="VS-1")
        r.tag_items(r.TagIn(source_type="Manual", source_id=m["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("25")),
                                                                            r.TagRow(location_id=1, weight_g=Decimal("15"))]),
                    self.req, self.db, self.officer)
        a, b = sorted(self.db.query(r.StockItem).all(), key=lambda i: i.id)
        b.status = "Sold"; self.db.commit()
        L = lambda held="": r.list_items(q="", category_id=None, status="", location_id=None, source_ref="", ids="", page=1,
                                         size=50, db=self.db, user=self.officer, held=held)["items"]
        self.assertEqual([i["tag_id"] for i in L("in")], [a.tag_id])
        self.assertEqual([i["tag_id"] for i in L("out")], [b.tag_id])
        self.assertEqual(len(L()), 2)
        cf = L("in")[0]["came_from"]
        self.assertEqual((cf["kind"], cf["who"], cf["bill"], cf["ref"]), ("Bought", "Venkatesa Stores", "VS-1", m["code"]))
        old = r.create_manual(r.ManualIn(category_id=2, quantity=Decimal("5"), source="Opening balance (physical count)",
                                         reason="Opening count", location_id=1, committee_member_id=self.mid), self.req, self.db, self.officer)
        r.verify_manual(old["id"], self.req, self.db, self.committee)
        r.tag_items(r.TagIn(source_type="Manual", source_id=old["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("5"))]),
                    self.req, self.db, self.officer)
        S = lambda q: [i["tag_id"] for i in r.list_items(q=q, category_id=None, status="", location_id=None, source_ref="", ids="",
                                                         page=1, size=50, db=self.db, user=self.officer)["items"]]
        self.assertEqual(sorted(S("vs-1")), sorted([a.tag_id, b.tag_id]))          # search by bill no.
        self.assertEqual(len(S("venkatesa")), 2)                                     # and by shop
        kinds = sorted(i["came_from"]["kind"] for i in L("in"))
        self.assertEqual(kinds, ["Bought", "Opening stock"])
        row = r.items_by_type(db=self.db, user=self.officer)["items"][0]
        self.assertEqual((row["in_store"], row["in_hand"], row["gone_out"], row["grams_in_hand"], row["weighed"]),
                         (2, 2, 1, 30.0, True))
        self.assertEqual(r.items_by_type(origin="Donated", db=self.db, user=self.officer)["items"], [])

    def test_manual_list_shows_tagging_progress(self):
        """Manual Entries (2026-12-07): a counted entry of a tagged item says how far its tagging got, so
        "Tag items" goes once every piece has an ID; quantity items and entries still waiting show none."""
        m = self.buy(cid=2, qty="40", location_id=1, shop="Venkatesa Stores", bill="VS-1")
        ghee = self.buy(cid=1, qty="5", location_id=1, bill="B-7")
        wait = r.create_manual(r.ManualIn(category_id=3, quantity=Decimal("4"), source="Old stock in store", reason="Found",
                                          location_id=1, committee_member_id=self.mid), self.req, self.db, self.officer)
        row = lambda e: next(x for x in r.list_manual("", self.db, self.officer)["items"] if x["id"] == e["id"])
        self.assertEqual((row(ghee)["tagging"], row(wait)["tagging"]), (None, None))
        self.assertFalse(row(m)["tagging"]["complete"])
        r.tag_items(r.TagIn(source_type="Manual", source_id=m["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("25"))]),
                    self.req, self.db, self.officer)
        self.assertFalse(row(m)["tagging"]["complete"])
        r.tag_items(r.TagIn(source_type="Manual", source_id=m["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("15"))]),
                    self.req, self.db, self.officer)
        self.assertTrue(row(m)["tagging"]["complete"])

    def test_register_counts_follow_the_list_filters(self):
        """Stock Register (2026-12-07): the status chips are counted with the same filters as the list."""
        self.db.add(r.StoreLocation(id=2, code="LOC-0002", name="Rack 2", active=True)); self.db.commit()
        m = self.buy(cid=2, qty="40", location_id=1, shop="Venkatesa Stores", bill="VS-1")
        r.tag_items(r.TagIn(source_type="Manual", source_id=m["id"], rows=[r.TagRow(location_id=1, weight_g=Decimal("25")),
                                                                            r.TagRow(location_id=2, weight_g=Decimal("15"))]),
                    self.req, self.db, self.officer)
        a, b = sorted(self.db.query(r.StockItem).all(), key=lambda i: i.id)
        b.status = "Sold"; self.db.commit()
        S = lambda **kw: {k: v["count"] for k, v in r.summary(db=self.db, user=self.officer, **kw)["by_status"].items() if v["count"]}
        self.assertEqual(S(), {"In Store": 1, "Sold": 1})
        self.assertEqual(S(location_id=2), {"Sold": 1})
        self.assertEqual(S(q=a.tag_id), {"In Store": 1})
        self.assertEqual(S(q="venkatesa"), {"In Store": 1, "Sold": 1})        # shop name, as in the list
        self.assertEqual(S(origin="Donated"), {})
        self.assertEqual(S(origin="Bought"), {"In Store": 1, "Sold": 1})
        self.assertEqual(S(deity_used=True), {})
        self.assertTrue(r.summary(db=self.db, user=self.officer, location_id=2)["balanced"])

    def test_unknown_source_is_refused(self):
        with self.assertRaises(ValidationError):
            r.ManualIn(category_id=1, quantity=Decimal("2"), source="Found on the road", reason="Something")

    def test_manual_list_filters(self):
        mk = lambda cid, src, why, **kw: r.create_manual(r.ManualIn(category_id=cid, quantity=Decimal("2"), source=src, reason=why,
                                                                    committee_member_id=self.mid, **kw), self.req, self.db, self.officer)
        mk(1, "Old stock in store", "Found in back room")
        self.buy(cid=2, qty="2", location_id=1, shop="Lakshmi Traders")
        M = lambda **kw: r.list_manual("", self.db, self.officer, **kw)
        self.assertEqual((M()["total"], len(M(size=1)["items"])), (2, 1))
        self.assertIn("Temple purchase", M()["sources"])
        self.assertEqual([x["item_name"] for x in M(q="lakshmi")["items"]], ["Silver"])
        self.assertEqual(M(category_id=1)["total"], 1)
        self.assertEqual(M(source="Temple purchase")["total"], 1)
        self.assertEqual(M(date_from=TODAY + timedelta(days=1))["total"], 0)


if __name__ == "__main__":
    unittest.main()
