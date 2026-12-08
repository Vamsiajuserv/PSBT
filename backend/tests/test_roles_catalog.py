"""Role & Access module catalog (2026-12-08): the "Users" and "Audit" ticks are labelled for
what they really give (Users / Roles / Settings / Backup are Administrator-only screens),
while the stored module keys stay unchanged. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace

from app.routers import roles as r
from app.security import MODULES


class RolesCatalog(unittest.TestCase):
    def setUp(self):
        self.mods = {m["key"]: m for m in r.catalog(SimpleNamespace(username="admin", role="Administrator"))["modules"]}

    def test_keys_unchanged_and_match_enforcement(self):
        self.assertEqual(list(self.mods), MODULES)
        self.assertEqual(r.ALL_KEYS, MODULES)

    def test_users_tick_says_administrator_only(self):
        self.assertIn("Administrator only", self.mods["Users"]["label"])

    def test_audit_tick_is_audit_trail_only(self):
        self.assertEqual(self.mods["Audit"]["label"], "Audit Trail")
        self.assertNotIn("backup", self.mods["Audit"]["description"].lower())


if __name__ == "__main__":
    unittest.main()
