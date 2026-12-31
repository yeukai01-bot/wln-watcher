"""python test_portal_hook.py : signed delivery, retries and limits, against a throwaway local server."""
import hashlib, hmac, json, os, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
import briefing, registrants
import portal_hook as ph, prove_it as pi

SECRET = "test-only-secret-0123456789abcdef-xyz"
class R:
    def __init__(s): s.h, s.k, s.l = {}, {}, {}
    def hset(s, key, f, v): s.h.setdefault(key, {})[f] = v; return 1
    def hget(s, key, f): return s.h.get(key, {}).get(f)
    def hdel(s, key, f): s.h.get(key, {}).pop(f, None)
    def hvals(s, key): return list(s.h.get(key, {}).values())
    def incr(s, k): s.k[k] = int(s.k.get(k, 0)) + 1; return s.k[k]
    def expire(s, *a): pass
    def exists(s, k): return k in s.k
    def setex(s, k, t, v): s.k[k] = v
    def get(s, k): return s.k.get(k)
    def delete(s, k): s.k.pop(k, None)
    def set(s, k, v, nx=False, ex=None):
        if nx and k in s.k: return None
        s.k[k] = v; return True
    def lpush(s, k, v): s.l.setdefault(k, []).insert(0, v)
    def ltrim(s, k, a, b): s.l[k] = s.l[k][a:b + 1]
    def lrange(s, k, a, b): return s.l.get(k, [])[a:b + 1]
class Store:
    def __init__(s): s.r = R()

got, reply = [], [200]
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        got.append((dict(s.headers), s.rfile.read(int(s.headers["Content-Length"]))))
        s.send_response(reply[0]); s.send_header("Location", "/elsewhere"); s.end_headers()
    def log_message(s, *a): pass
srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
real, local = requests.post, f"http://127.0.0.1:{srv.server_port}/hook"
def to_local(url, **kw):      # settings must be https, so the test swaps the address at the last moment
    assert url == "https://portal.test/hook"
    return real(local, **kw)
ph.requests.post = to_local
briefing._key = lambda: "k"
class Res: status_code = 201
briefing._brevo = lambda *a, **k: Res()

tg = []
fin = {"id": "a" * 36, "event": "finish", "v": 2, "name": "Ada", "email": "ada@care.co.uk", "optin": False, "src": "linkedin",
       "scores": [1, 0, 0, 1, 2, 1, 2, 1, 1, 0], "role": "Registered Manager", "type": "Homecare", "rating": "Good", "want": 1,
       "tried": [1, 4], "help": 1, "message": "Mrs Smith in room 4"}
def send(st, **kw): return pi.handle(st, {**fin, **kw}, tg.append, portal="prove_it")
def settle(st, n):
    for _ in range(100):
        if len(st.r.l.get(ph.LOG, [])) >= n and ph.BUSY not in st.r.k: return
        time.sleep(.05)
    raise AssertionError("did not settle")
def due(st):                  # move the clock on: everything waiting is due now
    for f, v in list(st.r.h[ph.QUEUE].items()): st.r.hset(ph.QUEUE, f, json.dumps({**json.loads(v), "next": 0}))

# off: nothing sent, nothing kept, alert still goes
os.environ.pop("PORTAL_WEBHOOK_URL", None); os.environ.pop("PORTAL_WEBHOOK_SECRET", None)
st = Store(); assert send(st)[1] == 200 and len(tg) == 1 and "Please check" not in tg[0] and ph.QUEUE not in st.r.h
assert "not connected" in ph.command("portal", st, tg.append)
os.environ["PORTAL_WEBHOOK_SECRET"] = SECRET
os.environ["PORTAL_WEBHOOK_URL"] = "http://portal.test/hook"; assert ph._cfg() is None      # not https
os.environ["PORTAL_WEBHOOK_URL"] = "https://portal.test/hook"

# delivered: right fields, valid signature, queue emptied, no personal details in the log
st, tg[:] = Store(), []
send(st); settle(st, 1)
h, body = got[-1]; d = json.loads(body)
assert set("assessment_type first_name email role organisation score band answers source marketing_consent submitted_at is_test".split()) <= set(d)
assert d["assessment_type"] == "prove_it" and d["score"] == 45 and d["band"] == "45-74" and d["is_test"] is False and d["marketing_consent"] is False
assert len(d["answers"]["scored"]) == 10 and b"Mrs Smith" not in body and "Mrs Smith" in tg[0]
want = "sha256=" + hmac.new(SECRET.encode(), h["X-WLN-Timestamp"].encode() + b"." + body, hashlib.sha256).hexdigest()
assert hmac.compare_digest(want, h["X-WLN-Signature"]) and h["X-WLN-Delivery"] == "a" * 36
assert not st.r.h[ph.QUEUE] and "ada" not in "".join(st.r.l[ph.LOG]).lower() and len(tg) == 1
n = len(got); assert send(st)[0].get("repeat"); time.sleep(.2); assert len(got) == n           # same person pressing twice
pi.handle(st, {**fin, "id": "s" * 36, "event": "start"}, tg.append, portal="prove_it"); time.sleep(.2); assert len(got) == n
send(st, id="t" * 36, email="t@example.com"); settle(st, 2); assert json.loads(got[-1][1])["is_test"] is True
assert [ph.band(x) for x in (0, 40, 45, 70, 75, 100)] == ["0-44", "0-44", "45-74", "45-74", "75-100", "75-100"]

# portal down: waits, then retries, same id each time, delivered when it is back
reply[0] = 503; st, tg[:] = Store(), []
send(st); settle(st, 1); j = json.loads(st.r.hvals(ph.QUEUE)[0]); assert 50 < j["next"] - time.time() <= 60 and len(tg) == 1
n = len(got); ph.flush(st, tg.append); assert len(got) == n                                     # not due yet
due(st); reply[0] = 200; ph.flush(st, tg.append); assert not st.r.h[ph.QUEUE] and got[-1][0]["X-WLN-Delivery"] == "a" * 36

# still down after 8 tries: stops, tells Yeukai once, "portal retry" brings it back
reply[0] = 503; st, tg[:] = Store(), []
send(st); settle(st, 1)
for _ in range(12): due(st); ph.flush(st, tg.append)
assert len(st.r.l[ph.LOG]) == 8 and len(tg) == 2 and "after 8 tries" in tg[1] and "ada" not in tg[1].lower()
assert "0 waiting, 1 stopped" in ph.command("portal", st, tg.append)
reply[0] = 200; assert ph.command("portal retry", st, tg.append) == "Trying 1 again."; settle(st, 9); assert not st.r.h[ph.QUEUE]

# refused, or redirected: stops at the first try and never follows the redirect
for code in (401, 302):
    reply[0] = code; st, tg[:] = Store(), []
    n = len(got); send(st); settle(st, 1); time.sleep(.1); assert len(got) == n + 1 and f"HTTP {code}, after 1 try" in tg[1]

# no reply at all
def down(*a, **k): raise requests.ConnectionError
ph.requests.post = down; st, tg[:] = Store(), []; send(st); settle(st, 1)
assert "no reply" in st.r.l[ph.LOG][0] and len(tg) == 1; ph.requests.post = to_local

# another run holds the lock: the 10-minute check leaves it alone
reply[0] = 200; due(st); st.r.set(ph.BUSY, "other"); n = len(got); ph.flush(st, tg.append); assert len(got) == n; st.r.delete(ph.BUSY)

# made-up test entry
st = Store(); assert "is_test" in ph.command("portal test", st, tg.append); settle(st, 1)
d = json.loads(got[-1][1]); assert d["is_test"] is True and d["email"].endswith("@example.com") and "TEST" in ph.command("portal", st, tg.append)
assert ph.command("queue", st, tg.append) is None
print("ok")
