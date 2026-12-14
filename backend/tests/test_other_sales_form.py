"""Other Sales entry form (FORM-RULES 2026-12-09): the server refuses what the screen refuses —
missing weight / rate / material / buyer name, zero amounts, long names — with 422 and a plain
message. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.waste_fixture import old_paper
from app.models import Base, User, WasteSale
from app.routers import waste as w
from tests.committee_fixture import approver


class OtherSaleForm(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        self.counter = User(id=1, employee_id="E1", username="counter1", name="Counter", role="Counter Staff",
                            modules="Counter", password_hash="x", is_active=True)
        self.db.add(self.counter); self.db.commit()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        for target in ("app.staff_alerts.other_sale_alert", "app.routers.waste.log_action"):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def sell(self, **kw):
        body = {"material": old_paper(self.db), "weight_kg": 10, "rate": 20, "buyer_name": "Raju Scrap", "mode": "Cash",
                "committee_member_id": approver(self.db), **kw}
        return w.create_sale(body, self.req, self.db, self.counter)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_required_fields_are_refused_with_422(self):
        self.assertIn("Weight", self.refused(422, lambda: self.sell(weight_kg=None)))
        self.assertIn("Weight", self.refused(422, lambda: self.sell(weight_kg="")))
        self.assertIn("Rate", self.refused(422, lambda: self.sell(rate=None)))
        self.assertIn("Material", self.refused(422, lambda: self.sell(material="  ")))
        self.refused(422, lambda: self.sell(weight_kg="ten"))
        self.assertEqual(self.db.query(WasteSale).count(), 0)

    def test_buyer_name_is_required_and_kept_short(self):
        self.assertIn("buyer's name", self.refused(422, lambda: self.sell(buyer_name="   ")))
        self.assertIn("120", self.refused(422, lambda: self.sell(buyer_name="R" * 121)))
        # digits only = a mobile typed into the name box, refused like Auction / Open Sale (QA 2026-12-13, 4-16)
        self.assertIn("in letters", self.refused(422, lambda: self.sell(buyer_name="12345")))
        self.assertEqual(self.sell(buyer_name="రాజు 2")["vendor_name"], "రాజు 2")       # Telugu letters are letters
        self.assertIn("120", self.refused(422, lambda: self.sell(material="M" * 121)))
        self.assertEqual(self.sell(buyer_name="  Raju  ")["vendor_name"], "Raju")

    def test_weight_and_rate_above_zero(self):
        self.refused(422, lambda: self.sell(weight_kg=0))
        self.refused(422, lambda: self.sell(rate=-5))
        self.assertEqual(float(self.sell()["amount"]), 200.0)


if __name__ == "__main__":
    unittest.main()
