"""Officers are users of the Officer role with NO login (user, 2026-12-12; app/officers.py).

The officer present at hundi counts, who receives the items and conducts the auctions, is added in User
Management like every user, with the role "Officer" (the separate Officers tab went). No password, e-mail
or 2FA is asked; the login and every API refuse the account; the role has no modules. Each Officer user
keeps its row in the officers list in step (name, Telugu name, mobile, active), and the hundi / auction
pickers list the active rows. A name already on records cannot change; a deleted officer's row is switched
off, never deleted. The old Officers-tab rows became Officer users once.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import officers as o
from app.models import Auction, Base, HundiCollection, Officer, Role, Setting, User
from app.routers import auth as a
from app.routers import roles as rr
from app.routers import users as r
from app.schemas import RoleUpdateIn, UserCreate, UserUpdate
from app.security import FIXED_ROLES, create_token, get_current_user, hash_password

ADMIN = SimpleNamespace(id=999, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


class Resp:
    def set_cookie(self, **kw):
        pass


class OfficerUsers(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        for mod in (r, rr):
            p = mock.patch.object(mod, "log_action"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return str(cm.exception.detail)

    def add(self, **kw):
        body = dict(name="Venkata Rao", role="Officer")
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def edit(self, u, **kw):
        return r.update_user(u.id, UserUpdate(**kw), REQ, db=self.db, admin=ADMIN)

    def row(self, u):
        return self.db.get(Officer, u.officer_id)

    def pickable(self):
        return [x["name"] for x in o.active_officers(self.db)]

    # ── a role like the others ──
    def test_officer_is_a_fixed_role_with_no_modules(self):
        self.assertIn("Officer", FIXED_ROLES)
        self.assertEqual(rr.role_modules(self.db, "Officer"), "")
        self.assertEqual(rr.ROLE_CODES["Officer"], "OFFICER")

    def test_role_and_access_shows_it_but_gives_it_nothing(self):
        role = Role(code="OFFICER", name="Officer", modules="", active=True)
        self.db.add(role); self.db.commit()
        self.assertTrue(rr._role_dict(self.db, role)["no_login"])
        self.assertIn("no login", self.refused(422, lambda: rr.update_role(role.id, RoleUpdateIn(modules=["Hundi"]), REQ,
                                                                             db=self.db, admin=ADMIN)))
        rr.update_role(role.id, RoleUpdateIn(description="Hundi and auction officer"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(role.modules, "")

    # ── adding ──
    def test_added_without_password_or_email_and_listed_for_the_pickers(self):
        u = self.add(name="  Venkata   Rao ", name_te="వెంకట రావు", mobile="98480 12345", email="v@x.org",
                     password="secret12", twofa_enabled=True)
        self.assertEqual((u.role, u.modules, u.email, u.twofa_enabled, u.must_change_password), ("Officer", "", None, False, False))
        self.assertTrue(u.username.startswith("officer-"))
        self.assertEqual((self.row(u).name, self.row(u).name_te, self.row(u).mobile, self.row(u).active),
                         ("Venkata Rao", "వెంకట రావు", "9848012345", True))
        self.assertEqual(self.pickable(), ["Venkata Rao"])

    def test_mobile_is_optional_for_an_officer_only(self):
        self.assertIsNone(self.add().mobile)
        self.assertIn("Mobile", self.refused(422, lambda: self.add(name="Clerk", role="Counter Staff", password="secret12")))

    def test_other_roles_still_need_a_password(self):
        self.assertIn("password", self.refused(422, lambda: self.add(name="Ravi", role="Counter Staff", mobile="9000000001")))
        u = self.add(name="Ravi", role="Counter Staff", mobile="9000000001", password="secret12")
        self.assertIsNone(u.officer_id)
        self.assertTrue(u.must_change_password)

    def test_two_active_officers_never_share_a_name(self):
        self.add(name="Venkata Rao")
        self.assertEqual(self.refused(409, lambda: self.add(name="venkata rao"))[:24], "An active officer named ")
        self.add(name="Venkata Rao", is_active=False)        # a switched-off one may share it

    # ── no login ──
    def test_an_officer_can_never_sign_in(self):
        u = self.add()
        u.password_hash = hash_password("known123")       # even if a password were somehow known
        self.db.commit()
        self.assertEqual(self.refused(401, lambda: a.login(SimpleNamespace(username=u.username, password="known123"),
                                                           SimpleNamespace(headers={}, cookies={}, client=SimpleNamespace(host="1.1.1.1"),
                                                                           state=SimpleNamespace()), Resp(), self.db)),
                         "Invalid username or password")
        token = create_token(u)
        self.refused(401, lambda: get_current_user(SimpleNamespace(headers={"Authorization": f"Bearer {token}"}, cookies={},
                                                                   client=SimpleNamespace(host="1.1.1.1"), state=SimpleNamespace()), self.db))

    def test_editing_an_officer_ignores_password_email_and_2fa(self):
        u = self.add()
        before = u.password_hash
        self.edit(u, password="newpass12", email="o@x.org", twofa_enabled=True, mobile="9848012345")
        self.assertEqual((u.password_hash, u.email, u.twofa_enabled, self.row(u).mobile), (before, None, False, "9848012345"))

    def test_no_moving_into_or_out_of_the_officer_role(self):
        u = self.add()
        self.assertIn("Officer role", self.refused(409, lambda: self.edit(u, role="Counter Staff")))
        clerk = self.add(name="Ravi", role="Counter Staff", mobile="9000000001", password="secret12")
        self.assertIn("Officer role", self.refused(409, lambda: self.edit(clerk, role="Officer")))

    # ── kept in step ──
    def test_edit_and_switch_off_follow_to_the_pickers(self):
        u = self.add()
        self.edit(u, name="Venkata Rao K", name_te="వెంకట రావు కె")
        self.assertEqual((self.row(u).name, self.row(u).name_te), ("Venkata Rao K", "వెంకట రావు కె"))
        self.edit(u, is_active=False)
        self.assertFalse(self.row(u).active)
        self.assertEqual(self.pickable(), [])
        self.edit(u, is_active=True)
        self.assertEqual(self.pickable(), ["Venkata Rao K"])

    def test_a_name_on_records_cannot_change(self):
        u = self.add()
        self.db.add(HundiCollection(code="HUN-1", counted_amount=0, officer="Venkata Rao")); self.db.commit()
        self.assertIn("cannot change", self.refused(409, lambda: self.edit(u, name="Someone Else")))
        self.edit(u, name="Venkata Rao", mobile="9848012345")        # same name: fine
        v = self.add(name="Ramana")
        self.db.add(Auction(code="AUC-1", item="x", officer_id=v.officer_id, officer="Ramana")); self.db.commit()
        self.refused(409, lambda: self.edit(v, name="Ramana Murthy"))

    def test_deleting_an_officer_keeps_its_row_switched_off(self):
        u = self.add()
        oid = u.officer_id
        r.delete_user(u.id, REQ, db=self.db, admin=ADMIN)
        self.assertFalse(self.db.get(Officer, oid).active)
        self.assertEqual(self.pickable(), [])

    def test_pick_officer_refuses_unknown_and_switched_off(self):
        u = self.add()
        self.assertEqual(o.pick_officer(self.db, u.officer_id, missing="Choose").name, "Venkata Rao")
        self.assertIn("from the list", self.refused(422, lambda: o.pick_officer(self.db, 999, missing="Choose")))
        self.edit(u, is_active=False)
        self.assertIn("switched off", self.refused(422, lambda: o.pick_officer(self.db, u.officer_id, missing="Choose")))
        self.assertEqual(self.refused(422, lambda: o.pick_officer(self.db, None, missing="Choose the officer")), "Choose the officer")

    # ── the old Officers tab ──
    def test_old_officers_become_officer_users_once(self):
        self.db.add_all([Officer(id=1, name="Old Officer", mobile="9848000001", active=True),
                         Officer(id=2, name="Retired One", active=False)])
        self.db.commit()
        o.sync_all_officers(self.db)
        users = {u.name: u for u in self.db.query(User).filter(User.role == "Officer").all()}
        self.assertEqual(set(users), {"Old Officer", "Retired One"})
        self.assertEqual((users["Old Officer"].officer_id, users["Old Officer"].is_active, users["Old Officer"].mobile),
                         (1, True, "9848000001"))
        self.assertFalse(users["Retired One"].is_active)
        self.assertEqual(self.db.query(Setting).filter(Setting.skey == "officers_to_users").count(), 1)
        # deleted later: its row stays switched off and is NOT turned into a user again
        r.delete_user(users["Old Officer"].id, REQ, db=self.db, admin=ADMIN)
        o.sync_all_officers(self.db)
        self.assertEqual({u.name for u in self.db.query(User).filter(User.role == "Officer").all()}, {"Retired One"})
        self.assertFalse(self.db.get(Officer, 1).active)

    def test_the_old_officers_api_is_gone(self):
        self.assertFalse(hasattr(o, "router"))


if __name__ == "__main__":
    unittest.main()
