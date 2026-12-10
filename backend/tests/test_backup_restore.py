"""Backup restore runs in ONE transaction (2026-12-09): it used to commit every 500 rows,
so a bad row half way left the database part old, part restored. Now any failure rolls
the whole restore back and returns a clear 422.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import AuctionItem, AuditLog, Backup, Base, CommitteeMember
from app.routers import backup as r
from app.schemas import BackupRestoreIn

REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="EO", role="Administrator")


class Restore(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(AuctionItem(id=1, code="AITM-0001", name="Saree", base_price=100, active=True))
        self.db.add(CommitteeMember(id=1, code="CM-0001", name="Rao", active=True))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def restore(self, snap):
        return r.restore_backup(BackupRestoreIn(snapshot=snap, confirm=True), REQ, self.db, ADMIN)

    def test_restore_round_trip(self):
        snap, _ = r._snapshot(self.db)
        self.db.get(AuctionItem, 1).name = "Changed"
        self.db.commit()
        out = self.restore(snap)
        self.assertTrue(out["ok"])
        self.db.expire_all()
        self.assertEqual(self.db.get(AuctionItem, 1).name, "Saree")
        self.assertEqual(self.db.query(Backup).filter(Backup.kind == "Restore").count(), 1)

    def test_failure_rolls_back_everything(self):
        # auction_items is restored before committee_members: the good row is written
        # first, then the bad one fails — the good one must not survive.
        names = [t.name for t in r._ordered_tables()]
        self.assertLess(names.index("auction_items"), names.index("committee_members"))
        snap = {"schema_version": r.SCHEMA_VERSION, "tables": {
            "auction_items": [{"id": 1, "code": "AITM-0001", "name": "Restored name", "base_price": 100, "active": True},
                              {"id": 2, "code": "AITM-0002", "name": "New item", "base_price": 50, "active": True}],
            "committee_members": [{"id": 2, "code": "CM-0002", "name": None, "active": True}],   # NOT NULL name
        }}
        with self.assertRaises(HTTPException) as cm:
            self.restore(snap)
        self.assertEqual(cm.exception.status_code, 422)
        self.assertIn("nothing was changed", cm.exception.detail)
        self.db.expire_all()
        self.assertEqual(self.db.get(AuctionItem, 1).name, "Saree")
        self.assertIsNone(self.db.get(AuctionItem, 2))
        self.assertEqual(self.db.query(Backup).filter(Backup.kind == "Restore").count(), 0)
        failed = self.db.query(AuditLog).filter(AuditLog.entity == "Restore", AuditLog.status == "FAILURE").count()
        self.assertEqual(failed, 1)

    def test_unconfirmed_restore_refused(self):
        snap, _ = r._snapshot(self.db)
        with self.assertRaises(HTTPException) as cm:
            r.restore_backup(BackupRestoreIn(snapshot=snap, confirm=False), REQ, self.db, ADMIN)
        self.assertEqual(cm.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
