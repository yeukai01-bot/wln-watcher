"""Offline: an approved article can be kept back until a date, shown and released, and Expert Session posts are
saved as drafts when the AdaptlyPost key may not schedule (23 Dec 2026, Keith Hickson)."""
import json, os, sys, tempfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
os.environ["STATE_FILE"] = os.path.join(tempfile.mkdtemp(), "s.json")
os.environ.pop("REDIS_URL", None)
os.environ["APPROVALS_KEY"] = "k"
os.environ["TELEGRAM_CHAT_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import web, main, expert_promo as ep

sent = []
web.telegram.send_message = lambda m, *a, **k: sent.append(m)
UK = ZoneInfo("Europe/London")
old = (datetime.now(UK) - timedelta(days=1)).strftime("%Y-%m-%d")
web.store.put_approval({"number": 940, "headline": "Keith write-up", "date": old, "status": "approved",
                        "draft": "para one\n" * 900, "expert_app_id": 1})
web.store.put_approval({"number": 2, "headline": "Other", "date": old, "status": "approved", "draft": "x"})
c = web.app.test_client()
live = lambda: [a["number"] for a in c.get("/approvals?key=k").get_json()]
assert sorted(live()) == [2, 940]
d = datetime.now(UK) + timedelta(days=16)
r = web.handle_text(f"Later 940 {d.day} {d:%b}")
assert r.startswith("Held until"), r
assert live() == [2], live()
assert "held until" in web.handle_text("queue")
main.telegram.send_message = lambda m, *a, **k: sent.append(m)
main.backlog_notice()
assert "Other" in sent[-1] and "Keith" not in sent[-1]
sent.clear()
last = web.handle_text("show 940")
assert "".join((x + "\n") for x in sent + [last]).count("para one") == 900
assert "couldn't read" in web.handle_text("later 940 soonish")
assert "couldn't read" in web.handle_text("later 940 31 feb")
assert "No approved topic" in web.handle_text("later 77 8 jan")
a = [x for x in web.store.approvals("approved") if x["number"] == 940][0]
a["not_before"] = datetime.now(UK).strftime("%Y-%m-%d"); web.store.put_approval(a)
assert 940 in live()                       # goes out by itself on the day
web.handle_text(f"later 940 {d.day} {d:%B} {d.year}"); assert 940 not in live()
web.handle_text("now 940"); assert 940 in live()

class R:
    def __init__(s, code, t=""): s.status_code, s.text = code, t
calls = []
def contributor(m, p, json=None):
    calls.append(json)
    return R(201) if json.get("saveAsDraft") else R(403, '{"requiredPermission":"posts.schedule"}')
ep._ad = contributor
T = {k: "x" for k in ("linkedin_me", "linkedin_page", "facebook", "instagram", "threads")}
out = ep._schedule(T, "", "u", "alt", datetime.now(UK))
assert len(out) == 2 and all("SAVED AS A DRAFT" in o for o in out), out
assert len(calls) == 4 and calls[1]["scheduledAt"]
calls.clear(); ep._ad = lambda m, p, json=None: calls.append(json) or R(201)
assert all(": scheduled" in o for o in ep._schedule(T, "", "u", "alt", datetime.now(UK))) and len(calls) == 2
ep._ad = lambda m, p, json=None: R(500, "boom")
assert all("NOT scheduled" in o for o in ep._schedule(T, "", "u", "alt", datetime.now(UK)))
for w in ("Home Angels", "Support Horizons", "PLS", "MT Supported"):
    assert w not in ep.COPY_SYSTEM
print("all passed")
