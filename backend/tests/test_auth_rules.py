"""Auth: login lockout setting, password change and session rules (2026-12-09).

- max_login_attempts is validated on save (1..100) and a bad stored value falls back to 5,
  so an admin can never lock every account out by saving 0 or -1.
- A wrong current password on change-password is 400, not 401 (the app signs out on 401).
- The new token issued by change-password is accepted even though it is issued in the same
  second as the change (JWT iat is whole seconds); tokens issued before the change are not.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings as cfg
from app.models import AuditLog, Base, RevokedToken, Setting, User
from app.routers import auth as a
from app.routers import settings as st
from app.schemas import PasswordChangeIn, SettingsUpdateIn
from app.security import create_token, get_current_user, hash_password, verify_password


def status(fn):
    try:
        fn()
    except HTTPException as e:
        return e.status_code
    return None


class FakeResponse:
    def set_cookie(self, **kw):
        self.cookie = kw

    def delete_cookie(self, **kw):
        self.cookie = None


def request(token=None):
    return SimpleNamespace(headers={"Authorization": f"Bearer {token}"} if token else {},
                           cookies={}, client=SimpleNamespace(host="127.0.0.1"), state=SimpleNamespace())


class Base_(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[User.__table__, Setting.__table__, AuditLog.__table__,
                                                 RevokedToken.__table__])
        self.db = sessionmaker(bind=engine)()
        self.user = User(name="Ravi", username="ravi", employee_id="EMP001", role="Counter Staff", is_active=True, modules="Counter",
                         password_hash=hash_password("oldpass1"))
        self.db.add(self.user)
        self.db.commit()
        self.admin = SimpleNamespace(username="admin", name="EO", role="Administrator")

    def tearDown(self):
        self.db.close()


class MaxLoginAttempts(Base_):
    def save(self, value):
        return st.update_settings(SettingsUpdateIn(max_login_attempts=value), request(), self.db, self.admin)

    def put(self, value):
        row = self.db.query(Setting).filter(Setting.skey == "max_login_attempts").first()
        if row:
            row.svalue = value
        else:
            self.db.add(Setting(skey="max_login_attempts", svalue=value))
        self.db.commit()

    def stored(self):
        row = self.db.query(Setting).filter(Setting.skey == "max_login_attempts").first()
        return row and row.svalue

    def test_bad_values_refused_422(self):
        for bad in ("0", "-1", "101", "abc", "2.5", ""):
            self.assertEqual(status(lambda: self.save(bad)), 422, bad)
        self.assertIsNone(self.stored())

    def test_good_values_saved(self):
        self.save("1")
        self.assertEqual(self.stored(), "1")
        self.save(" 100 ")
        self.assertEqual(self.stored(), "100")

    def test_bad_stored_value_falls_back_to_default(self):
        for bad in ("0", "-3", "x"):
            self.put(bad)
            self.assertEqual(a._max_attempts(self.db), a.DEFAULT_MAX_ATTEMPTS, bad)
        self.put("3")
        self.assertEqual(a._max_attempts(self.db), 3)

    def test_zero_stored_does_not_lock_out_login(self):
        self.put("0")
        out = a.login(SimpleNamespace(username="ravi", password="oldpass1"), request(), FakeResponse(), self.db)
        self.assertTrue(out.access_token)


class ChangePassword(Base_):
    def change(self, current, new):
        return a.change_password(PasswordChangeIn(current_password=current, new_password=new),
                                 request(), FakeResponse(), self.db, self.user)

    def test_wrong_current_password_is_400_not_401(self):
        self.assertEqual(status(lambda: self.change("wrongpass1", "newpass12")), 400)
        self.assertTrue(verify_password("oldpass1", self.user.password_hash))

    def test_same_password_refused_422(self):
        self.assertEqual(status(lambda: self.change("oldpass1", "oldpass1")), 422)

    def test_new_token_accepted_right_after_change(self):
        out = self.change("oldpass1", "newpass12")
        self.assertEqual(self.user.password_changed_at.microsecond, 0)
        me = get_current_user(request(out.access_token), self.db)
        self.assertEqual(me.username, "ravi")

    def test_token_from_same_second_accepted_microseconds_ignored(self):
        # Stored with microseconds (an older row / admin reset) — a token issued in that
        # same whole second must still work.
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.user.password_changed_at = now.replace(microsecond=900000)
        self.db.commit()
        token = jwt.encode({"sub": str(self.user.id), "kind": "access", "iat": int(now.timestamp()),
                            "exp": now + timedelta(minutes=5)}, cfg.JWT_SECRET, algorithm=cfg.JWT_ALGORITHM)
        self.assertEqual(get_current_user(request(token), self.db).id, self.user.id)

    def test_token_issued_before_change_rejected(self):
        old = create_token(self.user)
        self.user.password_changed_at = (datetime.now(timezone.utc) + timedelta(seconds=2)).replace(microsecond=0)
        self.db.commit()
        self.assertEqual(status(lambda: get_current_user(request(old), self.db)), 401)


class Logout(Base_):
    def test_logout_revokes_the_token(self):
        token = create_token(self.user)
        self.assertEqual(get_current_user(request(token), self.db).id, self.user.id)
        a.logout(request(token), FakeResponse(), self.db, self.user)
        self.assertEqual(status(lambda: get_current_user(request(token), self.db)), 401)


if __name__ == "__main__":
    unittest.main()
