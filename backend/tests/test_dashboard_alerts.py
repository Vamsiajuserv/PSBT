"""Dashboard "Important Alerts". The upcoming-festival line ("confirm committee prices in the Festival
Master") and the almanac review lines ("almanac date(s) to confirm against the TTD calendar") were removed
with Festival Master and the Pournami & Festivals screen (2026-12-10) — for every role. Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.helpers import IST_OFFSET, ist_today
from app.models import AlmanacEvent, Auction, AuctionSale, Base, Booking, Festival, HundiCollection
from app.routers import dashboard as dash


def login(role, modules="Hundi,Auction,Reports"):
    return SimpleNamespace(id=1, username=role.lower(), name=role, role=role, modules=modules)


class DashboardFestivalAlert(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(Festival(code="FEST-0001", name="Ugadi", start_date=ist_today() + timedelta(days=10),
                             status="Active"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def removed_alerts(self, user):
        out = dash.dashboard(start="", end="", day="", db=self.db, user=user)
        return [a for a in out["alerts"] if a["type"] in ("festival", "almanac")]

    def test_no_festival_or_almanac_review_alerts_for_anyone(self):
        self.db.add(AlmanacEvent(event_type="Pournami", event_date=ist_today() + timedelta(days=5),
                                 name="Pournami", status="DRAFT", needs_review=True))
        self.db.commit()
        for user in (login("Administrator", ""), login("Committee"), login("Accountant")):
            self.assertEqual(self.removed_alerts(user), [], user.role)



class DashboardFigures(unittest.TestCase):
    """2026-12-09: the deposit alert skips counts with no cash ("N/A"); the bookings change % compares
    paid bookings with paid bookings; the Auction tile is money by the day it was PAID, lot buyers included."""
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.today = ist_today()
        # a UTC timestamp that falls at IST noon on the given day
        self.at = lambda d: datetime.combine(d, datetime.min.time()) + timedelta(hours=12) - IST_OFFSET.utcoffset(None)

    def tearDown(self):
        self.db.close()

    def run_dash(self):
        return dash.dashboard(start="", end="", day="", db=self.db, user=login("Administrator", ""))

    def test_pending_deposit_alert_skips_counts_with_no_cash(self):
        self.db.add_all([HundiCollection(code="HUN-1", verification_status="Verified", deposit_status="N/A",
                                         counted_amount=0, collected_on=self.today),
                         HundiCollection(code="HUN-2", verification_status="Verified", deposit_status="Deposited",
                                         counted_amount=100, collected_on=self.today)])
        self.db.commit()
        self.assertNotIn("hundi_pending_deposit", [a["key"] for a in self.run_dash()["alerts"]])
        self.db.add(HundiCollection(code="HUN-3", verification_status="Verified", deposit_status="Pending Deposit",
                                    counted_amount=500, collected_on=self.today))
        self.db.commit()
        got = [a for a in self.run_dash()["alerts"] if a["key"] == "hundi_pending_deposit"]
        self.assertEqual(got[0]["params"]["count"], 1)

    def test_booking_change_compares_paid_with_paid(self):
        yesterday = self.today - timedelta(days=1)
        n = iter(range(1, 100))
        def booking(day, pay="Paid", status="Confirmed"):
            i = next(n)
            self.db.add(Booking(booking_code=f"BK-{i}", ticket_no=f"TKT-{i}", devotee_name="X", seva_name="Archana",
                                amount=100, scheduled_date=day, status=status, payment_status=pay, created_at=self.at(day)))
        booking(self.today); booking(self.today); booking(self.today)
        booking(yesterday); booking(yesterday, pay="Pending"); booking(yesterday, status="Cancelled")
        self.db.commit()
        wc = self.run_dash()["week_chart"]
        # QA 2026-12-13 (7-4): a PAID booking cancelled later still counts on its day, as in Daily Closing
        # (it was (2, 1, 100.0) when the dashboard dropped paid-then-cancelled bookings); unpaid never counts
        self.assertEqual((wc["this_week"], wc["last_week"], wc["change_pct"]), (3, 2, 50.0))
        self.assertEqual(wc["days"][-1]["count"], 3)

    def test_auction_tile_is_money_paid_in_the_range_including_lot_buyers(self):
        old = self.today - timedelta(days=5)
        # a single auction created days ago, paid today
        self.db.add(Auction(id=1, code="AUC-1", item="Lamp", base_amount=100, current_amount=600, status="Completed",
                            payment_status="Paid", paid_at=self.at(self.today), created_at=self.at(old)))
        # created today but not paid yet — no money
        self.db.add(Auction(id=2, code="AUC-2", item="Bell", base_amount=100, current_amount=900, status="Completed",
                            payment_status="Pending", created_at=self.at(self.today)))
        # a lot: one buyer paid today, the other has not paid
        self.db.add(Auction(id=3, code="AUC-3", item="Cloth × 4", base_amount=400, current_amount=700, status="Completed",
                            from_stock=True, payment_status="Partially Paid", created_at=self.at(old)))
        self.db.add_all([AuctionSale(auction_id=3, buyer_name="Ravi", amount=300, payment_status="Paid",
                                     paid_at=self.at(self.today)),
                         AuctionSale(auction_id=3, buyer_name="Sita", amount=400, payment_status="Pending")])
        self.db.commit()
        out = self.run_dash()
        self.assertEqual(out["tiles"]["auction"]["amount"], 900.0)
        row = next(x for x in out["today_overview"] if x["label"] == "Auction Sales")
        self.assertEqual((row["count"], row["amount"]), (2, 900.0))


if __name__ == "__main__":
    unittest.main()
