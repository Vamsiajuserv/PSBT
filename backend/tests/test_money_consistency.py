"""QA 2026-12-13 group D — the same money reads the same on every screen (app/money.py).

ONE fixture day holds: a hundi count with cash + gold, a cash donation, a material (goods) donation that
carries an amount, a paid booking cancelled later with its refund, a lot auction buyer's payment, an Open
Sale, a rejected (not voided) Other Sale, an annadanam paid by card, and donations either side of IST
midnight. Consolidated Summary, Daily Cash Collection, Payment Mode Analysis, Monthly Trends, the
Dashboard, Analytics and Daily Closing must all give the same money for that day:
  * hundi = the CASH part of verified counts (gold / silver estimates are never money; shown on their own);
  * goods donations are never money, whatever amount is stored;
  * a paid booking counts on its IST day even if cancelled later (the refund reverses it on its own day);
  * auction money = what buyers paid (lot buyers too); Open Sale is a head everywhere;
  * a rejected Other Sale stays counted until voided (waste.delete_sale);
  * every day is the IST calendar day.
Nothing here depends on the wall-clock time of day. Run from backend/:
    .venv/bin/python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import money
from app.helpers import IST_OFFSET
from app.models import (Annadanam, Auction, AuctionSale, Base, Booking, Donation, HundiCollection,
                        HundiCollectionItem, OpenSale, Refund, WasteSale)
from app.routers import analytics as an
from app.routers import daily_closing as dc
from app.routers import dashboard as dash
from app.routers import reports as rp

D = date(2026, 10, 7)
PREV = D - timedelta(days=1)
ADMIN = SimpleNamespace(id=1, username="admin", name="Admin", role="Administrator", modules="")

CASH_HUNDI, GOLD = 1000.0, 5000.0
# donations 500 + 50 (00:30 IST on D) · bookings 300 (cancelled later) + 200 · lot buyer 400 ·
# open sale 150 · rejected other sale 250 · annadanam 100 · hundi cash 1000
EXPECTED = 500 + 50 + 300 + 200 + 400 + 150 + 250 + 100 + CASH_HUNDI


def utc(day, hh, mm=0):
    """The UTC timestamp of IST clock time hh:mm on `day` (created_at / sold_at are stored in UTC)."""
    return datetime.combine(day, datetime.min.time()) + timedelta(hours=hh, minutes=mm) - IST_OFFSET.utcoffset(None)


class MoneyFixture(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        db = self.db
        h = HundiCollection(code="HUN-1", collected_on=D, counted_amount=CASH_HUNDI + GOLD,
                            verification_status="Verified", deposit_status="Deposited", deposited_on=D,
                            valuables_status="In Store", created_at=utc(D + timedelta(days=3), 10))  # entered later
        h.items = [HundiCollectionItem(item_name="Notes", item_type="Cash", value=CASH_HUNDI),
                   HundiCollectionItem(item_name="Gold chain", item_type="Gold", quantity=10, value=GOLD)]
        db.add(h)
        db.add_all([
            Donation(receipt_no="RCPT-1", donor_name="Ravi", fund="General", amount=500, mode="Cash",
                     donation_type="Cash", created_at=utc(D, 11)),
            # goods with an "amount" stored (live has 142 such rows) — never money
            Donation(receipt_no="RCPT-2", donor_name="Sita", fund="Pooja Materials", amount=700, est_value=700,
                     mode="-", donation_type="Material", created_at=utc(D, 12)),
            # 00:30 IST on D (still the 6th in UTC) — lands on D
            Donation(receipt_no="RCPT-3", donor_name="Early", fund="General", amount=50, mode="Cash",
                     donation_type="Cash", created_at=utc(D, 0, 30)),
            # 00:30 IST on the 8th (still D in UTC) — not on D
            Donation(receipt_no="RCPT-4", donor_name="Late", fund="General", amount=60, mode="Cash",
                     donation_type="Cash", created_at=utc(D + timedelta(days=1), 0, 30)),
            Booking(booking_code="BK-1", ticket_no="TKT-1", receipt_no="RCPT-B1", devotee_name="Uma",
                    seva_name="Archana", amount=300, payment_status="Paid", payment_method="UPI",
                    status="Cancelled", created_at=utc(D, 9)),
            Booking(booking_code="BK-2", ticket_no="TKT-2", receipt_no="RCPT-B2", devotee_name="Ram",
                    seva_name="Abhishekam", amount=200, payment_status="Paid", payment_method="Cash",
                    status="Confirmed", created_at=utc(D, 10)),
            # unpaid but carrying a receipt number — not money, not a receipt
            Booking(booking_code="BK-3", ticket_no="TKT-3", receipt_no="RCPT-B3", devotee_name="Unpaid",
                    seva_name="Archana", amount=999, payment_status="Pending", payment_method="UPI",
                    status="Confirmed", created_at=utc(D, 10)),
            Refund(refund_code="RF-1", entity_type="Booking", entity_id=1, amount=300, mode="UPI", refund_date=D),
            OpenSale(receipt_no="OSR-1", stock_item_id=1, tag_id="PAN-1", item_name="Pancha", buyer_name="Raju",
                     amount=150, payment_mode="UPI/QR Code", sold_at=utc(D, 15)),
            WasteSale(code="WMS-1", vendor_name="Scrap Co", material="Paper", weight_kg=10, rate=25, amount=250,
                      mode="Cash", status="Paid", verification_status="Rejected", paid_at=datetime(2026, 10, 7, 16, 0),
                      created_at=utc(D, 16)),
            WasteSale(code="WMS-2", vendor_name="Void Co", material="Paper", weight_kg=1, rate=5, amount=5,
                      mode="Cash", status="Void", paid_at=datetime(2026, 10, 7, 16, 0), created_at=utc(D, 16)),
            Annadanam(code="AN-1", donor="Lakshmi", plates=2, amount=100, mode="Card",
                      paid_at=datetime(2026, 10, 7, 13, 0), created_at=utc(D, 13)),
        ])
        lot = Auction(id=10, code="AUC-10", item="Cloth × 3", base_amount=300, current_amount=400, status="Completed",
                      from_stock=True, payment_status="Paid", created_at=utc(D, 8))
        db.add(lot); db.flush()
        db.add(AuctionSale(auction_id=10, buyer_name="Gopal", amount=400, payment_status="Paid", payment_mode="Cash",
                           receipt_no="AUR-1", paid_at=utc(D, 17)))
        # a scheduled lot: its current_amount is only its base price — never a sale
        db.add(Auction(id=11, code="AUC-11", item="Lamp × 2", base_amount=900, current_amount=900, status="Scheduled",
                       from_stock=True, created_at=utc(D, 8)))
        db.commit()

    def tearDown(self):
        self.db.close()

    def report(self, name, s=D, e=D):
        return rp.generate(name, s, e, self.db)

    # ── the one rule ──
    def test_every_screen_gives_the_same_money_for_the_day(self):
        consolidated = self.report("Consolidated Summary")["total"]["amount"]
        daily_cash = self.report("Daily Cash Collection")["total"]["amount"]
        modes = self.report("Payment Mode Analysis")["total"]["amount"]
        trends = self.report("Monthly Trends")["total"]["total"]
        board = dash.dashboard(start=str(D), end=str(D), day="", db=self.db, user=ADMIN)
        board_total = sum(o["amount"] for o in board["today_overview"])
        analytics = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)["total_revenue"]
        an_modes = an.get_payment_modes(granularity="daily", start=str(D), end=str(D), db=self.db, user=ADMIN)["summary"]["total"]
        an_trend = sum(p["amount"] for k in an.METRICS
                       for p in an.get_trends(metric="all", granularity="daily", start=str(D), end=str(D),
                                              db=self.db, user=ADMIN)[k])
        closing = dc._summary(self.db, D)
        closing_total = closing["total"]["total"] + closing["hundi"]["cash"]   # hundi is shown on its own there
        self.assertEqual(
            [consolidated, daily_cash, modes, trends, board_total, board["money_total"]["amount"], analytics, an_modes,
             an_trend, closing_total],
            [EXPECTED] * 10)

    def test_heads_agree_with_daily_closing(self):
        closing = {m["name"]: m["total"] for m in dc._summary(self.db, D)["modules"]}
        cons = {r["head"]: r["amount"] for r in self.report("Consolidated Summary")["rows"]}
        self.assertEqual((closing["Pooja Bookings"], cons["Pooja Bookings"]), (500.0, 500.0))
        self.assertEqual((closing["Donations"], cons["Donations"]), (550.0, 550.0))
        self.assertEqual((closing["Auction Receipts"], cons["Auctions"]), (400.0, 400.0))
        self.assertEqual((closing["Open Sale (Stores)"], cons["Open Sale (Stores)"]), (150.0, 150.0))
        self.assertEqual((closing["Other Material Sales"], cons["Other Sales"]), (250.0, 250.0))
        self.assertEqual((closing["Annadanam Donations"], cons["Annadanam"]), (100.0, 100.0))
        self.assertEqual(cons["Hundi Collections"], CASH_HUNDI)

    # ── 7-1 / 3-3: hundi valuables are not money ──
    def test_hundi_valuables_are_shown_apart_never_added(self):
        rows = {r["head"]: r for r in self.report("Consolidated Summary")["rows"]}
        val = rows["Hundi valuables (est.) — not in the total"]
        self.assertEqual((val["count"], val["amount"]), (1, GOLD))
        board = dash.dashboard(start=str(D), end=str(D), day="", db=self.db, user=ADMIN)
        self.assertEqual((board["tiles"]["hundi"]["amount"], board["tiles"]["hundi"]["valuables"]), (CASH_HUNDI, GOLD))
        self.assertEqual(board["hundi_valuables"]["amount"], GOLD)
        summ = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual((summ["metrics"]["hundi"]["amount"], summ["hundi_valuables"]["amount"]), (CASH_HUNDI, GOLD))
        self.assertEqual(dash.reports_summary(start=D, end=D, db=self.db, user=ADMIN)["hundi_collection"], CASH_HUNDI)

    def test_hundi_bank_deposit_is_cash_only(self):
        dep = self.report("Hundi Bank Deposits")
        self.assertEqual((dep["rows"][0]["amount"], dep["total"]["amount"]), (CASH_HUNDI, CASH_HUNDI))
        reg = self.report("Hundi Collection Register")
        self.assertEqual((reg["total"]["amount"], reg["total"]["cash"], reg["total"]["valuables"]),
                         (CASH_HUNDI + GOLD, CASH_HUNDI, GOLD))
        funnel = an.get_hundi_funnel(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual((funnel["funnel"]["deposited"]["amount"], funnel["valuables"]["amount"]), (CASH_HUNDI, GOLD))

    def test_hundi_screen_deposit_tile_is_cash(self):
        from app.routers import misc
        with mock.patch.object(misc, "ist_today", return_value=D):
            st = misc.hundi_stats(self.db, ADMIN)
        self.assertEqual((st["deposited_month_amount"], st["month_cash"], st["month_valuables"]), (CASH_HUNDI, CASH_HUNDI, GOLD))

    # ── 7-6: hundi on its collection date, not the day it was entered ──
    def test_hundi_counts_on_its_collection_date(self):
        entered = D + timedelta(days=3)
        board = dash.dashboard(start=str(entered), end=str(entered), day="", db=self.db, user=ADMIN)
        self.assertEqual(board["tiles"]["hundi"]["count"], 0)
        self.assertEqual(an.get_analytics_summary(start=str(entered), end=str(entered), db=self.db,
                                                  user=ADMIN)["metrics"]["hundi"]["count"], 0)

    # ── 3-2 / 7-7: goods are not money ──
    def test_material_donation_is_never_money(self):
        daily = self.report("Daily Donation Summary")
        self.assertEqual((daily["total"]["count"], daily["total"]["amount"], daily["total"]["upi"]), (2, 550.0, 0.0))
        reg = {r["receipt"]: r for r in self.report("Donation Register")["rows"]}
        self.assertEqual((reg["RCPT-2"]["amount"], reg["RCPT-2"]["est_value"], reg["RCPT-2"]["mode"]), (0.0, 700.0, "-"))
        cat = {r["category"]: r for r in self.report("Category-wise Donations")["rows"]}
        self.assertEqual((cat["Pooja Materials"]["amount"], cat["Pooja Materials"]["est_value"]), (0.0, 700.0))
        self.assertNotIn("RCPT-2", [r["receipt"] for r in self.report("Receipt Register")["rows"]])
        self.assertNotIn("Sita", [r["donor"] for r in self.report("Top Donors Report")["rows"]])
        board = dash.dashboard(start=str(D), end=str(D), day="", db=self.db, user=ADMIN)
        self.assertEqual((board["tiles"]["donations"]["amount"], board["donations_by_category"]["total"]), (550.0, 550.0))
        from app.routers import donations
        with mock.patch.object(donations, "ist_today", return_value=D):
            self.assertEqual(donations.stats(self.db, ADMIN)["today"]["amount"], 550.0)
        brk = an.get_breakdown(metric="donation", dimension="fund", start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual(brk["total_amount"], 550.0)

    # ── 7-4: a paid booking cancelled later still counts on its day ──
    def test_paid_then_cancelled_booking_counts(self):
        board = dash.dashboard(start=str(D), end=str(D), day="", db=self.db, user=ADMIN)
        self.assertEqual((board["tiles"]["pooja_bookings"]["count"], board["tiles"]["pooja_bookings"]["amount"]), (2, 500.0))
        summ = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual((summ["metrics"]["pooja"]["count"], summ["metrics"]["pooja"]["amount"]), (2, 500.0))
        self.assertEqual(dc._summary(self.db, D)["refunds"], 300.0)   # reversed by its refund, on the refund day

    # ── 7-5: lot buyers and Open Sale in Analytics ──
    def test_analytics_auction_and_open_sale(self):
        summ = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual((summ["metrics"]["auction"]["amount"], summ["metrics"]["open_sale"]["amount"]), (400.0, 150.0))
        tr = an.get_trends(metric="open_sale", granularity="daily", start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual(tr["data"], [{"date": str(D), "count": 1, "amount": 150.0}])

    # ── 7-13: every head and mode in the split ──
    def test_payment_mode_split_has_every_mode(self):
        out = an.get_payment_modes(granularity="daily", start=str(D), end=str(D), db=self.db, user=ADMIN)["summary"]
        modes = {m["mode"]: m["amount"] for m in out["modes"]}
        # cash: hundi 1000 + donations 550 + booking 200 + lot buyer 400 + other sale 250
        self.assertEqual(modes, {"Cash": 2400.0, "Online": 450.0, "Card": 100.0})
        rep = {r["mode"]: r["amount"] for r in self.report("Payment Mode Analysis")["rows"]}
        self.assertEqual(rep, modes)
        self.assertEqual((out["cash"]["amount"], out["upi"]["amount"]), (2400.0, 550.0))

    # ── 7-11 / 7-21: growth compares the same-length range before; nothing before → None ──
    def test_growth_uses_the_previous_range_of_the_same_length(self):
        summ = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual(summ["previous"], {"start": str(PREV), "end": str(PREV)})
        self.assertIsNone(summ["growth"])                       # nothing on the day before: no fake %
        self.assertIsNone(dash.dashboard(start=str(D), end=str(D), day="", db=self.db,
                                         user=ADMIN)["week_chart"]["change_pct"])
        self.db.add(Donation(receipt_no="RCPT-P", donor_name="Prev", fund="General", amount=295, mode="Cash",
                             donation_type="Cash", created_at=utc(PREV, 11)))
        self.db.commit()
        summ = an.get_analytics_summary(start=str(D), end=str(D), db=self.db, user=ADMIN)
        self.assertEqual((summ["previous_revenue"], summ["growth"]), (295.0, round((EXPECTED - 295) / 295 * 100, 2)))
        self.assertEqual(summ["metrics"]["donation"]["growth_amount"], round((550 - 295) / 295 * 100, 2))
        self.assertIsNone(summ["metrics"]["auction"]["growth_amount"])

    # ── 7-8: IST day, even near midnight ──
    def test_near_midnight_rows_land_on_their_ist_day(self):
        rows = self.report("Daily Donation Summary", PREV, D + timedelta(days=1))["rows"]
        self.assertEqual([(r["date"], r["count"], r["amount"]) for r in rows],
                         [("07 Oct 2026", 2, 550.0), ("08 Oct 2026", 1, 60.0)])
        closing = {m["name"]: m["total"] for m in dc._summary(self.db, D + timedelta(days=1))["modules"]}
        self.assertEqual(closing["Donations"], 60.0)
        rec = {r["receipt"]: r["date"] for r in self.report("Receipt Register", PREV, D + timedelta(days=1))["rows"]}
        self.assertEqual((rec["RCPT-3"], rec["RCPT-4"]), ("07 Oct 2026", "08 Oct 2026"))

    def test_cancelled_bookings_report_uses_the_ist_day(self):
        self.db.add(Booking(booking_code="BK-9", ticket_no="TKT-9", devotee_name="Night", seva_name="Archana",
                            amount=10, payment_status="Paid", payment_method="Cash", status="Cancelled",
                            created_at=utc(D, 0, 15)))     # 00:15 IST on D = the 6th in UTC
        self.db.commit()
        rows = {r["ticket"]: r["date"] for r in self.report("Cancelled Bookings Report")["rows"]}
        self.assertEqual(rows["TKT-9"], "07 Oct 2026")

    # ── 7-14: receipts are for money collected ──
    def test_receipt_register_lists_paid_money_only(self):
        reg = self.report("Receipt Register")
        receipts = {r["receipt"]: r for r in reg["rows"]}
        self.assertNotIn("RCPT-B3", receipts)                        # unpaid booking with a receipt no.
        self.assertEqual(receipts["RCPT-B1"]["mode"], "Online")      # "UPI" normalised
        self.assertEqual(receipts["AUR-1"]["type"], "Auction")
        self.assertEqual(reg["total"]["amount"], EXPECTED - CASH_HUNDI)   # hundi has no receipt

    # ── 4-7: the auction reports count sales, not base prices ──
    def test_auction_reports_count_sold_and_paid_only(self):
        reg = self.report("Auction Register")
        rows = {r["code"]: r for r in reg["rows"]}
        self.assertEqual((rows["AUC-11"]["amount"], rows["AUC-11"]["paid"]), (0.0, 0.0))    # scheduled: base price only
        self.assertEqual((rows["AUC-10"]["amount"], rows["AUC-10"]["paid"]), (400.0, 400.0))
        self.assertEqual((reg["total"]["amount"], reg["total"]["paid"]), (400.0, 400.0))
        summ = {r["status"]: r for r in self.report("Auction Summary")["rows"]}
        self.assertEqual((summ["Scheduled"]["count"], summ["Scheduled"]["amount"]), (1, 0.0))
        self.assertEqual((summ["Completed"]["amount"], summ["Completed"]["paid"]), (400.0, 400.0))

    # ── 4-8: a rejected other sale stays money until voided ──
    def test_rejected_other_sale_counts_until_voided(self):
        reg = self.report("Other Sales Register")
        self.assertEqual([(r["receipt"], r["status"]) for r in reg["rows"]],
                         [("WMS-1", "Rejected — still counted until voided")])
        self.assertEqual(reg["total"]["amount"], 250.0)
        self.assertEqual(self.report("Other Sales Summary")["total"]["amount"], 250.0)
        from app.routers import waste
        with mock.patch.object(waste, "ist_today", return_value=D):
            st = waste.stats(self.db, ADMIN)
        self.assertEqual((st["today_amount"], st["total_amount"]), (250.0, 250.0))
        # voided: gone from every money figure
        self.db.query(WasteSale).filter(WasteSale.code == "WMS-1").update({"status": "Void"})
        self.db.commit()
        self.assertEqual(self.report("Consolidated Summary")["total"]["amount"], EXPECTED - 250)
        self.assertEqual({m["name"]: m["total"] for m in dc._summary(self.db, D)["modules"]}["Other Material Sales"], 0.0)

    # ── QA 2026-12-13 group L, 4-21: quantities of different units are never added up ──
    def test_other_sales_quantity_has_its_unit(self):
        reg = self.report("Other Sales Register")
        self.assertIn(("qty", "Quantity"), [(c["key"], c["label"]) for c in reg["columns"]])
        self.assertEqual((reg["rows"][0]["unit"], reg["total"]["qty"], reg["total"]["unit"]), ("Kilogram (kg)", 10.0, "Kilogram (kg)"))
        self.db.add(WasteSale(code="WMS-3", vendor_name="Scrap Co", material="Paper", weight_kg=3, unit="Piece", rate=10, amount=30,
                              mode="Cash", status="Paid", paid_at=datetime(2026, 10, 7, 16, 0), created_at=utc(D, 16)))
        self.db.commit()
        reg = self.report("Other Sales Register")
        self.assertEqual((reg["total"]["qty"], reg["total"]["unit"]), ("", ""))       # kg + pieces: no sum
        summ = self.report("Other Sales Summary")
        self.assertEqual(sorted((r["material"], r["unit"], r["qty"]) for r in summ["rows"]),
                         [("Paper", "Kilogram (kg)", 10.0), ("Paper", "Piece", 3.0)])
        self.assertEqual((summ["total"]["qty"], summ["total"]["amount"]), ("", 280.0))
        # the Dashboard's "Total Weight (kg)" counts only kg-weighed sales — the 3 pieces are not 3 kg
        board = dash.dashboard(start=str(D), end=str(D), day="", db=self.db, user=ADMIN)
        self.assertEqual(board["tiles"]["waste"]["weight"], 10.0)

    def test_mode_group(self):
        self.assertEqual([money.mode_group(m) for m in (None, "", "Cash", " cash", "UPI", "UPI/QR Code", "Online",
                                                         "Card", "Cheque", "Bank Transfer")],
                         ["Cash", "Cash", "Cash", "Cash", "Online", "Online", "Online", "Card", "Cheque", "Bank Transfer"])
        self.assertIsNone(money.growth_pct(5, 0))
        self.assertEqual(money.growth_pct(150, 100), 50.0)


if __name__ == "__main__":
    unittest.main()
