"""Users screen form (FORM-RULES 2026-12-09): the server refuses what the Add / Edit User form
refuses — a blank / numeric / one-letter / over-long name, a bad mobile, a weak password, a Poojari
login without its Poojari Master link — with 422; the Telugu name is saved; only the
Administrator manages users. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, User
from app.routers import users as r
from app.schemas import UserCreate, UserUpdate
from app.security import require_admin

ADMIN = SimpleNamespace(id=1, username="admin", name="Admin", role="Administrator", modules="")
COUNTER = SimpleNamespace(id=2, username="counter1", name="Counter", role="Counter Staff", modules="Counter")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class UsersForm(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def add(self, **kw):
        body = dict(name="Ravi Kumar", role="Counter Staff", password="secret12", mobile="9000000101", modules=["Counter"])
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def refused(self, fn, code=422):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_name_rules_on_create(self):
        self.assertIn("required", self.refused(lambda: self.add(name="   ")))
        self.assertIn("numbers", self.refused(lambda: self.add(name="Ravi 7")))
        self.assertIn("2 characters", self.refused(lambda: self.add(name="R")))
        self.assertIn("120", self.refused(lambda: self.add(name="R" * 121)))
        self.assertEqual(self.db.query(User).count(), 0)

    def test_name_rules_on_edit_and_telugu_name_saved(self):
        u = self.add(name_te="రవి")
        self.assertEqual(u.name_te, "రవి")
        self.assertIn("numbers", self.refused(lambda: r.update_user(u.id, UserUpdate(name="R2"), REQ, db=self.db, admin=ADMIN)))
        u = r.update_user(u.id, UserUpdate(name="  Ravi K  ", name_te="రవి కె"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual((u.name, u.name_te), ("Ravi K", "రవి కె"))

    def test_mobile_password_and_poojari_link(self):
        self.refused(lambda: self.add(mobile="12345"))
        with self.assertRaises(ValidationError):
            self.add(password="abcdefg")                 # letters only
        self.assertIn("Linked Poojari", self.refused(lambda: self.add(role="Poojari")))

    def test_a_committee_login_must_be_linked_to_a_member(self):
        """2026-12-10: approvals go to one member's login, so a Committee login names its member."""
        from app.models import CommitteeMember
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Sastry Garu", active=True)])
        self.db.commit()
        committee = dict(role="Committee", modules=["Hundi"])
        self.assertIn("Linked Committee Member", self.refused(lambda: self.add(**committee)))
        self.assertEqual(self.refused(lambda: self.add(committee_member_id=99, **committee), code=404), "Linked committee member not found")
        u = self.add(committee_member_id=1, **committee)
        self.assertEqual(u.committee_member_id, 1)
        self.assertIn("already linked", self.refused(lambda: self.add(committee_member_id=1, mobile="9000000102", **committee), code=409))
        # editing: the link cannot be cleared, and a login moved to Committee must name its member
        self.assertIn("Linked Committee Member", self.refused(
            lambda: r.update_user(u.id, UserUpdate(committee_member_id=None), REQ, db=self.db, admin=ADMIN)))
        clerk = self.add(mobile="9000000103")
        self.assertIsNone(clerk.committee_member_id)                         # other roles: no link
        self.assertIn("Linked Committee Member", self.refused(
            lambda: r.update_user(clerk.id, UserUpdate(role="Committee"), REQ, db=self.db, admin=ADMIN)))
        moved = r.update_user(clerk.id, UserUpdate(role="Committee", committee_member_id=2), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(moved.committee_member_id, 2)

    def test_only_the_administrator_manages_users(self):
        self.assertEqual(self.refused(lambda: require_admin(COUNTER), code=403) is not None, True)
        self.assertIs(require_admin(ADMIN), ADMIN)


if __name__ == "__main__":
    unittest.main()
