"""New donations are in whole rupees — on the screen and in the API (owner's decision 15 Dec 2026,
validation audit Q-VAL-3.A / VAL-3.14). Older donations that already have paise (live: RCPT-1938 ₹1.01,
RCPT-1939 ₹11.01, RCPT-1945 ₹199.99) are kept exactly as they are, still add up to the paisa in the
totals, and can still be refunded in full (refunds keep 2 decimals) or voided.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
from datetime import date, datetime
from decimal import Decimal

from fastapi import HTTPException
from pydantic import ValidationError

from app import money
from app.models import Donation, DonationCategory, Refund
from app.routers import donations as r
from app.routers import refunds as rf
from app.schemas import DonationCreate, DonationVoidIn
from tests.test_donation_hundi_input import _DB, ADMIN, COUNTER, REQ, TODAY

WHOLE = "Whole rupees only"


class WholeRupeeDonations(_DB):
    def setUp(self):
        super().setUp()
        self.db.add(DonationCategory(code="C2", name="Aarti Sponsorship", type="Sponsorship", active=True))
        # an older donation with paise, as on live (made before the whole-rupee rule)
        self.db.add(Donation(id=900, donation_code="DON-0000900", receipt_no="RCPT-1945", donor_name="Old Donor",
                             donation_type="Sponsorship", fund="Aarti Sponsorship", amount=Decimal("199.99"),
                             mode="Cash", donated_on=TODAY, created_at=datetime(2026, 11, 15, 4, 0), created_by="admin"))
        self.db.commit()
        for target in ("app.routers.refunds.ist_today", "app.routers.refunds.log_action"):
            p = __import__("unittest").mock.patch(target, **({"return_value": TODAY} if "today" in target else {}))
            p.start(); self.addCleanup(p.stop)

    def give(self, **kw):
        body = dict(donor_name="Ravi", donation_type="Cash", fund="General Donation", amount=Decimal(500), mode="Cash")
        body.update(kw)
        return r.create_donation(DonationCreate(**body), REQ, db=self.db, user=COUNTER)

    def goods(self, **kw):
        body = dict(donation_type="Material", fund="Rice Bags", amount=Decimal(0), mode=None,
                    quantity=Decimal(2), unit="Bags / Kg")
        body.update(kw)
        return self.give(**body)

    def new_rows(self):
        return self.db.query(Donation).filter(Donation.id != 900).count()

    def old_row(self):
        self.db.expire_all()
        d = self.db.get(Donation, 900)
        return (d.amount, d.voided, d.receipt_no, d.donation_type)

    def refund(self, amount):
        return rf.create_refund(rf.RefundIn(entity_type="Donation", entity_id=900, amount=amount,
                                            reason="returned to donor"), REQ, self.db, ADMIN)

    # ── new donations ──
    def test_whole_rupee_amounts_are_saved_exactly(self):
        for amt, kind, fund in ((Decimal(250), "Cash", "General Donation"), (Decimal("250.00"), "Cash", "General Donation"),
                                ("250", "Cash", "General Donation"), (Decimal(1), "Sponsorship", "Aarti Sponsorship"),
                                (Decimal(99_999_999), "Cash", "General Donation")):
            d = self.give(amount=amt, donation_type=kind, fund=fund, confirmed=True)
            self.db.expire_all()
            self.assertEqual(self.db.get(Donation, d.id).amount, Decimal(str(int(Decimal(str(amt))))))

    def test_paise_are_refused_and_nothing_is_saved(self):
        for amt in ("250.50", "0.50", "0.01", "99999998.50", "250.5", "1.10"):
            for kind, fund in (("Cash", "General Donation"), ("Sponsorship", "Aarti Sponsorship")):
                detail = self.refused(422, lambda: self.give(amount=Decimal(amt), donation_type=kind, fund=fund, confirmed=True))
                self.assertIn(WHOLE, detail, amt)
        self.assertEqual(self.new_rows(), 0)

    def test_zero_negative_too_large_and_not_a_number_are_refused(self):
        self.refused(422, lambda: self.give(amount=Decimal(0)))
        self.refused(422, lambda: self.give(amount=Decimal(-5)))
        self.refused(422, lambda: self.give(amount=Decimal("-0.50")))
        self.assertIn("too large", self.refused(422, lambda: self.give(amount=Decimal(100_000_000))))
        self.assertIn("2 decimal", self.refused(422, lambda: self.give(amount=Decimal("10.555"))))
        for bad in ("NaN", "Infinity"):
            with self.assertRaises((HTTPException, ValidationError)):
                self.give(amount=bad)
            self.db.rollback()
        self.assertEqual(self.new_rows(), 0)

    def test_goods_estimated_value_is_whole_rupees_too(self):
        self.assertIn(WHOLE, self.refused(422, lambda: self.goods(est_value=Decimal("100.50"))))
        # an amount sent for goods becomes the estimated value — paise refused there as well
        self.assertIn(WHOLE, self.refused(422, lambda: self.goods(amount=Decimal("100.50"))))
        self.assertEqual(self.new_rows(), 0)
        d = self.goods(est_value=Decimal("100.00"))
        self.assertEqual((d.amount, d.est_value), (Decimal(0), Decimal(100)))
        self.assertEqual(float(self.goods(quantity=Decimal("2.5")).quantity), 2.5)   # quantity rule unchanged

    def test_the_administrator_gets_the_same_rule(self):
        refused = lambda: r.create_donation(DonationCreate(donor_name="Ravi", donation_type="Cash", fund="General Donation",
                                                           amount=Decimal("10.50"), mode="Cash"), REQ, db=self.db, user=ADMIN)
        self.assertIn(WHOLE, self.refused(422, refused))

    # ── the older paise donation ──
    def test_new_donations_leave_the_old_paise_row_unchanged(self):
        before = self.old_row()
        self.give(amount=Decimal(300))
        self.refused(422, lambda: self.give(amount=Decimal("300.25")))
        self.assertEqual(self.old_row(), before)
        self.assertEqual(before[0], Decimal("199.99"))

    def test_totals_count_the_old_paise_to_the_paisa(self):
        self.give(amount=Decimal(300))
        self.refused(422, lambda: self.give(amount=Decimal("0.01")))
        # the money rule (Daily Closing, reports) over all days: ₹199.99 + ₹300 exactly
        recs = [x for x in money.records(self.db, date(2020, 1, 1), date(2030, 12, 31)) if x.head == "donation"]
        self.assertEqual(sum(x.amount for x in recs), Decimal("499.99"))

    def test_the_old_paise_donation_can_be_refunded_in_full(self):
        self.refund(199.99)
        self.assertEqual([x.amount for x in self.db.query(Refund)], [Decimal("199.99")])
        self.assertIn("0.00", self.refused(422, lambda: self.refund(0.01)))   # nothing left
        self.assertEqual(self.old_row()[0], Decimal("199.99"))                 # the donation itself unchanged

    def test_the_old_paise_donation_can_be_refunded_in_parts_with_paise(self):
        self.refund(0.99)
        self.assertIn("199.00", self.refused(422, lambda: self.refund(199.01)))
        self.refund(199.00)
        self.assertEqual(sorted(x.amount for x in self.db.query(Refund)), [Decimal("0.99"), Decimal("199.00")])

    def test_the_old_paise_donation_can_be_voided(self):
        r.delete_donation(900, DonationVoidIn(reason="entered twice"), REQ, db=self.db, user=ADMIN)
        amount, voided, receipt, _ = self.old_row()
        self.assertEqual((amount, voided, receipt), (Decimal("199.99"), True, "RCPT-1945"))
