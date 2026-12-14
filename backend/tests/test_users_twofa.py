"""Two-factor sign-in switched on / off from User Management (QA 2026-12-13, 1-7; user 2026-12-14).
The Administrator turns it on per user (never for an Officer, who has no login); the setup secret is shown
right after saving so nobody is locked out. Switching it off clears the secret, so switching it on again
gives a new one. Settings rows no code reads are removed on startup. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import migrate
from app.models import Base, Setting, User
from app.routers import users as r
from app.schemas import UserCreate, UserUpdate

ADMIN = SimpleNamespace(id=1, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class TwoFactorSwitch(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def add(self, **kw):
        body = dict(name="Ravi Kumar", role="Counter Staff", password="secret12", mobile="9000000101")
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def edit(self, uid, **kw):
        return r.update_user(uid, UserUpdate(**kw), REQ, db=self.db, admin=ADMIN)

    def test_on_at_creation_gives_a_secret_to_show(self):
        u = self.add(twofa_enabled=True)
        self.assertTrue(u.twofa_enabled)
        self.assertTrue(u.totp_secret)
        out = r.totp_setup(u.id, self.db, ADMIN)
        self.assertEqual(out["secret"], u.totp_secret)
        self.assertTrue(out["otpauth_uri"].startswith("otpauth://totp/"))

    def test_off_clears_the_secret_and_on_again_gives_a_new_one(self):
        u = self.add()
        self.assertFalse(u.twofa_enabled)
        with self.assertRaises(HTTPException) as cm:
            r.totp_setup(u.id, self.db, ADMIN)                    # nothing to show while it is off
        self.assertEqual(cm.exception.status_code, 409)
        first = self.edit(u.id, twofa_enabled=True).totp_secret
        self.assertTrue(first)
        self.assertEqual(self.edit(u.id, name="Ravi K").totp_secret, first)   # other edits keep it
        off = self.edit(u.id, twofa_enabled=False)
        self.assertEqual((off.twofa_enabled, off.totp_secret), (False, None))
        again = self.edit(u.id, twofa_enabled=True).totp_secret
        self.assertTrue(again)
        self.assertNotEqual(again, first)

    def test_never_for_an_officer(self):
        o = self.add(name="Suresh Officer", role="Officer", password=None, mobile=None, twofa_enabled=True)
        self.assertEqual((o.twofa_enabled, o.totp_secret), (False, None))
        o = self.edit(o.id, twofa_enabled=True)
        self.assertEqual((o.twofa_enabled, o.totp_secret), (False, None))

    def test_only_the_administrator(self):
        for path, method in (("/api/users/{uid}", "PUT"), ("/api/users/{uid}/totp", "GET")):
            rt = next(x for x in r.router.routes if x.path == path and method in x.methods)
            dep = next(d for d in rt.dependant.dependencies if d.name in ("admin", "user")).call
            dep(user=ADMIN)
            for role in ("Counter Staff", "Committee", "Accountant", "Store Manager", "Poojari"):
                with self.assertRaises(HTTPException) as cm:
                    dep(user=SimpleNamespace(username="x", role=role, modules="Users"))
                self.assertEqual(cm.exception.status_code, 403, (path, role))

    def test_unused_settings_rows_are_removed(self):
        keep = ("default_role", "max_login_attempts")
        for k in migrate.DEAD_SETTINGS + keep:
            self.db.add(Setting(skey=k, svalue="x"))
        self.db.commit()
        self.assertEqual(migrate.drop_dead_settings(self.engine), len(migrate.DEAD_SETTINGS))
        self.db.expire_all()
        self.assertEqual(sorted(s.skey for s in self.db.query(Setting).all()), sorted(keep))
        self.assertEqual(migrate.drop_dead_settings(self.engine), 0)     # a no-op once gone


if __name__ == "__main__":
    unittest.main()
