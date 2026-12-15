"""Goods donations are never money (QA 2026-12-13, D / 3-2; user 2026-12-14).
- A new goods donation sent with an amount keeps it as the estimated value; the amount is 0.
- Once on startup, older goods rows with an amount are copied to a backup table, then the amount becomes the
  estimated value (where none was stated) and is set to 0. Money totals do not move: they already left goods out.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import migrate, money
from app.models import Base, Donation, DonationCategory, Setting
from app.routers import donations as r
from app.schemas import DonationCreate

COUNTER = SimpleNamespace(username="counter1", name="Counter", role="Counter Staff", modules="Donations")


class NewGoodsDonation(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
        seq = iter(range(1250, 9999))
        for target, kw in (("next_code_seq", {"side_effect": lambda *a, **k: next(seq)}), ("enforce_rate_limit", {}),
                           ("assert_txn_date_open", {}), ("ist_today", {"return_value": date(2026, 12, 14)})):
            p = mock.patch.object(r, target, **kw); p.start(); self.addCleanup(p.stop)
        p = mock.patch("app.notifications.notify"); p.start(); self.addCleanup(p.stop)
        self.db.add(DonationCategory(code="DC1", name="Brass Lamp", type="Material", unit="Nos", tracking="Quantity"))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def give(self, **kw):
        body = dict(donor_name="Ravi", donation_type="Material", fund="Brass Lamp", quantity=Decimal(2), unit="Nos",
                    mode=None, donated_on=date(2026, 12, 14), **kw)
        return r.create_donation(DonationCreate(**body), self.req, db=self.db, user=COUNTER)

    def test_an_amount_sent_for_goods_becomes_its_value(self):
        d = self.give(amount=Decimal("3000"))
        self.assertEqual((d.amount, d.est_value), (Decimal("0"), Decimal("3000")))

    def test_a_stated_value_wins_and_the_amount_is_still_dropped(self):
        d = self.give(amount=Decimal("3000"), est_value=Decimal("2500"))
        self.assertEqual((d.amount, d.est_value), (Decimal("0"), Decimal("2500")))

    def test_no_amount_no_value(self):
        d = self.give()
        self.assertEqual((d.amount, d.est_value), (Decimal("0"), None))


class OldGoodsRows(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        row = lambda rid, kind, amount, est=None, voided=False: Donation(
            id=rid, receipt_no=f"RCPT-{rid}", donor_name="X", fund="F", donation_type=kind, amount=amount,
            est_value=est, mode="-" if kind == "Material" else "Cash", voided=voided)
        self.db.add_all([row(1, "Material", Decimal("5000")),                     # → value 5000
                         row(2, "Material", Decimal("800"), est=Decimal("750")),  # keeps its stated 750
                         row(3, "Material", Decimal("0")),                        # nothing to do
                         row(4, "Cash", Decimal("1116")),                         # money: never touched
                         row(5, "Material", Decimal("200"), voided=True)])        # voided goods too
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def rows(self):
        self.db.expire_all()
        return {d.id: (d.amount, d.est_value) for d in self.db.query(Donation).order_by(Donation.id)}

    def money_total(self):
        return sum(money.donation_money(d) for d in self.db.query(Donation))

    def test_moves_the_amount_after_a_backup_once(self):
        before = self.money_total()
        self.assertEqual(migrate.goods_amount_to_value(self.engine), 3)
        self.assertEqual(self.rows(), {1: (Decimal("0"), Decimal("5000")), 2: (Decimal("0"), Decimal("750")),
                                       3: (Decimal("0"), None), 4: (Decimal("1116"), None),
                                       5: (Decimal("0"), Decimal("200"))})
        with self.engine.connect() as conn:
            backup = conn.execute(text(f"SELECT id, amount, est_value FROM {migrate.GOODS_BACKUP_TABLE} ORDER BY id")).all()
        self.assertEqual([(i, Decimal(str(a)), None if e is None else Decimal(str(e))) for i, a, e in backup],
                         [(1, Decimal("5000"), None), (2, Decimal("800"), Decimal("750")), (5, Decimal("200"), None)])
        self.assertEqual(self.money_total(), before)                    # money reports do not move
        mark = self.db.query(Setting).filter(Setting.skey == "goods_amount_to_value").one()
        self.assertEqual(mark.svalue, "3 row(s), ₹6000")
        self.db.query(Donation).filter(Donation.id == 3).update({"amount": Decimal("99")}); self.db.commit()
        self.assertEqual(migrate.goods_amount_to_value(self.engine), 0)  # once only
        self.assertEqual(self.rows()[3], (Decimal("99"), None))

    def test_an_error_never_stops_the_startup(self):
        # a failure is logged, nothing changes (one transaction), and the next startup tries again
        with mock.patch.object(migrate, "_goods_amount_to_value", side_effect=RuntimeError("boom")), \
                self.assertLogs(migrate.logger, "ERROR"):
            self.assertEqual(migrate.goods_amount_to_value(self.engine), 0)
        self.assertEqual(self.rows()[1], (Decimal("5000"), None))
        self.assertFalse(self.db.query(Setting).filter(Setting.skey == "goods_amount_to_value").first())
        self.assertEqual(migrate.goods_amount_to_value(self.engine), 3)

    def test_a_failure_midway_changes_nothing(self):
        real = migrate.text
        def failing(sql, *a, **k):
            if str(sql).startswith("UPDATE donations SET amount = 0"):
                raise RuntimeError("connection lost")
            return real(sql, *a, **k)
        with mock.patch.object(migrate, "text", side_effect=failing), self.assertLogs(migrate.logger, "ERROR"):
            migrate.goods_amount_to_value(self.engine)
        self.assertEqual(self.rows()[1], (Decimal("5000"), None))         # rolled back: est_value not set either
        self.assertEqual(migrate.goods_amount_to_value(self.engine), 3)   # next start: runs cleanly
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(f"SELECT COUNT(*) FROM {migrate.GOODS_BACKUP_TABLE}")).scalar(), 3)

    def test_nothing_to_move_still_marks_it_done(self):
        self.db.query(Donation).filter(Donation.donation_type == "Material").update({"amount": 0}); self.db.commit()
        self.assertEqual(migrate.goods_amount_to_value(self.engine), 0)
        self.assertTrue(self.db.query(Setting).filter(Setting.skey == "goods_amount_to_value").first())



class HeldBackForTheDemo(unittest.TestCase):
    """User, 2026-12-15: the goods-amount move and the removal of the unused settings rows are held back —
    a start runs them only when HELD_BACK_DATA_CHANGES names them; by default nothing is touched."""
    rows, tearDown = OldGoodsRows.rows, OldGoodsRows.tearDown     # same five donations, without re-running its tests

    def setUp(self):
        OldGoodsRows.setUp(self)
        for k in migrate.DEAD_SETTINGS:
            self.db.add(Setting(skey=k, svalue="kept"))
        self.db.commit()

    def keys(self):
        self.db.expire_all()
        return sorted(s.skey for s in self.db.query(Setting).all())

    def backup_table(self):
        with self.engine.connect() as c:
            return bool(c.execute(text("SELECT name FROM sqlite_master WHERE name = :t"),
                                  {"t": migrate.GOODS_BACKUP_TABLE}).first())

    def test_by_default_nothing_is_changed_or_deleted(self):
        before = self.rows()
        for env in ({}, {"HELD_BACK_DATA_CHANGES": ""}, {"HELD_BACK_DATA_CHANGES": "yes"}):
            self.assertEqual(migrate.run_held_back_data_changes(self.engine, env=env), [])
        self.assertEqual(self.rows(), before)                              # amounts as they were
        self.assertEqual(self.keys(), sorted(migrate.DEAD_SETTINGS))       # the five rows kept
        self.assertFalse(self.backup_table())                              # no backup table, no marker

    def test_runs_only_what_is_named(self):
        before = self.rows()
        self.assertEqual(migrate.run_held_back_data_changes(
            self.engine, env={"HELD_BACK_DATA_CHANGES": "drop_dead_settings"}), ["drop_dead_settings"])
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.keys(), [])
        self.assertEqual(migrate.run_held_back_data_changes(
            self.engine, env={"HELD_BACK_DATA_CHANGES": "goods_amount_to_value"}), ["goods_amount_to_value"])
        self.assertEqual(self.rows()[1], (Decimal("0"), Decimal("5000")))

    def test_startup_uses_the_guard(self):
        import inspect
        from app import main
        src = inspect.getsource(main.on_startup)
        self.assertIn("run_held_back_data_changes(engine)", src)
        self.assertNotIn("goods_amount_to_value(engine)", src)
        self.assertNotIn("drop_dead_settings(engine)", src)


if __name__ == "__main__":
    unittest.main()
