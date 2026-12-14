"""QA 2026-12-13 group H — approvals and stores rules. Run from backend/:
    python -m unittest discover -s tests -t .

Consumables:
  6-1  a write-off (expired stock, an approved count shortage) is cancelled only by the Administrator
  6-2  only an ACTIVE use can be cancelled (a pending / rejected shortage stays the committee's)
  6-6  a lot split by a move is one lot in "Next expiry" and "Expiring soon"
  6-7  stock found in a count is "Found in count", not "Opening stock"
  6-13 the counting start date says when it can no longer change
Tagged pieces:
  5-2  a lower gold / silver weight approved later does not send its receipt back to "To tag"
  5-3  a piece with a weight change waiting cannot be issued (and one already out can still come back)
  5-7  an emptied bundle is not in Unsold Items
  5-8  an emptied bundle cannot be moved
  5-12 a bundle line partly kept shows its kept pieces; "Returned today" leaves them out
  5-14 Store Locations gives the shelf count split by status (each opens the register on exactly those)
"""
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app import stock_reports as srs
from app.migrate import backfill_tagged_weight
from app.models import (ConsumableUse, ManualStockEntry, MissingCase, Setting, StockItem, StockMovement,
                        StoreLocation)
from app.routers import consumables as c
from app.routers import stores as r
from app.routers import stores_issue as si
from tests import test_consumables as tc
from tests import test_stores as ts
from tests.committee_fixture import approver

TODAY = tc.TODAY
STORE_MGR = SimpleNamespace(username="store1", name="Store1", role="Store Manager")


# ── Consumables ──────────────────────────────────────────────────────────────
class ConsumableRules(unittest.TestCase):
    setUp, tearDown, status, use, oil = (tc.Consumables.setUp, tc.Consumables.tearDown, tc.Consumables.status,
                                         tc.Consumables.use, tc.Consumables.oil)

    def count(self, n):
        return c.count_stock(1, c.CountIn(counted=Decimal(str(n)), note="Monthly count", committee_member_id=self.mid),
                             self.req, self.db, STORE_MGR)

    def cancel(self, uid, user, reason="Entered by mistake"):
        return c.cancel_use(uid, r.ReasonIn(reason=reason), self.req, self.db, user)

    def lot(self, qty, expiry, location_id=None, code="MSE-9001"):
        m = ManualStockEntry(code=code, category_id=1, item_name="Oil", quantity=qty, unit="Liters", source="Other",
                             reason="Opening stock counted", status="Verified", verified_by="X",
                             verified_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1),
                             expiry_date=expiry, location_id=location_id, created_by="x")
        self.db.add(m); self.db.commit()
        return m

    # 6-1
    def test_store_manager_cannot_cancel_an_approved_count_shortage(self):
        short = self.count(17)                                          # book 20 → 3 L short
        c.approve_shortage(short["id"], self.req, self.db, self.committee)
        self.assertEqual(self.oil()["remaining"], 17)
        self.assertIn("only by the Administrator", self.status(403, lambda: self.cancel(short["id"], STORE_MGR)))
        self.assertEqual((self.db.get(ConsumableUse, short["id"]).status, self.oil()["remaining"]), ("Active", 17))
        self.assertEqual(self.cancel(short["id"], self.admin)["status"], "Cancelled")     # the Administrator may
        self.assertEqual(self.oil()["remaining"], 20)

    def test_store_manager_cannot_cancel_an_expired_write_off(self):
        self.lot(5, TODAY - timedelta(days=1))
        off = c.write_off_expired(1, c.WriteOffIn(quantity=Decimal("2"), reason="Past best before"), self.req, self.db,
                                  STORE_MGR)
        self.status(403, lambda: self.cancel(off["id"], STORE_MGR))
        self.assertEqual(self.db.get(ConsumableUse, off["id"]).status, "Active")
        self.assertEqual(self.cancel(off["id"], self.admin)["status"], "Cancelled")

    def test_a_normal_use_is_still_cancelled_by_the_store_manager(self):
        u = self.use(2, user=STORE_MGR)
        self.assertEqual(self.cancel(u["id"], STORE_MGR)["status"], "Cancelled")

    # 6-2
    def test_pending_and_rejected_shortages_cannot_be_cancelled(self):
        short = self.count(15)
        for who in (STORE_MGR, self.admin):
            self.assertIn("Only an active use", self.status(409, lambda: self.cancel(short["id"], who)))
        self.assertEqual(self.db.get(ConsumableUse, short["id"]).status, c.PENDING)
        c.reject_shortage(short["id"], r.ReasonIn(reason="Recount tomorrow"), self.req, self.db, self.committee)
        for who in (STORE_MGR, self.admin):
            self.status(409, lambda: self.cancel(short["id"], who, reason="Overwrite the rejection"))
        u = self.db.get(ConsumableUse, short["id"])
        self.assertEqual((u.status, u.cancel_reason), ("Rejected", "Recount tomorrow"))    # the committee's kept

    # 6-6
    def test_a_lot_split_by_a_move_is_one_lot(self):
        self.db.add(StoreLocation(id=7, code="LOC-7", name="Kitchen", active=True)); self.db.commit()
        self.lot(Decimal("3.5"), TODAY + timedelta(days=3))
        c.move_stock(c.MoveIn(category_id=1, quantity=Decimal("1.5"), from_location_id=None, to_location_id=7),
                     self.req, self.db, STORE_MGR)
        self.assertEqual(self.oil()["next_expiry"]["left"], 3.5)          # the whole lot, not one location's part
        n = c.expiry_counts(self.db)
        self.assertEqual((n["total"], n["first"]["left"]), (1, 3.5))       # counted once
        # the per-location batch list still shows where each part is
        rows = [b for b in c.list_batches("expiring", 30, self.db, self.counter)["items"] if b["ref"] == "MSE-9001"]
        self.assertEqual(sorted(b["left"] for b in rows), [1.5, 2.0])

    # 6-7
    def test_stock_found_in_a_count_is_labelled_found_in_count(self):
        extra = self.count(23)                                            # 3 L more than the book
        r.verify_manual(extra["id"], self.req, self.db, self.committee)
        entry = next(e for e in c.ledger(1, self.db, self.counter)["entries"] if e.get("ref") == extra["code"])
        self.assertTrue(entry["found_in_count"])
        rows = srs._consumables_received(self.db, TODAY - timedelta(days=5), TODAY, 1, None, None)["rows"]
        self.assertEqual(next(x for x in rows if x["ref"] == extra["code"])["source"], "Found in count")
        # an ordinary opening entry keeps its label
        m = self.lot(4, None, code="MSE-9002")
        self.assertFalse(next(e for e in c.ledger(1, self.db, self.counter)["entries"] if e.get("ref") == m.code)["found_in_count"])
        rows = srs._consumables_received(self.db, TODAY - timedelta(days=5), TODAY, 1, None, None)["rows"]
        self.assertEqual(next(x for x in rows if x["ref"] == "MSE-9002")["source"], "Opening stock")

    # 6-13
    def test_start_date_says_when_it_is_fixed(self):
        self.assertFalse(c.balances(self.db, self.counter)["start_fixed"])
        self.use(1)
        self.assertTrue(c.balances(self.db, self.counter)["start_fixed"])
        self.status(409, lambda: c.set_start(c.StartIn(start_date=TODAY), self.req, self.db, self.admin))


# ── Tagged pieces ────────────────────────────────────────────────────────────
class PieceRules(unittest.TestCase):
    setUp, tearDown, status, donation, tag = (ts.Stores.setUp, ts.Stores.tearDown, ts.Stores.status,
                                             ts.Stores.donation, ts.Stores.tag)

    def silver(self):
        d = self.donation("Silver", Decimal("50.5"), "Grams")
        out = self.tag("Donation", d.id, [{"location_id": 1, "weight_g": Decimal("30.25")},
                                          {"location_id": 1, "weight_g": Decimal("20.25")}])
        self.assertTrue(out["progress"]["complete"])
        return d, [i["id"] for i in out["items"]]

    def lower(self, iid, grams):
        mid = approver(self.db, self.committee)
        r.correct_item(iid, r.CorrectIn(weight_g=Decimal(grams), reason="Reweighed on the scale", committee_member_id=mid),
                       self.req, self.db, STORE_MGR)
        return self.db.query(MissingCase).filter(MissingCase.stock_item_id == iid,
                                                 MissingCase.status == "Change requested").one()

    def pending_ids(self):
        return [p["source_id"] for p in r.pending_tagging(self.db, self.counter)["items"] if p["source_type"] == "Donation"]

    def issue(self, ids, pieces=None):
        return si.issue_items(si.IssueIn(ids=ids, issued_to="Venkatesh", purpose="Alankaram", pieces=pieces or {}),
                              self.req, self.db, STORE_MGR)

    # 5-2
    def test_a_lower_weight_approved_keeps_the_receipt_fully_tagged(self):
        d, (a, b) = self.silver()
        self.assertEqual([float(self.db.get(StockItem, i).tagged_weight_g) for i in (a, b)], [30.25, 20.25])
        si.approve_lost(self.lower(b, "19.5").id, self.req, self.db, self.committee)
        piece = self.db.get(StockItem, b)
        self.assertEqual((float(piece.weight_g), float(piece.tagged_weight_g)), (19.5, 20.25))   # the loss is on the piece
        p = r._progress(self.db, "Donation", d)
        self.assertEqual((p["done"], p["complete"]), (50.5, True))
        self.assertNotIn(d.id, self.pending_ids())                        # not back in "To tag"
        self.assertIn("Only 0 g is left", self.status(422, lambda: self.tag(
            "Donation", d.id, [{"location_id": 1, "weight_g": Decimal("0.75")}])))    # no phantom piece can be tagged

    def test_a_lighter_return_approved_keeps_the_receipt_fully_tagged(self):
        d, (a, b) = self.silver()
        slip = self.issue([a])
        si.return_items(slip["id"], si.ReturnIn(lines=[{"line_id": slip["lines"][0]["id"], "weight_g": "29.5"}],
                                                committee_member_id=approver(self.db, self.committee)),
                        self.req, self.db, STORE_MGR)
        case = self.db.query(MissingCase).filter(MissingCase.stock_item_id == a).one()
        si.approve_lost(case.id, self.req, self.db, self.committee)
        self.assertEqual(float(self.db.get(StockItem, a).weight_g), 29.5)
        self.assertTrue(r._progress(self.db, "Donation", d)["complete"])

    def test_a_higher_correction_raises_the_tagged_weight_and_is_still_capped(self):
        d = self.donation("Silver", Decimal("50"), "Grams")
        iid = self.tag("Donation", d.id, [{"location_id": 1, "weight_g": Decimal("40")}])["items"][0]["id"]
        r.correct_item(iid, r.CorrectIn(weight_g=Decimal("45"), reason="Typed wrong at tagging"), self.req, self.db, STORE_MGR)
        self.assertEqual(float(self.db.get(StockItem, iid).tagged_weight_g), 45.0)
        self.assertEqual(r._progress(self.db, "Donation", d)["done"], 45.0)
        self.assertIn("more than was received", self.status(422, lambda: r.correct_item(
            iid, r.CorrectIn(weight_g=Decimal("51"), reason="Typed wrong again"), self.req, self.db, STORE_MGR)))

    def test_backfill_rebuilds_the_tagged_weight_once(self):
        engine = self.db.get_bind()
        d, (a, b) = self.silver()
        for i in (a, b):
            self.db.get(StockItem, i).tagged_weight_g = None              # rows saved before the column
        self.db.get(StockItem, b).weight_g = Decimal("19.5")
        self.db.add(StockMovement(item_id=b, action=r.CORRECTED, detail="Weight 20.25 g → 19.5 g (approved by QA Committee)", by="x"))
        self.db.commit()
        self.assertFalse(r._progress(self.db, "Donation", d)["complete"])    # the bug, before the repair
        self.assertEqual(backfill_tagged_weight(engine), 1)
        self.db.expire_all()
        self.assertEqual(float(self.db.get(StockItem, b).tagged_weight_g), 20.25)
        self.assertIsNone(self.db.get(StockItem, a).tagged_weight_g)       # never corrected: untouched
        self.assertTrue(r._progress(self.db, "Donation", d)["complete"])
        self.assertTrue(self.db.query(Setting).filter(Setting.skey == "tagged_weight_backfill_2026_12_13").first())
        self.db.get(StockItem, b).tagged_weight_g = None; self.db.commit()
        self.assertEqual(backfill_tagged_weight(engine), 0)               # runs once

    # 5-3
    def test_a_piece_with_a_weight_change_waiting_is_not_issued(self):
        d, (a, b) = self.silver()
        case = self.lower(b, "19.5")
        self.assertIn("waiting for the committee", self.status(409, lambda: self.issue([b])))
        self.assertEqual(self.db.get(StockItem, b).status, "In Store")
        self.issue([a])                                                   # another piece is not held up
        si.approve_lost(case.id, self.req, self.db, self.committee)
        self.assertEqual(self.issue([b])["lines"][0]["tag_id"], self.db.get(StockItem, b).tag_id)

    def test_a_piece_already_out_with_a_change_waiting_still_comes_back(self):
        d, (a, b) = self.silver()
        slip = self.issue([b])
        self.lower(b, "19.5")                                             # asked while it was out
        out = si.return_items(slip["id"], si.ReturnIn(lines=[{"line_id": slip["lines"][0]["id"], "weight_g": "19.0"}],
                                                      committee_member_id=approver(self.db, self.committee)),
                              self.req, self.db, STORE_MGR)
        self.assertEqual((out["status"], self.db.get(StockItem, b).status), ("Returned", "In Store"))
        self.assertIn("weighed 19 g", out["lines"][0]["return_note"])
        self.assertEqual(self.db.query(MissingCase).filter(MissingCase.stock_item_id == b).count(), 1)   # no second case

    # bundles
    def bundle(self, n):
        d = self.donation("Cloth / Vastram", n, "Nos", rid=700 + n)
        return self.db.get(StockItem, self.tag("Donation", d.id, [{"description": "Pancha", "location_id": 1, "pieces": n}])["items"][0]["id"])

    # 5-7
    def test_an_emptied_bundle_is_not_unsold(self):
        b = self.bundle(3)
        b.unsold_count = 1; self.db.commit()
        self.assertEqual([i["tag_id"] for i in r.unsold_items(None, self.db, self.counter)["items"]], [b.tag_id])
        self.issue([b.id], {b.id: 3})                                     # every piece out: 0 left on the shelf
        self.db.refresh(b)
        self.assertEqual((b.status, b.pieces), ("In Store", 0))
        self.assertEqual(r.unsold_items(None, self.db, self.counter)["items"], [])
        self.assertEqual(r.unsold_count(self.db, self.counter)["total"], 0)

    # 5-8
    def test_an_emptied_bundle_cannot_be_moved(self):
        b = self.bundle(3)
        self.issue([b.id], {b.id: 3})
        self.assertIn("nothing to move", self.status(409, lambda: r.move_item(b.id, r.MoveIn(location_id=2), self.req,
                                                                               self.db, STORE_MGR)))
        self.assertEqual(self.db.get(StockItem, b.id).location_id, 1)
        b2 = self.bundle(4)                                               # with pieces on the shelf it still moves
        self.assertEqual(r.move_item(b2.id, r.MoveIn(location_id=2), self.req, self.db, STORE_MGR)["location_id"], 2)

    # 5-12
    def test_a_partly_kept_bundle_line_shows_the_kept_pieces(self):
        b = self.bundle(6)
        slip = self.issue([b.id], {b.id: 6})
        out = si.return_items(slip["id"], si.ReturnIn(lines=[{"line_id": slip["lines"][0]["id"], "condition": "Damaged",
                                                               "kept": 2, "note": "Two panchas kept after abhishekam"}]),
                              self.req, self.db, STORE_MGR)
        line = out["lines"][0]
        self.assertEqual((line["pieces"], line["kept"], line["back"], line["condition"]), (6, 2, 4, "Damaged"))
        self.assertEqual(si.issue_summary(self.db, STORE_MGR)["returned_today"], 4)     # the kept 2 never came back
        self.assertEqual(si.get_slip(slip["id"], self.db, STORE_MGR)["lines"][0]["kept"], 2)

    def test_a_wholly_kept_line_is_not_returned_today(self):
        b = self.bundle(2)
        slip = self.issue([b.id])
        out = si.return_items(slip["id"], si.ReturnIn(lines=[{"line_id": slip["lines"][0]["id"], "condition": "Kept",
                                                               "note": "Given to the poojaris"}]), self.req, self.db, STORE_MGR)
        self.assertEqual((out["lines"][0]["kept"], out["lines"][0]["back"]), (2, 0))
        self.assertEqual(si.issue_summary(self.db, STORE_MGR)["returned_today"], 0)

    # 5-14
    def test_location_counts_split_by_status(self):
        d = self.donation("Cloth / Vastram", 3, "Nos")
        ids = [i["id"] for i in self.tag("Donation", d.id, [{"location_id": 1}] * 3)["items"]]
        self.db.get(StockItem, ids[0]).status = "In Open Sale"
        self.db.get(StockItem, ids[1]).status = "In Auction"              # not on the shelf: not counted
        self.db.commit()
        rack = next(l for l in r.list_locations(self.db, self.counter)["items"] if l["id"] == 1)
        self.assertEqual((rack["pieces"], rack["in_store"], rack["in_open_sale"]), (2, 1, 1))
        listed = r.list_items(status="In Store", location_id=1, db=self.db, user=self.counter)["total"]
        self.assertEqual(listed, rack["in_store"])                        # the link opens exactly that number


if __name__ == "__main__":
    unittest.main()
