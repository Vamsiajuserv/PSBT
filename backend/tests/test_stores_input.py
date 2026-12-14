"""Stores bad input (QA 2026-12-13):
6-4  a quantity with more than 3 decimals (0.0001) was accepted and stored as 0 — a use / move got a slip
     number for nothing. Every store quantity now refuses it (422), money more than 2 decimals.
5-9  Issue "Return by" at most 1 year ahead (9999-12-31 never went overdue).
5-10 a correction body that leaves out a field keeps that field (it was wiped).
Run from backend/:
    python -m unittest discover -s tests -t .
"""
from datetime import timedelta
from decimal import Decimal

from pydantic import ValidationError

from app.helpers import ist_today
from app.models import StockItem
from app.routers import consumables as cs
from app.routers import stores as r
from app.routers import stores_issue as si
from app.routers import stores_receive as rc
from tests.test_issue_missing import Base_


class QuantityDecimals(Base_):
    MODELS = ((cs.UseIn, "quantity"), (cs.MoveIn, "quantity"), (cs.WriteOffIn, "quantity"), (cs.CountIn, "counted"),
              (r.ManualIn, "quantity"), (rc.ReceiveIn, "quantity"), (rc.RestIn, "quantity"),
              (rc.HundiLineIn, "quantity"), (r.CorrectIn, "weight_g"), (si.ReturnLine, "weight_g"))

    def errors_on(self, model, field, value):
        try:
            model.model_validate({field: value})
        except ValidationError as e:
            return [x["type"] for x in e.errors() if x["loc"] == (field,)]
        return []

    def test_more_than_three_decimals_is_refused(self):
        for model, field in self.MODELS:
            for bad in ("0.0001", "1.0005", 0.0004, "NaN", "Infinity"):
                self.assertTrue(self.errors_on(model, field, bad), f"{model.__name__}.{field} took {bad}")
            self.assertEqual(self.errors_on(model, field, "1.005"), [], model.__name__)   # 3 decimals are fine

    def test_money_more_than_two_decimals_is_refused(self):
        for model, field in ((r.ManualIn, "bill_amount"), (r.CorrectIn, "est_value")):
            self.assertTrue(self.errors_on(model, field, "10.555"), model.__name__)
            self.assertEqual(self.errors_on(model, field, "10.55"), [], model.__name__)


class ReturnByLimit(Base_):
    def test_return_by_at_most_one_year_ahead(self):
        far = ist_today() + timedelta(days=366)
        self.assertIn("1 year", self.status(422, lambda: self.issue([1], return_by=far)))
        self.status(422, lambda: self.issue([1], return_by=ist_today().replace(year=9999, month=12, day=31)))
        self.assertEqual(self.db.get(StockItem, 1).status, "In Store")
        slip = self.issue([1], return_by=ist_today() + timedelta(days=365))
        self.assertEqual(slip["return_by"], str(ist_today() + timedelta(days=365)))


class CorrectionKeepsFieldsLeftOut(Base_):
    def fix(self, **kw):
        return r.correct_item(1, r.CorrectIn(reason="Checked again", **kw), self.req, self.db, self.officer)

    def test_a_field_left_out_is_kept(self):
        self.fix(description="Silver lamp", details="Small")
        out = self.fix(weight_g=Decimal("26"))                                   # only the weight sent
        item = self.db.get(StockItem, 1)
        self.assertEqual((item.description, item.details, float(item.weight_g)), ("Silver lamp", "Small", 26.0))
        self.assertEqual(out["description"], "Silver lamp")
        self.fix(details=None)                                                   # sent empty: cleared
        self.assertEqual((item.description, item.details), ("Silver lamp", None))
        self.assertIn("Nothing", self.status(422, lambda: self.fix()))           # nothing sent: nothing changed
        self.assertIn("weight", self.status(422, lambda: self.fix(weight_g=None)))   # gold / silver: grams stay required
