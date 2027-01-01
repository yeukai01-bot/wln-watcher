"""Offline checks that nothing is sent on a bank holiday. Run: python test_bank_holidays.py"""
import contextlib, io, os, sys
sys.path.insert(0, ".")
os.environ.pop("REDIS_URL", None)
from datetime import date, datetime

import bank_holidays as b
import followups, followups_send, radar_auto

real_tick = followups.tick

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

# Good Friday, 26 March 2027: a lead found that day still gets its first email after Easter.
def lead(day):
    return {"can_email": True, "email": "a@example.com", "body": "B", "subject": "S", "status": "drafted",
            "radar_date": day.isoformat()}


def ok(found, today):
    return radar_auto.eligible(lead(found), set(), today)


assert radar_auto.RECENT_DAYS == 3
good_friday, tuesday = date(2027, 3, 26), date(2027, 3, 30)
assert b.is_bank_holiday(good_friday) and b.is_bank_holiday(date(2027, 3, 29))
assert b.working_days_since(good_friday, tuesday) == 1
assert ok(good_friday, tuesday) and ok(good_friday, date(2027, 4, 1))
assert not ok(good_friday, date(2027, 4, 2))                                       # fourth working day
assert ok(date(2027, 1, 1), date(2027, 1, 4))                                      # New Year's Day to Monday
assert ok(date(2027, 2, 5), date(2027, 2, 10)) and not ok(date(2027, 2, 5), date(2027, 2, 11))   # a plain weekend


# The 08:30 message on Good Friday: said once, nothing planned or sent, and the list is rebuilt on Tuesday.
class MemStore:
    r = None
    d: dict = {}

    def _load(self): return self.d
    def _save(self, d): self.d = d


st, msgs, planned = MemStore(), [], []
followups.enabled = lambda: True
followups.plan = boom
at = lambda d, h, m: datetime(d.year, d.month, d.day, h, m, tzinfo=followups.UK)
assert real_tick(st, msgs.append, at(good_friday, 8, 15), can_send=False) != "bank holiday, no sends" and not msgs
assert real_tick(st, msgs.append, at(good_friday, 8, 30), can_send=False) == "bank holiday, no sends"
for h in (9, 10, 11):
    real_tick(st, msgs.append, at(good_friday, h, 45), can_send=True)
assert msgs == ["Bank holiday: no radar emails are being sent today. Any that are due will be checked on the next working day."], msgs
followups.plan = lambda store, today: planned.append(today) or []
real_tick(st, msgs.append, at(tuesday, 8, 30), can_send=False)
assert planned == [tuesday] and len(msgs) == 1

# The early morning radar line says when the first emails really go.
made = [{"code": "P1", "can_email": True}]
note = radar_auto.morning_note(made, good_friday)
assert "P1 go out by email automatically from your Gmail from the next working day at 9:30" in note and "this morning" not in note, note
note = radar_auto.morning_note(made, tuesday)
assert "from 9:30 this morning" in note and "next working day" not in note, note
print("all bank holiday tests passed")
