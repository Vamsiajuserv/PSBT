"""Report missing from the Stock Register (QA 2026-12-13, 5-4; user 2026-12-14). The stock-check screen is
gone, so a piece not found on its shelf is reported here: it becomes Missing and opens a case in
Write-offs & Approvals, the same as a check that did not find it — then Found, or Report lost → Committee.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest

from fastapi import HTTPException
from pydantic import ValidationError

from app.models import MissingCase, StockItem, StockMovement
from app.routers import stock_report as sr, stores as r, stores_issue as si
from tests.committee_fixture import approver
from tests.test_issue_missing import Base_, login


class ReportMissing(Base_):
    def report(self, iid, user=None, reason="Not on the shelf at the morning count", pieces=None):
        return r.report_missing(iid, r.MissingIn(reason=reason, pieces=pieces), self.req, self.db, user or self.officer)

    def test_piece_becomes_missing_and_opens_a_case(self):
        out = self.report(3)
        self.assertEqual(out["status"], r.MISSING)
        case = self.db.query(MissingCase).one()
        self.assertEqual((case.stock_item_id, case.tag_id, case.kind, case.status, case.location_id, case.check_code),
                         (3, "SLV-00003", "Missing", "Missing", 1, None))
        mv = self.db.query(StockMovement).filter(StockMovement.item_id == 3).order_by(StockMovement.id.desc()).first()
        self.assertEqual((mv.action, mv.detail), ("Missing", "MISSING at Main Vault — Not on the shelf at the morning count"))
        # shown under "Missing now", counted in the badge; off the shelf for the next check
        cases = si.list_missing("missing", self.db, self.officer)["items"]
        self.assertEqual([(c["tag_id"], c["kind"], c["location"]) for c in cases], [("SLV-00003", "Missing", "Main Vault")])
        self.assertEqual(si.missing_count(self.db, self.officer)["missing"], 1)
        self.assertEqual([i.id for i in sr._expected(self.db, 1)], [1, 2, 4])
        self.status(409, lambda: self.issue([3]))

    def test_then_found_or_lost_as_before(self):
        self.report(3)
        self.report(4, user=self.admin)
        c3, c4 = (self.db.query(MissingCase).filter(MissingCase.stock_item_id == n).one().id for n in (3, 4))
        si.mark_found(c3, si.FoundIn(location_id=2), self.req, self.db, self.officer)
        self.assertEqual((self.db.get(StockItem, 3).status, self.db.get(StockItem, 3).location_id), ("In Store", 2))
        mid = approver(self.db, self.committee)
        si.report_lost(c4, si.LostIn(reason="Searched every rack", committee_member_id=mid), self.req, self.db, self.officer)
        self.assertEqual(si.approve_lost(c4, self.req, self.db, self.committee)["status"], "Lost")
        self.assertEqual(self.db.get(StockItem, 4).status, "Written Off")

    def test_open_sale_piece_leaves_the_sale(self):
        item = self.db.get(StockItem, 2)
        item.status, item.open_sale_price = "In Open Sale", 500
        self.db.commit()
        self.report(2)
        self.assertEqual((item.status, item.open_sale_price), (r.MISSING, None))

    def test_a_bundle_reports_only_the_missing_pieces(self):
        self.db.add(StockItem(id=10, tag_id="PAN-00001", category_id=1, item_name="Pancha", status="In Store", location_id=1,
                              source_type="Manual", source_ref="MSE-2", pieces=8, tagged_pieces=8))
        self.db.commit()
        out = self.report(10, pieces=2)
        self.assertEqual((out["tag_id"], out["status"], out["pieces"]), ("PAN-00001/1", r.MISSING, 2))
        self.assertEqual((self.db.get(StockItem, 10).pieces, self.db.get(StockItem, 10).status), (6, "In Store"))
        self.assertEqual(self.db.query(MissingCase).one().tag_id, "PAN-00001/1")
        self.assertIn("only 6 piece(s)", self.status(422, lambda: self.report(10, pieces=7)))
        # found again: the pieces go back into the bundle
        cid = self.db.query(MissingCase).one().id
        si.mark_found(cid, si.FoundIn(location_id=1), self.req, self.db, self.officer)
        self.assertEqual(self.db.get(StockItem, 10).pieces, 8)

    def test_only_a_piece_on_a_shelf(self):
        self.report(1)
        self.assertIn("this one is Missing", self.status(409, lambda: self.report(1)))       # not twice
        self.issue([2])
        self.assertIn("this one is Issued", self.status(409, lambda: self.report(2)))
        for st in ("Awaiting Placement", "Written Off", "In Auction", "Sold"):
            item = self.db.get(StockItem, 4)
            item.status = st
            self.db.commit()
            self.status(409, lambda: self.report(4))
        self.status(404, lambda: self.report(999))
        self.assertEqual(self.db.query(MissingCase).count(), 1)

    def test_reason_is_required(self):
        for bad in ("", "   ", "lost"):
            with self.assertRaises(ValidationError):
                r.MissingIn(reason=bad)
        with self.assertRaises(ValidationError):
            r.MissingIn(reason="x" * 501)
        with self.assertRaises(ValidationError):
            r.MissingIn(reason="Not on the shelf", pieces=0)
        self.assertEqual(r.MissingIn(reason="  Not on the shelf  ").reason, "Not on the shelf")

    def test_who_may_report(self):
        guard = self.guard(r.router, "POST", "/api/stores/items/{iid}/missing")
        guard(user=self.officer); guard(user=self.admin)
        for u in (self.counter, self.committee, login("accounts", "Accountant")):
            with self.assertRaises(HTTPException) as cm:
                guard(user=u)
            self.assertEqual(cm.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
