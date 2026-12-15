"""Login and login IDs (QA 2026-12-13, group J).

- 1-5 / 1-12: a login name may be typed as the username in any letter case or as the Employee ID.
  Order: exact username → username in any case (only when exactly one login has it) → Employee ID.
  A username always wins over another user's Employee ID.
- 1-10: wrong passwords lock the account on that computer (IP) only; many failures from any IPs lock the
  account everywhere, except an active Administrator. Wrong 2FA codes do not count toward it. The 429
  says how many minutes to wait.
- 1-13: "attempt(s) remaining" after a wrong 2FA code is right (5 tries really allowed); a code that is
  not 6 digits is refused 422 without using up a try.
- 1-8: login IDs are plain English letters / digits only (Telugu or symbol names get the role's word + a
  number), and an ID that ever existed (deleted user, audit trail, another user's Employee ID) is never
  handed out again. A name with symbols is refused 422; an Employee ID that is another user's login ID 409.
- 1-17: the public /api/translate has a list / length cap and a per-IP rate limit.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import pyotp
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import AuditLog, Base, Setting, User
from app.routers import auth as a
from app.routers import translate as trr
from app.routers import users as r
from app.schemas import TwoFAIn, UserCreate
from app.security import hash_password

ADMIN = SimpleNamespace(id=999, username="admin", name="Admin", role="Administrator", modules="")
PW = "right123"
HASH = hash_password(PW)     # once: bcrypt is slow


class Resp:
    def set_cookie(self, **kw):
        pass

    def delete_cookie(self, **kw):
        pass


def req(ip="10.0.0.1"):
    return SimpleNamespace(headers={}, cookies={}, client=SimpleNamespace(host=ip), state=SimpleNamespace())


def code_of(fn):
    try:
        fn()
    except HTTPException as e:
        return e.status_code
    return 200


class DbCase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()

    def user(self, username, emp, role="Counter Staff", **kw):
        u = User(name=kw.pop("name", username.title()), username=username, employee_id=emp, role=role,
                 is_active=True, modules="", password_hash=HASH, must_change_password=False, **kw)
        self.db.add(u)
        self.db.commit()
        return u

    def login(self, name, pw=PW, ip="10.0.0.1"):
        return a.login(SimpleNamespace(username=name, password=pw), req(ip), Resp(), self.db)


class LoginName(DbCase):
    def setUp(self):
        super().setUp()
        self.ravi = self.user("ravikumar", "EMP058")

    def test_username_any_letter_case(self):
        self.assertEqual(self.login("RaviKumar").user.username, "ravikumar")
        self.assertEqual(self.login("  RAVIKUMAR ").user.username, "ravikumar")

    def test_employee_id_any_letter_case(self):
        self.assertEqual(self.login("EMP058").user.username, "ravikumar")
        self.assertEqual(self.login("emp058").user.username, "ravikumar")

    def test_wrong_password_with_employee_id_refused_401(self):
        self.assertEqual(code_of(lambda: self.login("EMP058", pw="wrong999")), 401)
        # counted against the account, not the typed text
        self.assertEqual(a._recent_failures(self.db, "ravikumar"), 1)

    def test_username_wins_over_another_users_employee_id(self):
        self.user("sita", "ravikumar2")             # an old Employee ID that looks like a login ID
        other = self.user("ravikumar2", "EMP070")
        self.assertEqual(a.find_login(self.db, "RaviKumar2").id, other.id)

    def test_two_logins_differing_only_in_case(self):
        upper = self.user("RAVIKUMAR", "EMP071")
        self.assertEqual(self.login("RAVIKUMAR").user.id, upper.id)        # exact case wins
        self.assertEqual(self.login("ravikumar").user.id, self.ravi.id)
        self.assertEqual(code_of(lambda: self.login("RaviKumar")), 401)    # ambiguous: type it exactly

    def test_unknown_name_401(self):
        self.assertEqual(code_of(lambda: self.login("nobody")), 401)
        self.assertIsNone(a.find_login(self.db, "   "))


class Lockout(DbCase):
    def setUp(self):
        super().setUp()
        self.ravi = self.user("ravi", "EMP001")
        self.admin = self.user("eo", "EMP002", role="Administrator")

    def fail(self, name, n, ip="10.0.0.1"):
        for _ in range(n):
            self.assertEqual(code_of(lambda: self.login(name, pw="wrong999", ip=ip)), 401)

    def test_locked_on_that_computer_only(self):
        self.fail("ravi", 5, ip="10.0.0.9")
        with self.assertRaises(HTTPException) as cm:
            self.login("ravi", ip="10.0.0.9")                # even the right password
        self.assertEqual(cm.exception.status_code, 429)
        self.assertRegex(cm.exception.detail, r"try again in \d+ minute")
        self.assertTrue(self.login("ravi", ip="10.0.0.1").access_token)   # the temple PC still signs in

    def test_four_failures_do_not_lock(self):
        self.fail("ravi", 4)
        self.assertTrue(self.login("ravi").access_token)

    def test_setting_max_attempts_is_used(self):
        self.db.add(Setting(skey="max_login_attempts", svalue="2"))
        self.db.commit()
        self.fail("ravi", 2)
        self.assertEqual(code_of(lambda: self.login("ravi")), 429)

    def test_many_computers_lock_the_account_everywhere(self):
        for i in range(5):                               # 4 per IP × 5 IPs = 20 = 5 × ACCOUNT_CAP_FACTOR
            self.fail("ravi", 4, ip=f"10.1.0.{i}")
        self.assertEqual(code_of(lambda: self.login("ravi", ip="10.2.0.1")), 429)

    def test_administrator_never_locked_everywhere(self):
        for i in range(6):
            self.fail("eo", 4, ip=f"10.1.0.{i}")
        self.assertTrue(self.login("eo", ip="10.2.0.1").access_token)
        self.fail("eo", 5, ip="10.3.0.1")                # but still per computer
        self.assertEqual(code_of(lambda: self.login("eo", ip="10.3.0.1")), 429)

    # AUD-1.01 (2026-12-15): behind Azure every login arrived from the front end (169.254.x.1), so 5 wrong
    # passwords from anywhere locked the account on every PC. The address the front end adds is used now.
    def via_azure(self, name, visitor, xff_from_visitor="", pw=PW):
        xff = f"{xff_from_visitor}, {visitor}:51234" if xff_from_visitor else f"{visitor}:51234"
        rq = SimpleNamespace(headers={"x-forwarded-for": xff}, cookies={}, client=SimpleNamespace(host="169.254.130.1"),
                             state=SimpleNamespace())
        return a.login(SimpleNamespace(username=name, password=pw), rq, Resp(), self.db)

    def test_behind_azure_the_lock_is_per_visitor(self):
        for _ in range(5):
            self.assertEqual(code_of(lambda: self.via_azure("ravi", "203.0.113.5", pw="wrong999")), 401)
        self.assertEqual(code_of(lambda: self.via_azure("ravi", "203.0.113.5")), 429)        # that phone is locked
        self.assertTrue(self.via_azure("ravi", "198.51.100.7").access_token)                 # the temple PC is not

    def test_a_visitor_cannot_fake_another_address(self):
        for i in range(5):                                   # a new made-up address on every try
            self.assertEqual(code_of(lambda: self.via_azure("eo", "203.0.113.5", xff_from_visitor=f"10.9.9.{i}",
                                                            pw="wrong999")), 401)
        self.assertEqual(code_of(lambda: self.via_azure("eo", "203.0.113.5", xff_from_visitor="10.9.9.99")), 429)

    def test_case_and_employee_id_count_against_one_account(self):
        self.fail("RAVI", 2)
        self.fail("emp001", 3)
        self.assertEqual(code_of(lambda: self.login("ravi")), 429)

    def test_2fa_failures_do_not_count_toward_the_password_lock(self):
        for _ in range(6):
            self.db.add(AuditLog(username="ravi", action="LOGIN", entity="2FA", status="FAILURE", ip="10.0.0.1"))
        self.db.commit()
        self.assertTrue(self.login("ravi").access_token)


class TwoFactorAttempts(DbCase):
    def setUp(self):
        super().setUp()
        a._used_2fa_tokens.clear()      # a challenge from another test in the same second is the same token
        self.u = self.user("ravi", "EMP001", twofa_enabled=True, totp_secret=pyotp.random_base32())
        self.challenge = self.login("ravi").access_token

    def verify(self, code):
        return a.verify_2fa(TwoFAIn(challenge_token=self.challenge, code=code), req(), Resp(), self.db)

    def wrong(self):
        good = pyotp.TOTP(self.u.totp_secret)
        for c in ("000000", "111111", "222222"):
            if not good.verify(c, valid_window=2):
                return c

    def test_remaining_counts_are_right_and_five_tries_allowed(self):
        bad = self.wrong()
        for left in (4, 3, 2, 1):
            with self.assertRaises(HTTPException) as cm:
                self.verify(bad)
            self.assertEqual(cm.exception.status_code, 401)
            self.assertIn(f"{left} attempt(s) remaining", cm.exception.detail)
        self.assertEqual(code_of(lambda: self.verify(bad)), 429)          # the 5th wrong code
        self.assertEqual(code_of(lambda: self.verify(pyotp.TOTP(self.u.totp_secret).now())), 429)

    def test_not_six_digits_refused_422_without_using_a_try(self):
        for c in ("12a456", "      ", "１２３４５６"):
            self.assertEqual(code_of(lambda: self.verify(c)), 422)
        self.assertEqual(a._recent_2fa_failures(self.db, "ravi"), 0)
        self.assertTrue(self.verify(pyotp.TOTP(self.u.totp_secret).now()).access_token)


class LoginIds(DbCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)
        self.n = 0

    def add(self, name, role="Counter Staff", **kw):
        self.n += 1
        body = dict(name=name, role=role, password="secret12", mobile=f"90000{self.n:05d}")
        if role == "Officer":
            body.pop("password")
        body.update(kw)
        return r.create_user(UserCreate(**body), req(), db=self.db, admin=ADMIN)

    def refused(self, fn, code=422):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def test_english_name(self):
        self.assertEqual(self.add("Ravi Kumar").username, "ravikumar")
        self.assertEqual(self.add("Ravi Kumar").username, "ravikumar1")
        self.assertEqual(self.add("Ch. Srinivas").username, "ch.srinivas")
        self.assertEqual(self.add("QA-ONE Counter").username, "qa-onecounter")
        self.assertEqual(self.add("Renée O'Brien").username, "reneeobrien")

    def test_telugu_name_gets_the_role_word_and_a_number(self):
        u = self.add("క్యూఏ ఒకటి")
        self.assertEqual(u.username, "counter1")
        self.assertTrue(u.username.isascii())
        self.assertEqual(self.add("రమ").username, "counter2")
        self.assertEqual(self.add("రవి", role="Committee").username, "committee1")
        self.assertEqual(self.add("రవి", role="Officer").username, "officer1")
        self.assertEqual(self.add("Ravi", role="Officer").username, "officer-ravi")

    def test_name_with_symbols_refused_422(self):
        for bad in ("QA-ONE <b>x</b>", "Ravi & Co", "Ravi_Kumar", "Ravi@home"):
            self.assertIn("only letters", self.refused(lambda: self.add(bad)))
        self.assertEqual(self.db.query(User).count(), 0)
        self.assertEqual(self.add("D'Souza (Jr.)").username, "dsouzajr")

    def test_deleted_users_id_never_reused(self):
        with mock.patch.object(r, "log_action", wraps=r.log_action):
            old = self.add("QA One Counter")
            self.assertEqual(old.username, "qaonecounter")
            r.delete_user(old.id, req(), db=self.db, admin=ADMIN)
        self.assertIsNone(self.db.query(User).filter(User.username == "qaonecounter").first())
        self.assertEqual(self.add("QA One Counter", role="Store Manager").username, "qaonecounter1")

    def test_id_seen_in_the_audit_trail_never_reused(self):
        self.db.add(AuditLog(username="sita", action="LOGIN", entity="Auth", status="SUCCESS"))
        self.db.commit()
        self.assertEqual(self.add("Sita").username, "sita1")

    def test_failed_login_text_does_not_reserve_an_id(self):
        self.db.add(AuditLog(username="sita", action="LOGIN", entity="Auth", status="FAILURE"))
        self.db.commit()
        self.assertEqual(self.add("Sita").username, "sita")

    def test_another_users_employee_id_is_skipped(self):
        self.add("Lakshmi", employee_id="Sita")
        self.assertEqual(self.add("Sita").username, "sita1")

    def test_employee_id_that_is_a_login_id_refused_409(self):
        self.add("Ravi")
        self.assertIn("login ID", self.refused(lambda: self.add("Sita", employee_id="RAVI"), 409))


class TranslateLimits(DbCase):
    def call(self, texts, ip="10.0.0.1"):
        return trr.translate(trr.TranslateIn(texts=texts), req(ip), db=self.db)

    def test_happy_path(self):
        self.assertEqual(self.call(["Cash"])["translations"]["Cash"], "నగదు")

    def test_too_many_or_too_long_refused_422(self):
        self.assertEqual(code_of(lambda: self.call(["a"] * (trr.MAX_TEXTS + 1))), 422)
        self.assertEqual(code_of(lambda: self.call(["a" * (trr.MAX_TEXT_LEN + 1)])), 422)
        self.assertEqual(code_of(lambda: self.call(["a"] * trr.MAX_TEXTS)), 200)

    def test_only_telugu_target(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            trr.TranslateIn(texts=["Cash"], target="fr")

    def test_rate_limited_per_ip(self):
        for _ in range(trr.RATE_PER_MINUTE):
            self.call(["Cash"])
        self.assertEqual(code_of(lambda: self.call(["Cash"])), 429)
        self.assertEqual(code_of(lambda: self.call(["Cash"], ip="10.0.0.2")), 200)


class AuditTrailRangeAndExport(DbCase):
    """1-22: From after To is a plain 422, and the Audit Trail download is recorded like other registers."""
    def search(self, start, end):
        from app.routers import dashboard as dash
        return dash.audit_search(q="", action="", entity="", username="", start=start, end=end, sort_by="",
                                 sort_dir="desc", col_filters="", page=1, size=20, db=self.db, user=ADMIN)

    def test_from_after_to_refused_422(self):
        from datetime import date
        with self.assertRaises(HTTPException) as cm:
            self.search(date(2026, 12, 10), date(2026, 12, 1))
        self.assertEqual(cm.exception.status_code, 422)
        self.assertIn("To date", cm.exception.detail)
        self.assertEqual(self.search(date(2026, 12, 1), date(2026, 12, 1))["total"], 0)   # same day is fine

    def test_audit_trail_download_is_recorded(self):
        from app.routers import dashboard as dash
        dash.record_export({"screen": "Audit Trail", "format": "PDF", "summary": "Period: All dates", "records": 12},
                           req(), db=self.db, user=ADMIN)
        row = self.db.query(AuditLog).filter(AuditLog.action == "EXPORT").one()
        self.assertEqual((row.entity, row.username), ("Audit Trail", "admin"))



class ClientIp(unittest.TestCase):
    """AUD-1.01: which address counts as the visitor's."""
    def ip(self, peer, xff=None):
        from app.security import client_ip
        return client_ip(SimpleNamespace(headers={"x-forwarded-for": xff} if xff is not None else {},
                                         client=SimpleNamespace(host=peer) if peer else None))

    def test_behind_the_azure_front_end_the_added_address_counts(self):
        self.assertEqual(self.ip("169.254.130.1", "203.0.113.5:51234"), "203.0.113.5")
        self.assertEqual(self.ip("169.254.129.1", "[2001:db8::1]:443"), "2001:db8::1")
        self.assertEqual(self.ip("169.254.131.1", "2001:db8::2"), "2001:db8::2")

    def test_only_the_last_entry_counts(self):
        self.assertEqual(self.ip("169.254.130.1", "1.2.3.4, 10.0.0.1, 203.0.113.5:51234"), "203.0.113.5")

    def test_a_direct_request_keeps_its_own_address(self):
        self.assertEqual(self.ip("203.0.113.9", "1.2.3.4"), "203.0.113.9")     # header ignored
        self.assertEqual(self.ip("127.0.0.1", "1.2.3.4"), "127.0.0.1")

    def test_no_or_bad_header_falls_back_to_the_peer(self):
        self.assertEqual(self.ip("169.254.130.1"), "169.254.130.1")
        self.assertEqual(self.ip("169.254.130.1", "not-an-ip"), "169.254.130.1")
        self.assertEqual(self.ip(None, "1.2.3.4"), "-")


if __name__ == "__main__":
    unittest.main()
