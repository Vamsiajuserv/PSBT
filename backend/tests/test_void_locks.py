"""Conflicting operations sent at the same moment (validation audit 2026-12-15, VAL-3.03 / AUD-3.09).

On Postgres two requests for one record ran side by side: an approval and a void both succeeded (a verified
count ended Voided), a refund and a void both succeeded (the money taken out twice), two voids wrote two
audit entries. Every state change now locks the row and reads it afresh, so the second request waits and then
sees what the first did. SQLite has no row locks, so these tests check the two halves of that separately:
  1. the lock is ASKED for (tests/lock_spy.py), on the record's own table, before anything else;
  2. the record is read afresh — the row is changed underneath the session (what the other request's commit
     does) and the endpoint must refuse, not act on its stale copy.
The real race was run on a Postgres copy (scratchpad fx/race303*.py): 0 of 15 doubled after the fix.
Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import text

from app.models import Annadanam, Donation, Refund, StoreLocation
from app.routers import donations as dn
from app.routers import misc as r
from app.routers import refunds as rf
from app.schemas import DonationVoidIn, HundiDepositIn, HundiRejectIn, HundiResubmitIn, HundiStoreIn
from tests.lock_spy import locked_tables
from tests import test_hundi_two_member_approval as two   # a module, so its tests are not collected here a second time
login = two.login

TODAY = date(2026, 12, 15)
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
ADMIN = SimpleNamespace(username="admin", name="Admin", role="Administrator", modules="", committee_member_id=None)
VOID = DonationVoidIn(reason="Entered twice by mistake")


def refused(test, code, fn):
    with test.assertRaises(HTTPException) as cm:
        fn()
    test.assertEqual(cm.exception.status_code, code, cm.exception.detail)
    return cm.exception.detail


def _fixture(test):
    """The hundi fixture of test_hundi_two_member_approval (members 1–3, items, officer) — borrowed, not
    inherited, so that file's tests do not run twice."""
    t = two.TwoMemberApproval("test_admin_override"); t.setUp(); test.addCleanup(t.tearDown)
    return t


class HundiStateChangesLockTheCount(unittest.TestCase):
    """Every hundi state change takes the count's row lock first, and acts on what is in the database."""

    def setUp(self):
        t = _fixture(self)
        self.db, self.req, self.counter, self.admin = t.db, t.req, t.counter, t.admin
        self.create, self.verify = t.create, t.verify

    def _bypass(self, sql, **kw):
        # What the other request's commit does: the row changes, this session's copy does not know
        self.db.execute(text(sql), kw)

    def test_void_locks_the_count(self):
        h = self.create([1, 2])
        with locked_tables() as seen:
            r.void_hundi(h.id, VOID, self.req, self.db, self.admin)
        self.assertEqual(seen[0], "hundi_collections")

    def test_a_count_approved_meanwhile_is_not_voided(self):
        h = self.create([1, 2])
        self.assertEqual(h.verification_status, "Pending Verification")          # this session's copy
        self._bypass("UPDATE hundi_collections SET verification_status='Verified', status='Verified', "
                     "verified_by='Member 1 & Member 2' WHERE id=:i", i=h.id)
        self.assertIn("verified", refused(self, 409, lambda: r.void_hundi(h.id, VOID, self.req, self.db, self.admin)))
        row = self.db.execute(text("SELECT verification_status, verified_by FROM hundi_collections WHERE id=:i"),
                              {"i": h.id}).one()
        self.assertEqual(tuple(row), ("Verified", "Member 1 & Member 2"))

    def test_a_count_voided_meanwhile_is_not_approved(self):
        h = self.create([1, 2])
        self.verify(h, login("m1", member_id=1))                                   # first approval
        self._bypass("UPDATE hundi_collections SET verification_status='Voided', status='Voided' WHERE id=:i", i=h.id)
        self.assertIn("voided", refused(self, 409, lambda: self.verify(h, login("m2", member_id=2))))
        self.assertIsNone(self.db.execute(text("SELECT verified_by FROM hundi_collections WHERE id=:i"),
                                          {"i": h.id}).scalar())

    def test_a_second_void_is_refused_and_logged_once(self):
        h = self.create([1, 2])
        with mock.patch.object(r, "log_action") as log:
            r.void_hundi(h.id, VOID, self.req, self.db, self.admin)
            self.assertIn("voided", refused(self, 409, lambda: r.void_hundi(h.id, VOID, self.req, self.db, self.admin)))
        self.assertEqual(log.call_count, 1)

    def test_deposit_custody_and_resubmit_lock_the_count(self):
        self.db.add(StoreLocation(code="LOC-0001", name="Main Vault", active=True)); self.db.commit()
        h = self.create([1, 2])
        self.verify(h, self.admin)
        with locked_tables() as seen:
            r.deposit_hundi(h.id, HundiDepositIn(bank_name="SBI", bank_ref="CH12345"), self.req, self.db, self.counter)
        self.assertEqual(seen[0], "hundi_collections")
        with locked_tables() as seen:                       # the second deposit waits, then sees it Deposited
            refused(self, 409, lambda: r.deposit_hundi(h.id, HundiDepositIn(bank_name="SBI", bank_ref="CH99999"),
                                                       self.req, self.db, self.counter))
        self.assertEqual(seen[0], "hundi_collections")
        with locked_tables() as seen:
            r.store_hundi_valuables(h.id, HundiStoreIn(store_location="Main Vault", custodian="Member 1"),
                                    self.req, self.db, self.counter)
        self.assertEqual(seen[0], "hundi_collections")
        refused(self, 409, lambda: r.store_hundi_valuables(h.id, HundiStoreIn(store_location="Main Vault", custodian="Member 2"),
                                                           self.req, self.db, self.counter))
        self.assertEqual(self.db.execute(text("SELECT bank_ref, valuables_custodian FROM hundi_collections WHERE id=:i"),
                                         {"i": h.id}).one()[:], ("CH12345", "Member 1"))
        # resubmit: a rejected count
        h2 = self.create([1, 2])
        r.reject_hundi(h2.id, HundiRejectIn(reason="Short by 500"), self.req, self.db, login("m1", member_id=1))
        body = HundiResubmitIn(items=[{"hundi_item_id": 1, "item_name": "Notes", "item_type": "Cash", "value": 1500}],
                               note="Recounted the notes")
        with locked_tables() as seen:
            r.resubmit_hundi(h2.id, body, self.req, self.db, self.counter)
        self.assertEqual(seen[0], "hundi_collections")
        self.assertIn("rejected", refused(self, 409, lambda: r.resubmit_hundi(h2.id, body, self.req, self.db, self.counter)))

    def test_only_the_administrator_voids(self):
        h = self.create([1, 2])
        for who in (self.counter, login("m1", member_id=1)):
            # the route's guard is require_admin — the function itself is reached only by an Administrator
            from app.security import require_admin
            with self.assertRaises(HTTPException) as cm:
                require_admin(who)
            self.assertEqual(cm.exception.status_code, 403)
        self.assertEqual(self.db.get(type(h), h.id).verification_status, "Pending Verification")


class DonationVoidAndRefund(unittest.TestCase):
    """A donation's void and its refund lock the same row: one of them wins, the money leaves once."""

    def setUp(self):
        self.db = _fixture(self).db
        self.db.add(Donation(id=1, receipt_no="RCPT-1", donor_name="Ravi", donation_type="Cash", fund="General Donation",
                             amount=500, mode="Cash", donated_on=TODAY, created_at=datetime(2026, 12, 15, 4, 0)))
        self.db.add(Annadanam(id=1, code="ANND-1", donor="Ravi", plates=2, rate=50, amount=100, mode="Cash",
                              paid_at=datetime(2026, 12, 15, 9, 0), created_at=datetime(2026, 12, 15, 4, 0)))
        self.db.commit()
        for target in ("app.routers.donations.log_action", "app.routers.refunds.log_action", "app.routers.misc.log_action"):
            p = mock.patch(target); self.log = p.start(); self.addCleanup(p.stop)
        for target in ("app.routers.refunds.ist_today", "app.helpers.ist_today"):
            p = mock.patch(target, return_value=TODAY); p.start(); self.addCleanup(p.stop)

    def refund(self):
        return rf.create_refund(rf.RefundIn(entity_type="Donation", entity_id=1, amount=100, reason="part returned"),
                                REQ, self.db, ADMIN)

    def test_void_locks_the_donation(self):
        with locked_tables() as seen:
            dn.delete_donation(1, VOID, REQ, self.db, ADMIN)
        self.assertEqual(seen[0], "donations")

    def test_refund_then_void_refused(self):
        self.refund()
        self.assertIn("already refunded", refused(self, 409, lambda: dn.delete_donation(1, VOID, REQ, self.db, ADMIN)))
        self.assertFalse(self.db.execute(text("SELECT voided FROM donations WHERE id=1")).scalar())

    def test_void_then_refund_refused(self):
        dn.delete_donation(1, VOID, REQ, self.db, ADMIN)
        refused(self, 404, self.refund)
        self.assertEqual(self.db.query(Refund).count(), 0)

    def test_a_donation_voided_meanwhile_is_not_voided_again(self):
        stale = self.db.get(Donation, 1)          # this session's copy, held (as by a request in progress)
        self.assertFalse(stale.voided)
        self.db.execute(text("UPDATE donations SET voided=1, void_reason='other admin' WHERE id=1"))
        self.assertIn("already voided", refused(self, 409, lambda: dn.delete_donation(1, VOID, REQ, self.db, ADMIN)))
        self.assertEqual(self.db.execute(text("SELECT void_reason FROM donations WHERE id=1")).scalar(), "other admin")

    def test_annadanam_void_locks_and_reads_afresh(self):
        with locked_tables() as seen:
            r.void_annadanam(1, VOID, REQ, self.db, ADMIN)
        self.assertEqual(seen[0], "annadanam")
        self.assertIn("already voided", refused(self, 409, lambda: r.void_annadanam(1, VOID, REQ, self.db, ADMIN)))


if __name__ == "__main__":
    unittest.main()
