"""QA 2026-12-13 group H (3-7 / 6-5): one committee-member row per Committee login. Two logins on one
row let either approve the other's requests and renamed the row after whichever synced last. Now the
older login keeps the row and the newer gets its own — in committee.sync_member_for_user (every save and
every startup) and once in migrate.unshare_committee_members, which then adds a unique index. Run from
backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app import committee as cm
from app.migrate import USERS_MEMBER_INDEX, unshare_committee_members
from app.models import Base, CommitteeMember, Setting, User
from app.routers import users as r
from app.schemas import UserUpdate

ADMIN = SimpleNamespace(id=999, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
MARK = "committee_members_unshared_2026_12_13"


class OneRowPerLogin(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        self.db.add(CommitteeMember(id=5, code="CM-0005", name="QA Committee", active=True))
        self.db.add(CommitteeMember(id=6, code="CM-0006", name="Lakshmi", active=True))
        self.old = self.user(133, "ch.srinivas", "CH.SRINIVAS", 5, datetime(2026, 11, 25, 10, 0))
        self.new = self.user(140, "qa_committee", "QA Committee", 5, datetime(2026, 12, 11, 13, 6))
        self.solo = self.user(150, "lakshmi", "Lakshmi", 6, datetime(2026, 11, 1, 9, 0))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def user(self, uid, username, name, member, created, role="Committee"):
        u = User(id=uid, employee_id=f"E{uid}", username=username, name=name, role=role, modules="Stores",
                 password_hash="x", is_active=True, committee_member_id=member, created_at=created,
                 mobile=f"90000{uid:05d}")
        self.db.add(u)
        return u

    def refresh(self):
        self.db.expire_all()
        return self.db.get(User, 133), self.db.get(User, 140), self.db.get(User, 150)

    def test_startup_sync_gives_the_newer_login_its_own_row(self):
        cm.sync_all_members(self.db)
        old, new, solo = self.refresh()
        self.assertEqual(old.committee_member_id, 5)                     # the older login keeps the row
        self.assertNotIn(new.committee_member_id, (None, 5))
        self.assertEqual(self.db.get(CommitteeMember, 5).name, "CH.SRINIVAS")
        self.assertEqual(self.db.get(CommitteeMember, new.committee_member_id).name, "QA Committee")
        self.assertEqual(solo.committee_member_id, 6)                    # a normal row is untouched
        self.assertEqual(cm.member_logins(self.db, 5), [133])            # only one login may approve for member 5
        names = sorted(x["name"] for x in cm.active_members(self.db))
        self.assertEqual(names, ["CH.SRINIVAS", "Lakshmi", "QA Committee"])

    def test_saving_the_newer_login_detaches_it(self):
        r.update_user(140, UserUpdate(name="QA Committee", designation="Member"), REQ, db=self.db, admin=ADMIN)
        old, new, _ = self.refresh()
        self.assertEqual(old.committee_member_id, 5)
        self.assertNotIn(new.committee_member_id, (None, 5))

    def test_saving_the_older_login_keeps_its_row_and_name(self):
        r.update_user(133, UserUpdate(name="CH.SRINIVAS"), REQ, db=self.db, admin=ADMIN)
        old, _, _ = self.refresh()
        self.assertEqual((old.committee_member_id, self.db.get(CommitteeMember, 5).name), (5, "CH.SRINIVAS"))

    def test_a_login_leaving_the_committee_never_switches_off_a_shared_row(self):
        self.new.role = "Counter Staff"; self.db.commit()
        cm.sync_member_for_user(self.db, self.new); self.db.commit()
        old, new, _ = self.refresh()
        self.assertIsNone(new.committee_member_id)
        self.assertTrue(self.db.get(CommitteeMember, 5).active)          # still CH.SRINIVAS's

    def test_migrate_repair_runs_once_and_adds_the_unique_index(self):
        self.assertEqual(unshare_committee_members(self.engine), 1)
        old, new, solo = self.refresh()
        self.assertEqual((old.committee_member_id, solo.committee_member_id), (5, 6))
        self.assertNotIn(new.committee_member_id, (None, 5))
        self.assertEqual(self.db.query(Setting).filter(Setting.skey == MARK).one().svalue, "1 login(s)")
        self.assertEqual(unshare_committee_members(self.engine), 0)     # once
        with self.engine.connect() as conn:
            self.assertTrue(conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='index' AND name=:n"),
                                         {"n": USERS_MEMBER_INDEX}).first())
        new.committee_member_id = 5                                       # the index refuses a second link
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_startup_never_crashes_when_a_duplicate_is_left(self):
        # the repair already ran (marker) but a duplicate is there: the index is skipped and logged, no error
        self.db.add(Setting(skey=MARK, svalue="0 login(s)")); self.db.commit()
        with self.assertLogs("app.migrate", "WARNING"):
            self.assertEqual(unshare_committee_members(self.engine), 0)
        with self.engine.connect() as conn:
            self.assertFalse(conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='index' AND name=:n"),
                                          {"n": USERS_MEMBER_INDEX}).first())
        cm.sync_all_members(self.db)                                     # the startup sync still separates them
        _, new, _ = self.refresh()
        self.assertNotEqual(new.committee_member_id, 5)

    def test_no_duplicates_nothing_changes(self):
        self.new.committee_member_id = None; self.db.commit()
        cm.sync_member_for_user(self.db, self.new); self.db.commit()
        before = {u.id: u.committee_member_id for u in self.db.query(User).all()}
        self.assertEqual(unshare_committee_members(self.engine), 0)
        self.db.expire_all()
        self.assertEqual({u.id: u.committee_member_id for u in self.db.query(User).all()}, before)

    def test_the_newer_login_can_no_longer_approve_for_the_older(self):
        cm.sync_all_members(self.db)
        _, new, _ = self.refresh()
        with self.assertRaises(HTTPException) as e:
            cm.check_approver(self.db, new, 5)
        self.assertEqual(e.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
