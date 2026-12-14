"""Users / Audit Trail / notification log bad input (QA 2026-12-13, 1-1): every one of these was a 500 —
a long name gave a login ID longer than its 60-letter column, an Employee ID too long or already used,
a Telugu name over 160 letters, is_active / twofa_enabled sent as null, an audit page 0 or below.
Now 422 / 409 with a plain message, nothing saved. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import AuditLog, Base, User
from app.routers import dashboard as dash
from app.routers import users as r
from app.schemas import UserCreate, UserUpdate

ADMIN = SimpleNamespace(id=1, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class UsersInput(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def add(self, **kw):
        body = dict(name="Ravi Kumar", role="Counter Staff", password="secret12", mobile="9000000101")
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def refused(self, fn, code=422):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_a_long_name_gives_a_login_id_that_fits_its_column(self):
        name = "Venkata " + "a" * 100                     # 108 letters: allowed as a name (≤ 120)
        u1 = self.add(name=name)
        u2 = self.add(name=name, mobile="9000000102")   # same name again: the counter is added within 60
        self.assertLessEqual(len(u1.username), 60)
        self.assertLessEqual(len(u2.username), 60)
        self.assertNotEqual(u1.username, u2.username)
        self.assertEqual(u1.name, name)

    def test_employee_id_too_long_or_already_used(self):
        self.assertIn("40", self.refused(lambda: self.add(employee_id="E" * 41)))
        self.add(employee_id="EMP001")
        self.assertIn("already used", self.refused(lambda: self.add(employee_id="emp001", mobile="9000000102"), 409))
        self.assertEqual(self.db.query(User).count(), 1)
        self.assertEqual(self.add(employee_id="  EMP002  ", mobile="9000000103").employee_id, "EMP002")

    def test_telugu_name_over_160_letters(self):
        self.assertIn("160", self.refused(lambda: self.add(name_te="ర" * 161)))
        u = self.add(name_te="రవి")
        self.assertIn("160", self.refused(lambda: r.update_user(u.id, UserUpdate(name_te="ర" * 161), REQ, db=self.db, admin=ADMIN)))
        self.assertEqual(self.db.get(User, u.id).name_te, "రవి")

    def test_null_switches_on_edit_mean_no_change(self):
        u = self.add(twofa_enabled=False)
        out = r.update_user(u.id, UserUpdate(is_active=None, twofa_enabled=None, name="Ravi K"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual((out.is_active, out.twofa_enabled, out.name), (True, False, "Ravi K"))
        out = r.update_user(u.id, UserUpdate(is_active=False), REQ, db=self.db, admin=ADMIN)
        self.assertFalse(out.is_active)


class AuditPaging(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([AuditLog(username="admin", action="LOGIN", entity="User", detail=f"row {i}") for i in range(3)])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def search(self, page, size=20):
        return dash.audit_search(q="", action="", entity="", username="", start=None, end=None, sort_by="",
                                 sort_dir="desc", col_filters="", page=page, size=size, db=self.db, user=ADMIN)

    def test_page_zero_or_negative_reads_the_first_page(self):
        for page in (0, -1):
            out = self.search(page)
            self.assertEqual((out["page"], out["total"], len(out["items"])), (1, 3, 3))
        self.assertEqual(self.search(1, size=0)["size"], 1)               # size clamped too
        self.assertEqual(self.search(1, size=100000)["size"], 200)

    def test_notification_log_page_zero_or_negative(self):
        from app.routers import notifications as nt
        for page in (0, -5):
            out = nt.logs(q="", channel="", status="", event="", sort_by="", sort_dir="desc", page=page, size=15,
                          db=self.db, admin=ADMIN)
            self.assertEqual((out["page"], out["total"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
