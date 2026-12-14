"""80G tax exemption on donations: only Medical MONEY donations get it, and there it is mandatory
(always on, valid PAN and the donor's address required). Cash / material / sponsorship donations —
and goods given to a Medical category (QA 2026-12-13, 3-9; user 2026-12-14) — have no 80G and the
PAN / address stay optional. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Donation
from app.routers import donations as r
from app.schemas import DonationCreate

ADDR = "12-3-45, Temple Street, Guntur 522002"
COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Donations")


class Donation80G(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        seq = iter(range(1250, 9999))
        p = mock.patch.object(r, "next_code_seq", side_effect=lambda *a, **k: next(seq))
        p.start(); self.addCleanup(p.stop)
        for target in ("enforce_rate_limit", "assert_txn_date_open"):
            p = mock.patch.object(r, target)
            p.start(); self.addCleanup(p.stop)
        p = mock.patch("app.notifications.notify")
        p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(r, "ist_today", return_value=date(2026, 11, 12))   # the donations' day
        p.start(); self.addCleanup(p.stop)
        # donations must be under a Donation Master category (2026-11-15)
        from app.models import DonationCategory
        for i, (name, kind) in enumerate([("General Donation", "Cash"), ("Medical Donation", "Cash"), ("Annadanam Fund", "Cash"),
                                          ("Festival Sponsorship", "Sponsorship"), ("Rice", "Material"),
                                          ("Medical Equipment Fund", "Material")], start=1):
            self.db.add(DonationCategory(code=f"DC{i}", name=name, type=kind, unit="Box" if kind == "Material" else None,
                                         tracking="Quantity" if kind == "Material" else None))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def give(self, fund, donation_type="Cash", **kw):
        body = dict(donor_name="Ravi", donation_type=donation_type, fund=fund, amount=Decimal(kw.pop("amount", 500)),
                    donated_on=date(2026, 11, 12), **kw)
        if donation_type == "Material":
            body.update(quantity=Decimal(2), unit="Box", mode=None, amount=Decimal(0))
        return r.create_donation(DonationCreate(**body), self.req, db=self.db, user=COUNTER)

    def status(self, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        return cm.exception.status_code

    def test_normal_donations_need_no_pan_and_get_no_80g(self):
        for fund, kind in (("General Donation", "Cash"), ("Annadanam Fund", "Cash"),
                           ("Festival Sponsorship", "Sponsorship"), ("Rice", "Material")):
            d = self.give(fund, kind)
            self.assertFalse(d.g80, fund)
            self.assertIsNone(d.pan, fund)
        self.assertEqual(self.db.query(Donation).count(), 4)

    def test_normal_donation_keeps_an_optional_pan(self):
        d = self.give("General Donation", pan="ABCDE1234F")
        self.assertFalse(d.g80)
        self.assertIsNotNone(d.pan)

    def test_an_optional_pan_must_be_valid_too(self):
        # client, 2026-11-26: "696441GDSD" used to be saved as typed (and unencrypted)
        for bad in ("696441GDSD", "ABCDE1234", "abcde12345"):
            self.assertEqual(self.status(lambda: self.give("General Donation", pan=bad)), 422, bad)
        self.assertEqual(self.db.query(Donation).count(), 0)
        with mock.patch.object(r, "encrypt_pan", side_effect=lambda p: f"ENC:{p}"):
            d = self.give("General Donation", pan=" abcde1234f ")         # lower case / spaces are fine
        self.assertEqual(d.pan, "ENC:ABCDE1234F")                         # goes through encryption
        self.assertIsNone(self.give("General Donation", pan="  ").pan)    # blank stays blank

    def test_donor_mobile_must_be_a_real_number(self):
        # client, 2026-11-26: "12345" was saved as typed; a foreign number (country picker) is still taken
        self.assertEqual(self.status(lambda: self.give("General Donation", mobile="12345")), 422)
        # 2026-12-09: a foreign number now comes with its "+code" (the screen adds it); bare digits
        # that are not an Indian mobile are refused
        self.assertEqual(self.status(lambda: self.give("General Donation", mobile="4155550123")), 422)
        d = self.give("General Donation", mobile="+14155550123")          # foreign — kept, no devotee made
        self.assertEqual((d.mobile, d.devotee_id), ("+14155550123", None))

    def test_80g_refused_for_a_normal_donation(self):
        self.assertEqual(self.status(lambda: self.give("General Donation", g80=True, pan="ABCDE1234F")), 422)
        self.assertEqual(self.db.query(Donation).count(), 0)

    def test_medical_donation_is_always_80g_and_needs_a_valid_pan(self):
        d = self.give("Medical Donation", pan="abcde1234f", address=ADDR)   # 80G not ticked: turned on anyway
        self.assertTrue(d.g80)
        self.assertEqual(self.status(lambda: self.give("Medical Donation", address=ADDR)), 422)                 # no PAN
        self.assertEqual(self.status(lambda: self.give("Medical Donation", pan="ABC123", address=ADDR)), 422)   # bad PAN
        self.assertEqual(self.db.query(Donation).count(), 1)

    def test_medical_goods_get_no_80g_and_need_no_pan(self):
        # 3-9 (user 2026-12-14): 80G is for money only — medicines / equipment get the normal receipt
        d = self.give("Medical Equipment Fund", "Material")
        self.assertEqual((d.g80, d.pan, d.address), (False, None, None))
        d = self.give("Medical Equipment Fund", "Material", pan="ABCDE1234F")     # an optional PAN is kept
        self.assertFalse(d.g80)
        self.assertIsNotNone(d.pan)
        detail = None
        try:
            self.give("Medical Equipment Fund", "Material", g80=True, pan="ABCDE1234F", address=ADDR)
        except HTTPException as e:
            detail = (e.status_code, e.detail)
        self.assertEqual(detail, (422, "80G is only for money donations — goods (medicines, equipment…) get the normal receipt."))
        self.assertEqual(self.db.query(Donation).count(), 2)

    def test_80g_needs_the_donors_address(self):
        # 3-10: Form 10BD / 10BE needs name, PAN and address — the 80G report's Address column was always "-"
        for bad in (None, "", "   ", "Guntur"):                       # missing / too short to be an address
            with self.assertRaises(HTTPException) as cm:
                self.give("Medical Donation", pan="ABCDE1234F", address=bad)
            self.assertEqual((cm.exception.status_code, cm.exception.detail),
                             (422, "Enter the donor's full address — it is required on an 80G receipt."), bad)
        self.assertEqual(self.status(lambda: self.give("Medical Donation", pan="ABCDE1234F", address="x" * 251)), 422)
        self.assertEqual(self.db.query(Donation).count(), 0)
        d = self.give("Medical Donation", pan="ABCDE1234F", address="  " + ADDR + "  ")
        self.assertEqual(d.address, ADDR)                                 # trimmed, stored, returned
        self.assertEqual(r.DonationOut.model_validate(d).address, ADDR)

    def test_address_is_optional_without_80g(self):
        self.assertIsNone(self.give("General Donation").address)
        self.assertEqual(self.give("General Donation", address="Main Road, Guntur").address, "Main Road, Guntur")

    def test_80g_report_shows_the_address(self):
        from app.routers import reports
        self.give("Medical Donation", pan="ABCDE1234F", address=ADDR)
        self.give("General Donation")
        out = reports.generate("80G Donations Report", date(2026, 1, 1), date(2030, 12, 31), self.db)
        self.assertEqual([x["address"] for x in out["rows"]], [ADDR])

    def test_is_medical_fund(self):
        self.assertEqual([r.is_medical_fund(f) for f in ("Medical Donation", "SSRI medical fund", "General", "", None)],
                         [True, True, False, False, False])


if __name__ == "__main__":
    unittest.main()
