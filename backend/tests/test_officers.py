"""User Management → Officers (client, 2026-12-11, app/officers.py). The officer present at hundi counts,
who receives the items and conducts the auctions, is NOT a login and NOT a role: just a name the
Administrator keeps. Only the Administrator manages the list; an officer named on a record cannot be
deleted or renamed (switched off instead); names are unique; only active officers are offered.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import officers as o
from app.models import Auction, Base, HundiCollection
from app.security import FIXED_ROLES, RequireRole

ADMIN = SimpleNamespace(username="admin", role="Administrator")


class OfficersList(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        p = mock.patch("app.officers.log_action"); p.start(); self.addCleanup(p.stop)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return str(cm.exception.detail)

    def add(self, **kw):
        return o.create_officer(o.OfficerIn(**kw), self.req, db=self.db, admin=ADMIN)

    def edit(self, oid, **kw):
        return o.update_officer(oid, o.OfficerIn(**kw), self.req, db=self.db, admin=ADMIN)

    def test_officer_is_not_a_role_or_a_login(self):
        self.assertNotIn("Officer", FIXED_ROLES)
        self.assertEqual(len(FIXED_ROLES), 6)

    def test_only_the_administrator_manages_the_list(self):
        for fn in (o.list_officers, o.create_officer, o.update_officer, o.delete_officer):
            guard = fn.__defaults__[-1].dependency
            self.assertIsInstance(guard, RequireRole)
            self.assertEqual(guard.roles, {"Administrator", "Admin"})
        for role in ("Counter Staff", "Committee", "Accountant", "Stores Officer", "Poojari"):
            self.refused(403, lambda: o.list_officers.__defaults__[-1].dependency(SimpleNamespace(role=role)))

    def test_add_cleans_the_name_and_mobile_and_lists_active_first(self):
        a = self.add(name="  Ramana   Rao ", name_te=" రమణ రావు ", mobile="98765 43210")
        self.assertEqual((a["name"], a["name_te"], a["mobile"], a["active"], a["used"]),
                         ("Ramana Rao", "రమణ రావు", "9876543210", True, 0))
        self.assertEqual(a["created_by"], "admin")
        self.add(name="Old Officer", active=False)
        self.add(name="Bhaskar")
        self.assertEqual([x["name"] for x in o.list_officers(db=self.db, admin=ADMIN)["items"]],
                         ["Bhaskar", "Ramana Rao", "Old Officer"])
        self.assertEqual([x["name"] for x in o.active_officers(self.db)], ["Bhaskar", "Ramana Rao"])

    def test_bad_input_is_refused(self):
        self.assertIn("officer's name", self.refused(422, lambda: self.add(name="  ")))
        self.assertIn("officer's name", self.refused(422, lambda: self.add()))
        self.assertIn("too long", self.refused(422, lambda: self.add(name="x" * 121)))
        self.refused(422, lambda: self.add(name="Rao", mobile="12345"))
        self.assertIsNone(self.add(name="Rao", mobile="")["mobile"])               # mobile is optional

    def test_names_are_unique_ignoring_capitals(self):
        a = self.add(name="Ramana Rao")
        self.assertIn("already in the list", self.refused(409, lambda: self.add(name="RAMANA rao")))
        b = self.add(name="Bhaskar")
        self.refused(409, lambda: self.edit(b["id"], name="ramana rao"))
        self.assertEqual(self.edit(a["id"], name="Ramana Rao")["name"], "Ramana Rao")   # its own name is fine

    def test_edit_and_switch_off(self):
        a = self.add(name="Ramana Rao")
        out = self.edit(a["id"], name="Ramana Rao K", name_te="", mobile="9123456789", active=False)
        self.assertEqual((out["name"], out["name_te"], out["mobile"], out["active"]),
                         ("Ramana Rao K", None, "9123456789", False))
        self.assertEqual(o.active_officers(self.db), [])
        self.assertTrue(self.edit(a["id"], active=True)["active"])
        self.refused(404, lambda: self.edit(999, active=True))

    def test_an_officer_named_on_records_is_kept(self):
        a = self.add(name="Ramana Rao")
        b = self.add(name="Bhaskar")
        unused = self.add(name="New Person")
        self.db.add(HundiCollection(code="HUN-1", counted_amount=0, officer="ramana rao"))
        self.db.add(Auction(code="AUC-1", item="Saree", officer_id=b["id"], officer="Bhaskar"))
        self.db.commit()
        for x in (a, b):
            self.assertIn("switch the officer off", self.refused(409, lambda: o.delete_officer(x["id"], self.req, db=self.db, admin=ADMIN)))
            self.assertIn("cannot change", self.refused(409, lambda: self.edit(x["id"], name="Someone Else")))
        self.assertEqual(o.list_officers(db=self.db, admin=ADMIN)["items"][0]["used"], 1)
        self.assertFalse(self.edit(a["id"], name="RAMANA RAO", active=False)["active"])  # capitals only + switch off: fine
        self.assertEqual(o.delete_officer(unused["id"], self.req, db=self.db, admin=ADMIN), {"ok": True})
        self.refused(404, lambda: o.delete_officer(unused["id"], self.req, db=self.db, admin=ADMIN))


if __name__ == "__main__":
    unittest.main()
