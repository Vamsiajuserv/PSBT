"""Six fixed roles, access from the role only (2026-12-11).

- Role & Access lists only the six roles; no role is added, renamed or switched off, and the
  Administrator's access cannot be cut (422). Saving a role's modules copies them to its users.
- A login holds one of the six roles (422 otherwise); its modules are its role's — a module list sent
  by the form is ignored, and a role change brings the new role's modules.
- Mobile is required; a NEW poojari link must be an active poojari no other login holds.
- Startup puts the drifted role rows back on their built-in sets once, then keeps users = role.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.migrate import _ROLE_CANON, sync_role_access
from app.models import Base, Poojari, Role, User
from app.routers import roles as rr
from app.routers import users as r
from app.schemas import RoleUpdateIn, UserCreate, UserUpdate
from app.security import FIXED_ROLES

ADMIN = SimpleNamespace(id=999, username="admin", name="Admin", role="Administrator", modules="")
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
CODES = rr.ROLE_CODES


def seed_roles(db, **override):
    for name in FIXED_ROLES:
        code = CODES[name]
        db.add(Role(code=code, name=name, modules=override.get(code, ",".join(_ROLE_CANON[code])), active=True))
    db.add(Role(code="TEMPLE_MANAGER", name="Temple Manager", modules="", active=True))   # an old custom role
    db.commit()


class Base_(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        for mod in (r, rr):
            p = mock.patch.object(mod, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "hash_password", return_value="x"); p.start(); self.addCleanup(p.stop)
        self.n = 0

    def tearDown(self):
        self.db.close()

    def status(self, fn):
        with self.assertRaises(HTTPException) as c:
            fn()
        return c.exception.status_code

    def add(self, **kw):
        self.n += 1
        body = dict(name="Ravi Kumar", role="Counter Staff", password="secret12", mobile=f"90000002{self.n:02d}")
        body.update(kw)
        return r.create_user(UserCreate(**body), REQ, db=self.db, admin=ADMIN)

    def role(self, name):
        return self.db.query(Role).filter_by(name=name).one()


class FixedRoles(Base_):
    def setUp(self):
        super().setUp()
        seed_roles(self.db)

    def test_only_the_seven_roles_are_listed_in_order(self):
        names = [x["name"] for x in rr.list_roles(db=self.db, user=ADMIN)["items"]]
        self.assertEqual(names, list(FIXED_ROLES))
        self.assertEqual(rr.stats(db=self.db, user=ADMIN)["total"], 7)
        self.assertEqual(self.status(lambda: rr.get_role(self.role("Temple Manager").id, db=self.db, user=ADMIN)), 404)
        self.assertTrue(rr.get_role(self.role("Administrator").id, db=self.db, user=ADMIN)["full_access"])

    def test_no_role_can_be_added(self):
        self.assertFalse(hasattr(rr, "create_role"))

    def test_a_role_cannot_be_renamed_switched_off_or_the_admin_cut(self):
        upd = lambda role, **kw: rr.update_role(self.role(role).id, RoleUpdateIn(**kw), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(self.status(lambda: upd("Poojari", name="Priest")), 422)
        self.assertEqual(self.status(lambda: upd("Poojari", active=False)), 422)
        self.assertEqual(self.status(lambda: upd("Administrator", modules=["Reports"])), 422)
        self.assertEqual(self.status(lambda: upd("Temple Manager", modules=["Reports"])), 404)
        upd("Poojari", name="Poojari", active=True, description="Own queue")          # unchanged name is fine
        self.assertEqual(self.role("Poojari").description, "Own queue")

    def test_saving_a_role_copies_its_modules_to_its_users(self):
        p = Poojari(code="PJ-1", name="Sastry", active=True); self.db.add(p); self.db.commit()
        u = self.add(role="Poojari", poojari_id=p.id)
        rr.update_role(self.role("Poojari").id, RoleUpdateIn(modules=["Sevas", "Bookings", "Devotees", "Foo"]),
                       REQ, db=self.db, admin=ADMIN)
        self.db.refresh(u)
        self.assertEqual(u.modules, "Sevas,Bookings,Devotees")            # unknown keys dropped


class UserAccess(Base_):
    def setUp(self):
        super().setUp()
        seed_roles(self.db)

    def test_role_must_be_one_of_the_six(self):
        self.assertEqual(self.status(lambda: self.add(role="Superman")), 422)
        self.assertEqual(self.status(lambda: self.add(role="Temple Manager")), 422)
        u = self.add(role="Accountant")
        self.assertEqual(self.status(lambda: r.update_user(u.id, UserUpdate(role="Superman"), REQ, db=self.db, admin=ADMIN)), 422)
        meta = r.meta(db=self.db, user=ADMIN)
        self.assertEqual(meta["roles"], list(FIXED_ROLES))
        self.assertIn("Treasurer", meta["designations"])

    def test_modules_come_from_the_role_only(self):
        u = self.add(role="Counter Staff", modules=["Audit", "Users", "Reports"])
        self.assertEqual(u.modules, ",".join(_ROLE_CANON["COUNTER_STAFF"]))
        r.update_user(u.id, UserUpdate(modules=["Audit"]), REQ, db=self.db, admin=ADMIN)
        self.assertNotIn("Audit", u.modules)
        r.update_user(u.id, UserUpdate(role="Accountant"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(u.modules, ",".join(_ROLE_CANON["ACCOUNTANT"]))

    def test_mobile_is_required(self):
        self.assertEqual(self.status(lambda: self.add(mobile=None)), 422)
        self.assertEqual(self.status(lambda: self.add(mobile="  ")), 422)
        u = self.add()
        self.assertEqual(self.status(lambda: r.update_user(u.id, UserUpdate(mobile=""), REQ, db=self.db, admin=ADMIN)), 422)

    def test_a_new_poojari_link_is_active_and_unshared(self):
        on = Poojari(code="PJ-1", name="Sastry", active=True)
        off = Poojari(code="PJ-2", name="Sarma", active=False)
        self.db.add_all([on, off]); self.db.commit()
        self.assertEqual(self.status(lambda: self.add(role="Poojari", poojari_id=off.id)), 422)
        u = self.add(role="Poojari", poojari_id=on.id)
        self.assertEqual(self.status(lambda: self.add(name="Other Poojari", role="Poojari", poojari_id=on.id)), 409)
        # an existing link stays editable even after the poojari is switched off
        on.active = False; self.db.commit()
        r.update_user(u.id, UserUpdate(name="Ravi K", poojari_id=on.id, role="Poojari"), REQ, db=self.db, admin=ADMIN)
        self.assertEqual(u.poojari_id, on.id)


class StartupSync(Base_):
    def test_drifted_roles_reset_once_then_users_follow_their_role(self):
        seed_roles(self.db, POOJARI="Sevas,Bookings,Donations,Audit", ACCOUNTANT="Donations,Reports")
        self.db.add_all([
            User(username="p", name="P", employee_id="E1", role="Poojari", modules="Sevas,Bookings", password_hash="x"),
            User(username="a", name="A", employee_id="E2", role="Accountant", modules="Donations", password_hash="x"),
            User(username="m", name="M", employee_id="E3", role="Temple Manager", modules="Reports", password_hash="x")])
        self.db.commit()
        sync_role_access(self.engine)
        self.db.expire_all()
        self.assertEqual(self.role("Poojari").modules, "Sevas,Bookings")
        self.assertIn("Bookings", self.role("Accountant").modules)
        self.assertNotIn("mark completion", self.role("Poojari").description or "")
        mods = {u.username: u.modules for u in self.db.query(User)}
        self.assertEqual(mods["p"], "Sevas,Bookings")
        self.assertEqual(mods["a"], self.role("Accountant").modules)
        self.assertEqual(mods["m"], "Reports")                           # a non-fixed role is left alone
        # the reset runs once: a later Administrator choice is kept, and users follow it
        with self.engine.begin() as c:
            c.execute(text("UPDATE roles SET modules = 'Sevas,Bookings,Devotees' WHERE code = 'POOJARI'"))
            c.execute(text("UPDATE users SET modules = 'Audit' WHERE username = 'p'"))
        sync_role_access(self.engine)
        self.db.expire_all()
        self.assertEqual(self.role("Poojari").modules, "Sevas,Bookings,Devotees")
        self.assertEqual(self.db.query(User).filter_by(username="p").one().modules, "Sevas,Bookings,Devotees")


if __name__ == "__main__":
    unittest.main()
