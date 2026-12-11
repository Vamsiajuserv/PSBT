"""Committee members are Committee users (2026-12-11). The Committee Member Master screen is gone: the
Administrator adds a committee person in User Management (role Committee, with a designation picked from
the list or typed). Each Committee login gets its internal member record automatically, kept in step with
the login (name, mobile, designation, active), so the approval pickers list exactly the active Committee
users and an approval goes to that login. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import committee as cm
from app.models import Base, CommitteeMember, User
from app.routers import masters
from app.routers import users as r
from app.schemas import UserCreate, UserUpdate
from app.security import require_admin

ADMIN = SimpleNamespace(id=999, username="admin", name="Admin", role="Administrator", modules="")
COUNTER = SimpleNamespace(id=2, username="counter1", name="Counter", role="Counter Staff", modules="Counter")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class CommitteeUsers(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)
        self.n = 0

    def tearDown(self):
        self.db.close()

    def add(self, **kw):
        self.n += 1
        body = dict(name="Rama Rao", role="Committee", password="secret12", mobile=f"90000001{self.n:02d}")
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def edit(self, u, **kw):
        return r.update_user(u.id, UserUpdate(**kw), REQ, db=self.db, admin=ADMIN)

    def status(self, fn):
        with self.assertRaises(HTTPException) as c:
            fn()
        return c.exception.status_code, c.exception.detail

    def member(self, u):
        return self.db.get(CommitteeMember, u.committee_member_id)

    def approvers(self):
        return {x["name"]: x for x in cm.active_members(self.db)}

    # ── adding ──
    def test_a_new_committee_user_is_in_the_approver_list(self):
        u = self.add(name="Srinivas", designation="Treasurer", email="sri@temple.org")
        m = self.member(u)
        self.assertEqual((m.name, m.phone, m.email, m.designation, m.active),
                         ("Srinivas", u.mobile, "sri@temple.org", "Treasurer", True))
        self.assertTrue(m.code.startswith("CM-"))
        self.assertEqual(u.designation, "Treasurer")
        a = self.approvers()["Srinivas"]
        self.assertTrue(a["has_login"])
        self.assertEqual(cm.member_logins(self.db, m.id), [u.id])     # an approval goes to this login

    def test_designation_listed_or_typed(self):
        self.assertEqual(self.add(name="Rao A", designation="Chairman").designation, "Chairman")
        self.assertEqual(self.add(name="Rao B", designation="  Temple   Advisor ").designation, "Temple Advisor")
        self.assertIsNone(self.add(name="Rao C").designation)                 # optional
        self.assertEqual(self.status(lambda: self.add(name="Rao D", designation="Member 2"))[0], 422)
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):                              # over 60 letters (API: 422)
            self.add(name="Rao E", designation="x" * 61)

    def test_other_roles_have_no_designation_or_member(self):
        u = self.add(name="Clerk One", role="Counter Staff", designation="Chairman")
        self.assertIsNone(u.designation)
        self.assertIsNone(u.committee_member_id)
        self.assertEqual(self.db.query(CommitteeMember).count(), 0)

    def test_two_active_committee_users_never_share_a_name(self):
        self.add(name="Srinivas")
        code, detail = self.status(lambda: self.add(name="srinivas"))
        self.assertEqual(code, 409)
        self.assertIn("already exists", detail)
        self.add(name="Srinivas", is_active=False)                       # an inactive one may
        self.add(name="Srinivas", role="Counter Staff")                  # another role may
        other = self.add(name="Srinivas K")
        self.assertEqual(self.status(lambda: self.edit(other, name="SRINIVAS"))[0], 409)

    # ── editing ──
    def test_edits_flow_to_the_member_record(self):
        u = self.add(name="Rama Rao", designation="Member")
        self.edit(u, name="Rama Rao Garu", mobile="9000000199", designation="Secretary")
        m = self.member(u)
        self.assertEqual((m.name, m.phone, m.designation), ("Rama Rao Garu", "9000000199", "Secretary"))

    def test_switching_off_the_login_takes_the_member_off_the_list(self):
        u = self.add(name="Rama Rao")
        self.edit(u, is_active=False)
        self.assertFalse(self.member(u).active)
        self.assertNotIn("Rama Rao", self.approvers())
        self.edit(u, is_active=True)
        self.assertIn("Rama Rao", self.approvers())

    def test_leaving_and_joining_the_committee_role(self):
        u = self.add(name="Rama Rao")
        old = u.committee_member_id
        self.edit(u, role="Counter Staff")
        self.assertIsNone(u.committee_member_id)
        self.assertIsNone(u.designation)
        self.assertFalse(self.db.get(CommitteeMember, old).active)   # kept for old records, switched off
        self.edit(u, role="Committee", designation="Trustee")
        self.assertIsNotNone(u.committee_member_id)
        self.assertTrue(self.member(u).active)

    def test_deleting_a_committee_user_keeps_the_name_for_old_records(self):
        u = self.add(name="Rama Rao")
        mid = u.committee_member_id
        r.delete_user(u.id, REQ, db=self.db, admin=ADMIN)
        m = self.db.get(CommitteeMember, mid)
        self.assertIsNotNone(m)
        self.assertFalse(m.active)
        self.assertEqual(m.name, "Rama Rao")

    # ── startup ──
    def test_startup_gives_every_committee_login_a_member_and_retires_the_rest(self):
        orphan = CommitteeMember(code="CM-0001", name="No Login", active=True)
        self.db.add(orphan)
        self.db.add_all([User(username="c1", name="Old Committee", employee_id="E1", role="Committee",
                              modules="", password_hash="x", is_active=True),
                         User(username="c2", name="Gone Committee", employee_id="E2", role="Committee",
                              modules="", password_hash="x", is_active=False, committee_member_id=777)])
        self.db.commit()
        cm.sync_all_members(self.db)
        c1 = self.db.query(User).filter_by(username="c1").one()
        c2 = self.db.query(User).filter_by(username="c2").one()
        self.assertTrue(self.member(c1).active)
        self.assertEqual(self.member(c1).name, "Old Committee")
        self.assertFalse(self.member(c2).active)                     # a missing record is re-made, inactive
        self.assertFalse(self.db.get(CommitteeMember, orphan.id).active)
        self.assertEqual(set(self.approvers()), {"Old Committee"})
        before = self.db.query(CommitteeMember).count()
        cm.sync_all_members(self.db)                                 # idempotent
        self.assertEqual(self.db.query(CommitteeMember).count(), before)

    def test_startup_makes_the_login_the_source_of_a_hand_linked_member(self):
        """Before 2026-12-11 a login was linked by hand to a master row that could carry another name:
        the list must show the login's own name, and the row's designation moves to the login."""
        old = CommitteeMember(code="CM-0001", name="P. Anjaneyulu", designation="Treasurer", phone="9000000999", active=True)
        self.db.add(old); self.db.commit()
        self.db.add(User(username="chs", name="CH. Srinivas", employee_id="E9", role="Committee", modules="",
                         password_hash="x", is_active=True, mobile="9000000555", committee_member_id=old.id))
        self.db.commit()
        cm.sync_all_members(self.db)
        u = self.db.query(User).filter_by(username="chs").one()
        self.assertEqual(u.committee_member_id, old.id)                 # same record: old approvals keep pointing here
        self.assertEqual((old.name, old.phone, old.designation), ("CH. Srinivas", "9000000555", "Treasurer"))
        self.assertEqual(u.designation, "Treasurer")
        self.assertEqual(set(self.approvers()), {"CH. Srinivas"})

    # ── the old master ──
    def test_the_member_master_no_longer_adds_edits_or_deletes(self):
        for name in ("cm_create", "cm_update", "cm_delete"):
            self.assertFalse(hasattr(masters, name), name)

    def test_only_the_administrator_adds_committee_users(self):
        with self.assertRaises(HTTPException) as c:
            require_admin(COUNTER)
        self.assertEqual(c.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
