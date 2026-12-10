"""Temple renamed (client, 2026-12-10): "Shri Shirdi Sai Baba Temple" → "Shri Shirdi Sai Prem Samaj",
with the small place line "Dwarakapuri Colony, Punjagutta" printed under it.

Covers the Settings defaults, the one-time startup fix of a saved old name, the public temple
profile the screens and printouts read, and the SMS / WhatsApp / email signature.
Run from backend/:
    python -m unittest tests.test_branding
"""
import unittest
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import notifications as notif
from app.models import AuditLog, Base, NotificationLog, Pooja, Setting, Translation
from app.routers import public
from app.routers import settings as r

OLD = "Shri Shirdi Sai Baba Temple"
NEW = "Shri Shirdi Sai Prem Samaj"
NEW_TE = "శ్రీ షిర్డీ సాయి ప్రేమ్ సమాజ్"
PLACE = "Dwarakapuri Colony, Punjagutta"
PLACE_TE = "ద్వారకాపురి కాలనీ, పంజాగుట్ట"
OLD_ABOUT = ("Shri Shirdi Sai Baba Temple is dedicated to the worship of Shirdi Sai Baba and provides "
             "various services to devotees.")


class Base_(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[t.__table__ for t in
                                                 (Setting, AuditLog, Translation, NotificationLog, Pooja)])
        self.db = sessionmaker(bind=engine)()
        self.admin = SimpleNamespace(username="admin", name="EO", role="Administrator")

    def tearDown(self):
        self.db.close()

    def put(self, key, value):
        self.db.add(Setting(skey=key, svalue=value, updated_by="admin"))
        self.db.commit()

    def stored(self, key):
        row = self.db.query(Setting).filter(Setting.skey == key).first()
        return row and row.svalue


class SettingsDefaults(Base_):
    def test_defaults_carry_the_new_name_and_place_line(self):
        self.assertEqual(r.DEFAULTS["temple_name"], NEW)
        self.assertEqual(r.DEFAULTS["temple_name_te"], NEW_TE)
        self.assertEqual(r.DEFAULTS["temple_place"], PLACE)
        self.assertEqual(r.DEFAULTS["temple_place_te"], PLACE_TE)
        self.assertNotIn("Sai Baba Temple", r.DEFAULTS["about"])

    def test_fresh_install_reads_the_new_name(self):
        data = r.get_settings(self.db, self.admin)
        self.assertEqual(data["temple_name"], NEW)
        self.assertEqual(data["temple_place"], PLACE)


class StartupRename(Base_):
    def test_old_default_name_is_replaced(self):
        self.put("temple_name", OLD)
        self.assertEqual(r.rename_old_temple_name(self.db), 1)
        self.assertEqual(self.stored("temple_name"), NEW)

    def test_other_old_spellings_are_replaced(self):
        for old in ("Punjagutta Shri Shirdi Sai Baba Temple", "SHRI SHIRDI SAI BABA TEMPLE", OLD + "  "):
            with self.subTest(old=old):
                self.db.query(Setting).delete()
                self.put("temple_name", old)
                r.rename_old_temple_name(self.db)
                self.assertEqual(self.stored("temple_name"), NEW)

    def test_old_default_about_text_is_replaced(self):
        self.put("about", OLD_ABOUT)
        r.rename_old_temple_name(self.db)
        self.assertEqual(self.stored("about"), r.DEFAULTS["about"])
        self.assertIn(NEW, self.stored("about"))

    def test_a_name_the_admin_typed_is_kept(self):
        self.put("temple_name", "Sri Sai Mandir, Punjagutta")
        self.put("about", "Our own words about the temple.")
        self.assertEqual(r.rename_old_temple_name(self.db), 0)
        self.assertEqual(self.stored("temple_name"), "Sri Sai Mandir, Punjagutta")
        self.assertEqual(self.stored("about"), "Our own words about the temple.")

    def test_runs_safely_every_start(self):
        self.put("temple_name", OLD)
        self.assertEqual(r.rename_old_temple_name(self.db), 1)
        self.assertEqual(r.rename_old_temple_name(self.db), 0)   # nothing left to change
        self.assertEqual(self.stored("temple_name"), NEW)

    def test_nothing_saved_writes_nothing(self):
        self.assertEqual(r.rename_old_temple_name(self.db), 0)
        self.assertIsNone(self.stored("temple_name"))


class PublicTempleProfile(Base_):
    def test_defaults(self):
        t = public._temple(self.db, {})
        self.assertEqual((t["name"], t["nameTelugu"], t["locality"], t["localityTe"]),
                         (NEW, NEW_TE, PLACE, PLACE_TE))

    def test_settings_win(self):
        for k, v in (("temple_name", "Sai Samaj"), ("temple_name_te", "సాయి సమాజ్"),
                     ("temple_place", "Punjagutta"), ("temple_place_te", "పంజాగుట్ట")):
            self.put(k, v)
        t = public._temple(self.db, {})
        self.assertEqual((t["name"], t["nameTelugu"], t["locality"], t["localityTe"]),
                         ("Sai Samaj", "సాయి సమాజ్", "Punjagutta", "పంజాగుట్ట"))

    def test_blank_place_line_falls_back_to_default(self):
        self.put("temple_place", "")
        self.assertEqual(public._temple(self.db, {})["locality"], PLACE)


class MessageSignature(Base_):
    CTX = {"devotee": "Ramesh", "fund": "General Donation", "amount": "1116.00", "receipt": "RC-1"}

    def test_english_messages_sign_with_the_new_name(self):
        for ch in ("SMS", "WhatsApp", "Email"):
            with self.subTest(channel=ch):
                body = notif.render_message(self.db, "donation_received", ch, self.CTX, "English")["body"]
                self.assertIn(NEW, body)
                self.assertNotIn("Sai Baba Temple", body)
                self.assertNotIn("{temple}", body)

    def test_telugu_messages_sign_with_the_telugu_name(self):
        body = notif.render_message(self.db, "donation_received", "SMS", self.CTX, "Telugu")["body"]
        self.assertIn(NEW_TE, body)
        self.assertNotIn("సాయిబాబా ఆలయం", body)

    def test_every_template_signs_without_the_old_name(self):
        for event, chans in notif.TEMPLATES.items():
            for ch in chans:
                for lang in ("English", "Telugu"):
                    out = notif.render_message(self.db, event, ch, dict(self.CTX, name="A", subject="B"), lang)
                    self.assertNotIn("Sai Baba Temple", out["body"])
                    self.assertNotIn("సాయిబాబా ఆలయం", out["body"])

    def test_signature_follows_settings(self):
        self.put("temple_name", "Sai Samaj")
        self.put("temple_name_te", "సాయి సమాజ్")
        both = notif.render_message(self.db, "test", "SMS", {}, "Both")["body"]
        self.assertIn("Sai Samaj", both)
        self.assertIn("సాయి సమాజ్", both)


if __name__ == "__main__":
    unittest.main()
