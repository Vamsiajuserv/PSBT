"""Other Sales and the Vendor Master: bad input is refused BEFORE anything is saved (QA 2026-12-13).
4-2  weight / rate "NaN", "Infinity", 1e20 → 422 and no row (it was committed, then a 500 that broke the
     list, stats and Daily Closing for everyone); a bad stored row no longer breaks them.
4-5  material from the Other Material Master (active only); vendor must exist (404) and be active (422).
4-11 vendor name required / ≤ 120, active a real true / false, the same name + mobile twice → 409.
4-12 too big a weight, an unknown unit, a reject reason over 300 letters → 422; more than 2 decimals → 422.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, User, WasteSale, WasteVendor
from app.routers import daily_closing as dc
from app.routers import waste as w
from tests.committee_fixture import approver
from tests.waste_fixture import old_paper

ADMIN = SimpleNamespace(id=2, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class Base_(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.counter = User(id=1, employee_id="E1", username="counter1", name="Counter", role="Counter Staff",
                            modules="Counter", password_hash="x", is_active=True)
        self.db.add(self.counter); self.db.commit()
        for target in ("app.staff_alerts.other_sale_alert", "app.routers.waste.log_action",
                       "app.routers.waste.assert_txn_date_open"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail


class OtherSaleInput(Base_):
    def sell(self, **kw):
        body = {"material": old_paper(self.db), "weight_kg": 10, "rate": 20, "buyer_name": "Raju Scrap",
                "mode": "Cash", "committee_member_id": approver(self.db), **kw}
        return w.create_sale(body, REQ, self.db, self.counter)

    def test_nan_infinity_and_huge_numbers_are_refused_and_nothing_is_saved(self):
        for bad in ("NaN", "nan", "Infinity", "-Infinity", "1e20", 99999999999, True, "ten"):
            self.refused(422, lambda: self.sell(weight_kg=bad))
            self.refused(422, lambda: self.sell(rate=bad))
        self.assertIn("too large", self.refused(422, lambda: self.sell(weight_kg=1_000_000, rate=1000)))   # amount
        self.assertEqual(self.db.query(WasteSale).count(), 0)
        s = self.sell(weight_kg="2.5", rate="12.40")
        self.assertEqual((s["weight_kg"], s["rate"], s["amount"]), (2.5, 12.4, 31.0))

    def test_more_than_two_decimals_is_refused_not_rounded(self):
        self.assertIn("2 decimal", self.refused(422, lambda: self.sell(weight_kg="1.235")))
        self.assertIn("2 decimal", self.refused(422, lambda: self.sell(rate="10.555")))
        self.assertEqual(self.sell(weight_kg="1.230")["weight_kg"], 1.23)      # a trailing zero is fine

    def test_material_from_the_master_active_only(self):
        self.assertIn("Other Material Master", self.refused(422, lambda: self.sell(material="Unobtainium")))
        old_paper(self.db, "Old Iron", active=False)
        self.assertIn("switched off", self.refused(422, lambda: self.sell(material="Old Iron")))
        self.assertEqual(self.db.query(WasteSale).count(), 0)
        self.assertEqual(self.sell(material="  old paper ")["material"], "Old Paper")   # the master's spelling

    def test_vendor_must_exist_and_be_active(self):
        self.refused(422, lambda: self.sell(vendor_id="abc"))
        self.assertIn("Vendor not found", self.refused(404, lambda: self.sell(vendor_id=999999)))
        self.db.add_all([WasteVendor(id=1, code="WV01", name="Raju Scrap", active=True),
                         WasteVendor(id=2, code="WV02", name="Old Vendor", active=False)])
        self.db.commit()
        self.assertIn("switched off", self.refused(422, lambda: self.sell(vendor_id=2)))
        self.assertEqual(self.db.query(WasteSale).count(), 0)
        self.assertEqual(self.sell(vendor_id="1")["vendor_name"], "Raju Scrap")

    def test_unit_from_the_list(self):
        self.assertIn("unit", self.refused(422, lambda: self.sell(unit="U" * 25)))
        self.assertEqual(self.sell(unit="Tonne")["unit"], "Tonne")
        old_paper(self.db, "Coir Rope", unit="Coil")                     # the material's own unit is fine
        self.assertEqual(self.sell(material="Coir Rope", unit="Coil")["unit"], "Coil")

    def test_reject_reason_at_most_300_letters(self):
        s = self.sell()
        with mock.patch.object(w, "check_approver", return_value=None):
            self.assertIn("300", self.refused(422, lambda: w.reject_sale(s["id"], {"reason": "x" * 301}, REQ, self.db, ADMIN)))
            self.refused(422, lambda: w.reject_sale(s["id"], {"reason": "   "}, REQ, self.db, ADMIN))
            out = w.reject_sale(s["id"], {"reason": "Weight was wrong"}, REQ, self.db, ADMIN)
        self.assertEqual(out["verification_status"], "Rejected")


class BadStoredRow(Base_):
    """A NaN saved before the rule (Postgres numeric holds NaN) never takes a screen down."""
    def test_sale_dict_and_daily_closing_skip_non_finite_values(self):
        row = SimpleNamespace(id=1, code="WMS-1", vendor_name="X", mobile=None, material="Old Paper", unit=None,
                              weight_kg=Decimal("NaN"), rate=Decimal("10"), amount=Decimal("Infinity"),
                              void_reason=None, mode="Cash", txn_ref=None, paid_at=None, verified_by=None,
                              verification_status=None, verified_at=None, rejection_reason=None,
                              committee_member_id=None, committee_member=None, payment_ref=None, status="Paid",
                              sold_on=None, created_by="c", created_at=None)
        d = w._sale(row)
        self.assertEqual((d["weight_kg"], d["rate"], d["amount"]), (0.0, 10.0, 0.0))
        q = mock.MagicMock()
        q.filter.return_value = q
        q.all.return_value = [SimpleNamespace(amount=Decimal("NaN"), mode="Cash"),
                              SimpleNamespace(amount=Decimal("50"), mode="Cash")]
        db = mock.MagicMock(); db.query.return_value = q
        head = dc._head(db, "Other Material Sales", WasteSale, "amount", WasteSale.id, date(2026, 12, 13), "mode")
        self.assertEqual((head["total"], head["count"]), (50.0, 1))

    def test_list_total_counts_only_the_filtered_live_rows(self):
        sell = lambda **kw: w.create_sale({"material": old_paper(self.db), "weight_kg": 1, "rate": 100,
                                           "buyer_name": "Raju", "mode": "Cash",
                                           "committee_member_id": approver(self.db), **kw}, REQ, self.db, self.counter)
        a, b = sell(), sell()
        self.db.get(WasteSale, b["id"]).status = "Void"; self.db.commit()
        out = w.list_sales(q="", material="", mode="", start=None, end=None, sort_by="", sort_dir="desc",
                           col_filters="", page=1, size=50, db=self.db, user=ADMIN)
        self.assertEqual((out["total"], out["total_amount"]), (2, 100.0))
        st = w.stats(db=self.db, user=ADMIN)
        self.assertEqual(st["total_amount"], 100.0)


class VendorMaster(Base_):
    def create(self, **kw):
        return w.create_vendor({"name": "Raju Scrap", "phone": "9876500011", **kw}, REQ, self.db, ADMIN)

    def update(self, vid, **kw):
        return w.update_vendor(vid, dict(kw), REQ, self.db, ADMIN)

    def test_name_required_trimmed_and_within_120(self):
        for bad in ("", "   ", None):
            self.assertIn("Vendor name", self.refused(422, lambda: self.create(name=bad)))
        self.assertIn("120", self.refused(422, lambda: self.create(name="V" * 121)))
        self.refused(422, lambda: self.create(active="no"))
        self.assertEqual(self.db.query(WasteVendor).count(), 0)
        v = self.create(name="  Raju Scrap  ")
        self.assertEqual(v["name"], "Raju Scrap")
        for bad in ("", "   ", None):
            self.refused(422, lambda: self.update(v["id"], name=bad))
        self.refused(422, lambda: self.update(v["id"], name="V" * 121))
        self.refused(422, lambda: self.update(v["id"], active="no"))
        self.assertEqual(self.db.get(WasteVendor, v["id"]).name, "Raju Scrap")

    def test_the_same_name_and_mobile_twice_is_409(self):
        v = self.create()
        self.assertIn(v["code"], self.refused(409, lambda: self.create(name="raju scrap")))
        other = self.create(phone="9876500012")                          # another mobile: another vendor
        self.refused(409, lambda: self.update(other["id"], phone="9876500011"))
        self.update(v["id"], active=False)
        self.assertTrue(self.create()["active"])                          # the old one is switched off
        self.assertEqual(self.update(other["id"], name="Raju Scrap Two")["name"], "Raju Scrap Two")


if __name__ == "__main__":
    unittest.main()
