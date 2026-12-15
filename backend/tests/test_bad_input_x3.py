"""Bad input never ends in a 500 — AUD-2.03 and group X3 (audit 2026-12-15).

Text longer than its column, numbers too large for it, 1e400, a malformed backup file, a list limit of -1,
"active": "no" — each is now a 422 / 400 / 409 with a message, never "Internal Server Error".
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import inspect
import unittest
from decimal import Decimal
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DataError
from sqlalchemy.orm import sessionmaker

from app import errors, schemas
from app.models import Base, Booking, Pooja, PoojaPlan, Seva, WasteMaterial
from app.routers import backup as bk
from app.routers import dashboard as dash
from app.routers import donation_master as dm
from app.routers import masters as ms
from app.routers import poojas as pj
from app.routers import sevas as sv

ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class _Db(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        self.db.rollback()
        return cm.exception.detail


# ── the safety net (app/errors.py) ───────────────────────────────────────────────
class SafetyNet(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        errors.register(app)

        class Body(BaseModel):
            amount: Decimal

        @app.post("/money")
        def money(body: Body):
            return {"ok": True}

        @app.post("/too-long")
        def too_long():
            raise DataError("INSERT …", {}, Exception("value too long for type character varying(40)"))

        self.client = TestClient(app, raise_server_exceptions=False)

    def test_1e400_is_a_422_not_a_500(self):                      # AUD-3.04
        r = self.client.post("/money", content='{"amount": 1e400}', headers={"content-type": "application/json"})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn("detail", r.json())

    def test_ordinary_bad_input_keeps_the_usual_422_shape(self):
        r = self.client.post("/money", json={"amount": "abc"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"][0]["loc"], ["body", "amount"])

    def test_a_value_too_long_for_the_database_is_a_422(self):
        r = self.client.post("/too-long")
        self.assertEqual((r.status_code, r.json()["detail"]), (422, errors.TOO_LONG))

    def test_the_real_app_has_the_handlers(self):
        from fastapi.exceptions import RequestValidationError
        from app.main import app
        self.assertIs(app.exception_handlers[RequestValidationError], errors.validation_error)
        self.assertIs(app.exception_handlers[DataError], errors.data_error)


# ── AUD-2.03: booking text = the column sizes ────────────────────────────────────
class BookingText(unittest.TestCase):
    def quick(self, **kw):
        return schemas.QuickCreateBookingIn(**{"devotee_name": "Ravi", "mobile": "9000000101", "amount": 20, **kw})

    def test_devotee_name_at_most_120(self):
        self.assertEqual(len(self.quick(devotee_name="R" * 120).devotee_name), 120)
        with self.assertRaises(ValidationError):
            self.quick(devotee_name="R" * 121)

    def test_nakshatram_and_rasi_as_long_as_on_the_devotee(self):
        q = self.quick(nakshatram="N" * 80, rasi="R" * 80)               # the Devotee form allows 80
        self.assertEqual((len(q.nakshatram), len(q.rasi)), (80, 80))
        with self.assertRaises(ValidationError):
            self.quick(nakshatram="N" * 81)
        self.assertEqual(Booking.__table__.c.nakshatram.type.length, 80)
        self.assertEqual(Booking.__table__.c.rasi.type.length, 80)

    def test_the_live_column_is_widened_at_startup(self):
        from app.migrate import COLUMN_WIDENINGS
        self.assertIn(("bookings", "nakshatram", 80), COLUMN_WIDENINGS)
        self.assertIn(("bookings", "rasi", 80), COLUMN_WIDENINGS)

    def test_booking_create_limits(self):
        base = dict(devotee_name="Ravi", seva_name="Archana", amount=20)
        schemas.BookingCreate(**base)
        for field, n in (("devotee_name", 121), ("seva_name", 121), ("gothram", 81), ("vehicle_no", 21)):
            with self.assertRaises(ValidationError, msg=field):
                schemas.BookingCreate(**{**base, field: "x" * n})


# ── AUD-2.10: Sevas ──────────────────────────────────────────────────────────────
class Sevas(_Db):
    def test_blank_name_negative_fee_and_long_category_refused(self):
        with self.assertRaises(ValidationError):
            schemas.SevaIn(name="  ", amount=10)
        with self.assertRaises(ValidationError):
            schemas.SevaIn(name="Archana", amount=-50)
        with self.assertRaises(ValidationError):
            schemas.SevaIn(name="Archana", amount=10, category="X" * 500)
        self.assertEqual(schemas.SevaIn(name="  Archana ", amount=0).name, "Archana")

    def test_a_seva_used_by_bookings_is_not_deleted(self):
        self.db.add_all([Seva(id=1, code="SV01", name="Archana", amount=20), Seva(id=2, code="SV02", name="Unused", amount=5),
                         Booking(booking_code="BK1", devotee_name="Ravi", seva_name="Archana", seva_id=1, amount=20)])
        self.db.commit()
        msg = self.refused(409, lambda: sv.delete_seva(1, REQ, db=self.db, user=ADMIN))
        self.assertIn("used by 1 booking", msg)
        self.assertIsNotNone(self.db.get(Seva, 1))
        sv.delete_seva(2, REQ, db=self.db, user=ADMIN)
        self.assertIsNone(self.db.get(Seva, 2))


# ── AUD-3.03: Hundi + Donation Master ────────────────────────────────────────────
class HundiAndDonationMaster(_Db):
    def test_hundi_text_limits(self):
        with self.assertRaises(ValidationError):
            schemas.HundiDepositIn(bank_name="SBI", bank_ref="R" * 61)
        self.assertEqual(len(schemas.HundiDepositIn(bank_ref="R" * 60).bank_ref), 60)
        denom = schemas.HundiCreate.model_fields["denomination"]
        self.assertEqual([m.max_length for m in denom.metadata if hasattr(m, "max_length")], [40])

    def cat(self, **kw):
        return dm.create_category({"name": "QA Oil", "type": "Material", "unit": "Liters", "tracking": "Quantity", **kw},
                                  REQ, db=self.db, user=ADMIN)

    def test_numbers_too_large_are_a_422(self):
        self.assertIn("at most 99,999,999", self.refused(422, lambda: self.cat(low_stock_level="9999999999")))
        self.assertIn("at most 99,999,999", self.refused(422, lambda: self.cat(name="QA Lamp", type="Material", unit="Nos",
                                                                                tracking="Tagged", id_prefix="LMP",
                                                                                default_value="99999999999")))
        self.assertIn("must be a number", self.refused(422, lambda: self.cat(low_stock_level="Infinity")))
        self.assertEqual(float(self.cat(low_stock_level="10")["low_stock_level"]), 10)

    def test_active_must_be_yes_or_no(self):
        self.refused(422, lambda: self.cat(active="abc"))
        self.refused(422, lambda: self.cat(active="false"))       # text is not a yes / no


# ── AUD-4.05: Auctions ───────────────────────────────────────────────────────────
class AuctionText(unittest.TestCase):
    def test_item_and_winner_at_the_column_sizes(self):
        with self.assertRaises(ValidationError):
            schemas.AuctionEditIn(item="Q" * 161, reason="QA reason")
        with self.assertRaises(ValidationError):
            schemas.AuctionEditIn(winner="W" * 121, reason="QA reason")
        with self.assertRaises(ValidationError):
            schemas.AuctionResultIn(status="In Progress", winner="W" * 121)


# ── AUD-1.08: Audit list limit ───────────────────────────────────────────────────
class AuditLimit(unittest.TestCase):
    def test_limit_is_1_to_10000(self):
        p = inspect.signature(dash.audit).parameters["limit"].default
        bounds = {type(m).__name__: m for m in p.metadata}
        self.assertEqual((bounds["Ge"].ge, bounds["Le"].le, p.default), (1, 10000, 100))


# ── AUD-005: backup file structure ───────────────────────────────────────────────
class BackupStructure(unittest.TestCase):
    def test_tables_not_a_dict_or_rows_not_a_list_is_a_400(self):
        for snap in ({"tables": "x"}, {"tables": ["devotees"]}, {"tables": {"devotees": "x"}},
                     {"tables": {"devotees": [1, 2]}}):
            with self.assertRaises(HTTPException, msg=snap) as cm:
                bk._validate(snap)
            self.assertEqual(cm.exception.status_code, 400)

    def test_a_good_file_still_validates(self):
        out = bk._validate({"schema_version": bk.SCHEMA_VERSION, "tables": {"devotees": [{"id": 1}]}})
        self.assertEqual(out["table_counts"], {"devotees": 1})


# ── AUD-4.06 / AUD-2.11: masters' active flags and plan names ────────────────────
class MasterFlags(_Db):
    def test_other_material_active_no_is_off_not_a_500(self):
        x = ms.wm_create({"name": "QA Paper", "active": "no"}, REQ, db=self.db, user=ADMIN)
        self.assertFalse(self.db.get(WasteMaterial, x["id"]).active)
        ms.wm_update(x["id"], {"active": True}, REQ, db=self.db, user=ADMIN)
        ms.wm_update(x["id"], {"active": "false"}, REQ, db=self.db, user=ADMIN)
        self.assertFalse(self.db.get(WasteMaterial, x["id"]).active)    # was switched ON

    def test_pooja_active_text_and_a_number_plan_name_are_refused(self):
        self.db.add_all([Pooja(id=1, code="P1", name="Archana", category="Daily"),
                         PoojaPlan(id=1, pooja_id=1, plan_name="Daily", time_slots="11:30 AM", fee=20)])
        self.db.commit()
        self.refused(422, lambda: pj.set_active(1, {"active": "false"}, REQ, db=self.db, user=ADMIN))
        self.assertTrue(self.db.get(Pooja, 1).active is not False)
        self.assertIn("Plan name must be text", self.refused(422, lambda: pj._add_plan({"plan_name": 5})))
        self.refused(422, lambda: pj.update_pooja(1, {"active": "no"}, REQ, db=self.db, user=ADMIN))



# ── AUD-2.11 / AUD-4.06 remaining points (2026-12-15) ─────────────────────────────
class PoojaLongText(_Db):
    def setUp(self):
        super().setUp()
        self.db.add(Pooja(id=1, code="P1", name="Archana", category="Daily", description="old"))
        self.db.commit()

    def test_description_documents_and_materials_at_most_2000(self):
        for field, label in (("description", "Description"), ("docs_required", "Documents required"),
                             ("materials", "Materials")):
            msg = self.refused(422, lambda: pj.create_pooja({"name": "QA Long", field: "x" * 2001}, REQ,
                                                            db=self.db, user=ADMIN))
            self.assertEqual(msg, f"{label} can be at most 2000 letters.")
            self.refused(422, lambda: pj.update_pooja(1, {field: "x" * 20000}, REQ, db=self.db, user=ADMIN))
            self.refused(422, lambda: pj.update_pooja(1, {field: ["a"]}, REQ, db=self.db, user=ADMIN))
        self.assertEqual(self.db.get(Pooja, 1).description, "old")
        self.assertIsNone(self.db.query(Pooja).filter(Pooja.name == "QA Long").first())

    def test_up_to_2000_saves_trimmed_and_blank_clears(self):
        from unittest import mock
        with mock.patch.object(pj, "log_action"):
            pj.update_pooja(1, {"description": "  " + "d" * 2000 + " ", "materials": "Flowers, Ghee"}, REQ,
                            db=self.db, user=ADMIN)
            self.assertEqual(self.db.get(Pooja, 1).description, "d" * 2000)
            self.assertEqual(self.db.get(Pooja, 1).materials, "Flowers, Ghee")
            pj.update_pooja(1, {"description": ""}, REQ, db=self.db, user=ADMIN)
            self.assertIsNone(self.db.get(Pooja, 1).description)
            out = pj.create_pooja({"name": "QA Ok", "description": "Short", "plans": []}, REQ, db=self.db, user=ADMIN)
        self.assertEqual(out["description"], "Short")


class MasterRatesTwoDecimals(_Db):
    def test_three_decimals_refused_not_rounded(self):
        from app.models import AuctionItem
        msg = self.refused(422, lambda: ms.wm_create({"name": "QA Paper", "default_rate": 1.555}, REQ,
                                                     db=self.db, user=ADMIN))
        self.assertIn("at most 2 digits after the point", msg)
        self.assertIn("at most 2 digits", self.refused(
            422, lambda: ms.ai_create({"name": "QA Saree", "base_price": "1.555"}, REQ, db=self.db, user=ADMIN)))
        self.assertEqual(self.db.query(WasteMaterial).count() + self.db.query(AuctionItem).count(), 0)
        x = ms.wm_create({"name": "QA Paper", "default_rate": "12.50"}, REQ, db=self.db, user=ADMIN)
        self.assertEqual(self.db.get(WasteMaterial, x["id"]).default_rate, Decimal("12.50"))
        self.refused(422, lambda: ms.wm_update(x["id"], {"default_rate": "12.505"}, REQ, db=self.db, user=ADMIN))
        self.assertEqual(self.db.get(WasteMaterial, x["id"]).default_rate, Decimal("12.50"))
        a = ms.ai_create({"name": "QA Saree", "base_price": 100.5}, REQ, db=self.db, user=ADMIN)
        self.assertEqual(self.db.get(AuctionItem, a["id"]).base_price, Decimal("100.50"))
        ms.ai_update(a["id"], {"base_price": "100.000"}, REQ, db=self.db, user=ADMIN)     # trailing zeros are fine


if __name__ == "__main__":
    unittest.main()
