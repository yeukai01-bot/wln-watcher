"""Offline tests for the 'recorded but not on the podcast' daily check. 24 Dec 2026."""
import os, sys
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["EZYSTAGE_API_KEY"] = "k"
import episode_watch as w
UK = w.UK

class R:
    def __init__(s): s.h, s.kv = {}, {}
    def hset(s, k, f, v): s.h.setdefault(k, {})[f] = v
    def hdel(s, k, f): s.h.get(k, {}).pop(f, None)
    def hgetall(s, k): return dict(s.h.get(k, {}))
    def get(s, k): return s.kv.get(k)
    def set(s, k, v, ex=None, nx=False):
        if nx and k in s.kv: return None
        s.kv[k] = v; return True
class Store:
    def __init__(s): s.r = R()

def web(i, title, start, end, **k):
    return {"id": i, "title": title, "startedAt": start, "startsAt": start, "endedAt": end, "liveMinutes": 31, **k}
LISA = web("l", "Expert Session: Lisa Brown (Supported Living Property Network)", "2026-12-17T09:57:45.000Z", "2026-12-17T10:35:01.000Z")
KEITH = web("k", "Expert Session: Keith Hickson (KH InfoSec)", "2026-12-23T16:55:39.000Z", "2026-12-23T17:49:11.000Z")
TEST = web("t", "Expert Session: Test", "2026-12-12T09:00:00.000Z", None)
FALSE_START = web("f", "Expert Session: Jo Bloggs", "2026-12-18T09:00:00.000Z", "2026-12-18T09:02:00.000Z", liveMinutes=2)
OTHER = web("o", "Who Checks the Checker?", "2026-12-17T20:00:00.000Z", "2026-12-17T20:48:00.000Z")
WEBS, FAIL = [KEITH, LISA, TEST, FALSE_START, OTHER], {}
def ez(path, **q):
    if FAIL.get("ez"): raise RuntimeError("EzyStage said 500")
    return {"webinars": WEBS, "nextCursor": None}
w.es._ez = ez
FEED = [("Is Your Care Service's Data Safe? With Keith Hickson", "Wed, 23 Dec 2026 22:08:46 +0000"),
        ("Find the Cracks, with Paula Cashmore", "Wed, 18 Nov 2026 23:42:25 +0000")]
class Resp:
    def __init__(s, b): s.content = b
    def raise_for_status(s):
        if FAIL.get("feed"): raise RuntimeError("feed 503")
def get(url, timeout=0):
    return Resp(("<rss><channel>" + "".join(f"<item><title>{t}</title><pubDate>{d}</pubDate></item>" for t, d in FEED)
                 + "</channel></rss>").encode())
w.requests.get = get
at = lambda d, h=10: datetime(2026, 12, d, h, 5, tzinfo=UK)

assert w.guest_name(LISA["title"]) == "Lisa Brown" and w.guest_name(OTHER["title"]) == ""
assert w.guest_name("Expert Session: Anne-Marie O'Neil") == "Anne-Marie O'Neil"

st, msgs = Store(), []
assert w.check(st, msgs.append, at(24, 9)) == "not due" and not msgs
assert w.check(st, msgs.append, at(24)) == "asked about 1"
assert "Lisa Brown: recorded Thu 17 Dec, 7 days ago" in msgs[0] and "Keith" not in msgs[0] and "Bloggs" not in msgs[0]
assert w.check(st, msgs.append, at(24, 11)) == "done today" and len(msgs) == 1          # once a day
assert w.check(st, msgs.append, at(25)) == "asked about 1" and len(msgs) == 2           # and again tomorrow
print("ASKS EVERY DAY PASSED")

s2, m2 = Store(), []
WEBS[:] = [KEITH]; FEED_K = FEED.pop(0)
assert w.check(s2, m2.append, at(23, 19)) == "all published" and not m2                 # recording day left alone
assert w.check(s2, m2.append, at(24)) == "asked about 1" and "1 day ago" in m2[0]
FEED.insert(0, FEED_K); WEBS[:] = [KEITH, LISA]
print("RECORDING DAY PASSED")

PAULA = web("p", "Expert Session: Paula Cashmore", "2026-12-20T09:00:00.000Z", "2026-12-20T09:40:00.000Z")
WEBS.append(PAULA)                                                                      # old episode must not hide a new session
assert w.check(Store(), m2.append, at(24)) == "asked about 2" and "Paula Cashmore" in m2[-1]
WEBS.remove(PAULA); print("RETURNING GUEST PASSED")

s3, m3 = Store(), []
for k in ("ez", "feed"):
    FAIL[k] = 1
    assert w.check(s3, m3.append, at(24)).startswith("failed") and not m3               # no false alarm
    FAIL.clear()
FAIL["feed"] = 1; w.check(s3, m3.append, at(24, 17)); w.check(s3, m3.append, at(24, 18)); FAIL.clear()
assert len(m3) == 1 and "couldn't check" in m3[0]                                       # but not silent, and only once
assert w.check(s3, m3.append, at(24, 19)) == "asked about 1"                            # still recovers the same day
print("OUTAGE PASSED")

assert "Lisa Brown (Thu 17 Dec): NOT on the podcast" in w.handle("Episodes", st)
assert "won't ask" in w.handle("episode skip Lisa Brown", st) and w.check(st, msgs.append, at(26)) == "all published"
assert "every day" in w.handle("episode restart lisa brown", st) and w.check(st, msgs.append, at(27)) == "asked about 1"
assert "can't find" in w.handle("episode skip nobody", st) and w.handle("recorded 123", st) is None
FEED.insert(0, ("How to Find Supported Living Property, with Lisa Brown", "Mon, 28 Dec 2026 09:00:00 +0000"))
assert w.check(st, msgs.append, at(28)) == "all published"                              # stops by itself once live
print("COMMANDS AND STOP PASSED\nALL PASSED")
