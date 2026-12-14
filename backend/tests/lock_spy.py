"""Records which tables a piece of code locks with SELECT … FOR UPDATE (QA 2026-12-13, group B).
SQLite ignores the lock, so the tests check that it is ASKED for — on Postgres that is what makes a
second request sent at the same moment wait and then see the first one's outcome."""
from contextlib import contextmanager
from unittest import mock

from sqlalchemy.orm import Query


@contextmanager
def locked_tables():
    seen = []
    orig = Query.with_for_update

    def spy(self, *a, **k):
        seen.append(self.column_descriptions[0]["entity"].__tablename__)
        return orig(self, *a, **k)

    with mock.patch.object(Query, "with_for_update", spy):
        yield seen
