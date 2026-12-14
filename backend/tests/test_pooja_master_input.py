"""Pooja Master API and Pooja History paging — bad input refused with 422 / 409, never saved or a 500
(QA 2026-12-13, 2-8 and 2-22). Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, Pooja, PoojaPlan
from app.routers import pooja_history as ph
from app.routers import poojas as pj

ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class PoojaMasterInput(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(pj, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def create(self, **kw):
        body = {"name": "Abhishekam", "category": "Daily", "plans": [{"plan_name": "Daily", "fee": 100}], **kw}
        return pj.create_pooja(body, REQ, db=self.db, user=ADMIN)

    def update(self, pid, **kw):
        return pj.update_pooja(pid, dict(kw), REQ, db=self.db, user=ADMIN)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        self.db.rollback()
        return cm.exception.detail

    def test_name_required_2_to_120_and_unique(self):
        for bad in ("", "   ", None, "A"):
            self.refused(422, lambda: self.create(name=bad))
        self.assertIn("120", self.refused(422, lambda: self.create(name="A" * 121)))
        p = self.create(name="  Abhishekam  ")
        self.assertEqual(p["name"], "Abhishekam")
        self.assertIn("already exists", self.refused(409, lambda: self.create(name="abhishekam")))
        for bad in ("  ", None):
            self.refused(422, lambda: self.update(p["id"], name=bad))
        other = self.create(name="Archana")
        self.refused(409, lambda: self.update(other["id"], name="ABHISHEKAM"))
        self.assertEqual(self.update(p["id"], name="Abhishekam")["name"], "Abhishekam")   # its own name
        self.assertEqual(self.db.query(Pooja).count(), 2)

    def test_category_from_the_list(self):
        self.assertIn("category", self.refused(422, lambda: self.create(category="Bogus")))
        p = self.create()
        self.refused(422, lambda: self.update(p["id"], category="Bogus"))
        self.assertEqual(self.update(p["id"], category="Monthly")["category"], "Monthly")

    def test_duplicate_code_is_409_not_500(self):
        p = self.create()
        self.assertIn("code", self.refused(409, lambda: self.create(name="Archana", code=p["code"].lower())))
        self.assertEqual(self.create(name="Archana", code="  ")["code"][:2], "PJ")   # blank = a new code

    def test_plan_numbers_and_names(self):
        self.assertIn("number", self.refused(422, lambda: self.create(plans=[{"plan_name": "1-Day", "fee": 10,
                                                                               "validity_value": "abc"}])))
        self.refused(422, lambda: self.create(plans=[{"plan_name": "1-Day", "fee": 10, "duration_days": "abc"}]))
        self.refused(422, lambda: self.create(plans=[{"plan_name": "1-Day", "fee": 10, "validity_value": 1.5}]))
        self.refused(422, lambda: self.create(plans=[{"plan_name": "P" * 61, "fee": 10}]))
        self.assertIn("same name", self.refused(422, lambda: self.create(plans=[{"plan_name": "Daily", "fee": 10},
                                                                                {"plan_name": "daily", "fee": 20}])))
        self.assertEqual(self.db.query(Pooja).count(), 0)
        p = self.create(plans=[{"plan_name": "Monthly", "fee": 300, "validity_value": "30", "duration_days": 30}])
        self.assertEqual(p["plans"][0]["validity_value"], 30)
        self.refused(422, lambda: self.update(p["id"], plans=[{"plan_name": "Monthly", "validity_value": "abc"}]))
        self.refused(422, lambda: self.update(p["id"], plans=[{"plan_name": "A", "fee": 1}, {"plan_name": "A", "fee": 2}]))
        self.assertEqual(self.db.query(PoojaPlan).one().validity_value, 30)


class PoojaHistoryPaging(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()

    def page(self, page, size):
        return ph.list_history(q="", pooja="", plan="", status="", start=None, end=None, sort_by="", sort_dir="desc",
                               col_filters="", page=page, size=size, db=self.db, user=ADMIN)

    def test_page_and_size_are_bounded(self):
        self.assertEqual((self.page(0, 20)["page"], self.page(-3, 20)["page"]), (1, 1))
        self.assertEqual(self.page(1, 0)["size"], 1)
        self.assertEqual(self.page(1, 100000)["size"], ph.EXPORT_MAX_SIZE)   # the export's own cap
        self.assertEqual(self.page(1, 10000)["size"], 10000)
        with self.assertRaises(HTTPException) as cm:
            self.page(10001, 20)
        self.assertEqual(cm.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
