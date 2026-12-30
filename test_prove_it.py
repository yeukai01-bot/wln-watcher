"""python test_prove_it.py : lead handling for the free assessment, with no network calls."""
import json
import prove_it as p
import briefing, registrants

class R:                                   # the few Redis calls the module uses
    def __init__(s): s.h, s.k = {}, {}
    def hset(s, key, f, v): s.h.setdefault(key, {})[f] = v; return 1
    def hvals(s, key): return list(s.h.get(key, {}).values())
    def incr(s, k): s.k[k] = int(s.k.get(k, 0)) + 1; return s.k[k]
    def expire(s, *a): pass
    def exists(s, k): return k in s.k
    def setex(s, k, t, v): s.k[k] = v
    def get(s, k): return s.k.get(k)
    def set(s, k, v): s.k[k] = v
class Store: r = R()
class Res:
    status_code = 201; text = ""
    def __init__(s, j=None): s.j = j or {"id": 5}
    def json(s): return s.j
    def raise_for_status(s): pass
mails, contacts, tg, docs = [], [], [], []
briefing._key = lambda: "k"
briefing._brevo = lambda m, path, b=None: mails.append(b) or Res()
def rb(m, path, b=None):
    if path == "/contacts": contacts.append(b)
    return Res({"lists": [{"id": 9, "name": "Assessment Leads"}]}) if path.startswith("/contacts/lists") else Res()
registrants._brevo = rb
st = Store()
base = {"id": "a" * 36, "event": "start", "name": "Ada", "email": "ada@care.co.uk", "optin": True, "src": "signature"}
fin = {**base, "v": 2, "event": "finish", "scores": [1, 0, 0, 1, 2, 1, 2, 1, 1, 0], "role": "Registered Manager", "type": "Homecare",
       "rating": "Requires Improvement", "want": 1, "tried": [1, 4], "help": 2, "message": "=HELP <b>us</b>"}
assert p.handle(st, base, tg.append)[1] == 200 and not tg
assert p.handle(st, fin, tg.append) == ({"ok": True}, 200)
assert "PRIORITY: New assessment, 45 out of 100" in tg[0] and "10. Would standards slip" in tg[0] and "3. Do the same issues keep coming back in your audits?\n   Yes, or not sure" in tg[0] and "Came from: signature" in tg[0]
assert "&lt;b&gt;" in mails[0]["htmlContent"] and mails[0]["replyTo"]["email"] == "ada@care.co.uk"
assert contacts[0]["listIds"] == [9]
assert p.handle(st, fin, tg.append)[0].get("repeat") and len(tg) == 1
p.handle(st, {**fin, "id": "b" * 36, "optin": False}, tg.append); assert len(contacts) == 1 and len(tg) == 2
t = p.handle(st, {**fin, "id": "c" * 36, "email": "t@example.com"}, tg.append); assert tg[-1].startswith("TEST: ") and t[0]["detail"]["brevo"].startswith("skipped")
p.handle(st, {**fin, "id": "e" * 36, "role": "Deputy or senior"}, tg.append); assert "Share with their director" in tg[-1] and "PRIORITY" not in tg[-1]
p.handle(st, {**fin, "id": "f" * 36, "v": 1}, tg.append); assert "3. Do you check that completed actions actually worked?\n   No, or not sure" in tg[-1]
g = {**fin, "rating": "Good", "help": 1, "due": 0}
p.handle(st, {**g, "id": "g" * 36, "email": "t2@example.com"}, tg.append); assert "Inspection Readiness Sprint" in tg[-1] and "PRIORITY" in tg[-1] and "next three months: Yes" in tg[-1]
p.handle(st, {**g, "id": "h" * 36, "email": "t3@example.com", "due": 1}, tg.append); assert "Well-Led Inner Circle" in tg[-1]
p.handle(st, {**g, "id": "i" * 36, "email": "t4@example.com", "help": 0}, tg.append); assert "Well-Led Inner Circle" in tg[-1]
for bad in ({**fin, "scores": [9] * 10}, {**fin, "scores": [1]}, {**fin, "email": "x"}, {**fin, "website": "spam"}, None, [], {**fin, "id": "1"}):
    assert p.handle(st, bad, tg.append)[1] == 400
def boom(*a): raise RuntimeError
briefing._brevo = boom
assert p.handle(st, {**fin, "id": "d" * 36}, tg.append)[1] == 200 and "Please check: email failed" in tg[-1]
assert "2 started" not in p.command("assessments", st, None) and "5 finished" in p.command("assessments", st, None)
p.command("assessments csv", st, lambda *a: docs.append(a)); assert "'=HELP" in docs[0][1]
assert p.command("queue", st, None) is None
print("ok")
