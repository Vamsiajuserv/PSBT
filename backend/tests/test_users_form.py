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

    def test_a_committee_login_is_its_own_committee_member(self):
        """2026-12-11: no hand-made link — a Committee login gets its member record automatically
        (a committee_member_id sent by the form is ignored)."""
        from app.models import CommitteeMember
        self.db.add(CommitteeMember(id=1, code="CM-0001", name="Old Member", active=True)); self.db.commit()
        u = self.add(role="Committee", committee_member_id=1, designation="Treasurer")
        m = self.db.get(CommitteeMember, u.committee_member_id)
        self.assertNotEqual(m.id, 1)
        self.assertEqual((m.name, m.phone, m.designation, m.active), ("Ravi Kumar", "9000000101", "Treasurer", True))
        clerk = self.add(name="Sita Devi", mobile="9000000103")
        self.assertIsNone(clerk.committee_member_id)                         # other roles: no member record
        moved = r.update_user(clerk.id, UserUpdate(role="Committee"), REQ, db=self.db, admin=ADMIN)
        self.assertIsNotNone(moved.committee_member_id)

    def test_only_the_administrator_manages_users(self):
        self.assertEqual(self.refused(lambda: require_admin(COUNTER), code=403) is not None, True)
        self.assertIs(require_admin(ADMIN), ADMIN)


    def test_a_password_reset_saves_though_an_older_login_shares_the_email_in_capitals(self):
        """Live data (2026-12-11): two logins hold one address in different letter case. Editing either one —
        e.g. only a new password, the form sending its email back unchanged — must save."""
        a = self.add(name="Gs Reddy", mobile="9000000102", email="meetgsreddy@gmail.com")
        b = self.add(name="Ch Srinivas", mobile="9000000103")
        b.email = "MEETGSREDDY@gmail.com"; self.db.commit()                  # as it is on the live database
        for u, mail in ((a, "meetgsreddy@gmail.com"), (b, "MEETGSREDDY@gmail.com")):
            r.update_user(u.id, UserUpdate(email=mail, password="newpass12", name=u.name), REQ, db=self.db, admin=ADMIN)
            self.db.refresh(u)
            self.assertEqual((u.email, u.must_change_password), (mail, True))

    def test_a_new_or_changed_email_held_by_another_login_is_refused_naming_them(self):
        a = self.add(name="Gs Reddy", mobile="9000000102", email="meetgsreddy@gmail.com")
        msg = self.refused(lambda: self.add(name="Other Person", mobile="9000000104", email="MeetGsReddy@gmail.com"), 409)
        self.assertIn("already used by Gs Reddy", msg)
        b = self.add(name="Ch Srinivas", mobile="9000000103", email="srinivas@gmail.com")
        self.assertIn(a.username, self.refused(lambda: r.update_user(
            b.id, UserUpdate(email="MEETGSREDDY@gmail.com"), REQ, db=self.db, admin=ADMIN), 409))
        r.update_user(b.id, UserUpdate(email="ch.srinivas@gmail.com"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(b.email, "ch.srinivas@gmail.com")


if __name__ == "__main__":
    unittest.main()
