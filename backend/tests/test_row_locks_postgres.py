"""Row locks on models that always join a related row (2026-12-11 bug: "Unable to connect to the server"
when collecting an auction buyer's payment). Auction.committee_member is loaded with lazy="joined", so a
plain `.with_for_update()` became `... LEFT OUTER JOIN committee_members ... FOR UPDATE`, which Postgres
refuses ("FOR UPDATE cannot be applied to the nullable side of an outer join") -> 500 on live. SQLite
ignores FOR UPDATE, so the other tests never saw it. The lock must name its own table: `of=Model`.
Run from backend/:
    python -m unittest discover -s tests -t .
"""
import pathlib
import re
import unittest

from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app import models
from app.models import Auction

APP = pathlib.Path(__file__).resolve().parent.parent / "app"


def joined_models():
    """Every mapped class that has a relationship loaded with a JOIN."""
    out = []
    for mapper in models.Base.registry.mappers:
        if any(rel.lazy == "joined" for rel in mapper.relationships):
            out.append(mapper.class_.__name__)
    return out


class RowLocks(unittest.TestCase):
    def test_auction_is_one_of_them(self):
        self.assertIn("Auction", joined_models())

    def test_no_plain_lock_on_a_joined_model(self):
        bad = []
        for path in APP.rglob("*.py"):
            src = path.read_text(encoding="utf-8")
            for name in joined_models():
                for m in re.finditer(rf"query\({name}\)[^\n]*?\.with_for_update\(([^)]*)\)", src):
                    if f"of={name}" not in m.group(1):
                        line = src[:m.start()].count("\n") + 1
                        bad.append(f"{path.relative_to(APP.parent)}:{line}")
        self.assertEqual(bad, [], "lock only the model's own row: .with_for_update(of=Model)")

    def test_the_lock_names_the_auctions_table_on_postgres(self):
        q = Session().query(Auction).filter(Auction.id == 1).with_for_update(of=Auction)
        sql = str(q.statement.compile(dialect=postgresql.dialect()))
        self.assertIn("FOR UPDATE OF auctions", sql)
        self.assertIsNotNone(inspect(Auction).relationships.get("committee_member"))


if __name__ == "__main__":
    unittest.main()
