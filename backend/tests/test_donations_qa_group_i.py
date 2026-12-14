"""QA 2026-12-13 group I — donations / annadanam / refunds rules:
3-8  every non-cash payment mode needs its reference (Online / Bank Transfer the UTR rule, a cheque its
     number, a card its reference) and the reference is kept; Cash needs none.
3-17 voided receipts are listed on request (?status=voided / all), never in the default list or totals.
3-19 a refund of less than a paisa is refused; a refund mode must be a payment mode.
3-21 Annadanam takes the same mobile rule as donations (no 7-digit number without a country code).
3-27 the large-amount message uses Indian grouping (₹1,50,000).
Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
import unittest.mock
from datetime import datetime
from decimal import Decimal

from app.helpers import assert_payment_ref, indian_number
from app.models import Booking, Refund
from app.routers import donations as r
from app.routers import misc as m
from app.routers import refunds as rf
from app.schemas import DonationVoidIn

from tests import test_donations_rules as _rules   # module import: its test class is not collected twice

ADMIN, COUNTER, REQ, TODAY = _rules.ADMIN, _rules.COUNTER, _rules.REQ, _rules.TODAY


class GroupIRules(unittest.TestCase):
    setUp = _rules.DonationRules.setUp
    tearDown = _rules.DonationRules.tearDown
    give = _rules.DonationRules.give
    refused = _rules.DonationRules.refused
    setting = _rules.DonationRules.setting
    annadanam = _rules.DonationRules.annadanam

    # ── 3-8: a reference for every non-cash mode ──
    def test_cash_needs_no_reference_and_drops_a_typed_one(self):
        self.assertIsNone(self.give(mode="Cash", txn_ref="ANYTHING1").txn_ref)

    def test_online_mode_needs_its_utr_like_upi(self):
        self.assertIn("UTR", self.refused(422, lambda: self.give(mode="Online")))
        self.assertEqual(self.give(mode="Online", txn_ref="UTR900000001").txn_ref, "UTR900000001")
        # the same UTR cannot pay a second bill, whatever the mode label
        self.assertIn("RCPT-", self.refused(409, lambda: self.give(mode="UPI/QR Code", txn_ref="utr900000001")))

    def test_cheque_number_is_required_and_kept(self):
        self.assertIn("cheque number", self.refused(422, lambda: self.give(mode="Cheque")))
        self.assertIn("6–40", self.refused(422, lambda: self.give(mode="Cheque", txn_ref="12")))
        self.assertIn("6–40", self.refused(422, lambda: self.give(mode="Cheque", txn_ref="CHQ 12-34")))
        d = self.give(mode="Cheque", txn_ref=" CHQ123456 ")
        self.assertEqual((d.mode, d.txn_ref), ("Cheque", "CHQ123456"))

    def test_card_reference_is_required_and_kept(self):
        self.assertIn("card", self.refused(422, lambda: self.give(mode="Card")))
        self.assertEqual(self.give(mode="Card", txn_ref="APPR778899").txn_ref, "APPR778899")

    def test_bank_transfer_follows_the_utr_rule(self):
        self.assertIn("bank transfer", self.refused(422, lambda: self.give(mode="Bank Transfer")))
        self.assertEqual(self.give(mode="Bank Transfer", txn_ref="NEFT00000001").txn_ref, "NEFT00000001")
        self.assertIn("RCPT-", self.refused(409, lambda: self.give(mode="Bank Transfer", txn_ref="NEFT00000001")))

    def test_goods_carry_no_payment_reference(self):
        d = self.give(donation_type="Material", fund="Rice Bags", amount=Decimal(0), mode=None,
                      quantity=Decimal("2"), txn_ref="CHQ123456")
        self.assertEqual((d.mode, d.txn_ref), ("-", None))

    def test_annadanam_non_cash_modes_need_their_reference(self):
        self.assertIn("card", self.refused(422, lambda: self.annadanam(mode="Card")))
        self.assertIn("cheque number", self.refused(422, lambda: self.annadanam(mode="Cheque")))
        self.assertIn("UTR", self.refused(422, lambda: self.annadanam(mode="Online")))
        self.assertEqual(self.annadanam(mode="Cheque", txn_ref="CHQ654321").txn_ref, "CHQ654321")
        self.assertIsNone(self.annadanam(mode="Cash", txn_ref="IGNORED01").txn_ref)

    def test_helper_unknown_or_cash_modes(self):
        self.assertIsNone(assert_payment_ref(self.db, None, "X"))
        self.assertIsNone(assert_payment_ref(self.db, "-", "X"))

    # ── 3-17: voided receipts stay in the register ──
    def test_voided_donations_listed_on_request_never_by_default(self):
        keep = self.give()
        gone = self.give(amount=Decimal(700))
        r.delete_donation(gone.id, DonationVoidIn(reason="entered twice"), REQ, db=self.db, user=ADMIN)
        default = r.list_donations(db=self.db, user=COUNTER)
        self.assertEqual([x["id"] for x in default["items"]], [keep.id])
        voided = r.list_donations(status="voided", db=self.db, user=COUNTER)
        self.assertEqual([(x["id"], x["voided"], x["void_reason"]) for x in voided["items"]],
                         [(gone.id, True, "entered twice")])
        both = r.list_donations(status="all", db=self.db, user=COUNTER)
        self.assertEqual({x["id"] for x in both["items"]}, {keep.id, gone.id})
        self.assertEqual(r.stats(db=self.db, user=COUNTER)["cash"], 1)               # still out of the totals
        self.refused(422, lambda: r.list_donations(status="deleted", db=self.db, user=COUNTER))

    def test_voided_annadanam_listed_on_request(self):
        a = self.annadanam()
        m.void_annadanam(a.id, DonationVoidIn(reason="wrong donor"), REQ, db=self.db, user=ADMIN)
        self.assertEqual(m.list_annadanam(db=self.db, user=COUNTER)["total"], 0)
        rows = m.list_annadanam(status="voided", db=self.db, user=COUNTER)["items"]
        self.assertEqual([(x["code"], x["voided"], x["void_reason"]) for x in rows], [(a.code, True, "wrong donor")])
        self.assertEqual(m.annadanam_stats(db=self.db, user=COUNTER)["total_records"], 0)   # still out of totals
        self.refused(422, lambda: m.list_annadanam(status="x", db=self.db, user=COUNTER))

    # ── 3-22: the filters reach every stored mode ──
    def test_mode_filter_online_covers_every_online_label_and_cheque_is_its_own(self):
        a = self.give(mode="UPI/QR Code", txn_ref="UTR100000001")
        b = self.give(mode="Online", txn_ref="UTR100000002")
        c = self.give(mode="Cheque", txn_ref="CHQ100003")
        self.give()
        ids = lambda mode: {x["id"] for x in r.list_donations(mode=mode, db=self.db, user=COUNTER)["items"]}
        self.assertEqual(ids("UPI/QR Code"), {a.id, b.id})
        self.assertEqual(ids("Cheque"), {c.id})
        self.assertEqual(len(ids("Cash")), 1)
        self.annadanam(mode="Online", txn_ref="UTR100000004")
        self.assertEqual(m.list_annadanam(mode="UPI/QR Code", db=self.db, user=COUNTER)["total"], 1)

    def test_a_switched_off_category_can_still_be_filtered(self):
        from app.models import Donation
        self.db.add(Donation(donation_code="DON-OLD", receipt_no="RCPT-OLD", donor_name="Old", donation_type="Cash",
                             fund="Temple Development", amount=100, mode="Cash", donated_on=TODAY))
        self.db.commit()
        rows = r.list_donations(category="Temple Development", db=self.db, user=COUNTER)["items"]
        self.assertEqual([x["receipt_no"] for x in rows], ["RCPT-OLD"])

    # ── 3-21: annadanam mobile ──
    def test_annadanam_mobile_rule_matches_donations(self):
        for bad in ("1234567", "12345", "5123456789", "+91512345678"):
            self.refused(422, lambda: self.annadanam(mobile=bad))
        self.assertEqual(self.annadanam(mobile="+14155550123").mobile, "+14155550123")
        self.assertEqual(self.annadanam(mobile="+919000000102").mobile, "9000000102")
        self.assertIsNone(self.annadanam(mobile="").mobile)

    # ── 3-27: Indian grouping ──
    def test_large_amount_message_uses_indian_grouping(self):
        detail = self.refused(409, lambda: self.give(amount=Decimal(150000)))
        self.assertIn("₹1,50,000 is more than ₹1,00,000", detail)
        self.assertEqual([indian_number(v) for v in (0, 999, 1000, 150000, 12345678, Decimal("99999.6"))],
                         ["0", "999", "1,000", "1,50,000", "1,23,45,678", "1,00,000"])

    # ── 3-19: refunds ──
    def refund(self, amount, **kw):
        return rf.create_refund(rf.RefundIn(entity_type="Booking", entity_id=1, amount=amount,
                                            reason="part returned", **kw), REQ, self.db, ADMIN)

    def paid_booking(self):
        self.db.add(Booking(id=1, booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-1", devotee_name="Ravi",
                            seva_name="Archana", plan_name="Daily", amount=1000, scheduled_date=TODAY,
                            status="Confirmed", payment_status="Paid", payment_method="Cash",
                            created_at=datetime(2026, 11, 14, 4, 0)))
        self.db.commit()

    def test_refund_below_a_paisa_is_refused(self):
        self.paid_booking()
        with unittest.mock.patch("app.routers.refunds.ist_today", return_value=TODAY), \
             unittest.mock.patch("app.routers.refunds.log_action"):
            self.assertIn("greater than zero", self.refused(422, lambda: self.refund(0.001)))
            self.assertEqual(self.db.query(Refund).count(), 0)
            self.assertEqual(float(self.refund(10.005)["amount"]), 10.01)

    def test_refund_mode_must_be_a_payment_mode(self):
        self.paid_booking()
        with unittest.mock.patch("app.routers.refunds.ist_today", return_value=TODAY), \
             unittest.mock.patch("app.routers.refunds.log_action"):
            self.assertIn("Refund mode", self.refused(422, lambda: self.refund(10, mode="X" * 40)))
            self.assertEqual(self.refund(10, mode="Cheque")["mode"], "Cheque")
            self.assertEqual(self.refund(10)["mode"], "Cash")                 # default: the original payment's mode


if __name__ == "__main__":
    unittest.main()
