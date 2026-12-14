"""Devotee mobiles by role (client, 2026-12-07, app/privacy.py): Counter Staff and the Administrator see
the full number, and since 2026-12-10 so do Committee, Store Manager and Accountant; the Poojari gets
"••••••4321" in every API answer.
A masked number sent back on an auction save stands for the real one — never stored masked.
Run from backend/:  python -m unittest discover -s tests -t .
"""
import json
import unittest
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import privacy as pv
from app.models import Base, Devotee, User
from app.routers import auction_lots as lots
from app.routers import misc as r
from app.schemas import AuctionResultIn, LotResultIn
from tests import test_auction_rules as ar

FULL = ["Administrator", "Admin", "Counter Staff", "Committee", "Store Manager", "Accountant"]   # 2026-12-10
MASKED = ["Poojari"]


class MaskingRules(unittest.TestCase):
    def test_a_number_keeps_only_its_last_4_digits(self):
        self.assertEqual(pv.mask_mobile("9876543210"), "••••••3210")
        self.assertEqual(pv.mask_mobile("+91 98765-43210"), "••••••3210")
        self.assertEqual(pv.mask_mobile(9876543210), "••••••3210")
        self.assertEqual((pv.mask_mobile(None), pv.mask_mobile("")), (None, ""))
        self.assertTrue(pv.is_masked("••••••3210"))
        self.assertFalse(pv.is_masked("9876543210"))

    def test_who_sees_the_full_number(self):
        for role in FULL:
            self.assertTrue(pv.sees_full_mobile(role), role)
        for role in MASKED + [None, "Devotee"]:
            self.assertFalse(pv.sees_full_mobile(role), role)

    def test_every_devotee_number_is_masked_nested_and_in_notes(self):
        out = pv.mask_payload({
            "items": [{"mobile": "9876543210", "name": "Ravi", "devotee": {"mobile": "9123456789"}}],
            "donor_mobile": "9000000101", "buyer_mobile": "8000000202", "winner_mobile": "7000000303",
            "phone": "+91 040 2335 3589",                                   # the temple's number stays
            "notes": "Not paid: Ravi (9876543210) did not pay ₹2,500 — left",
            "history": [{"detail": "Sita (8000000202) did not pay ₹1,000"}],
            "txn_ref": "9876543210", "amount": 9876543210,                  # not a mobile field: unchanged
        })
        self.assertEqual(out["items"][0]["mobile"], "••••••3210")
        self.assertEqual(out["items"][0]["devotee"]["mobile"], "••••••6789")
        self.assertEqual((out["donor_mobile"], out["buyer_mobile"], out["winner_mobile"]),
                         ("••••••0101", "••••••0202", "••••••0303"))
        self.assertEqual(out["phone"], "+91 040 2335 3589")
        self.assertEqual(out["notes"], "Not paid: Ravi (••••••3210) did not pay ₹2,500 — left")
        self.assertEqual(out["history"][0]["detail"], "Sita (••••••0202) did not pay ₹1,000")
        self.assertEqual((out["txn_ref"], out["amount"]), ("9876543210", 9876543210))
        self.assertEqual(pv.mask_text("AUC-2026-0012 ₹12,50,000 ticket 123456789012"), "AUC-2026-0012 ₹12,50,000 ticket 123456789012")

    def test_a_masked_number_sent_back_becomes_the_real_one_or_is_refused(self):
        self.assertEqual(pv.unmask("••••••0101", None, "9000000101"), "9000000101")
        self.assertEqual(pv.unmask("9111111111", "9000000101"), "9111111111")          # a new full number
        self.assertIsNone(pv.unmask(None, "9000000101"))
        with self.assertRaises(HTTPException) as e:
            pv.unmask("••••••9999", "9000000101")
        self.assertEqual(e.exception.status_code, 422)
        self.assertIn("last 4 digits", e.exception.detail)


def _app():
    """A small app with the real middleware; the dependency stands in for get_current_user."""
    app = FastAPI()
    app.add_middleware(pv.MobilePrivacyMiddleware)

    def staff(request: Request):
        role = request.headers.get("x-role")
        if role:
            request.state.staff_role = role
        return role

    payload = {"items": [{"name": "Ravi", "mobile": "9876543210"}], "phone": "+91 040 2335 3589"}

    @app.get("/api/devotees")
    def devotees(role=Depends(staff)):
        return payload

    @app.get("/api/auth/me")
    def me(role=Depends(staff)):
        return {"mobile": "9876543210"}

    @app.get("/api/export.csv")
    def export(role=Depends(staff)):
        return PlainTextResponse("name,mobile\nRavi,9876543210\n")

    @app.get("/api/login-ish")
    def cookie(role=Depends(staff)):
        resp = JSONResponse({"mobile": "9876543210"})
        resp.set_cookie("a", "1"); resp.set_cookie("b", "2")
        return resp

    @app.get("/api/public/info")
    def public():
        return payload
    return app


class Middleware(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(_app())

    def get(self, path, role=None):
        return self.c.get(path, headers={"x-role": role} if role else {})

    def test_roles_that_call_devotees_get_the_full_number(self):
        for role in FULL:
            self.assertEqual(self.get("/api/devotees", role).json()["items"][0]["mobile"], "9876543210", role)

    def test_every_other_role_gets_it_masked(self):
        for role in MASKED:
            res = self.get("/api/devotees", role)
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["items"][0]["mobile"], "••••••3210", role)
            self.assertEqual(body["phone"], "+91 040 2335 3589")
            self.assertEqual(int(res.headers["content-length"]), len(res.content))
            self.assertNotIn(b"9876543210", res.content)

    def test_public_calls_own_profile_and_files_are_left_alone(self):
        self.assertEqual(self.get("/api/public/info").json()["items"][0]["mobile"], "9876543210")
        self.assertEqual(self.get("/api/auth/me", "Poojari").json()["mobile"], "9876543210")
        self.assertIn("9876543210", self.get("/api/export.csv", "Poojari").text)

    def test_headers_and_cookies_survive_the_rewrite(self):
        res = self.get("/api/login-ish", "Poojari")
        self.assertEqual(res.json()["mobile"], "••••••3210")
        self.assertEqual(sorted(res.cookies.keys()), ["a", "b"])
        self.assertIn("application/json", res.headers["content-type"])

    def test_the_real_app_runs_it_and_login_records_the_role(self):
        from app.main import app
        self.assertIn(pv.MobilePrivacyMiddleware, [m.cls for m in app.user_middleware])
        from app.security import create_token, get_current_user
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        u = User(employee_id="E1", username="acc1", name="Acc", role="Accountant", password_hash="x", is_active=True,
                 must_change_password=False)   # a pending first-login change refuses the token (QA 2026-12-13, 1-2)
        db.add(u); db.commit()
        req = SimpleNamespace(cookies={}, headers={"Authorization": f"Bearer {create_token(u)}"}, state=SimpleNamespace())
        self.assertIs(get_current_user(req, db), u)
        self.assertEqual(req.state.staff_role, "Accountant")
        db.close()


class AuctionSavesWithAMaskedNumber(unittest.TestCase):
    """A masked number sent back on a save (an older open page, or the Poojari-masked form) still stands for the real one."""
    setUp, tearDown, refused, lot, single, sell, approved = (
        ar.AuctionRules.setUp, ar.AuctionRules.tearDown, ar.AuctionRules.refused, ar.AuctionRules.lot,
        ar.AuctionRules.single, ar.AuctionRules.sell, ar.AuctionRules.approved)

    def resell(self, au, mobile, user=ar.COMMITTEE, **kw):
        return r.record_result(au.id, AuctionResultIn(status="Completed", winner="Ravi", winner_mobile=mobile,
                                                      current_amount=2600, **kw), self.req, self.db, user)

    def test_a_corrected_single_result_keeps_the_real_number(self):
        au = self.sell(self.single())                                    # Counter Staff: 9000000101
        au = self.resell(au, "••••••0101")                               # the Committee sends the mask back
        self.assertEqual(au.winner_mobile, "9000000101")
        self.assertIn("last 4 digits", self.refused(422, lambda: self.resell(au, "••••••9999")))
        self.assertEqual(self.resell(au, "9222222222").winner_mobile, "9222222222")   # a new full number

    def test_a_picked_devotee_stands_for_the_masked_number(self):
        dev = Devotee(code="DEV-1", name="Sita", mobile="9333333333", status="Active")
        self.db.add(dev); self.db.commit()
        au = self.resell(self.single(), "••••••3333", devotee_id=dev.id)
        self.assertEqual((au.winner_mobile, au.devotee_id), ("9333333333", dev.id))

    def test_a_corrected_lot_result_keeps_each_buyers_real_number(self):
        au = self.lot()
        p = [x.id for x in au.pieces]
        lines = [{"buyer_name": "Ravi", "buyer_mobile": "9000000101", "piece_ids": p[:2], "amount": 1000},
                 {"buyer_name": "Sita", "buyer_mobile": "9000000202", "piece_ids": p[2:], "amount": 1200}]
        lots.record_lot_result(au.id, LotResultIn(lines=lines, bids=2), self.req, self.db, ar.COUNTER)
        masked = [{**l, "buyer_mobile": pv.mask_mobile(l["buyer_mobile"])} for l in lines]
        au = lots.record_lot_result(au.id, LotResultIn(lines=masked, bids=3), self.req, self.db, ar.COMMITTEE)
        self.assertEqual(sorted(s.buyer_mobile for s in au.sales), ["9000000101", "9000000202"])
        bad = [{**masked[0], "buyer_mobile": "••••••7777"}, masked[1]]
        self.assertIn("Ravi", self.refused(422, lambda: lots.record_lot_result(au.id, LotResultIn(lines=bad, bids=3),
                                                                              self.req, self.db, ar.COMMITTEE)))
        self.assertEqual(sorted(s.buyer_mobile for s in au.sales), ["9000000101", "9000000202"])


if __name__ == "__main__":
    unittest.main()
