"""QA 2026-12-13 group H — approval alerts are settled for EVERY recipient once the record is decided
or voided (7-10 / 3-20), an already-decided count shortage's alert opens the item instead of an empty
list (7-24), and the hundi "Pending Deposit / Custody" counts and the Collection Register total take
verified counts only (3-14 / 7-18). Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
import unittest.mock
from datetime import date, datetime, timezone

from app import staff_alerts as sa
from app.models import Donation, HundiCollection, User
from app.routers import donations as dn
from app.routers import misc as r
from app.routers import reports as rep
from app.routers import stores_issue as si
from app.schemas import DonationVoidIn, HundiRejectIn
from tests import test_hundi_alerts as th
from tests import test_issue_missing as tim
from tests.committee_fixture import approver


class HundiSettle(unittest.TestCase):
    setUp, tearDown, count, alerts, stages, unread = (th.HundiAlerts.setUp, th.HundiAlerts.tearDown, th.HundiAlerts.count,
                                                     th.HundiAlerts.alerts, th.HundiAlerts.stages, th.HundiAlerts.unread)

    def waiting_unread(self, uname):
        return [a for a in self.alerts(uname) if a["params"].get("stage") == "approve" and not a["read"]]

    def test_admin_override_settles_every_members_waiting_alert(self):
        h = self.count()
        self.assertEqual((len(self.waiting_unread("m1")), len(self.waiting_unread("m2"))), (1, 1))
        r.verify_hundi(h.id, self.req, self.db, self.u["admin"])
        for m in ("m1", "m2"):
            self.assertEqual(self.waiting_unread(m), [], m)
            self.assertEqual(self.unread(m), 0, m)
        self.assertEqual(self.stages("counter1"), ["verified"])               # the new alert is still news
        self.assertFalse(self.alerts("counter1")[0]["read"])

    def test_a_rejection_settles_the_other_members_waiting_alert(self):
        h = self.count()
        r.reject_hundi(h.id, HundiRejectIn(reason="Notes short by 100"), self.req, self.db, self.u["m1"])
        self.assertEqual(self.waiting_unread("m2"), [])
        rejected = [a for a in self.alerts("counter1") if a["params"].get("stage") == "rejected"]
        self.assertFalse(rejected[0]["read"])                                 # the counter still has to correct it

    def test_a_void_settles_everything_about_the_count(self):
        h = self.count()
        r.void_hundi(h.id, DonationVoidIn(reason="Entered twice by mistake"), self.req, self.db, self.u["admin"])
        for who in ("m1", "m2", "admin"):
            self.assertEqual(self.unread(who), 0, who)

    def test_the_last_approval_settles_a_partly_approved_count(self):
        h = self.count()
        r.verify_hundi(h.id, self.req, self.db, self.u["m1"])
        self.assertEqual(len(self.waiting_unread("m2")), 1)                   # still waiting for m2
        r.verify_hundi(h.id, self.req, self.db, self.u["m2"])
        self.assertEqual((self.waiting_unread("m1"), self.waiting_unread("m2")), ([], []))

    # ── 3-14 ──
    def test_pending_deposit_and_custody_count_verified_counts_only(self):
        h1, h2, h3 = self.count(), self.count(), self.count()
        r.verify_hundi(h1.id, self.req, self.db, self.u["admin"])
        r.reject_hundi(h2.id, HundiRejectIn(reason="Notes short by 100"), self.req, self.db, self.u["admin"])
        for h in (h1, h2, h3):                                        # every one still says "Pending Deposit"
            self.assertEqual(self.db.get(HundiCollection, h.id).deposit_status, "Pending Deposit")
        self.db.get(HundiCollection, h1.id).valuables_status = "Pending Custody"
        self.db.get(HundiCollection, h2.id).valuables_status = "Pending Custody"
        self.db.get(HundiCollection, h3.id).valuables_status = "Pending Custody"
        self.db.commit()
        st = r.hundi_stats(self.db, self.u["admin"])
        self.assertEqual((st["pending_deposit_count"], st["pending_deposit_amount"]), (1, 1200.0))
        self.assertEqual((st["pending_custody_count"], st["pending_count"], st["pending_amount"]), (1, 1, 1200.0))

    # ── 7-18 ──
    def test_collection_register_total_is_verified_only(self):
        h1, h2, h3 = self.count(), self.count(), self.count()
        r.verify_hundi(h1.id, self.req, self.db, self.u["admin"])
        r.reject_hundi(h2.id, HundiRejectIn(reason="Notes short by 100"), self.req, self.db, self.u["admin"])
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for h in (h1, h2, h3):
            self.db.get(HundiCollection, h.id).created_at = now
        self.db.commit()
        from app.helpers import ist_today
        out = rep.generate("Hundi Collection Register", ist_today(), ist_today(), self.db)
        self.assertEqual(len(out["rows"]), 3)                              # every count is still listed
        self.assertEqual((out["total"]["code"], out["total"]["amount"]), ("Verified total", 1200.0))
        self.assertIn("Counted (₹)", [c["label"] for c in out["columns"]])


class VoidSettles(unittest.TestCase):
    """3-20: a voided donation's / annadanam's alert is no longer unread in anyone's bell."""
    setUp, tearDown = th.HundiAlerts.setUp, th.HundiAlerts.tearDown

    def test_voided_donation_alert_is_settled_for_everyone(self):
        d = Donation(receipt_no="RCPT-9001", donor_name="Ravi", donation_type="Material", fund="Gold", amount=0,
                     quantity=5, unit="Grams", mode="-", donated_on=date.today())
        self.db.add(d); self.db.commit()
        sa.push_alert(self.db, "valuable", "Gold donation", ["Store Manager", "Administrator"], entity="Donation",
                      entity_id=d.id, params={"receipt": d.receipt_no})
        self.assertEqual(sa.unread_count(self.db, self.u["store"]), 1)
        with unittest.mock.patch.object(dn, "_assert_stock_allows_void"):
            dn.delete_donation(d.id, DonationVoidIn(reason="Entered twice by mistake"), self.req, self.db, self.u["admin"])
        for who in ("store", "admin"):
            self.assertEqual(sa.unread_count(self.db, self.u[who]), 0, who)

    def test_settle_only_the_stages_asked(self):
        sa.push_alert(self.db, "hundi", "x", ["Administrator"], entity="Hundi", entity_id=77, params={"stage": "approve"})
        sa.push_alert(self.db, "hundi", "y", ["Administrator"], entity="Hundi", entity_id=77, params={"stage": "verified"})
        self.assertEqual(sa.settle_entity(self.db, "Hundi", 77, stages=("approve",)), 1)
        left = [a["params"]["stage"] for a in sa.fetch(self.db, self.u["admin"]) if not a["read"]]
        self.assertEqual(left, ["verified"])
        self.assertEqual(sa.settle_entity(self.db, "Hundi", 999), 0)        # nothing there: no error


class FoundSettles(unittest.TestCase):
    """7-10 (Stores): a piece found while its write-off waited — the member's alert is settled."""
    setUp, tearDown, check = tim.Base_.setUp, tim.Base_.tearDown, tim.Missing.check

    def test_found_while_the_write_off_waits(self):
        member = User(id=50, employee_id="E50", username="committee1", name="Committee1", role="Committee", modules="Stores",
                      password_hash="x", is_active=True)
        self.db.add(member); self.db.commit()
        mid = approver(self.db, member)
        self.check([1, 2, 3])
        cid = si.list_missing("open", self.db, self.officer)["items"][0]["id"]
        si.report_lost(cid, si.LostIn(reason="Not found after 2 checks", committee_member_id=mid), self.req, self.db, self.officer)
        self.assertEqual(sa.unread_count(self.db, member), 1)
        si.mark_found(cid, si.FoundIn(location_id=1, note="Behind the box"), self.req, self.db, self.officer)
        self.assertEqual(sa.unread_count(self.db, member), 0)


class ShortageLink(unittest.TestCase):
    """7-24: the count-shortage alert carries its item, so an already-decided one can open the item history."""
    def test_link_carries_the_item(self):
        link = sa.record_link("stores_approval", "ConsumableUse", 5, {"code": "USE-0028", "stage": "count", "category_id": 114})
        self.assertEqual(link, "/admin/stores/missing?focus=USE-0028&item=114")
        rejected = sa.record_link("stores_approval", "ConsumableUse", 5, {"code": "USE-0028", "stage": "rejected", "category_id": 114})
        self.assertEqual(rejected, "/admin/stores/consumables?item=114&q=USE-0028&focus=USE-0028")
        old = sa.record_link("stores_approval", "ConsumableUse", 5, {"code": "USE-0001", "stage": "count"})   # an older alert
        self.assertEqual(old, "/admin/stores/missing?focus=USE-0001")


if __name__ == "__main__":
    unittest.main()
