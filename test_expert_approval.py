"""Offline dry run of an Expert Session approval (12 Dec 2026, Blocker 1): slot-first email, text-only
portal step with no links, Stage 3 "Approved, awaiting booking", and no second approval for anyone already done."""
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
assert "Reply to this email with your preferred date and time" in body
assert "Thursday at 9:00 AM UK time" in body and "personal EzyStage webinar joining link" in body
assert "https://" not in body, "approval email must carry no booking link"
# portal step
portal = [c for c in calls if c[1].endswith("/application-items") and c[0] == "POST"][0][2]
assert portal["title"] == "Book your Expert Session"
assert "href" not in portal["instructions"] and "http" not in portal["instructions"]
# stage
stage = [c for c in calls if c[0] == "PATCH" and c[1] == "/applications/555"][0][2]
assert stage == {"stage": "3. Approved, awaiting booking"}, stage
# nothing anywhere mentions the old platform or the banned EzyStage routes
blob = (body + json.dumps(calls) + out).lower()
for bad in ("vectera", "shor.by/expert-session", "/meet/", "ezystage.com/well-led-network/book"):
    assert bad not in blob, bad
# already-approved guests are skipped by check(): DONE holds them
assert st.r.hexists(es.DONE, "555")
print("EMAIL SUBJECT:", subj, "\n\nEMAIL BODY:\n" + body + "\n\nPORTAL STEP:", portal["instructions"])
print("\nAPPROVAL DRY RUN PASSED")
