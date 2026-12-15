"""Backups are always encrypted (audit AUD-1.02, 2026-12-15): a backup holds password hashes, 2FA secrets,
PANs and mobiles. Without BACKUP_ENCRYPTION_KEY none is made; the downloaded file stays encrypted (an envelope
only this server's key opens) and Restore takes it back; an old plain backup is never handed out, and is
encrypted in place at startup once the key is set (never deleted). An old plain file the Administrator
kept can still be restored.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import json
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import helpers, migrate
from app.config import settings
from app.models import AuctionItem, Backup, Base, User
from app.routers import backup as r
from app.schemas import BackupRestoreIn, BackupValidateIn

REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="EO", role="Administrator")
SECRET = "JBSWY3DPEHPK3PXPQA15"          # a test 2FA secret: must never appear in a stored / downloaded backup


@contextmanager
def backup_key(key):
    """Run with this BACKUP_ENCRYPTION_KEY ("" = not set); the cached cipher is reset around it."""
    with mock.patch.object(settings, "BACKUP_ENCRYPTION_KEY", key):
        helpers._backup_cipher = None
        try:
            yield
        finally:
            helpers._backup_cipher = None


class BackupEncryption(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add(AuctionItem(id=1, code="AITM-0001", name="Saree", base_price=100, active=True))
        self.db.add(User(id=1, employee_id="EMP-2FA", username="qa2fa", name="Two Factor", email="2fa@example.com", password_hash="x",
                         role="Administrator", totp_secret=SECRET))
        self.db.commit()
        self.key = Fernet.generate_key().decode()
        p = mock.patch.object(r, "log_action"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "enforce_rate_limit"); p.start(); self.addCleanup(p.stop)
        helpers._backup_cipher = None
        self.addCleanup(setattr, helpers, "_backup_cipher", None)

    def tearDown(self):
        self.db.close()

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def download(self, bid):
        return json.loads(r.download_backup(bid, self.db, ADMIN).body)

    def plain_row(self):
        snap, counts = r._snapshot(self.db)
        b = Backup(filename="old.json", kind="Backup", payload=json.dumps(snap), encrypted=False,
                   record_counts=json.dumps(counts))
        self.db.add(b); self.db.commit()
        return b

    def test_no_key_no_backup(self):
        with backup_key(""):
            self.assertIn("BACKUP_ENCRYPTION_KEY", self.refused(409, lambda: r.create_backup(REQ, self.db, ADMIN)))
        self.assertEqual(self.db.query(Backup).count(), 0)

    def test_a_new_backup_is_stored_and_downloaded_encrypted(self):
        with backup_key(self.key):
            out = r.create_backup(REQ, self.db, ADMIN)
            self.assertTrue(out["encrypted"])
            row = self.db.get(Backup, out["id"])
            self.assertTrue(row.encrypted)
            self.assertNotIn(SECRET, row.payload)
            self.assertNotIn("Saree", row.payload)
            env = self.download(out["id"])
        self.assertEqual(env["format"], r.ENVELOPE)
        self.assertNotIn(SECRET, json.dumps(env))                       # the file on the PC stays encrypted
        self.assertTrue(r.list_backups(self.db, ADMIN)["items"][0]["encrypted"])

    def test_the_encrypted_file_validates_and_restores(self):
        with backup_key(self.key):
            env = self.download(r.create_backup(REQ, self.db, ADMIN)["id"])
            self.assertEqual(r.validate_backup(BackupValidateIn(snapshot=env), ADMIN)["table_counts"]["auction_items"], 1)
            self.db.get(AuctionItem, 1).name = "Changed"; self.db.commit()
            self.assertTrue(r.restore_backup(BackupRestoreIn(snapshot=env, confirm=True), REQ, self.db, ADMIN)["ok"])
        self.db.expire_all()
        self.assertEqual(self.db.get(AuctionItem, 1).name, "Saree")

    def test_an_encrypted_file_needs_the_same_key(self):
        with backup_key(self.key):
            env = self.download(r.create_backup(REQ, self.db, ADMIN)["id"])
        with backup_key(Fernet.generate_key().decode()):
            self.assertIn("different key", self.refused(422, lambda: r.validate_backup(BackupValidateIn(snapshot=env), ADMIN)))
            self.refused(422, lambda: r.restore_backup(BackupRestoreIn(snapshot=env, confirm=True), REQ, self.db, ADMIN))
        with backup_key(""):
            self.refused(409, lambda: r.validate_backup(BackupValidateIn(snapshot=env), ADMIN))

    def test_an_old_plain_file_kept_by_the_administrator_still_restores(self):
        snap, _ = r._snapshot(self.db)
        self.db.get(AuctionItem, 1).name = "Changed"; self.db.commit()
        with backup_key(self.key):
            self.assertTrue(r.restore_backup(BackupRestoreIn(snapshot=snap, confirm=True), REQ, self.db, ADMIN)["ok"])
        self.db.expire_all()
        self.assertEqual(self.db.get(AuctionItem, 1).name, "Saree")

    def test_an_old_plain_backup_is_never_handed_out(self):
        b = self.plain_row()
        with backup_key(self.key):
            self.assertIn("before encryption", self.refused(409, lambda: r.download_backup(b.id, self.db, ADMIN)))

    def test_startup_encrypts_old_backups_in_place_and_they_restore(self):
        b = self.plain_row()
        original = b.payload
        with backup_key(""):
            self.assertEqual(migrate.encrypt_old_backups(self.engine), 0)      # no key: left as it is
        self.db.expire_all()
        self.assertFalse(self.db.get(Backup, b.id).encrypted)
        with backup_key(self.key):
            self.assertEqual(migrate.encrypt_old_backups(self.engine), 1)
            self.assertEqual(migrate.encrypt_old_backups(self.engine), 0)      # once
            self.db.expire_all()
            row = self.db.get(Backup, b.id)
            self.assertTrue(row.encrypted)
            self.assertNotIn(SECRET, row.payload)
            self.assertEqual(helpers.decrypt_backup_payload(row.payload, True), original)   # same snapshot, kept
            env = self.download(b.id)
            self.db.get(AuctionItem, 1).name = "Changed"; self.db.commit()
            r.restore_backup(BackupRestoreIn(snapshot=env, confirm=True), REQ, self.db, ADMIN)
        self.db.expire_all()
        self.assertEqual(self.db.get(AuctionItem, 1).name, "Saree")
        self.assertEqual(self.db.query(Backup).filter(Backup.kind == "Backup").count(), 1)   # nothing deleted

    def test_an_error_never_stops_startup(self):
        self.plain_row()
        with backup_key(self.key), mock.patch.object(helpers, "encrypt_backup_payload", return_value=("x", False)):
            with self.assertLogs("app.migrate", level="ERROR"):
                self.assertEqual(migrate.encrypt_old_backups(self.engine), 0)
        self.db.expire_all()
        self.assertFalse(self.db.query(Backup).first().encrypted)                  # unchanged


    # --- the key the backups were made with is recorded; a different key never encrypts more (2026-12-15) ---
    def check_row(self):
        from app.models import Setting
        self.db.expire_all()
        return self.db.query(Setting).filter(Setting.skey == helpers.BACKUP_KEY_CHECK).first()

    def test_startup_records_the_key_without_storing_it(self):
        with backup_key(self.key):
            migrate.encrypt_old_backups(self.engine)
            row = self.check_row()
            self.assertIsNotNone(row)
            self.assertNotIn(self.key, row.svalue)
            self.assertTrue(helpers.backup_key_opens(row.svalue))

    def test_a_different_key_later_encrypts_nothing_and_makes_no_backup(self):
        with backup_key(self.key):
            migrate.encrypt_old_backups(self.engine)                      # records the real key
            r.create_backup(REQ, self.db, ADMIN)
        b = self.plain_row()                                              # e.g. restored from an old plain file
        other = Fernet.generate_key().decode()
        with backup_key(other):
            with self.assertLogs("app.migrate", level="ERROR") as logs:
                self.assertEqual(migrate.encrypt_old_backups(self.engine), 0)
            self.assertIn("NOT the key", "".join(logs.output))
            self.assertNotIn(other, "".join(logs.output))
            self.assertIn("original key", self.refused(409, lambda: r.create_backup(REQ, self.db, ADMIN)))
        self.db.expire_all()
        self.assertFalse(self.db.get(Backup, b.id).encrypted)             # left for the real key
        self.assertEqual(self.db.query(Backup).count(), 2)
        with backup_key(self.key):                                        # the real key back: carries on
            self.assertEqual(migrate.encrypt_old_backups(self.engine), 1)
            r.create_backup(REQ, self.db, ADMIN)

    def test_with_no_record_yet_the_newest_encrypted_backup_is_the_check(self):
        with backup_key(self.key):
            r.create_backup(REQ, self.db, ADMIN)                          # made before the record existed
        self.plain_row()
        with backup_key(Fernet.generate_key().decode()):
            with self.assertLogs("app.migrate", level="ERROR"):
                self.assertEqual(migrate.encrypt_old_backups(self.engine), 0)
        self.assertIsNone(self.check_row())                               # the wrong key is never recorded
        with backup_key(self.key):
            self.assertEqual(migrate.encrypt_old_backups(self.engine), 1)
            self.assertIsNotNone(self.check_row())

    def test_the_record_is_not_a_setting_anyone_reads_or_edits(self):
        from app.routers import settings as st
        from app.schemas import SettingsUpdateIn
        with backup_key(self.key):
            migrate.encrypt_old_backups(self.engine)
            token = self.check_row().svalue
            self.assertNotIn(helpers.BACKUP_KEY_CHECK, st.get_settings(self.db, ADMIN))
            with mock.patch.object(st, "log_action"):
                out = st.update_settings(SettingsUpdateIn(**{helpers.BACKUP_KEY_CHECK: "x"}), REQ, self.db, ADMIN)
            self.assertNotIn(helpers.BACKUP_KEY_CHECK, out)
            self.assertEqual(self.check_row().svalue, token)
            r.create_backup(REQ, self.db, ADMIN)                          # still the right key


    def test_the_list_and_stats_never_read_a_payload(self):              # AUD-1.03
        from sqlalchemy import event
        with backup_key(self.key):
            r.create_backup(REQ, self.db, ADMIN)
        self.db.expire_all()
        seen = []
        listen = lambda conn, cur, stmt, *a: seen.append(stmt)
        event.listen(self.engine, "before_cursor_execute", listen)
        try:
            items = r.list_backups(self.db, ADMIN)["items"]
            st = r.stats(self.db, ADMIN)
        finally:
            event.remove(self.engine, "before_cursor_execute", listen)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["encrypted"])
        self.assertEqual(st["total_backups"], 1)
        self.assertIsNotNone(st["last_backup"])
        self.assertFalse([q for q in seen if "payload" in q], seen)


if __name__ == "__main__":
    unittest.main()
