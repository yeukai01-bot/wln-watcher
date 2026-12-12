"""Offline tests for 'guest date 123 Thu 7 Jan 9am' (EzyStage webinar + registration) and the webinar watch
(ended -> stage 4, cancelled -> reminders restart + waiting list emailed). 12 Dec 2026."""
import json, os, sys
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CLUSTDOC_API_TOKEN"] = "t"
os.environ["EZYSTAGE_API_KEY"] = "k"
import expert_sessions as es
import expert_brief as eb
UK = es.UK

# ---- date parsing
now = datetime(2026, 12, 12, 15, 0, tzinfo=UK)
assert es.parse_slot("thu 7 jan 9am", now) == datetime(2027, 1, 7, 9, 0, tzinfo=UK)
assert es.parse_slot("Thursday 7th January 2027 9:30am", now) == datetime(2027, 1, 7, 9, 30, tzinfo=UK)
assert es.parse_slot("17 dec 17:00", now) == datetime(2026, 12, 17, 17, 0, tzinfo=UK)
assert es.parse_slot("thu 17 dec 12pm", now).hour == 12 and es.parse_slot("thu 17 dec 12am", now).hour == 0
for bad, why in (("fri 7 jan 9am", "is a Thursday"), ("7 jan", "couldn't read"), ("31 feb 9am", "doesn't exist"),
                 ("7 jan 13pm", "doesn't look right"), ("1 dec 2026 9am", "past")):
    try:
        es.parse_slot(bad, now); raise AssertionError(bad)
    except ValueError as e:
        assert why in str(e), (bad, e)
print("DATE PARSING PASSED")

class R:
    def __init__(s): s.h, s.kv = {}, {}
    def hget(s, k, f): return s.h.get(k, {}).get(f)
    def hset(s, k, f, v): s.h.setdefault(k, {})[f] = v
    def hdel(s, k, f): s.h.get(k, {}).pop(f, None)
    def hexists(s, k, f): return f in s.h.get(k, {})
    def hgetall(s, k): return dict(s.h.get(k, {}))
    def get(s, k): return s.kv.get(k)
    def set(s, k, v, ex=None, nx=False): s.kv[k] = v; return True
    def delete(s, k): s.kv.pop(k, None)
class Store:
    def __init__(s): s.r = R()
class Resp:
    def __init__(s, data, code=200): s._d, s.status_code, s.text = data, code, json.dumps(data)
    def json(s): return s._d
    def raise_for_status(s): pass

cd_calls, ez_calls, tags, emails, msgs = [], [], [], [], []
APP = {"id": 777, "contact": {"firstname": "Lisa", "lastname": "Brown", "email": "lisa@slpn.co.uk"}}
def fake_cd(method, path, **kw):
    cd_calls.append((method, path, kw.get("json")))
    if method == "GET" and path == "/applications/777": return Resp({"data": APP})
    if method == "GET" and path.endswith("/application-items"):
        return Resp({"data": [{"title": "About you", "content": [{"label": "Business name", "value": "SLPN"}]},
                              {"id": 55, "title": "Book your Expert Session", "status": "1"}]})
    return Resp({"data": {}})
WEB = {"status": "scheduled", "endedAt": None}
def fake_ez(path, method="GET", body=None, **q):
    ez_calls.append((method, path, body))
    if method == "POST" and path == "/v1/webinars": return {"webinar": {"id": "wX"}}
    if path == "/v1/webinars/wX/tickets": return {"tickets": [{"id": "tk1", "kind": "free"}]}
    if path == "/v1/webinars/wX" and method == "GET":
        if WEB.get("gone"): raise RuntimeError("EzyStage GET /v1/webinars/wX said 404: not found")
        return {"id": "wX", **WEB}
    return {}
es._cd, es._ez = fake_cd, fake_ez
es._tag = lambda aid, name: tags.append((aid, name))
es._email = lambda c, subj, text: emails.append((c.get("email"), subj, text)) or "emailed"

st = Store()
out = es.handle("guest date 777 Thu 7 Jan 9am", st)
print(out, "\n")
create = [c for c in ez_calls if c[:2] == ("POST", "/v1/webinars")][0][2]
assert create["kind"] == "live" and create["quality"] == "1080p" and create["startsLocal"].endswith("-01-07T09:00")
assert create["timezone"] == "Europe/London" and create["showOnChannel"] is False and create["announceFollowers"] is False
assert create["title"] == "Expert Session: Lisa Brown (SLPN)", create["title"]
for h in create["page"]["hosts"]:   # EzyStage 422s without these (live test 12 Dec)
    assert {"name", "bio", "photo", "userId"} <= set(h) and h["bio"] is not None, h
assert ("POST", "/v1/webinars/wX/publish", {"notify": False}) in ez_calls
reg = [c for c in ez_calls if c[1] == "/v1/webinars/wX/registrations"][0][2]
assert reg["ticketId"] == "tk1" and reg["email"] == "lisa@slpn.co.uk"
assert st.r.hexists(es.BOOKED_APPS, "777") and (777, "Expert Session - Booked") in tags and not emails
assert "already has" in es.handle("guest date 777 Thu 14 Jan 9am", st)          # no double booking
assert "is a Thursday" in es.handle("guest date 777 Fri 7 Jan 9am", st)
assert ("POST", "/application-items/55/approve", None) in cd_calls and "booking step ticked" in out
print("GUEST DATE PASSED")

# ---- still scheduled: nothing happens
send = msgs.append
assert es.watch_webinars(st, send) == [] and not msgs

# ---- ended -> stage 4 + Telegram prompt
WEB.update(status="ended", endedAt="2027-01-07T09:47:00Z")
assert es.watch_webinars(st, send) == ["ended wX"]
assert ("PATCH", "/applications/777", {"stage": "4. Session recorded"}) in cd_calls and "recorded 777" in msgs[-1]
assert es.watch_webinars(st, send) == []                                           # only once
print("ENDED PASSED")

# ---- cancelled (deleted) -> unbooked, reminders restart, waiting list emailed
st.r.hdel(es.EZ_WEBINARS, "wX"); st.r.hdel(es.BOOKED_APPS, "777")
es.handle("guest date 777 Thu 14 Jan 9am", st)
WEB.clear(); WEB["gone"] = True
st.r.hset(eb.WAITLIST, "888", "2026-12-01")
APPS2 = {"888": {"id": 888, "contact": {"firstname": "Ann", "email": "ann@care.co.uk"}}}
base_cd = es._cd
es._cd = lambda m, p, **kw: Resp({"data": APPS2["888"]}) if p == "/applications/888" else base_cd(m, p, **kw)
assert es.watch_webinars(st, send) == ["deleted wX"]
assert not st.r.hexists(es.BOOKED_APPS, "777") and json.loads(st.r.hget(es.CHASE, "777")) == {"n": 0}
assert ("PATCH", "/applications/777", {"stage": "3. Approved - awaiting booking"}) in cd_calls
assert emails and emails[-1][0] == "ann@care.co.uk" and "reply to this email" in emails[-1][2]
assert "Emailed 1 of 1" in msgs[-1]
print("CANCELLED PASSED")

# ---- Guest Brief + 7am reminder for any upcoming "Expert Session:" webinar (hand-made one, like Lisa's)
import types
sys.modules["telegram_io"] = types.SimpleNamespace(send_document=lambda *a, **k: None)
eb.write_brief = lambda b: f"GUEST BRIEF: {b['name']} | app {b.get('app_id')} | " + \
    "; ".join(f"{a['label']}={a['value']}" for a in b.get("booking_answers") or [])
st3 = Store(); msgs3 = []; send3 = msgs3.append
st3.r.hset(es.DONE, "777", "approved 1 Dec 10:00")
es._cd = fake_cd
LIST = {"webinars": [
    {"id": "wL", "kind": "live", "isTest": False, "endedAt": None, "startsAt": "2026-12-17T10:00:00.000Z",
     "title": "Expert Session: Lisa Brown (Supported Living Property Network)"},
    {"id": "wT", "kind": "live", "isTest": True, "endedAt": None, "startsAt": "2026-12-24T09:00:00.000Z",
     "title": "Expert Session: Test"},
    {"id": "wM", "kind": "live", "isTest": False, "endedAt": None, "startsAt": "2026-12-17T20:00:00.000Z",
     "title": "Well-Led Network Masterclass"}], "nextCursor": None}
REGS = {"wL": []}
def fake_ez2(path, method="GET", body=None, **q):
    if path == "/v1/webinars": return LIST
    if path.endswith("/registrations"): return {"registrations": REGS.get(path.split("/")[3], [])}
    raise AssertionError(path)
es._ez = fake_ez2

sat = datetime(2026, 12, 12, 16, 0, tzinfo=UK)
assert eb.ez_check(st3, send3, sat) == ["ez found wL"]
assert "Expert Session found in EzyStage" in msgs3[-1] and "Lisa Brown" in msgs3[-1] and "No guest registered" in msgs3[-1]
assert st3.r.hexists(es.EZ_WEBINARS, "wL")              # handed to the ended/cancelled watch (matched by name)
assert not st3.r.hexists(eb.BOOKED, "ez:wT") and not st3.r.hexists(eb.BOOKED, "ez:wM")
n = len(msgs3)
REGS["wL"] = [{"name": "Lisa Brown", "email": "lisa@slpn.co.uk", "status": "registered"}]
assert eb.ez_check(st3, send3, datetime(2026, 12, 15, 15, 59, tzinfo=UK)) == [] and len(msgs3) == n  # Tue 3:59pm
assert json.loads(st3.r.hget(eb.BOOKED, "ez:wL"))["email"] == "lisa@slpn.co.uk"
assert eb.ez_check(st3, send3, datetime(2026, 12, 15, 16, 5, tzinfo=UK)) == ["ez brief wL"]       # Tue 4:05pm
assert msgs3[-1].startswith("GUEST BRIEF: Lisa Brown | app 777") and "Supported Living Property Network" in msgs3[-1]
assert eb.ez_check(st3, send3, datetime(2026, 12, 16, 12, 0, tzinfo=UK)) == []                    # sent once
assert eb.ez_check(st3, send3, datetime(2026, 12, 17, 6, 50, tzinfo=UK)) == []                    # before 7am
assert eb.ez_check(st3, send3, datetime(2026, 12, 17, 7, 5, tzinfo=UK)) == ["ez today wL"]
assert any("Today at 10:00am: Expert Session with Lisa Brown on EzyStage" in m for m in msgs3) and "recorded 777" in msgs3[-2]
assert eb.ez_check(st3, send3, datetime(2026, 12, 17, 8, 0, tzinfo=UK)) == []
# moved, then gone from the list
LIST["webinars"][0]["startsAt"] = "2026-12-18T10:00:00.000Z"
assert eb.ez_check(st3, send3, datetime(2026, 12, 17, 8, 30, tzinfo=UK)) == ["ez moved wL", "ez brief wL"] and any("moved in EzyStage" in m for m in msgs3[-2:])
LIST["webinars"] = LIST["webinars"][1:]
eb.ez_check(st3, send3, datetime(2026, 12, 17, 9, 0, tzinfo=UK))
assert not st3.r.hexists(eb.BOOKED, "ez:wL")
print("EZYSTAGE GUEST BRIEF AND REMINDER PASSED")

# ---- a calendar booking at the same time owns the brief (Lisa Brown, 12 Dec 2026: alerted twice)
st4 = Store(); msgs4 = []
st4.r.hset(eb.BOOKED, "cal-uid-1", json.dumps({"start": "2026-12-17T10:00:00+00:00", "name": "Lisa Brown",
                                               "email": "lisa@slpn.co.uk", "app_id": 777}))
LIST["webinars"] = [{"id": "wL2", "kind": "live", "isTest": False, "endedAt": None,
                     "startsAt": "2026-12-17T10:00:00.000Z", "title": "Expert Session: Lisa Brown (SLPN)"}]
out = eb.ez_check(st4, msgs4.append, datetime(2026, 12, 15, 16, 5, tzinfo=UK))
assert out == ["ez found wL2 (calendar has it)"] and not msgs4, (out, msgs4)
assert eb.ez_check(st4, msgs4.append, datetime(2026, 12, 17, 7, 5, tzinfo=UK)) == [] and not msgs4
# an existing ez entry (found before the fix) is handed over to the calendar on the next run
st5 = Store(); m5 = []
st5.r.hset(eb.BOOKED, "ez:wL2", json.dumps({"start": "2026-12-17T10:00:00+00:00", "name": "Lisa Brown", "email": ""}))
st5.r.hset(eb.BOOKED, "cal-uid-1", json.dumps({"start": "2026-12-17T10:00:00+00:00", "name": "Lisa Brown", "email": "x"}))
assert eb.ez_check(st5, m5.append, datetime(2026, 12, 15, 16, 5, tzinfo=UK)) == ["ez wL2 handed to calendar"] and not m5
print("NO DOUBLE BRIEF PASSED")
