"""Every Download / Print of a list is recorded in the Audit Trail (client, 2026-11-26): who took
which list, in which format, with which period / filters, and how many records.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import AuditLog, Base
from app.routers import dashboard as dash

USER = SimpleNamespace(username="ravi", name="Ravi", role="Counter Staff")
REQ = SimpleNamespace(client=SimpleNamespace(host="10.0.0.5"), headers={})


class ExportAudit(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[AuditLog.__table__])
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()

    def test_a_download_is_recorded(self):
        dash.record_export({"screen": "Donation Register", "format": "Excel",
                            "summary": "Period: All dates · Category: Medical", "records": 2345},
                           REQ, db=self.db, user=USER)
        row = self.exports().one()
        self.assertEqual((row.username, row.action, row.entity), ("ravi", "EXPORT", "Donation Register"))
        self.assertEqual(row.detail, "Excel · Period: All dates · Category: Medical · 2345 record(s)")

    def exports(self):   # the rate limiter keeps its own RATE_LIMIT rows in the same table
        return self.db.query(AuditLog).filter(AuditLog.action == "EXPORT")

    def refused(self, body, user=USER):
        with self.assertRaises(HTTPException) as cm:
            dash.record_export(body, REQ, db=self.db, user=user)
        self.assertEqual(cm.exception.status_code, 422)
        return cm.exception.detail

    def test_blank_summary_reads_all_dates(self):
        dash.record_export({"screen": "Pooja Queue Report", "format": "Print", "records": 0}, REQ, db=self.db, user=USER)
        self.assertEqual(self.exports().one().detail, "Print · All dates · 0 record(s)")

    def test_the_list_must_be_named(self):
        self.refused({"format": "PDF"})
        self.assertEqual(self.exports().count(), 0)

    # ── QA 2026-12-13, 7-19: only real downloads reach the Audit Trail ──
    # (The old test "bad count is zero" recorded {"records": "lots"} as 0 and "Stock Check" as a screen;
    # a bad count and an unknown screen are now refused.)
    def test_unknown_screen_bad_format_and_bad_count_refused(self):
        self.assertEqual(self.refused({"screen": "QA7 test", "format": "Excel"}), "This is not a list that can be downloaded.")
        self.refused({"screen": "Stock Check", "format": "Print"})
        self.refused({"screen": "Donation Register", "format": "Word"})
        self.refused({"screen": "Donation Register", "format": "Excel", "records": "lots"})
        self.refused({"screen": "Donation Register", "format": "Excel", "records": -1})
        self.refused({"screen": "Donation Register", "format": "Excel", "records": 10 ** 9})
        self.assertEqual(self.exports().count(), 0)

    def test_every_register_and_report_is_accepted(self):
        names = ["Hundi Collection Register", "Auction Register", "Annadanam Register", "Other Material Sales Register",
                 "Pooja History", "Pooja Performance Report", "Stores Day Closing", "Consumable Stock",
                 "Consumable Stock — Expiry", "Consumable Item History", "Consumables History",
                 "Consolidated Summary", "Monthly Trends", "Stock Summary"]
        for i, n in enumerate(names):
            dash.record_export({"screen": n, "format": ("Excel", "PDF", "Print", "CSV")[i % 4], "records": 1},
                               REQ, db=self.db, user=SimpleNamespace(username=f"u{i}", role="Accountant"))
        self.assertEqual(self.exports().count(), len(names))

    def test_always_under_the_callers_login_and_bounded(self):
        dash.record_export({"screen": "Donation Register", "format": "PDF", "username": "admin",
                            "summary": "x" * 5000, "records": 3}, REQ, db=self.db, user=USER)
        row = self.exports().one()
        self.assertEqual(row.username, "ravi")
        self.assertLessEqual(len(row.detail), 700)

    def test_at_most_60_a_minute_per_user(self):
        body = {"screen": "Donation Register", "format": "Excel", "records": 1}
        for _ in range(60):
            dash.record_export(body, REQ, db=self.db, user=USER)
        with self.assertRaises(HTTPException) as cm:
            dash.record_export(body, REQ, db=self.db, user=USER)
        self.assertEqual(cm.exception.status_code, 429)
        dash.record_export(body, REQ, db=self.db, user=SimpleNamespace(username="sita", role="Accountant"))   # per user
        self.assertEqual(self.exports().count(), 61)


if __name__ == "__main__":
    unittest.main()
