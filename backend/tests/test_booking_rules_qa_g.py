"""Booking rules — QA 2026-12-13, group G.

- 2-3  A Pournami plan (Sai Vratam) is ONE pooja, valid 29 days (it was given the Monthly 30): auto-perform
       records one pooja, Verify shows 1 remaining, and the next Pournami can be booked (no "duplicate").
       Existing wrong rows are corrected once at startup (migrate.fix_tithi_quotas).
- 2-4  Rescheduling a Yearly booking moves its fixed pooja date(s).
- 2-7  A plan with no rate (not Committee Decided) is never billed with the amount the screen sent.
- 2-10 A pooja with bookings is never deleted (no "force") — mark it Inactive.
- 2-14 A Counter bill needs a mobile number, like the screen.
- 2-23 The festival window in errors reads "DD Mon YYYY".
- 2-24 A fixed time is over from the next whole minute, as on the screen.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import auto_perform as ap
from app.helpers import plan_terms, slot_is_over
from app.migrate import fix_tithi_quotas
from app.models import Base, Booking, BookingPerformance, Festival, Pooja, PoojaPlan, Setting
from app.routers import almanac as ra
from app.routers import bookings as rb
from app.routers import poojas as pj
from app.schemas import QuickCreateBookingIn
from tests import test_counter_billing as cb
from tests.test_counter_billing import COUNTER, DAY, REQ, login

ADMIN = login("Administrator", "")
NEXT = DAY + timedelta(days=29)              # a 29-day lunar month: the next Pournami


class _Base(unittest.TestCase):
    # same in-memory DB, clock (DAY 9:00 AM) and helpers as the Counter Billing tests
    setUp_base, tearDown, item, bill, error = (cb.CounterBilling.setUp, cb.CounterBilling.tearDown,
                                               cb.CounterBilling.item, cb.CounterBilling.bill, cb.CounterBilling.error)

    def setUp(self):
        self.setUp_base()
        self.db.add_all([
            Pooja(id=6, code="P6", name="Sai Vratam (Pournami)", category="Monthly"),
            PoojaPlan(id=9, pooja_id=6, plan_name="Monthly", validity_type="Months", validity_value=1,
                      duration_days=30, time_slots="09:00 AM", fee=200, tithi_type="Pournami"),
            Pooja(id=7, code="P7", name="Sai Pooja with Gothranamam", category="Long-Term"),
            PoojaPlan(id=10, pooja_id=7, plan_name="Yearly Once", validity_type="Years", validity_value=1,
                      time_slots="11:30 AM", fee=1116),
            PoojaPlan(id=11, pooja_id=7, plan_name="Yearly Thrice", validity_type="Years", validity_value=1,
                      time_slots="11:30 AM", fee=3000),
        ])
        self.db.commit()
        self.pournamis = {DAY, NEXT}
        p = mock.patch("app.routers.almanac.almanac_days", side_effect=lambda db, a, b, types=(): [
            SimpleNamespace(event_date=d) for d in sorted(self.pournamis) if a <= d <= b and "Pournami" in types])
        p.start(); self.addCleanup(p.stop)

    def refused(self, code, fn):
        with self.assertRaises(HTTPException) as cm:
            fn()
        self.assertEqual(cm.exception.status_code, code, cm.exception.detail)
        self.db.rollback()
        return cm.exception.detail

    def vratam(self, **kw):
        return self.item(**{**dict(pooja_id=6, plan_id=9, plan_name="Monthly", seva_name="Sai Vratam (Pournami)",
                                   amount=200, time_slot="09:00 AM"), **kw})


# ── 2-3 Pournami plans: one pooja ─────────────────────────────────────────────
class PournamiQuota(_Base):
    def test_plan_terms_one_pooja_valid_until_before_the_next_pournami(self):
        self.assertEqual(plan_terms(self.db.get(PoojaPlan, 9), DAY), (1, DAY + timedelta(days=28)))
        monthly = self.db.get(PoojaPlan, 2)                        # an ordinary Monthly: one a day, unchanged
        self.assertEqual(plan_terms(monthly, DAY), (30, DAY + timedelta(days=29)))

    def test_counter_bill_gets_one_pooja(self):
        out = self.bill(self.vratam(scheduled_date=DAY, amount=1))
        self.assertEqual(out["success_count"], 1, out)
        b = self.db.query(Booking).one()
        self.assertEqual((b.performances_allowed, b.valid_until, float(b.amount)), (1, NEXT - timedelta(days=1), 200.0))
        view = rb._ticket_view(self.db, b, ADMIN)                  # Verify Ticket
        self.assertEqual((view["performances_allowed"], view["remaining"], view["verdict_code"]), (1, 1, "valid"))

    def test_next_pournami_can_be_booked_but_the_same_one_cannot(self):
        self.assertEqual(self.bill(self.vratam(scheduled_date=DAY))["success_count"], 1)
        did = self.db.query(Booking).one().devotee_id
        dup = rb.check_duplicate(pooja_id=6, plan_id=9, devotee_id=did, mobile=None, scheduled_date=NEXT,
                                 db=self.db, user=COUNTER)
        self.assertFalse(dup["has_duplicate"], dup)
        out = self.bill(self.vratam(scheduled_date=NEXT), source="Advance", atomic=True)
        self.assertEqual(out["success_count"], 1, out)
        # the same Pournami again is still a duplicate
        dup = rb.check_duplicate(pooja_id=6, plan_id=9, devotee_id=did, mobile=None, scheduled_date=DAY,
                                 db=self.db, user=COUNTER)
        self.assertTrue(dup["has_duplicate"])
        self.assertIn("already has an active Monthly booking", self.error(self.bill(self.vratam(scheduled_date=DAY))))

    def test_auto_perform_records_one_pooja_even_with_the_next_pournami_inside_29_days(self):
        self.bill(self.vratam(scheduled_date=DAY))
        b = self.db.query(Booking).one()
        b.valid_until = NEXT                                       # even an old 30-day window
        self.db.commit()
        self.assertEqual(ap.auto_perform(self.db, datetime.combine(NEXT + timedelta(days=1), time(10))), 1)
        self.db.refresh(b)
        self.assertEqual([p.performed_on for p in self.db.query(BookingPerformance)], [DAY])
        self.assertEqual((b.status, b.performances_done), ("Completed", 1))

    def test_reschedule_keeps_one_pooja(self):
        self.bill(self.vratam(scheduled_date=DAY))
        b = self.db.query(Booking).one()
        out = rb.reschedule_booking(b.id, {"scheduled_date": NEXT.isoformat()}, REQ, db=self.db, user=ADMIN)
        self.assertEqual((out.performances_allowed, out.valid_until), (1, NEXT + timedelta(days=28)))


# ── 2-3 data fix for existing rows (runs once at startup) ─────────────────────
class PournamiQuotaDataFix(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.db.add_all([
            Pooja(id=1, code="P1", name="Sai Vratam (Pournami)", category="Monthly"),
            PoojaPlan(id=1, pooja_id=1, plan_name="Monthly", fee=200, tithi_type="Pournami"),
            Pooja(id=2, code="P2", name="Abhishekam", category="Monthly"),
            PoojaPlan(id=2, pooja_id=2, plan_name="Monthly", fee=500),
        ])
        self.db.commit()
        self.n = 0

    def tearDown(self):
        self.db.close()

    def book(self, plan_id=1, start=date(2026, 12, 24), days=29, allowed=30, done=0, status="Confirmed"):
        self.n += 1
        b = Booking(id=self.n, booking_code=f"BK-{self.n}", devotee_name="Ravi", plan_id=plan_id, pooja_id=plan_id, plan_name="Monthly",
                    seva_name="x", amount=200, scheduled_date=start, valid_until=start + timedelta(days=days),
                    status=status, payment_status="Paid", performances_allowed=allowed, performances_done=done)
        self.db.add(b); self.db.commit()
        return b.id

    def row(self, bid):
        self.db.expire_all()
        b = self.db.get(Booking, bid)
        return (b.performances_allowed, b.performances_done, b.valid_until, b.status, float(b.amount))

    def test_wrong_rows_corrected_right_rows_untouched_runs_once(self):
        s = date(2026, 12, 24)
        open_ = self.book()                                              # 7725…7764 on the copy
        used = self.book(start=date(2026, 9, 7), done=4)                 # performed by hand, old rule
        odd_until = self.book(days=20)                                   # validity not the plan's 30 days
        cancelled = self.book(status="Cancelled")
        correct = self.book(allowed=1, days=28)
        other_monthly = self.book(plan_id=2)                             # a one-a-day Monthly plan
        self.assertEqual(fix_tithi_quotas(self.engine), 3)
        self.assertEqual(self.row(open_), (1, 0, s + timedelta(days=28), "Confirmed", 200.0))
        self.assertEqual(self.row(used), (4, 4, date(2026, 9, 7) + timedelta(days=28), "Completed", 200.0))
        self.assertEqual(self.row(odd_until), (1, 0, s + timedelta(days=20), "Confirmed", 200.0))
        self.assertEqual(self.row(cancelled), (30, 0, s + timedelta(days=29), "Cancelled", 200.0))
        self.assertEqual(self.row(correct), (1, 0, s + timedelta(days=28), "Confirmed", 200.0))
        self.assertEqual(self.row(other_monthly), (30, 0, s + timedelta(days=29), "Confirmed", 200.0))
        self.assertIsNotNone(self.db.query(Setting).filter_by(skey="tithi_quota_fix_2026_12_13").first())
        # once only: a later row is never touched by the startup again
        again = self.book()
        self.assertEqual(fix_tithi_quotas(self.engine), 0)
        self.assertEqual(self.row(again)[0], 30)


# ── 2-6 Life Long by the plan's Validity Type ─────────────────────────────────
class LifeLongByValidityType(_Base):
    def test_a_life_long_plan_with_another_name_is_never_completed(self):
        self.db.add_all([Pooja(id=8, code="P8", name="Nithya", category="Long-Term"),
                         PoojaPlan(id=12, pooja_id=8, plan_name="Nithya (Permanent)", validity_type="Life Long",
                                   fee=5001)])
        self.db.commit()
        self.assertEqual(plan_terms(self.db.get(PoojaPlan, 12), DAY), (None, None))
        start = DAY - timedelta(days=2)
        b = Booking(booking_code="BK-L", devotee_name="Ravi", pooja_id=8, plan_id=12, plan_name="Nithya (Permanent)", seva_name="Nithya",
                    amount=5001, scheduled_date=start, valid_until=DAY + timedelta(days=10), status="Confirmed",
                    payment_status="Paid", performances_allowed=None, performances_done=0)
        self.db.add(b); self.db.commit()
        self.assertEqual(ap.auto_perform(self.db, datetime.combine(DAY, time(22))), 3)   # was 1, then Completed
        self.db.refresh(b)
        self.assertEqual((b.status, b.performances_allowed, b.performances_done), ("Confirmed", None, 3))

    def test_unlimited_when_neither_quota_nor_end_date(self):
        b = Booking(booking_code="BK-L", devotee_name="Ravi", pooja_id=1, plan_id=1, plan_name="Daily", seva_name="x", amount=20,
                    scheduled_date=DAY - timedelta(days=1), valid_until=None, status="Confirmed",
                    payment_status="Paid", performances_allowed=None, performances_done=0)
        self.db.add(b); self.db.commit()
        self.assertEqual(ap.auto_perform(self.db, datetime.combine(DAY, time(22))), 2)
        self.db.refresh(b)
        self.assertEqual((b.status, b.performances_allowed, b.performances_done), ("Confirmed", None, 2))


# ── 2-4 Reschedule moves the Yearly pooja dates ───────────────────────────────
class RescheduleYearly(_Base):
    def yearly(self, plan_id, dates, start=DAY + timedelta(days=6)):
        b = Booking(booking_code=f"BK-Y{plan_id}", devotee_name="Ravi", pooja_id=7, plan_id=plan_id, devotee_id=None,
                    plan_name="Yearly Once" if plan_id == 10 else "Yearly Thrice", seva_name="Sai Pooja", amount=1116,
                    scheduled_date=start, valid_until=start + timedelta(days=365), time_slot="11:30 AM",
                    status="Confirmed", payment_status="Paid", performances_allowed=1 if plan_id == 10 else 3,
                    performances_done=0, perform_dates=",".join(d.isoformat() for d in dates))
        self.db.add(b); self.db.commit()
        return b

    def move(self, b, nd, user=ADMIN, **kw):
        return rb.reschedule_booking(b.id, {"scheduled_date": nd.isoformat(), **kw}, REQ, db=self.db, user=user)

    def test_yearly_once_date_moves_and_is_performed_and_verified_there(self):
        old = DAY + timedelta(days=6)
        b = self.yearly(10, [old])
        nd = DAY + timedelta(days=13)
        out = self.move(b, nd)
        self.assertEqual((out.perform_dates, out.scheduled_date, out.valid_until), (nd.isoformat(), nd, nd + timedelta(days=365)))
        self.assertIsNone(ra.off_tithi_reason(self.db, b, nd))                 # Verify: not "not one of its dates"
        self.assertIsNotNone(ra.off_tithi_reason(self.db, b, old))
        self.assertEqual(ap.auto_perform(self.db, datetime.combine(nd, time(12))), 1)
        self.assertEqual(self.db.query(BookingPerformance).one().performed_on, nd)

    def test_yearly_thrice_dates_move_together(self):
        d1 = DAY + timedelta(days=6)
        b = self.yearly(11, [d1, d1 + timedelta(days=100), d1 + timedelta(days=200)], start=d1)
        out = self.move(b, d1 + timedelta(days=7))
        self.assertEqual(out.perform_dates, ",".join((d1 + timedelta(days=x)).isoformat() for x in (7, 107, 207)))

    def test_yearly_thrice_dates_can_be_picked_again(self):
        d1 = DAY + timedelta(days=6)
        b = self.yearly(11, [d1, d1 + timedelta(days=100), d1 + timedelta(days=200)], start=d1)
        nd = d1 + timedelta(days=7)
        picks = [(nd + timedelta(days=30)).isoformat(), (nd + timedelta(days=60)).isoformat()]
        self.assertEqual(self.move(b, nd, perform_dates=picks).perform_dates, ",".join([nd.isoformat()] + picks))

    def test_bad_picked_dates_are_refused_and_nothing_changes(self):
        d1 = DAY + timedelta(days=6)
        dates = [d1, d1 + timedelta(days=100), d1 + timedelta(days=200)]
        b = self.yearly(11, dates, start=d1)
        nd = d1 + timedelta(days=7)
        self.refused(422, lambda: self.move(b, nd, perform_dates=[(nd + timedelta(days=30)).isoformat()]))   # 2 of 3
        self.refused(422, lambda: self.move(b, nd, perform_dates=[(nd + timedelta(days=30)).isoformat(),
                                                                  (nd + timedelta(days=400)).isoformat()]))  # past validity
        self.refused(422, lambda: self.move(b, nd, perform_dates=["2027-02-30", "2027-03-01"]))
        self.db.refresh(b)
        self.assertEqual((b.scheduled_date, b.perform_dates), (d1, ",".join(d.isoformat() for d in dates)))

    def test_only_the_administrator_reschedules(self):
        b = self.yearly(10, [DAY + timedelta(days=6)])
        self.refused(403, lambda: self.move(b, DAY + timedelta(days=13), user=COUNTER))


# ── 2-7 A plan with no rate is never billed with the client's amount ──────────
class NoRatePlan(_Base):
    def setUp(self):
        super().setUp()
        self.db.add_all([Pooja(id=9, code="P9", name="Nofee Pooja", category="Daily"),
                         PoojaPlan(id=13, pooja_id=9, plan_name="Daily", time_slots="11:30 AM", fee=None)])
        self.db.commit()

    def test_counter_refuses_it(self):
        err = self.error(self.bill(self.item(pooja_id=9, plan_id=13, seva_name="Nofee Pooja", amount=1)))
        self.assertEqual(err, "No rate is set for Nofee Pooja (Daily) — enter its rate in Pooja Master first.")
        self.assertEqual(self.db.query(Booking).count(), 0)
        body = QuickCreateBookingIn(**self.item(pooja_id=9, plan_id=13, seva_name="Nofee Pooja", amount=1),
                                    payment_method="Cash")
        self.refused(422, lambda: rb.quick_create(body, REQ, db=self.db, user=COUNTER))

    def test_pooja_master_refuses_a_plan_with_no_rate(self):
        body = {"name": "Archana", "category": "Daily", "plans": [{"plan_name": "Daily", "fee": None}]}
        msg = self.refused(422, lambda: pj.create_pooja(body, REQ, db=self.db, user=ADMIN))
        self.assertEqual(msg, "Enter the rate of the Daily plan, or mark it Committee Decided.")
        self.assertEqual(self.db.query(Pooja).filter_by(name="Archana").count(), 0)
        ok = pj.create_pooja({"name": "Archana", "category": "Daily",
                              "plans": [{"plan_name": "Daily", "fee": None, "committee_decided": True}]},
                             REQ, db=self.db, user=ADMIN)
        self.refused(422, lambda: pj.update_pooja(ok["id"], {"plans": [{"plan_name": "Daily", "committee_decided": False}]},
                                                  REQ, db=self.db, user=ADMIN))
        self.refused(422, lambda: pj.update_plan(1, {"fee": None}, REQ, db=self.db, user=ADMIN))
        self.assertEqual(self.db.get(PoojaPlan, 1).fee, Decimal(20))
        self.assertEqual(pj.update_plan(1, {"fee": 25}, REQ, db=self.db, user=ADMIN)["fee"], 25.0)


# ── 2-10 A pooja with bookings is never deleted ───────────────────────────────
class DeletePooja(_Base):
    def test_refused_with_bookings_and_bookings_kept(self):
        self.assertEqual(self.bill(self.item())["success_count"], 1)
        with mock.patch.object(pj, "log_action"):
            msg = self.refused(409, lambda: pj.delete_pooja(1, REQ, db=self.db, user=ADMIN))
        self.assertIn("Mark it Inactive instead", msg)
        self.assertEqual((self.db.query(Booking).count(), self.db.get(Pooja, 1) is not None), (1, True))

    def test_force_is_gone(self):
        with self.assertRaises(TypeError):
            pj.delete_pooja(1, REQ, force=True, db=self.db, user=ADMIN)

    def test_a_pooja_never_booked_is_deleted(self):
        with mock.patch.object(pj, "log_action"):
            pj.delete_pooja(6, REQ, db=self.db, user=ADMIN)
        self.assertIsNone(self.db.get(Pooja, 6))


# ── 2-14 Counter bill needs a mobile ───────────────────────────────────────────
class CounterMobile(_Base):
    def test_counter_without_mobile_is_refused(self):
        for blank in (None, "", "   "):
            self.assertEqual(self.error(self.bill(self.item(mobile=blank))), "Enter the mobile number.")
        body = QuickCreateBookingIn(**self.item(mobile=None), payment_method="Cash")
        self.assertEqual(self.refused(422, lambda: rb.quick_create(body, REQ, db=self.db, user=COUNTER)),
                         "Enter the mobile number.")
        self.assertEqual(self.db.query(Booking).count(), 0)

    def test_counter_with_mobile_and_advance_without_are_billed(self):
        self.assertEqual(self.bill(self.item())["success_count"], 1)
        out = self.bill(self.item(mobile=None, scheduled_date=DAY + timedelta(days=1)), source="Advance", atomic=True)
        self.assertEqual(out["success_count"], 1, out)


# ── 2-23 Festival window dates ─────────────────────────────────────────────────
class FestivalWindowDates(_Base):
    def test_window_reads_day_month_year(self):
        self.db.add_all([Pooja(id=10, code="P10", name="Karthika Masam Pooja", category="Festival"),
                         PoojaPlan(id=14, pooja_id=10, plan_name="1-Day", fee=300),
                         Festival(id=1, code="FST-001", name="Karthika Masam", status="Active",
                                  start_date=date(2026, 11, 20), end_date=date(2026, 11, 22), pooja_ids="10")])
        self.db.commit()
        line = self.item(pooja_id=10, plan_id=14, seva_name="Karthika Masam Pooja", time_slot=None,
                         scheduled_date=DAY + timedelta(days=20))
        err = self.error(self.bill(line, source="Advance", atomic=True))
        self.assertEqual(err, "This festival pooja must be scheduled within its festival window "
                              "(Karthika Masam: 20 Nov 2026 to 22 Nov 2026).")


# ── 2-24 Whole minutes, like the screen ───────────────────────────────────────
class SlotCutOff(unittest.TestCase):
    def test_fixed_time_bookable_through_its_minute(self):
        self.assertFalse(slot_is_over("05:30 PM", time(17, 30, 0)))
        self.assertFalse(slot_is_over("05:30 PM", time(17, 30, 59, 999)))
        self.assertTrue(slot_is_over("05:30 PM", time(17, 31)))

    def test_range_over_at_its_end_minute(self):
        self.assertFalse(slot_is_over("09:00 AM - 11:30 AM", time(11, 29, 59)))
        self.assertTrue(slot_is_over("09:00 AM - 11:30 AM", time(11, 30, 0)))
        self.assertTrue(slot_is_over("09:00 AM - 11:30 AM", time(11, 30, 30)))



# ── AUD-2.02 (2026-12-15): Reschedule follows the duplicate rules of a new booking ─────────────
class RescheduleDuplicates(_Base):
    def move(self, b, nd, user=ADMIN):
        return rb.reschedule_booking(b.id, {"scheduled_date": nd.isoformat()}, REQ, db=self.db, user=user)

    def test_a_second_sai_vratam_on_the_same_pournami_is_refused(self):
        self.assertEqual(self.bill(self.vratam(scheduled_date=DAY))["success_count"], 1)
        self.assertEqual(self.bill(self.vratam(scheduled_date=NEXT), source="Advance", atomic=True)["success_count"], 1)
        first, second = self.db.query(Booking).order_by(Booking.id).all()
        msg = self.refused(409, lambda: self.move(first, NEXT))
        self.assertIn(f"already has an active Monthly booking ({second.ticket_no or second.booking_code}", msg)
        self.db.refresh(first)
        self.assertEqual((first.scheduled_date, first.valid_until), (DAY, NEXT - timedelta(days=1)))   # unchanged

    def test_moving_onto_its_own_dates_or_a_free_pournami_is_allowed(self):
        self.bill(self.vratam(scheduled_date=DAY))
        b = self.db.query(Booking).one()
        self.assertEqual(self.move(b, DAY).scheduled_date, DAY)          # never its own duplicate
        self.assertEqual(self.move(b, NEXT).scheduled_date, NEXT)

    def test_another_devotee_is_not_a_duplicate(self):
        self.bill(self.vratam(scheduled_date=DAY))
        self.bill(self.vratam(scheduled_date=NEXT, devotee_name="Sita", mobile="9000000102"), source="Advance", atomic=True)
        first = self.db.query(Booking).order_by(Booking.id).first()
        self.assertEqual(self.move(first, NEXT).scheduled_date, NEXT)

    def test_overlapping_monthly_windows_are_refused(self):
        later = DAY + timedelta(days=40)
        self.bill(self.item(plan_id=2, plan_name="Monthly", amount=500, scheduled_date=DAY))
        self.bill(self.item(plan_id=2, plan_name="Monthly", amount=500, scheduled_date=later), source="Advance", atomic=True)
        first, second = self.db.query(Booking).order_by(Booking.id).all()
        self.assertIn("already has an active Monthly booking", self.refused(409, lambda: self.move(first, later - timedelta(days=5))))
        self.assertIn("already has an active Monthly booking", self.refused(409, lambda: self.move(second, DAY + timedelta(days=10))))

    def test_a_one_day_pooja_on_a_day_their_monthly_covers_is_refused(self):
        self.bill(self.item(plan_id=2, plan_name="Monthly", amount=500, scheduled_date=DAY + timedelta(days=5)), source="Advance", atomic=True)
        self.bill(self.item(scheduled_date=DAY))                          # Daily, before the Monthly starts
        daily = self.db.query(Booking).filter(Booking.plan_id == 1).one()
        msg = self.refused(409, lambda: self.move(daily, DAY + timedelta(days=7)))
        self.assertIn("already covers", msg)
        self.db.refresh(daily)
        self.assertEqual(daily.scheduled_date, DAY)

    def test_reschedule_locks_the_booking_first(self):
        from tests.lock_spy import locked_tables
        self.bill(self.vratam(scheduled_date=DAY))
        b = self.db.query(Booking).one()
        with locked_tables() as seen:
            self.move(b, NEXT)
        self.assertEqual(seen[0], "bookings")


if __name__ == "__main__":
    unittest.main()
