"""Consumable Stock redesign (client, 2026-12-10): the Balance tab shows a period (opening · received by
source · used · written off · closing — the Consumable Stock Report's figures), and History shows expired
stock and count shortages as "Written off", apart from normal use. Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import timedelta

from app.models import ConsumableUse
from app.routers import consumables as c
from app.routers import stock_report as rep
from tests import test_consumables as tc

TODAY = tc.TODAY


class ConsumablePeriod(unittest.TestCase):
    setUp_base, tearDown, status = tc.Consumables.setUp, tc.Consumables.tearDown, tc.Consumables.status

    def setUp(self):
        self.setUp_base()            # Oil: R-1 20 L two days ago; counting from 10 days ago; low level 10
        self.officer = tc.login("store1", "Stores Officer")
        c.record_use(c.UseIn(category_id=1, quantity=3, purpose="Abhishekam", used_on=TODAY), self.req, self.db, self.officer)
        self.db.add_all([
            ConsumableUse(code="U-EXP", category_id=1, quantity=2, purpose=c.EXPIRED_PURPOSE, used_on=TODAY, created_by="store1"),
            ConsumableUse(code="U-CNT", category_id=1, quantity=1, purpose=c.COUNT_SHORT, used_on=TODAY, created_by="store1"),
            ConsumableUse(code="U-PEND", category_id=1, quantity=4, purpose=c.COUNT_SHORT, used_on=TODAY,
                          status=c.PENDING, created_by="store1"),
        ])
        self.db.commit()

    def oil(self, user=None, **kw):
        out = c.balances(self.db, user or self.counter, **kw)
        return out, next(i for i in out["items"] if i["name"] == "Oil")

    # ── Balance tab: period figures ──
    def test_period_figures_match_the_report_and_closing_today_is_the_balance_now(self):
        out, oil = self.oil(date_from=TODAY - timedelta(days=5), date_to=TODAY)
        self.assertEqual(out["period"], {"start": str(TODAY - timedelta(days=5)), "end": str(TODAY)})
        p = oil["period"]
        self.assertEqual((p["opening"], p["received"], p["received_donated"], p["received_purchased"], p["received_other"]),
                         (0, 20, 20, 0, 0))
        self.assertEqual((p["used"], p["written_off"], p["closing"]), (3, 3, 14))      # the pending shortage is not counted
        self.assertEqual(p["closing"], oil["remaining"])                               # To = today: closing is the balance now
        q = rep.stock_report(TODAY - timedelta(days=5), TODAY, self.db, None)["quantity"][0]
        self.assertEqual({k: q[k] for k in p}, p)                                     # one computation, the report's

    def test_a_later_period_opens_with_what_was_left(self):
        _, oil = self.oil(date_from=TODAY - timedelta(days=1), date_to=TODAY)
        self.assertEqual((oil["period"]["opening"], oil["period"]["received"], oil["period"]["closing"]), (20, 0, 14))
        _, before = self.oil(date_from=TODAY - timedelta(days=9), date_to=TODAY - timedelta(days=5))
        self.assertEqual(before["period"], {k: 0.0 for k in before["period"]})       # nothing yet

    def test_without_dates_there_is_no_period_and_anyone_with_stores_can_view(self):
        out, oil = self.oil()
        self.assertNotIn("period", out)
        self.assertNotIn("period", oil)
        self.assertIn("period", self.oil(self.officer, date_from=TODAY, date_to=TODAY)[1])

    def test_bad_period_is_refused(self):
        self.assertEqual(self.status(422, lambda: c.balances(self.db, self.counter, date_from=TODAY)), "Pick both dates.")
        self.status(422, lambda: c.balances(self.db, self.counter, date_to=TODAY))
        self.assertEqual(self.status(422, lambda: c.balances(self.db, self.counter, date_from=TODAY, date_to=TODAY - timedelta(days=1))),
                         "The To date cannot be before the From date.")
        self.status(422, lambda: c.balances(self.db, self.counter, date_from=TODAY - timedelta(days=4000), date_to=TODAY))

    # ── History: Written off is its own kind ──
    def h(self, **kw):
        return c.history(db=self.db, user=self.counter, **kw)

    def test_history_shows_write_offs_apart_from_use(self):
        out = self.h()
        what = {e["ref"]: e["what"] for e in out["items"]}
        self.assertEqual((what["U-EXP"], what["U-CNT"], what["U-PEND"]), ("Written off", "Written off", "Written off"))
        self.assertEqual(what["R-1"], "Donated")
        self.assertIn("Written off", out["what"])
        t = out["totals"][0]
        self.assertEqual((t["in"], t["used"], t["written_off"], t["waiting"]), (20, 3, 3, 0))   # pending listed, not counted
        self.assertEqual(sorted(e["ref"] for e in self.h(what="Written off")["items"]), ["U-CNT", "U-EXP", "U-PEND"])
        used = self.h(what="Used")
        self.assertEqual([(e["what"], e["out"]) for e in used["items"]], [("Used", 3)])   # write-offs not here
        self.assertEqual((used["totals"][0]["used"], used["totals"][0]["written_off"]), (3, 0))

    def test_item_history_rows_say_what_happened(self):
        led = c.ledger(1, self.db, self.counter)
        self.assertEqual(sorted(e["what"] for e in led["entries"]), ["Donated", "Used", "Written off", "Written off", "Written off"])
        self.assertEqual(led["remaining"], 14)

    def test_report_and_consumable_stock_share_one_write_off_rule(self):
        self.assertTrue(rep._is_write_off(c.EXPIRED_PURPOSE) and rep._is_write_off(c.COUNT_SHORT))
        self.assertFalse(rep._is_write_off("Abhishekam") or c.is_write_off(None))


if __name__ == "__main__":
    unittest.main()
