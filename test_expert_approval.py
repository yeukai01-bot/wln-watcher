"""Offline dry run of an Expert Session approval (12 Dec 2026, Blocker 1): slot-first email, text-only
portal step with no links, Stage 3 "3. Approved - awaiting booking", and no second approval for anyone already done."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CLUSTDOC_API_TOKEN"] = "t"
import expert_sessions as es

class FakeRedis:
    def __init__(s): s.h = {}
    def hget(s, k, f): return s.h.get(k, {}).get(f)
    def hset(s, k, f, v): s.h.setdefault(k, {})[f] = v
    def hdel(s, k, f): s.h.get(k, {}).pop(f, None)
    def hexists(s, k, f): return f in s.h.get(k, {})
    def hgetall(s, k): return dict(s.h.get(k, {}))
class Store:
    def __init__(s): s.r = FakeRedis()
class Resp:
    def __init__(s, data, code=200): s._d, s.status_code, s.text = data, code, json.dumps(data)
    def json(s): return s._d

calls, emails = [], []
def fake_cd(method, path, **kw):
    calls.append((method, path, kw.get("json")))
    if path.endswith("/application-items") and method == "GET":
        return Resp({"data": []})
    if path.endswith("/application-items") and method == "POST":
        return Resp({"data": {"id": 9}}, 201)
    if path.startswith("/application-items/"):
        return Resp({"data": {"visible_to_client": True}})
    return Resp({"data": {}})
es._cd = fake_cd
es._email = lambda c, subj, text: emails.append((c.get("email"), subj, text)) or "emailed"
es.add_to_list = lambda c: "added to list (stub)"

st = Store()
app = {"id": 555, "contact": {"firstname": "Test", "lastname": "Guest", "email": "test@example.com"}}
out = es.approve(st, app, items=[{"id": 1, "status": "1", "type": "form"}])
print(out, "\n")

# email
(to, subj, body), = emails
assert subj == "Your Expert Session with the Well-Led Network", subj
assert body.startswith("Thank you for applying to join me on the Well-Led Network Expert Sessions.")
assert "just reply to this email with the date and time that suits you" in body
assert "Thursday at 9:00 AM UK time" in body and body.rstrip().endswith("Looking forward to it.")
assert "https://" not in body, "approval email must carry no booking link"
# portal step
portal = [c for c in calls if c[1].endswith("/application-items") and c[0] == "POST"][0][2]
assert portal["title"] == "Book your Expert Session"
assert "href" not in portal["instructions"] and "http" not in portal["instructions"]
# stage
stage = [c for c in calls if c[0] == "PATCH" and c[1] == "/applications/555"][0][2]
assert stage == {"stage": "3. Approved - awaiting booking"}, stage
# nothing anywhere mentions the old platform or the banned EzyStage routes
blob = (body + json.dumps(calls) + out).lower()
for bad in ("vectera", "shor.by/expert-session", "/meet/", "ezystage.com/well-led-network/book"):
    assert bad not in blob, bad
# already-approved guests are skipped by check(): DONE holds them
assert st.r.hexists(es.DONE, "555")
print("EMAIL SUBJECT:", subj, "\n\nEMAIL BODY:\n" + body + "\n\nPORTAL STEP:", portal["instructions"])
print("\nAPPROVAL DRY RUN PASSED")

# ---- EzyStage booking detection stops the chase
class R2(FakeRedis):
    def __init__(s): super().__init__(); s.kv = {}
    def get(s, k): return s.kv.get(k)
    def set(s, k, v, ex=None, nx=False): s.kv[k] = v; return True
st2 = Store(); st2.r = R2()
os.environ["EZYSTAGE_API_KEY"], os.environ["EZYSTAGE_API_BASE"] = "k", "https://ez.example"
seen = []
def fake_ez(path, **q):
    seen.append(path)
    if path == "/v1/webinars":
        return {"webinars": [
            {"id": "w1", "kind": "live", "isTest": False, "title": "Expert Session: Lisa Brown (SLPN)"},
            {"id": "w2", "kind": "live", "isTest": True, "title": "API Test: Expert Session with Test Guest"},
            {"id": "w3", "kind": "live", "isTest": False, "title": "Well-Led Network Masterclass"}], "nextCursor": None}
    return {"registrations": [{"email": "Guest@Care.co.uk", "status": "registered"}]}
es._ez = fake_ez
tags = []
es._tag = lambda aid, name: tags.append((aid, name))
assert es._is_booked(st2, "701", {"contact": {"email": "guest@care.co.uk"}})            # by registration email
assert es._is_booked(st2, "702", {"contact": {"firstname": "Lisa", "lastname": "Brown", "email": "x@y.z"}})  # by title
assert not es._is_booked(st2, "703", {"contact": {"firstname": "Ann", "lastname": "Lee", "email": "ann@lee.co.uk"}})
assert "/v1/webinars/w2/registrations" not in seen and "/v1/webinars/w3/registrations" not in seen
assert st2.r.hexists(es.BOOKED_APPS, "701") and (701, "Expert Session - Booked") in tags
print("EZYSTAGE BOOKING DETECTION PASSED")

# ---- waiting-list email is slot-first
import expert_brief as eb
w = eb.WAIT_TEXT.format(when="Thu 7 Jan, 9am")
assert "reply to this email" in w and "EzyStage" in w and "https://" not in w and "vectera" not in w.lower()
print("WAITING LIST EMAIL PASSED")
