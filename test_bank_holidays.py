"""Offline checks that nothing is sent on a bank holiday. Run: python test_bank_holidays.py"""
import contextlib, io, os, sys
sys.path.insert(0, ".")
os.environ.pop("REDIS_URL", None)
from datetime import date, datetime

import bank_holidays as b
import followups, followups_send, radar_auto

assert b.for_year(2027) == {date(2027, 1, 1), date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 3),
                            date(2027, 5, 31), date(2027, 8, 30), date(2027, 12, 27), date(2027, 12, 28)}
assert b.for_year(2028) == {date(2028, 1, 3), date(2028, 4, 14), date(2028, 4, 17), date(2028, 5, 1),
                            date(2028, 5, 29), date(2028, 8, 28), date(2028, 12, 25), date(2028, 12, 26)}
assert not b.is_bank_holiday(date(2027, 1, 4))


def boom(*a, **k):
    raise AssertionError("touched on a bank holiday")


class Clock(datetime):
    day = (2027, 1, 1)

    @classmethod
    def now(cls, tz=None):
        return cls(*cls.day, 10, 30, tzinfo=tz)


# The cron job: on a bank holiday it logs, exits 0 and never opens the store, Gmail or Telegram.
followups_send.datetime = Clock
followups_send.Store = followups.tick = radar_auto.tick = followups_send.telegram.send_message = boom
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert followups_send.main() == 0
assert out.getvalue() == "bank holiday, no sends\n", out.getvalue()

# The next working day it runs both jobs as normal.
ran = []
Clock.day = (2027, 1, 4)
followups_send.Store = lambda: None
followups.tick = lambda *a, **k: ran.append("followups")
radar_auto.tick = lambda *a, **k: ran.append("radar")
with contextlib.redirect_stdout(io.StringIO()):
    assert followups_send.main() == 0
assert ran == ["followups", "radar"], ran

# First emails have their own guard, before the store or Gmail is touched.
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert radar_auto.send_emails(None, boom, date(2027, 1, 1), sender=boom, imap_factory=boom) == "bank holiday, no sends"
assert out.getvalue() == "bank holiday, no sends\n"
print("all bank holiday tests passed")
