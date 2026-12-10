"""Users: an admin can't lock themselves (or everyone) out, and a duplicate email is a
clear 409, not a 500 (2026-12-09).
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import AuditLog, Base, User
from app.routers import users as r
from app.schemas import UserUpdate
from app.security import hash_password

REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
PW = hash_password("pass1234")


def status(fn):
    try:
        fn()
    except HTTPException as e:
        return e.status_code
    return None


class AdminRules(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        n = 0

        def mk(username, role, active=True, email=None):
            nonlocal n
            n += 1
            u = User(username=username, name=username.title(), employee_id=f"EMP{n:03d}", role=role,
                     is_active=active, email=email, modules="", password_hash=PW)
            self.db.add(u)
            self.db.commit()
            return u
        self.mk = mk
        self.eo = mk("eo", "Administrator", email="eo@temple.org")
        self.clerk = mk("clerk", "Counter Staff", email="clerk@temple.org")

    def tearDown(self):
        self.db.close()

    def update(self, target, by, **kw):
        return r.update_user(target.id, UserUpdate(**kw), REQ, self.db, by)

    # ── self lock-out ──
    def test_admin_cannot_deactivate_self(self):
        self.mk("eo2", "Administrator")   # even with another admin around
        self.assertEqual(status(lambda: self.update(self.eo, self.eo, is_active=False)), 409)
        self.assertTrue(self.db.get(User, self.eo.id).is_active)

    def test_admin_cannot_demote_self(self):
        self.mk("eo2", "Administrator")
        self.assertEqual(status(lambda: self.update(self.eo, self.eo, role="Counter Staff")), 409)
        self.assertEqual(self.db.get(User, self.eo.id).role, "Administrator")

    def test_admin_can_edit_own_other_fields(self):
        out = self.update(self.eo, self.eo, name="Executive Officer", role="Administrator", is_active=True)
        self.assertEqual(out.name, "Executive Officer")

    # ── last active admin ──
    def test_last_active_admin_cannot_be_demoted_or_deactivated(self):
        other = self.mk("eo2", "Admin")
        self.update(other, self.eo, is_active=False)          # eo still active → allowed
        # Now eo is the only active admin; another (inactive) admin can't remove it either.
        by = SimpleNamespace(id=other.id, username="eo2", role="Admin")
        self.assertEqual(status(lambda: self.update(self.eo, by, is_active=False)), 409)
        self.assertEqual(status(lambda: self.update(self.eo, by, role="Accountant")), 409)

    def test_demoting_one_of_two_admins_allowed(self):
        other = self.mk("eo2", "Administrator")
        out = self.update(other, self.eo, role="Accountant")
        self.assertEqual(out.role, "Accountant")

    def test_non_admin_edits_unaffected(self):
        self.assertFalse(self.update(self.clerk, self.eo, is_active=False).is_active)

    def test_delete_last_active_admin_refused(self):
        other = self.mk("eo2", "Administrator")
        by = SimpleNamespace(id=other.id, username="eo2", role="Administrator")
        self.update(other, self.eo, is_active=False)
        self.assertEqual(status(lambda: r.delete_user(self.eo.id, REQ, self.db, by)), 409)
        self.assertIsNotNone(self.db.get(User, self.eo.id))

    def test_delete_admin_when_another_active_admin_remains(self):
        other = self.mk("eo2", "Administrator")
        r.delete_user(other.id, REQ, self.db, self.eo)
        self.assertIsNone(self.db.get(User, other.id))

    def test_delete_self_still_400(self):
        self.assertEqual(status(lambda: r.delete_user(self.eo.id, REQ, self.db, self.eo)), 400)

    # ── duplicate email ──
    def test_duplicate_email_on_edit_is_409_any_case(self):
        self.assertEqual(status(lambda: self.update(self.clerk, self.eo, email="EO@Temple.org")), 409)
        self.assertEqual(self.db.get(User, self.clerk.id).email, "clerk@temple.org")

    def test_keeping_own_email_is_fine(self):
        self.assertEqual(self.update(self.clerk, self.eo, email="Clerk@temple.org").email, "Clerk@temple.org")

    def test_duplicate_email_on_create_is_409_any_case(self):
        from app.schemas import UserCreate
        body = UserCreate(name="New Clerk", email="CLERK@temple.org", mobile="9876543210",
                          role="Counter Staff", password="pass1234")
        self.assertEqual(status(lambda: r.create_user(body, REQ, self.db, self.eo)), 409)


if __name__ == "__main__":
    unittest.main()
