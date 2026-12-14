"""Stores Day Closing: one IST day of the store — received, placed, moved, sold, written off,
location-wise opening → closing, consumables, and the Store Manager's sign-off (a frozen
snapshot; later changes show as "changed after closing"). Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import (Base, ConsumableUse, DonationCategory, ManualStockEntry, Setting, StockItem, StockMovement,
                        StoreLocation)
from app.routers import stock_report as sr, stores as r, stores_day as sd

DAY = date(2026, 10, 19)
YESTERDAY_AT = datetime(2026, 10, 18, 6, 0)    # UTC → 18 Oct 11:30 IST
TODAY_AT = datetime(2026, 10, 19, 6, 0)        # UTC → 19 Oct 11:30 IST
TOMORROW_AT = datetime(2026, 10, 20, 6, 0)


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role, modules="Stores")


class DayClosing(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.officer = login("store1", "Store Manager")
        self.db.add_all([
            DonationCategory(id=1, code="CAT-1", name="Cloth / Vastram", type="Material", unit="Nos",
                             tracking="Tagged", id_prefix="PAN"),
            DonationCategory(id=2, code="CAT-2", name="Ghee", type="Material", unit="Kg", tracking="Quantity",
                             low_stock_level=5),
            StoreLocation(id=1, code="LOC-0001", name="Rack 2", active=True),
            StoreLocation(id=2, code="LOC-0002", name="Main Vault", active=True),
            StoreLocation(id=3, code="LOC-0003", name="Locker 1", active=True),
            Setting(skey="consumables_start_date", svalue="2026-10-01"),
            ManualStockEntry(code="MSE-0001", category_id=2, item_name="Ghee", quantity=8, unit="Kg",
                             source="Opening balance (physical count)", reason="Opening count", status="Verified",
                             verified_at=YESTERDAY_AT),
        ])
        self.db.flush()
        # A: in Rack 2 since yesterday, moved to Main Vault today
        self.piece(1, "PAN-00001", "R1", "Ravi", [("Tagged", "From R1 (Ravi) — placed in Rack 2", YESTERDAY_AT),
                                                   ("Moved", "Rack 2 → Main Vault", TODAY_AT)], "In Store", 2)
        # B: tagged today without a location, placed in Rack 2 today
        self.piece(2, "PAN-00002", "R2", "Lakshmi", [(r.TAGGED_UNPLACED, "From R2 (Lakshmi)", TODAY_AT),
                                                      (r.PLACED, "in Rack 2 · top shelf", TODAY_AT)], "In Store", 1)
        # C: tagged today, still not placed
        self.piece(3, "PAN-00003", "R2", "Lakshmi", [(r.TAGGED_UNPLACED, "From R2 (Lakshmi)", TODAY_AT)], r.AWAITING)
        # D: in Rack 2 since yesterday, written off today
        self.piece(4, "PAN-00004", "R1", "Ravi", [("Tagged", "From R1 (Ravi) — placed in Rack 2", YESTERDAY_AT),
                                                   ("Written off", "Torn", TODAY_AT)], "Written Off", 1)
        # E: in Rack 2 since yesterday, put in auction today
        self.piece(5, "PAN-00005", "R1", "Ravi", [("Tagged", "From R1 (Ravi) — placed in Rack 2", YESTERDAY_AT),
                                                   ("Put in auction", "AUC-2026-0001 on 2026-10-25 — base ₹100", TODAY_AT)],
                   "In Auction", 1)
        # F: unplaced since yesterday, nothing today
        self.piece(6, "PAN-00006", "R0", "Old", [(r.TAGGED_UNPLACED, "From R0 (Old)", YESTERDAY_AT)], r.AWAITING)
        # G: tagged tomorrow — not part of the day
        self.piece(7, "PAN-00007", "R3", "Later", [("Tagged", "From R3 (Later) — placed in Rack 2", TOMORROW_AT)], "In Store", 1)
        self.db.add(ConsumableUse(code="USE-0001", category_id=2, quantity=4, purpose="Nithya Pooja", used_on=DAY,
                                  created_by="store1"))
        self.db.commit()
        # "today" is 19 Oct for these tests
        self.today = mock.patch.object(sd, "ist_today", return_value=DAY)
        self.today.start()

    def tearDown(self):
        self.today.stop()
        self.db.close()

    def piece(self, iid, tag, ref, donor, moves, status, location_id=None):
        self.db.add(StockItem(id=iid, tag_id=tag, category_id=1, item_name="Cloth / Vastram", status=status,
                              source_type="Donation", source_ref=ref, donor_name=donor, location_id=location_id))
        self.db.flush()
        for action, detail, at in moves:
            self.db.add(StockMovement(item_id=iid, action=action, detail=detail, by="Store1", at=at))

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_day_figures(self):
        rep = sd.build_day(self.db, DAY, self.officer)
        self.assertEqual(rep["kpis"], {"received": 2, "placed": 1, "moved": 1, "issued": 0, "returned": 0, "sold": 0,
                                       "written_off": 1, "missing": 0, "unplaced": 2, "out_on_issue": 0,
                                       "received_at_store": 0, "short_at_store": 0})
        locs = {x["location"]: x for x in rep["locations"]}
        self.assertEqual({k: locs["Rack 2"][k] for k in ("opening", "placed_in", "moved_in", "moved_out", "left", "closing")},
                         {"opening": 3, "placed_in": 1, "moved_in": 0, "moved_out": 1, "left": 2, "closing": 1})
        self.assertEqual((locs["Main Vault"]["opening"], locs["Main Vault"]["moved_in"], locs["Main Vault"]["closing"]), (0, 1, 1))
        self.assertEqual(locs["Locker 1"]["closing"], 0)              # active location shown even when empty
        self.assertEqual((locs[None]["opening"], locs[None]["closing"]), (1, 2))   # "Not placed" row
        # every location reconciles: opening + in − out = closing
        for x in rep["locations"][:-1]:
            self.assertEqual(x["opening"] + x["placed_in"] + x["moved_in"] + x["returned"] + x["back_from_issue"]
                             - x["moved_out"] - x["issued_out"] - x["left"],
                             x["closing"], x["location"])
        # donation_code: the piece's Donation ID (DON-…); these pieces carry no donation link
        self.assertEqual(rep["received"], [{"source_type": "Donation", "source_ref": "R2", "donation_code": None,
                                            "donor_name": "Lakshmi", "source_word": "Donated",
                                            "item_name": "Cloth / Vastram", "tagged": 2, "placed": 1}])
        ghee = rep["consumables"][0]
        self.assertEqual((ghee["opening"], ghee["used"], ghee["closing"], ghee["low"]), (8, 4, 4, True))
        self.assertEqual(rep["attention"]["unplaced"], 2)

    def test_received_names_the_source_not_a_made_up_donor(self):
        """QA 2026-12-13, 5-6 / 5-13: a purchased piece showed "Purchased item" and donor "Manual — Temple purchase"."""
        bought = ManualStockEntry(code="MSE-0009", category_id=1, item_name="Cloth / Vastram", quantity=1, source="Temple purchase",
                                  reason="Bought for the festival", status="Verified", created_by="store1")
        opening = ManualStockEntry(code="MSE-0010", category_id=1, item_name="Cloth / Vastram", quantity=1,
                                   source="Received without receipt", reason="Found on the shelf", status="Verified", created_by="store1")
        self.db.add_all([bought, opening]); self.db.flush()
        for iid, tag, entry, donor in ((90, "PAN-00090", bought, "Manual — Temple purchase"), (91, "PAN-00091", opening, None)):
            self.db.add(StockItem(id=iid, tag_id=tag, category_id=1, item_name="Cloth / Vastram", status="Awaiting Placement",
                                  source_type="Manual", source_ref=entry.code, manual_entry_id=entry.id, donor_name=donor))
            self.db.add(StockMovement(item_id=iid, action=sd.TAGGED_UNPLACED, detail="test", by="Store1",
                                      at=datetime(DAY.year, DAY.month, DAY.day, 6, 0)))
        self.db.commit()
        got = {g["source_ref"]: (g["source_word"], g["donor_name"]) for g in sd.build_day(self.db, DAY, self.officer)["received"]}
        self.assertEqual((got["MSE-0009"], got["MSE-0010"]), (("Purchased", None), ("Opening stock", None)))

    def test_renamed_location_is_grouped_under_its_new_name(self):
        """History names locations by their name then; after a rename the day groups it under the new name,
        never as a second, phantom row (2026-12-09)."""
        admin = login("admin", "Administrator")
        r.update_location(1, r.LocationIn(name="Rack Two"), self.req, self.db, admin)      # logged as a rename
        rep = sd.build_day(self.db, DAY, self.officer)
        locs = {x["location"]: x for x in rep["locations"]}
        self.assertNotIn("Rack 2", locs)
        self.assertEqual({k: locs["Rack Two"][k] for k in ("opening", "placed_in", "moved_out", "left", "closing")},
                         {"opening": 3, "placed_in": 1, "moved_out": 1, "left": 2, "closing": 1})
        # a rename made before renames were logged: worked out from where the pieces now sit
        self.db.query(StoreLocation).filter(StoreLocation.id == 3).update({"name": "Locker A"})
        self.db.add(StockItem(id=20, tag_id="PAN-00020", category_id=1, item_name="Cloth / Vastram", status="In Store",
                              source_type="Manual", location_id=3))
        self.db.add(StockMovement(item_id=20, action="Tagged", detail="From M1 — placed in Locker 1", by="Store1", at=YESTERDAY_AT))
        self.db.commit()
        locs = {x["location"]: x for x in sd.build_day(self.db, DAY, self.officer)["locations"]}
        self.assertNotIn("Locker 1", locs)
        self.assertEqual((locs["Locker A"]["opening"], locs["Locker A"]["closing"]), (1, 1))

    def test_needs_attention_counts_pieces_and_not_damaged(self):
        from app.models import IssueLine, IssueSlip, MissingCase
        self.db.add_all([
            StockItem(id=30, tag_id="PAN-00030/1", category_id=1, item_name="Cloth / Vastram", status=r.ISSUED,
                      source_type="Manual", location_id=1, pieces=5, tagged_pieces=5, bundle_id=7),
            StockItem(id=31, tag_id="PAN-00031", category_id=1, item_name="Cloth / Vastram", status=r.ISSUED,
                      source_type="Manual", location_id=1),
            StockItem(id=32, tag_id="PAN-00032", category_id=1, item_name="Cloth / Vastram", status=r.MISSING,
                      source_type="Manual", location_id=1),
            StockItem(id=33, tag_id="PAN-00033", category_id=1, item_name="Cloth / Vastram", status=r.WRITEOFF_REQ,
                      source_type="Manual", location_id=1),
            IssueSlip(id=1, code="ISS-0001", issued_to="Poojari", purpose="Pooja", return_by=date(2026, 10, 18)),
        ])
        self.db.flush()
        self.db.add_all([IssueLine(slip_id=1, stock_item_id=30, tag_id="PAN-00030/1"),
                         IssueLine(slip_id=1, stock_item_id=31, tag_id="PAN-00031"),
                         MissingCase(stock_item_id=32, tag_id="PAN-00032", status="Missing", kind="Missing"),
                         MissingCase(stock_item_id=33, tag_id="PAN-00033", status="Write-off requested", kind="Damaged")])
        self.db.commit()
        att = sd.build_day(self.db, DAY, self.officer)["attention"]
        self.assertEqual((att["out_on_issue"], att["overdue"], att["missing"]), (6, 6, 1))   # 5 + 1 pieces; damaged is not missing

    def test_matches_stock_report_closing(self):
        rep = sd.build_day(self.db, DAY, self.officer)
        on_shelf = sum(x["closing"] for x in rep["locations"])            # incl. "Not placed"
        in_auction = 1
        stock = sr._tagged_rows(self.db, DAY, DAY)[0]
        self.assertEqual(on_shelf + in_auction, stock["closing"])
        self.assertEqual(rep["kpis"]["unplaced"], stock["awaiting_placement"])

    def test_previous_day_is_replayed(self):
        rep = sd.build_day(self.db, date(2026, 10, 18), self.officer)
        locs = {x["location"]: x for x in rep["locations"]}
        self.assertEqual(rep["kpis"]["received"], 4)                      # A, D, E, F tagged on the 18th
        self.assertEqual((locs["Rack 2"]["opening"], locs["Rack 2"]["closing"]), (0, 3))
        self.assertEqual(locs[None]["closing"], 1)

    def test_close_freezes_and_flags_later_changes(self):
        self.status(422, lambda: sd.close_day(sd.CloseIn(date=date(2026, 10, 20)), self.req, self.db, self.officer))
        out = sd.close_day(sd.CloseIn(date=DAY, notes="All shelves checked"), self.req, self.db, self.officer)
        self.assertEqual((out["closing"]["closed_by"], out["closing"]["notes"]), ("Store1", "All shelves checked"))
        self.assertFalse(out["changed_after_close"])
        self.assertIn("already closed", self.status(409, lambda: sd.close_day(sd.CloseIn(date=DAY), self.req, self.db, self.officer)))
        # a late placement after closing: nothing is blocked, the day shows as changed
        self.db.add(StockMovement(item_id=3, action=r.PLACED, detail="in Locker 1", by="Store1", at=TODAY_AT))
        self.db.get(StockItem, 3).status = "In Store"
        self.db.commit()
        got = sd.get_day(DAY, self.db, self.officer)
        self.assertTrue(got["changed_after_close"])
        self.assertEqual(got["closing"]["kpis"]["unplaced"], 2)            # signed-off figure unchanged
        self.assertEqual(got["live"]["kpis"]["unplaced"], 1)
        self.assertEqual([h["date"] for h in sd.history(30, self.db, self.officer)["items"]], ["2026-10-19"])

    def test_admin_reopens_with_reason_and_history_is_kept(self):
        admin = login("admin", "Administrator")
        self.assertIn("not closed", self.status(409, lambda: sd.reopen_day(sd.ReopenIn(date=DAY, reason="Closed too early"),
                                                                           self.req, self.db, admin)))
        sd.close_day(sd.CloseIn(date=DAY, notes="First close"), self.req, self.db, self.officer)
        with self.assertRaises(Exception):                                   # a reason is mandatory
            sd.ReopenIn(date=DAY, reason="  no ")
        out = sd.reopen_day(sd.ReopenIn(date=DAY, reason="Closed too early, 1 piece came later"), self.req, self.db, admin)
        self.assertIsNone(out["closing"])
        self.assertEqual((out["reopened"]["reopened_by"], out["reopened"]["reason"]), ("Admin", "Closed too early, 1 piece came later"))
        self.assertEqual([(h["closed_by"], h["notes"], h["reopened_by"]) for h in out["history"]], [("Store1", "First close", "Admin")])
        self.assertNotIn("snapshot", out["history"][0])                      # history list stays light
        self.status(409, lambda: sd.reopen_day(sd.ReopenIn(date=DAY, reason="Again please"), self.req, self.db, admin))
        # the late piece is placed, then the Store Manager closes the day again with fresh figures
        self.db.add(StockMovement(item_id=3, action=r.PLACED, detail="in Locker 1", by="Store1", at=TODAY_AT))
        self.db.commit()
        again = sd.close_day(sd.CloseIn(date=DAY, notes="Second close"), self.req, self.db, self.officer)
        self.assertEqual((again["closing"]["notes"], again["closing"]["kpis"]["unplaced"], again["reopened"]), ("Second close", 1, None))
        self.assertFalse(again["changed_after_close"])
        self.assertEqual(len(again["history"]), 1)
        h = sd.history(30, self.db, self.officer)["items"][0]
        self.assertEqual((h["status"], h["times_reopened"]), ("Closed", 1))

    def test_a_day_before_the_store_started_cannot_be_closed(self):
        """QA 2026-12-13, 6-16: the store's first day is the consumables start (1 Oct here) or its first
        record if earlier; a day before it is refused (422), the future too; the first day itself is fine."""
        self.assertEqual(sd.store_start(self.db), date(2026, 10, 1))
        for day in (date(2026, 9, 30), date(1900, 1, 1)):
            detail = self.status(422, lambda: sd.close_day(sd.CloseIn(date=day), self.req, self.db, self.officer))
            self.assertIn("records start on 01 Oct 2026", detail)
        self.status(422, lambda: sd.close_day(sd.CloseIn(date=date(2026, 10, 20)), self.req, self.db, self.officer))
        self.assertTrue(sd.close_day(sd.CloseIn(date=date(2026, 10, 1)), self.req, self.db, self.officer)["closing"])
        # an earlier piece movement moves the first day back
        self.db.add(StockMovement(item_id=6, action="Tagged", detail="From R0 (Old)", by="Store1", at=datetime(2026, 8, 3, 6, 0)))
        self.db.commit()
        self.assertEqual(sd.store_start(self.db), date(2026, 8, 3))
        self.assertTrue(sd.close_day(sd.CloseIn(date=date(2026, 8, 3)), self.req, self.db, self.officer)["closing"])

    def test_store_start_with_nothing_recorded_is_today(self):
        for model in (StockMovement, ManualStockEntry, Setting):
            self.db.query(model).delete()
        self.db.commit()
        with mock.patch("app.routers.consumables.ist_today", return_value=DAY):
            self.assertEqual(sd.store_start(self.db), DAY)
            self.status(422, lambda: sd.close_day(sd.CloseIn(date=date(2026, 10, 18)), self.req, self.db, self.officer))

    def test_written_off_is_apart_and_consumables_need_attention(self):
        """QA 2026-12-13, 6-15: a consumable row gives the written-off part (only when there is one, so older
        closings still match); Needs attention counts count shortages waiting and expired consumable batches."""
        rep = sd.build_day(self.db, DAY, self.officer)
        self.assertNotIn("written_off", rep["consumables"][0])                 # nothing written off: key left out
        self.assertEqual((rep["attention"]["count_shortages"], rep["attention"]["expired_consumables"]), (0, 0))
        self.db.add_all([
            ConsumableUse(code="USE-0002", category_id=2, quantity=1, purpose="Expired — written off", used_on=DAY,
                          created_by="store1"),
            ConsumableUse(code="USE-0003", category_id=2, quantity=1, purpose="Stock count shortage", used_on=DAY,
                          created_by="store1", status="Pending approval"),
        ])
        self.db.get(ManualStockEntry, 1).expiry_date = date(2026, 10, 10)    # the 8 Kg lot is past its best-before
        self.db.commit()
        with mock.patch("app.routers.consumables.ist_today", return_value=DAY):
            rep = sd.build_day(self.db, DAY, self.officer)
        ghee = rep["consumables"][0]
        self.assertEqual((ghee["used"], ghee["written_off"], ghee["closing"]), (5, 1, 3))   # used = all that went out
        self.assertEqual((rep["attention"]["count_shortages"], rep["attention"]["expired_consumables"]), (1, 1))

    def test_guards(self):
        def guard(path, method):
            rt = next(x for x in sd.router.routes if x.path == path and method in x.methods)
            return next(d for d in rt.dependant.dependencies if d.name == "user").call
        close, view = guard("/api/stores/day-closing/close", "POST"), guard("/api/stores/day-closing", "GET")
        reopen = guard("/api/stores/day-closing/reopen", "POST")
        reopen(user=login("u", "Administrator"))
        for role in ("Store Manager", "Committee", "Accountant", "Counter Staff"):   # never their own sign-off
            with self.assertRaises(HTTPException):
                reopen(user=login("u", role))
        for role in ("Store Manager", "Administrator"):
            close(user=login("u", role))
        for role in ("Committee", "Accountant", "Counter Staff"):
            with self.assertRaises(HTTPException):
                close(user=login("u", role))
        for role in ("Committee", "Accountant", "Store Manager", "Administrator"):
            view(user=login("u", role))                                     # may view
        # Counter Staff hold Stores but the screen is hidden from them: the API refuses them too
        # (QA 2026-12-13, 6-8; this test used to let them view)
        hist = guard("/api/stores/day-closing/history", "GET")
        for g in (view, hist):
            with self.assertRaises(HTTPException) as cm:
                g(user=login("u", "Counter Staff"))
            self.assertEqual(cm.exception.status_code, 403)
            with self.assertRaises(HTTPException):
                g(user=SimpleNamespace(username="p", role="Poojari", modules="Sevas,Bookings"))
        hist(user=login("u", "Accountant"))
        self.status(422, lambda: sd.get_day(date(2026, 10, 21), self.db, self.officer))


if __name__ == "__main__":
    unittest.main()
