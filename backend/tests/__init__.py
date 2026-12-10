"""Test package setup.

Auction results (2026-12-10): a result can be recorded only once the auction has begun — not today
before its start time. The tests create auctions for later today (an auction today must start later
than now) and then record their results straight away, so by default the result check reads the clock
as 11:59:59 PM IST today. Tests of the rule itself patch `app.routers.misc._result_clock` themselves.
"""
import os
from datetime import datetime, time
from unittest import mock

# Never start the background jobs from a test (they would use the real database).
os.environ.setdefault("AUTO_PERFORM", "off")
os.environ.setdefault("FESTIVAL_EXPIRY", "off")

from app.helpers import ist_today

mock.patch("app.routers.misc._result_clock",
           side_effect=lambda: datetime.combine(ist_today(), time(23, 59, 59))).start()
