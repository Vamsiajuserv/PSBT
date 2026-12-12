"""Auction workflow (client 2026-12-10, docs/plans/AUCTION-FINDINGS.md last section): no approval before
the auction; the committee member chosen as present (or the Administrator, "on behalf of" the member)
approves the RESULT (Sold / Unsold) — never the person who recorded it; until then no payment, no receipt,
no re-auction; a rejected result (reason 5+ characters) is corrected and waits for the same member again;
only the Administrator edits details (reason mandatory), never after payment.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import migrate
from app.helpers import ist_today
from app.models import Auction, AuditLog, Base, CommitteeMember, DailyClosing
from app.routers import misc as r

from app.schemas import (AuctionCreate, AuctionEditIn, AuctionOut, AuctionPaymentIn,
                         AuctionReauctionIn, AuctionRejectIn, AuctionResultIn)
from app.security import WRITE_MATRIX
from tests.officer_fixture import OFFICER_ID, add_officer

TODAY = ist_today()


def login(username, role, member=None):
    return SimpleNamespace(username=username, name=username.title(), role=role, committee_member_id=member)


class AuctionWorkflow(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with engine.begin() as conn:   # created by migrate.py, not the models
            conn.execute(text("CREATE TABLE counters (name VARCHAR(40) PRIMARY KEY, value BIGINT NOT NULL)"))
        self.engine = engine
        self.db = sessionmaker(bind=engine)()
        add_officer(self.db)
        self.db.add_all([CommitteeMember(id=1, code="CM-0001", name="Rao Garu", active=True),
                         CommitteeMember(id=2, code="CM-0002", name="Sharma Garu", active=True),
                         CommitteeMember(id=3, code="CM-0003", name="Old Member", active=False)])
        self.db.commit()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        self.counter = login("counter1", "Counter Staff")
        self.committee = login("committee1", "Committee", member=1)        # Rao Garu's login
        self.other_member = login("committee2", "Committee", member=2)     # Sharma Garu's login
        self.admin = login("admin", "Administrator")

    def tearDown(self):
        self.db.close()

    def status(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        return cm.exception.detail

    def create(self, base=5000, when=TODAY, member=1, approval="Approved"):
        # New free-text auctions are no longer created (2026-11-15: from Stock only); these tests cover
        # the single-item flow that older auctions and their re-auctions still follow.
        self.n = getattr(self, "n", 0) + 1
        au = Auction(code=f"AUC-2026-{self.n:04d}", item="Silver Lamp", base_amount=base, current_amount=base, bids=0,
                     status="Scheduled", auction_date=when, start_time="11:59 PM", created_by="counter1",
                     approval_status=approval, committee_member_id=member)
        r._au_log(au, self.counter, "Created")
        self.db.add(au); self.db.commit(); self.db.refresh(au)
        return au

    def result(self, au, status, amount=None, winner=None, bids=None, user=None):
        body = AuctionResultIn(status=status, current_amount=amount, winner=winner, bids=bids,
                               winner_mobile="9000000101" if status == "Completed" else None)   # required for a sale
        return r.record_result(au.id, body, self.req, self.db, user or self.counter)

    def approve(self, au, user=None):
        return r.verify_auction(au.id, self.req, self.db, user or self.committee)

    def reject(self, au, reason="Wrong winner name", user=None):
        return r.reject_auction(au.id, AuctionRejectIn(reason=reason), self.req, self.db, user or self.committee)

    def pay(self, au):
        return r.collect_auction_payment(au.id, AuctionPaymentIn(), self.req, self.db, self.counter)

    def history(self, au):
        return [h["action"] for h in AuctionOut.model_validate(au).history]

    def history_detail(self, au):
        return AuctionOut.model_validate(au).history[-1]["detail"]

    # ── roles ──
    def test_counter_staff_may_write_auctions_but_not_approve(self):
        self.assertIn("Auction", WRITE_MATRIX["Counter Staff"])
        # verify / reject are guarded by RequireRole("Committee"), which Counter Staff fails
        guard = r.RequireRole("Committee")
        self.status(403, lambda: guard(self.counter))
        self.assertIs(guard(self.committee), self.committee)

    def test_only_counter_staff_or_admin_collect_payment(self):
        self.assertIs(r.a_pay(self.counter), self.counter)
        self.assertIs(r.a_pay(self.admin), self.admin)
        for role in ("Committee", "Accountant", "Poojari"):
            self.status(403, lambda: r.a_pay(login("x", role)))

    def test_old_before_auction_approval_endpoints_are_gone(self):
        for name in ("approve_auction", "decline_auction", "resubmit_auction"):
            self.assertFalse(hasattr(r, name), name)

    # ── no approval before the auction ──
    def test_result_is_recorded_without_any_approval_before_the_auction(self):
        au = self.create()
        au = self.result(au, "In Progress", 5200, bids=1)                              # bids at once
        au = self.result(au, "Completed", 6000, "Ravi", bids=3)
        self.assertEqual((au.status, au.verification_status, au.result_by), ("Completed", "Pending", "counter1"))
        self.assertIn("waiting for approval by Rao Garu", self.history_detail(au))

    def test_an_old_auction_still_waiting_for_before_auction_approval_is_usable(self):
        old = self.create(approval="Pending", member=None)
        with self.engine.begin() as conn:
            self.assertEqual(migrate.settle_old_auction_approvals(conn), 1)
            self.assertEqual(migrate.settle_old_auction_approvals(conn), 0)        # idempotent
        self.db.expire_all()
        self.assertEqual(self.db.get(Auction, old.id).approval_status, "Approved")
        au = self.result(self.db.get(Auction, old.id), "Completed", 6000, "Ravi")      # and even unmigrated rows work
        self.assertEqual(au.verification_status, "Pending")
        # no member chosen: only the Administrator approves its result
        self.assertIn("Administrator", self.status(403, lambda: self.approve(au)))
        self.assertEqual(self.approve(au, user=self.admin).verification_status, "Verified")

    def test_new_auctions_default_to_approved(self):
        au = Auction(code="AUC-X", item="Bell", base_amount=1, current_amount=1, status="Scheduled")
        self.db.add(au); self.db.commit()
        self.assertEqual(au.approval_status, "Approved")

    # ── who approves the result ──
    def test_member_present_approves_then_payment(self):
        au = self.result(self.create(), "Completed", 6500, "Ravi", bids=4)
        self.assertIn("waiting for approval by Rao Garu", self.status(409, lambda: self.pay(au)))   # no receipt yet
        self.assertIsNone(self.db.get(Auction, au.id).receipt_no)
        au = self.approve(au)
        self.assertEqual((au.verification_status, au.verified_by), ("Verified", "Committee1"))
        self.status(409, lambda: self.approve(au))                                        # once
        au = self.pay(au)
        self.assertEqual(au.payment_status, "Paid")
        self.assertTrue(au.receipt_no.startswith("AUCR-"))
        self.assertEqual(self.history(au), ["Created", "Result recorded", "Result approved", "Payment collected"])

    def test_other_member_counter_staff_accountant_and_recorder_cannot_approve(self):
        au = self.result(self.create(), "Completed", 6500, "Ravi")
        self.assertIn("Rao Garu", self.status(403, lambda: self.approve(au, user=self.other_member)))
        self.status(403, lambda: self.reject(au, user=self.other_member))
        self.status(403, lambda: self.approve(au, user=login("committee9", "Committee")))     # login with no member
        for role in ("Counter Staff", "Accountant"):
            self.status(403, lambda: self.approve(au, user=login("someone", role)))
        # the person who recorded it — even the member's own login or an Administrator
        mine = self.result(self.create(), "Completed", 6500, "Ravi", user=self.committee)
        self.assertIn("recorded the result", self.status(403, lambda: self.approve(mine)))
        by_admin = self.result(self.create(), "Unsold", user=self.admin)
        self.status(403, lambda: self.approve(by_admin, user=self.admin))
        self.status(403, lambda: self.reject(by_admin, user=self.admin))
        self.assertEqual(self.db.get(Auction, au.id).verification_status, "Pending")

    def test_admin_approves_on_behalf_of_the_member_with_audit_and_history(self):
        au = self.result(self.create(), "Completed", 6500, "Ravi")
        au = self.approve(au, user=self.admin)
        self.assertEqual((au.verification_status, au.verified_by), ("Verified", "Admin on behalf of Rao Garu"))
        last = AuctionOut.model_validate(au).history[-1]
        self.assertEqual((last["action"], last["by"]), ("Result approved", "Admin"))
        self.assertIn("by Admin on behalf of Rao Garu", last["detail"])
        audit = self.db.query(AuditLog).filter(AuditLog.username == "admin").order_by(AuditLog.id.desc()).first()
        self.assertIn("on behalf of Rao Garu", audit.detail)
        # and a rejection on behalf
        au2 = self.result(self.create(), "Unsold")
        au2 = self.reject(au2, "Bids were not read out", user=self.admin)
        self.assertIn("by Admin on behalf of Rao Garu", self.history_detail(au2))
        audit = self.db.query(AuditLog).filter(AuditLog.username == "admin").order_by(AuditLog.id.desc()).first()
        self.assertIn("Rejected the result", audit.detail)
        self.assertIn("on behalf of Rao Garu", audit.detail)

    def test_reject_needs_a_reason_then_correction_waits_for_the_same_member(self):
        for reason in ("", "  ", "no"):
            with self.assertRaises(ValidationError):
                AuctionRejectIn(reason=reason)
        au = self.result(self.create(), "Completed", 6500, "Ravi")
        au = self.reject(au, "Winner was Ramesh")
        self.assertEqual((au.verification_status, au.rejection_reason), ("Rejected", "Winner was Ramesh"))
        self.assertIn("rejected", self.status(409, lambda: self.pay(au)))
        self.status(409, lambda: self.approve(au))                                        # correct it first
        au = self.result(au, "Completed", 6500, "Ramesh")                                 # Counter Staff correct it
        self.assertEqual((au.verification_status, au.rejection_reason, au.committee_member_id), ("Pending", None, 1))
        self.assertEqual(self.history(au)[-1], "Result corrected")
        au = self.approve(au)
        self.assertEqual((au.winner, au.verification_status), ("Ramesh", "Verified"))

    def test_correcting_before_approval_stays_pending_and_after_approval_waits_again(self):
        au = self.result(self.create(), "Completed", 6500, "Ravi")
        au = self.result(au, "Completed", 6600, "Ravi")
        self.assertEqual((float(au.current_amount), au.verification_status), (6600, "Pending"))
        au = self.approve(au)
        au = self.result(au, "Completed", 6700, "Ravi")                                   # changed after approval
        self.assertEqual(au.verification_status, "Pending")
        self.status(409, lambda: self.pay(au))

    def test_sold_needs_winner_and_base_and_locks_after_payment(self):
        au = self.create()
        self.status(422, lambda: self.result(au, "Completed", 6000))                 # sold needs a winner
        self.status(422, lambda: self.result(au, "Completed", 4000, "Ravi"))         # below base
        au = self.approve(self.result(au, "Completed", 6500, "Ravi", bids=4))
        au = self.pay(au)
        # Locked: no correction, edit, void or second payment
        self.status(409, lambda: self.result(au, "Completed", 7000, "Someone"))
        edit = AuctionEditIn(item="Silver Lamp (big)", reason="Typo in item name")
        self.assertIn("locked", self.status(409, lambda: r.edit_auction(au.id, edit, self.req, self.db, self.admin)))
        self.status(409, lambda: r.delete_auction(au.id, self.req, self.db, self.admin))
        self.status(409, lambda: self.pay(au))

    def test_payment_refused_once_today_is_closed(self):
        au = self.approve(self.result(self.create(), "Completed", 6500, "Ravi", bids=4))
        self.db.add(DailyClosing(closing_date=ist_today(), total_amount=0, cash_amount=0, upi_amount=0, status="Closed"))
        self.db.commit()
        self.assertIn("closed", self.status(409, lambda: self.pay(au)))
        self.assertEqual(self.db.get(Auction, au.id).payment_status, "Pending")

    # ── re-auction ──
    def test_unsold_reauction_waits_for_approval_and_names_a_member(self):
        au = self.result(self.create(), "Unsold", bids=0)
        self.assertEqual((au.status, au.winner, float(au.current_amount), au.verification_status),
                         ("Unsold", None, 0, "Pending"))
        reauc = AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", base_amount=4000, committee_member_id=2)
        self.assertIn("waiting for approval", self.status(409, lambda: r.reauction(au.id, reauc, self.req, self.db, self.counter)))
        au = self.approve(au)
        self.status(409, lambda: self.pay(au))                                            # unsold: nothing to pay
        no_member = AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM")
        self.assertIn("committee member", self.status(422, lambda: r.reauction(au.id, no_member, self.req, self.db, self.counter)))
        inactive = AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", committee_member_id=3)
        self.assertIn("not active", self.status(422, lambda: r.reauction(au.id, inactive, self.req, self.db, self.counter)))
        new = r.reauction(au.id, reauc, self.req, self.db, self.counter)
        self.db.refresh(au)
        self.assertEqual((new.item, new.status, float(new.base_amount), new.approval_status, new.committee_member_id),
                         ("Silver Lamp", "Scheduled", 4000, "Approved", 2))
        self.assertEqual(AuctionOut.model_validate(new).committee_member_name, "Sharma Garu")
        self.assertEqual((new.reauction_of, au.reauctioned_to), (au.code, new.code))
        self.status(409, lambda: r.reauction(au.id, reauc, self.req, self.db, self.counter))     # only once
        self.status(409, lambda: self.result(au, "Completed", 5000, "Ravi"))                    # re-auctioned: fixed
        self.assertEqual(self.history(au)[-1], "Re-auctioned")
        # The re-auction runs at once — its result goes to Sharma Garu
        new = self.result(new, "Completed", 4500, "Ravi")
        self.status(403, lambda: self.approve(new))                                           # Rao Garu is not the member now
        new = self.approve(new, user=self.other_member)
        self.assertEqual(self.pay(new).payment_status, "Paid")

    def test_reauction_date_rules(self):
        au = self.approve(self.result(self.create(), "Unsold", bids=0))
        past = AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY - timedelta(days=1), start_time="11:59 PM", committee_member_id=1)
        self.assertIn("past", self.status(422, lambda: r.reauction(au.id, past, self.req, self.db, self.counter)))
        with self.assertRaises(ValidationError):
            AuctionReauctionIn(officer_id=OFFICER_ID, auction_date=TODAY, start_time="11:59 PM", base_amount=0)

    # ── Administrator edits ──
    def test_admin_edit_needs_reason_base_change_stands_and_date_not_in_past(self):
        with self.assertRaises(ValidationError):
            AuctionEditIn(item="Brass Lamp")                                         # no reason
        with self.assertRaises(ValidationError):
            AuctionEditIn(item="Brass Lamp", reason="  ")
        au = self.create()
        au = r.edit_auction(au.id, AuctionEditIn(item="Silver Deepam", reason="Typo in item name"),
                            self.req, self.db, self.admin)
        self.assertEqual((au.item, au.approval_status), ("Silver Deepam", "Approved"))
        self.status(422, lambda: r.edit_auction(au.id, AuctionEditIn(item="Silver Deepam", reason="No change here"),
                                                self.req, self.db, self.admin))
        self.assertIn("item", self.status(422, lambda: r.edit_auction(au.id, AuctionEditIn(item="   ", reason="Blank item name"),
                                                                     self.req, self.db, self.admin)))
        self.status(422, lambda: r.edit_auction(au.id, AuctionEditIn(winner="Ravi", reason="Winner before result"),
                                                self.req, self.db, self.admin))
        self.assertIn("past", self.status(422, lambda: r.edit_auction(
            au.id, AuctionEditIn(auction_date=TODAY - timedelta(days=1), reason="Held yesterday"), self.req, self.db, self.admin)))
        au = r.edit_auction(au.id, AuctionEditIn(auction_date=TODAY + timedelta(days=2), reason="Moved to Sunday"),
                            self.req, self.db, self.admin)
        self.assertEqual(au.auction_date, TODAY + timedelta(days=2))
        au = r.edit_auction(au.id, AuctionEditIn(base_amount=5500, auction_date=TODAY, reason="Market price went up"),
                            self.req, self.db, self.admin)
        self.assertEqual((float(au.base_amount), au.approval_status), (5500, "Approved"))    # no approval needed
        au = self.approve(self.result(au, "Completed", 6000, "Ravi"))
        au = r.edit_auction(au.id, AuctionEditIn(current_amount=6500, reason="Bid misread at counter"),
                            self.req, self.db, self.admin)
        last = AuctionOut.model_validate(au).history[-1]
        self.assertEqual(last["action"], "Edited by admin")
        self.assertIn("Amount: ₹6,000 → ₹6,500 — Reason: Bid misread at counter", last["detail"])
        self.status(422, lambda: r.edit_auction(au.id, AuctionEditIn(current_amount=100, reason="Below base check"),
                                                self.req, self.db, self.admin))

    def test_new_auction_cannot_start_with_a_result(self):
        body = AuctionCreate(item="Brass Bell", base_amount=500, status="Completed", winner="Ravi", current_amount=600)
        self.status(422, lambda: r.create_auction(body, self.req, self.db, self.counter))

    def test_future_auction_result_blocked(self):
        au = self.create(when=TODAY + timedelta(days=3))
        self.status(422, lambda: self.result(au, "Unsold"))
        self.result(au, "In Progress", 5200, bids=2)                                   # interim bids are fine

    # ── lists ──
    def test_stats_and_filter_show_results_waiting_for_the_member(self):
        self.result(self.create(), "Completed", 6000, "Ravi")                          # Rao Garu's
        self.result(self.create(member=2), "Unsold")                                   # Sharma Garu's
        self.create()                                                                  # not held yet
        self.assertEqual(r.auction_stats(self.db, self.counter)["result_pending"], 2)
        self.assertEqual(r.auction_stats(self.db, self.committee)["result_pending"], 1)     # only theirs
        self.assertEqual(r.list_auctions(verification="Pending", db=self.db, user=self.admin)["total"], 2)
        mine = r.list_auctions(verification="Pending", db=self.db, user=self.committee)
        self.assertEqual([(a["committee_member_name"], a["member_has_login"]) for a in mine["items"]], [("Rao Garu", False)])
        self.assertEqual(r.list_auctions(verification="Pending", db=self.db, user=login("c9", "Committee"))["total"], 0)

    def test_member_picker_lists_active_members_and_who_has_a_login(self):
        from app.models import User
        self.db.add(User(id=7, employee_id="E7", username="rao", name="Rao", role="Committee", modules="Auction",
                         password_hash="x", is_active=True, committee_member_id=1))
        self.db.commit()
        got = r.auction_members(self.db, self.counter)["items"]
        self.assertEqual([(m["name"], m["has_login"]) for m in got], [("Rao Garu", True), ("Sharma Garu", False)])


if __name__ == "__main__":
    unittest.main()
