"""Website inquiries reach staff (audit AUD-1.12, 2026-12-15). Live had no e-mail provider, so every inquiry was
only a SKIPPED log row nobody saw. Now each one is also an Administrator alert (bell + Alerts page); e-mail is
sent when SMTP is configured, and a failure is logged without the SMTP password; one address may send at most
5 an hour.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import smtplib
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import notifications as nt
from app.config import settings
from app.models import Base, ContactMessage, NotificationLog, StaffAlert
from app.routers import public as pub


def req(ip="203.0.113.7"):
    return SimpleNamespace(headers={}, client=SimpleNamespace(host=ip))


def body(**kw):
    return pub.ContactIn(**{"name": "Ravi Kumar", "email": "ravi@example.com", "subject": "Pooja",
                            "message": "Please tell me the Abhishekam timings.", **kw})


class Inquiry(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        p = mock.patch.object(settings, "SMTP_HOST", ""); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def send(self, ip="203.0.113.7", **kw):
        return pub.contact(body(**kw), req(ip), db=self.db)

    def test_the_administrator_is_alerted_even_with_no_email_provider(self):
        out = self.send()
        msg = self.db.get(ContactMessage, out["id"])
        a = self.db.query(StaffAlert).one()
        self.assertEqual((a.event, a.roles, a.entity, a.entity_id), ("inquiry", ",Administrator,", "ContactMessage", msg.id))
        self.assertIsNone(a.link)                                      # the alert holds the whole inquiry
        self.assertIsNone(a.created_by)
        self.assertIn('"message": "Please tell me the Abhishekam timings."', a.params)
        log = self.db.query(NotificationLog).one()
        self.assertEqual((log.event, log.status), ("contact_inquiry", "SKIPPED"))
        self.assertEqual(nt.EVENTS["contact_inquiry"], "Website inquiry")

    def test_a_long_message_is_cut_in_the_alert_but_kept_whole(self):
        out = self.send(message="x" * 1500)
        self.assertEqual(len(self.db.get(ContactMessage, out["id"]).message), 1500)
        self.assertIn("x" * 500 + "…", self.db.query(StaffAlert).one().params)

    def test_honeypot_saves_and_alerts_nothing(self):
        self.assertEqual(self.send(website="http://spam"), {"ok": True})
        self.assertEqual(self.db.query(ContactMessage).count() + self.db.query(StaffAlert).count(), 0)

    def test_five_an_hour_from_one_address(self):
        for _ in range(5):
            self.send()
        with self.assertRaises(HTTPException) as cm:
            self.send()
        self.assertEqual(cm.exception.status_code, 429)
        self.assertIn("call the temple office", cm.exception.detail)
        self.assertEqual(self.db.query(ContactMessage).count(), 5)
        self.send(ip="198.51.100.9")                                   # another visitor is not blocked
        self.assertEqual(self.db.query(StaffAlert).count(), 6)

    def test_email_sent_through_smtp_is_logged_sent(self):
        smtp = mock.MagicMock()
        with mock.patch.object(settings, "SMTP_HOST", "smtp.example.org"), \
             mock.patch.object(settings, "SMTP_USER", "office@example.org"), \
             mock.patch.object(settings, "SMTP_PASSWORD", "s3cret-pass"), \
             mock.patch.object(nt.smtplib, "SMTP", return_value=smtp):
            self.send()
        log = self.db.query(NotificationLog).one()
        self.assertEqual((log.status, log.provider, log.attempts), ("SENT", "smtp", 1))
        sent = smtp.__enter__.return_value
        sent.starttls.assert_called_once()
        sent.login.assert_called_once_with("office@example.org", "s3cret-pass")
        self.assertEqual(self.db.query(StaffAlert).count(), 1)

    def test_a_failed_email_is_retried_logged_and_never_shows_the_password(self):
        err = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
        with mock.patch.object(settings, "SMTP_HOST", "smtp.example.org"), \
             mock.patch.object(settings, "SMTP_USER", "office@example.org"), \
             mock.patch.object(settings, "SMTP_PASSWORD", "s3cret-pass"), \
             mock.patch.object(nt.smtplib, "SMTP", side_effect=err):
            out = self.send()                                          # the devotee still gets "received"
        self.assertTrue(out["ok"])
        log = self.db.query(NotificationLog).one()
        self.assertEqual((log.status, log.attempts), ("FAILED", nt.MAX_ATTEMPTS))
        self.assertIn("535", log.error)
        self.assertNotIn("s3cret-pass", log.error + (log.body or ""))
        self.assertEqual(self.db.query(StaffAlert).count(), 1)         # staff still see it



class NothingConfiguredNeverWaits(unittest.TestCase):
    """With no SMTP / SMS / WhatsApp provider (live today), a notification is logged SKIPPED at once:
    no connection is ever opened, so no 10 s timeout can delay billing or the Contact page (2026-12-15)."""
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        for k in ("SMTP_HOST", "SMS_API_URL", "WHATSAPP_API_URL"):
            p = mock.patch.object(settings, k, ""); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.db.close()

    def test_no_network_and_no_wait_on_any_channel(self):
        import socket, time
        boom = mock.Mock(side_effect=AssertionError("a network call was attempted"))
        with mock.patch.object(socket, "create_connection", boom), mock.patch.object(nt.smtplib, "SMTP", boom), \
             mock.patch.object(nt.urllib.request, "urlopen", boom):
            t0 = time.monotonic()
            logs = nt.notify(self.db, "booking_confirmed",
                             {"devotee": "Ravi", "pooja": "Abhishekam", "plan": "Daily", "ticket": "TKT-1",
                              "date": "15 Dec 2026", "amount": "100", "temple": "PSBT"},
                             mobile="9876501234", email="ravi@example.com")
            pub.contact(body(), req(), db=self.db)
            took = time.monotonic() - t0
        boom.assert_not_called()
        self.assertEqual({l.status for l in logs}, {"SKIPPED"})
        self.assertEqual({l.channel for l in logs}, {"SMS", "WhatsApp", "Email"})
        self.assertLess(took, 2.0)


if __name__ == "__main__":
    unittest.main()
