"""Consumables Stock: received (donations from the start date + verified manual entries),
used, remaining; a use can never exceed what is left. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from decimal import Decimal

from app.schemas import DonationVoidIn
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.helpers import ist_today
from app.models import Base, Donation, DonationCategory, Setting, StoreLocation, User
from app.routers import consumables as c
from app.routers import donation_master as dm
from app.routers import donations as dn
from app.routers import stores as s
from tests.committee_fixture import approver

TODAY = ist_today()             # the temple's day, as the server uses (CI runs on UTC)


def login(username, role):
    return SimpleNamespace(username=username, name=username.title(), role=role)


class Consumables(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.counter, self.committee, self.admin = (login("counter1", "Counter Staff"), login("committee1", "Committee"),
                                                    login("admin", "Administrator"))
        self.db.add_all([
            DonationCategory(id=1, code="C1", name="Oil", type="Material", unit="Liters", tracking="Quantity", low_stock_level=10),
            DonationCategory(id=2, code="C2", name="Cloth / Vastram", type="Material", unit="Nos", tracking="Tagged", id_prefix="PAN"),
            Setting(skey=c.START_KEY, svalue=str(TODAY - timedelta(days=10))),
            # before the start date: not counted
            Donation(receipt_no="R-OLD", donor_name="Old", donation_type="Material", fund="Oil", amount=0, quantity=500,
                     unit="Liters", mode="-", donated_on=TODAY - timedelta(days=40)),
            Donation(receipt_no="R-1", donor_name="Vamsi T", donation_type="Material", fund="Oil", amount=0, quantity=20,
                     unit="Liters", mode="-", donated_on=TODAY - timedelta(days=2)),
            Donation(receipt_no="R-VOID", donor_name="X", donation_type="Material", fund="Oil", amount=0, quantity=99,
                     unit="Liters", mode="-", donated_on=TODAY, voided=True),
        ])
        self.db.commit()
        self.mid = approver(self.db, self.committee)     # the member chosen on each request (2026-12-10)

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def use(self, qty, when=TODAY, cid=1, user=None):
        return c.record_use(c.UseIn(category_id=cid, quantity=qty, purpose="Nithya Pooja – Deepam", used_on=when),
                            self.req, self.db, user or self.counter)

    def oil(self):
        return next(i for i in c.balances(self.db, self.counter)["items"] if i["name"] == "Oil")

    def test_balance_counts_from_start_date_plus_opening_balance(self):
        b = self.oil()
        self.assertEqual((b["received"], b["used"], b["remaining"]), (20, 0, 20))     # old and voided ignored
        m = s.create_manual(s.ManualIn(category_id=1, quantity=15, source="Opening balance (physical count)",
                                       reason="Counted in Store Room B", committee_member_id=self.mid), self.req, self.db, self.counter)
        self.assertEqual(self.oil()["pending_manual"], 1)
        self.assertEqual(self.oil()["remaining"], 20)                                    # not until verified
        s.verify_manual(m["id"], self.req, self.db, self.committee)
        self.assertEqual(self.oil()["remaining"], 35)

    # ── physical count (Stores audit, 2026-11-15) ──
    def count(self, n, user=None):
        return c.count_stock(1, c.CountIn(counted=Decimal(str(n)), note="Monthly count", committee_member_id=self.mid), self.req, self.db,
                             user or login("store1", "Store Manager"))

    def test_count_matches_short_and_extra(self):
        self.assertEqual(self.count(20)["result"], "Matches")
        short = self.count(17)                                                          # 3 L less than the book
        self.assertEqual((short["result"], short["difference"]), ("Short", -3.0))
        self.assertEqual(self.oil()["remaining"], 20)                                   # not until the committee approves
        self.assertIn("already waiting", self.status(409, lambda: self.count(16)))
        self.assertEqual(c.count_pending(self.db, self.committee)["total"], 1)
        self.assertIn("who counted", self.status(403, lambda: c.approve_shortage(short["id"], self.req, self.db,
                                                                                   login("store1", "Committee"))))
        c.approve_shortage(short["id"], self.req, self.db, self.committee)
        self.assertEqual(self.oil()["remaining"], 17)
        led = c.ledger(1, self.db, self.counter)
        self.assertEqual(led["entries"][-1]["balance"], 17)
        extra = self.count(19)                                                          # 2 L more than the book
        self.assertEqual(extra["result"], "Extra")
        self.assertEqual(self.oil()["remaining"], 17)                                   # verified like any manual entry
        # 2026-12-09: no second count while that extra waits — it would add the same extra twice
        self.assertIn("earlier count", self.status(409, lambda: self.count(19)))
        self.assertIn("earlier count", self.status(409, lambda: self.count(15)))
        s.verify_manual(extra["id"], self.req, self.db, self.committee)
        self.assertEqual(self.oil()["remaining"], 19)
        self.assertEqual(self.count(19)["result"], "Matches")                          # verified: counting is open again
        extra2 = self.count(21)
        s.reject_manual(extra2["id"], s.ReasonIn(reason="Miscounted"), self.req, self.db, self.committee)
        self.assertEqual(self.count(19)["result"], "Matches")                          # rejected: open again too

    def test_verify_and_reject_of_an_entry_lock_it_first(self):
        """QA 2026-12-13 (5-1): a verify and a reject sent together give one decision."""
        from tests.lock_spy import locked_tables
        extra = self.count(22)                                                          # 2 L more than the book (20)
        self.assertEqual(extra["result"], "Extra")
        with locked_tables() as seen:
            s.verify_manual(extra["id"], self.req, self.db, self.committee)
        self.assertEqual(seen[0], "manual_stock_entries")
        with locked_tables() as seen:
            self.assertIn("already verified", self.status(409, lambda: s.reject_manual(
                extra["id"], s.ReasonIn(reason="Miscounted"), self.req, self.db, self.committee)))
        self.assertEqual(seen[0], "manual_stock_entries")

    def test_count_shortage_rejected_changes_nothing(self):
        short = self.count(15)
        c.reject_shortage(short["id"], s.ReasonIn(reason="Recount tomorrow"), self.req, self.db, self.committee)
        self.assertEqual(self.oil()["remaining"], 20)
        self.status(409, lambda: c.approve_shortage(short["id"], self.req, self.db, self.committee))

    def test_who_counts_and_who_decides(self):
        from app.routers.consumables import router
        dep = lambda path: next(d for rt in router.routes if rt.path == path for d in rt.dependant.dependencies if d.name == "user").call
        for u in (self.counter, self.committee):
            self.status(403, lambda: dep("/api/stores/consumables/{cid}/count")(u))
        self.status(403, lambda: dep("/api/stores/consumables/use/{uid}/approve")(login("store1", "Store Manager")))

    # ── QA 2026-12-13 group L ──
    def test_used_for_is_at_most_80_characters_with_a_plain_message(self):
        """6-10: the screen showed the server's raw "String should have at most 80 characters"."""
        with self.assertRaises(ValidationError) as cm:
            c.UseIn(category_id=1, quantity=1, purpose="x" * 81, used_on=TODAY)
        self.assertIn("Used for: at most 80 characters.", str(cm.exception))
        self.assertEqual(len(c.UseIn(category_id=1, quantity=1, purpose=" " + "x" * 80 + " ", used_on=TODAY).purpose), 80)

    def test_shortage_shows_who_counted_by_name(self):
        """6-14: the shortage box named the login ("store1")."""
        self.db.add(User(username="store1", employee_id="EMP-S1", name="Sri Store Keeper", password_hash="x", role="Store Manager"))
        self.db.commit()
        self.count(17)
        row = c.count_pending(self.db, self.committee)["items"][0]
        self.assertEqual((row["created_by"], row["created_by_name"]), ("store1", "Sri Store Keeper"))

    def test_move_error_says_location_not_set(self):
        """6-12: the Move error said "is at —." where the screen says "Location not set"."""
        self.db.add(StoreLocation(id=7, code="L7", name="Main Vault", active=True)); self.db.commit()
        msg = self.status(422, lambda: c.move_stock(c.MoveIn(category_id=1, quantity=500, to_location_id=7),
                                                    self.req, self.db, self.admin))
        self.assertIn("is at Location not set.", msg)

    # AUD-6.01 (2026-12-15): a use "From: Location not set" took the stock from another location
    def kept(self):
        rows = c.batches(self.db, self.db.get(DonationCategory, 1))
        return {k["location"] or "not set": k["left"] for k in c.where_kept(rows, {7: "Main Vault"})}

    def unplaced_use(self, qty, **kw):
        return c.record_use(c.UseIn(category_id=1, quantity=qty, purpose="Nithya Pooja – Deepam", used_on=TODAY,
                                    from_unplaced=True, **kw), self.req, self.db, self.counter)

    def test_a_use_from_location_not_set_takes_only_unplaced_stock(self):
        self.db.add(StoreLocation(id=7, code="L7", name="Main Vault", active=True)); self.db.commit()
        c.move_stock(c.MoveIn(category_id=1, quantity=12, to_location_id=7), self.req, self.db, self.admin)
        self.assertEqual(self.kept(), {"Main Vault": 12, "not set": 8})
        out = self.unplaced_use(5)
        self.assertEqual(self.kept(), {"Main Vault": 12, "not set": 3})              # the vault is untouched
        self.assertEqual(c._slip(self.db, self.db.get(c.ConsumableUse, out["id"]))["location"], "Location not set")
        self.assertIn("Only 3 Liters of Oil is at Location not set", self.status(422, lambda: self.unplaced_use(4)))
        self.assertEqual(self.kept(), {"Main Vault": 12, "not set": 3})
        self.use(3)                                                                    # an older-style use ("any") as before
        self.assertEqual(sum(self.kept().values()), 12)

    def test_use_limits_and_low_stock(self):
        self.status(422, lambda: self.use(21))                                           # only 20 left
        r = self.use(12)
        self.assertEqual((r["remaining"], r["low"]), (8, True))                          # at/below 10 → low
        self.assertIn("Only 8", self.status(422, lambda: self.use(9)))
        self.status(422, lambda: self.use(1, when=TODAY + timedelta(days=1)))            # future
        self.status(422, lambda: self.use(1, when=TODAY - timedelta(days=11)))           # before start
        self.status(422, lambda: self.use(1, cid=2))                                     # tagged item
        with self.assertRaises(ValidationError):
            c.UseIn(category_id=1, quantity=0, purpose="x", used_on=TODAY)
        with self.assertRaises(ValidationError):
            c.UseIn(category_id=1, quantity=1, purpose="  ", used_on=TODAY)

    def test_back_dated_use_checks_that_day_and_later_days(self):
        """2026-12-09: a use dated earlier must fit the stock of that day, and must not leave a later day
        below zero (the uses already entered after it)."""
        from datetime import datetime
        from app.models import ManualStockEntry
        self.assertIn("was in stock on", self.status(422, lambda: self.use(5, when=TODAY - timedelta(days=5))))   # oil came on day −2
        self.use(15, when=TODAY - timedelta(days=1))                                     # day −1 closes at 5
        self.db.add(ManualStockEntry(code="MSE-0001", category_id=1, item_name="Oil", quantity=10, unit="Liters",
                                     source="Purchased", reason="Bought", status="Verified", verified_by="Committee1",
                                     verified_at=datetime(TODAY.year, TODAY.month, TODAY.day, 6, 30)))   # noon IST today
        self.db.commit()
        self.assertEqual(self.oil()["remaining"], 15)
        self.assertIn("Only 5", self.status(422, lambda: self.use(8, when=TODAY - timedelta(days=1))))   # only 5 that day
        self.assertIn("less than nothing", self.status(422, lambda: self.use(6, when=TODAY - timedelta(days=2))))
        self.use(5, when=TODAY - timedelta(days=2))                                      # fits every day after
        self.assertEqual(self.oil()["remaining"], 10)
        self.use(10)                                                                      # today: the purchase is here
        self.assertEqual(self.oil()["remaining"], 0)

    def test_cancel_use_and_ledger(self):
        u = self.use(5)
        c.cancel_use(u["id"], s.ReasonIn(reason="Entered twice by mistake"), self.req, self.db, self.admin)
        self.status(409, lambda: c.cancel_use(u["id"], s.ReasonIn(reason="again please"), self.req, self.db, self.admin))
        self.use(3)
        led = c.ledger(1, self.db, self.counter)
        self.assertEqual([(e["kind"], e["in"], e["out"], e["status"], e["balance"]) for e in led["entries"]],
                         [("Donation", 20, None, "Active", 20), ("Use", None, 5, "Cancelled", 20), ("Use", None, 3, "Active", 17)])
        self.assertEqual(led["remaining"], 17)

    def test_issue_slip(self):
        from app.models import User
        self.db.add(User(username="counter1", employee_id="EMP-T1", name="K. Srinivas", password_hash="x", role="Counter Staff")); self.db.commit()
        u = c.record_use(c.UseIn(category_id=1, quantity=3, purpose="Annadanam", issued_to="Priest Sharma",
                                 used_on=TODAY, notes="Evening"), self.req, self.db, self.counter)
        slip = u["slip"]
        self.assertEqual((slip["code"], slip["item"], slip["unit"], slip["quantity"], slip["purpose"], slip["issued_to"],
                          slip["issued_by"], slip["status"]),
                         ("USE-0001", "Oil", "Liters", 3.0, "Annadanam", "Priest Sharma", "K. Srinivas", "Active"))
        c.cancel_use(u["id"], s.ReasonIn(reason="Wrong item"), self.req, self.db, self.admin)
        again = c.use_slip(u["id"], self.db, self.counter)                 # reprint shows it cancelled
        self.assertEqual((again["status"], again["cancel_reason"]), ("Cancelled", "Wrong item"))
        self.status(404, lambda: c.use_slip(999, self.db, self.counter))

    def test_start_date_rules(self):
        # Administrator only; fixed once any use is recorded (Stores audit, 2026-11-15) — moving it would
        # quietly change every balance
        self.status(422, lambda: c.set_start(c.StartIn(start_date=TODAY + timedelta(days=1)), self.req, self.db, self.admin))
        c.set_start(c.StartIn(start_date=TODAY - timedelta(days=60)), self.req, self.db, self.admin)   # before any use
        self.assertEqual(self.oil()["received"], 520)                                    # old donation now counted
        self.use(2, when=TODAY - timedelta(days=5))
        for day in (TODAY - timedelta(days=1), TODAY - timedelta(days=90)):
            self.assertIn("fixed now", self.status(409, lambda: c.set_start(c.StartIn(start_date=day), self.req, self.db, self.admin)))

    def test_void_cannot_make_balance_negative(self):
        self.use(15)                                             # 20 received, 5 left
        d = self.db.query(Donation).filter(Donation.receipt_no == "R-1").one()
        self.assertIn("negative", self.status(409, lambda: dn.delete_donation(d.id, DonationVoidIn(reason='test void'), self.req, self.db, self.admin)))
        self.db.add(Donation(receipt_no="R-2", donor_name="Y", donation_type="Material", fund="Oil", amount=0, quantity=3,
                             unit="Liters", mode="-", donated_on=TODAY))
        self.db.commit()
        d2 = self.db.query(Donation).filter(Donation.receipt_no == "R-2").one()
        dn.delete_donation(d2.id, DonationVoidIn(reason='test void'), self.req, self.db, self.admin)  # 8 left, voiding 3 is fine
        self.assertEqual(self.oil()["remaining"], 5)

    def test_category_with_stock_is_protected(self):
        self.use(2)
        oil = self.db.get(DonationCategory, 1)
        self.assertIn("Renaming", self.status(409, lambda: dm.update_category(1, {"name": "Oil (Til)"}, self.req, self.db, self.admin)))
        self.assertIn("tracking", self.status(409, lambda: dm.update_category(1, {"tracking": "Tagged", "id_prefix": "OIL"}, self.req, self.db, self.admin)))
        self.assertIn("unit", self.status(409, lambda: dm.update_category(1, {"unit": "Kg"}, self.req, self.db, self.admin)))
        self.status(409, lambda: dm.delete_category(1, self.req, self.db, self.admin))
        self.status(409, lambda: dm.reset_categories(self.req, self.db, self.admin))
        # harmless edits still work
        out = dm.update_category(1, {"name": "Oil", "unit": "Liters", "tracking": "Quantity", "low_stock_level": 5,
                                     "description": "Til oil for deepam"}, self.req, self.db, self.admin)
        self.assertEqual((out["low_stock_level"], oil.description), (5.0, "Til oil for deepam"))


if __name__ == "__main__":
    unittest.main()
