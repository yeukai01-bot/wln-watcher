import os, sys, tempfile, time, subprocess
from pathlib import Path
from datetime import datetime, date, timedelta

tmp = tempfile.TemporaryDirectory()
os.environ.pop("REDIS_URL", None)
os.environ["STATE_FILE"] = str(Path(tmp.name) / "state.json")
os.environ["GMAIL_APP_PASSWORD"] = "test"
sys.path.insert(0, os.getcwd())
def no_network(*a, **k):
    raise AssertionError("network access is forbidden in this test")
import socket
socket.socket.connect = no_network

import followups as f
import radar_auto
import send_log
import holds
from store import Store

logs = Path(tmp.name) / "logs"
logs.mkdir()
send_log.LOCAL = logs
f.time.sleep = lambda *_: None
st = Store()
today = date(2027, 1, 4)
first = int(datetime(2026, 12, 20, 10, tzinfo=f.UK).timestamp())

class M:
    def logout(self): pass
    def search(self, *a): return "OK", [b""]

gmail_extra = {}
def search(m, raw):
    for e, count in gmail_extra.items():
        if f"to:{e} " in raw and raw.startswith("in:sent"):
            if "week after" in raw and count >= 1: return [b"1"]
            if "One quick thing" in raw and count >= 2: return [b"2"]
    return []
f._search = search

def person(e, steps=None):
    s = {"email": e, "first_sent": first, "name": "Test Person", "service": "Test Care",
         "report_date": "2026-12-20", "orig_subject": "Your CQC report", "steps": steps or {}}
    f.put_state(st, s)
    return s

sent = []
def sender(s, body):
    sent.append(s["email"])
    return "<test@example.com>"

items = [
 ("zero@example.com", {}, "fu1"),
 ("one@example.com", {"fu1": first + 86400}, "fu2"),
 ("three@example.com", {}, "fu3"),
 ("four@example.com", {"fu1": first}, "fu4"),
 ("capped@example.com", {"fu1": first, "fu2": first + 2}, "fu1"),
 ("gmail@example.com", {}, "fu1"),
 ("one@example.com", None, "fu2"),
]
batch = {"date": today.isoformat(), "sent_done": False, "items": []}
for n, (e, steps, step) in enumerate(items, 1):
    if steps is not None: person(e, steps)
    batch["items"].append({"email": e, "step": step, "code": f"F{n}"})
gmail_extra["gmail@example.com"] = 2
f._set(st, f.BATCH, batch)
print(f.send_batch(st, lambda _: None, today, imap_factory=M, sender=sender))
assert sent == ["zero@example.com", "one@example.com"], sent
assert not f._batch_pending(f._get(st, f.BATCH, {}))
assert f.next_step(f.states(st)["one@example.com"], today + timedelta(days=30)) is None
assert f.build("fu3", f.states(st)["zero@example.com"], today) is None
assert f.build("fu4", f.states(st)["zero@example.com"], today) is None

sent.clear()
person("oldtwo@example.com", {"fu1": first, "fu2": first + 1})
person("oldok@example.com")
person("oldgmail@example.com")
gmail_extra["oldgmail@example.com"] = 2
f._set(st, f.OLDER, {"approved": True, "queue": ["oldtwo@example.com", "oldgmail@example.com", "oldok@example.com"], "done": []})
f.send_older(st, lambda _: None, today, imap_factory=M, sender=sender)
assert sent == ["oldok@example.com"], sent

p = dict(id="p1", email="first@example.com", can_email=True, subject="A free review", body="Body",
         status="drafted", radar_date=today.isoformat(), location_name="First Care")
st.put_prospect(p)
import types
review = types.ModuleType('review')
sys.modules['review'] = review
review.add_check = lambda b: b
radar_auto.send_emails(st, lambda _: None, today, sender=lambda p: "<first@example.com>",
                       imap_factory=M, hold_loader=lambda m: ({}, 0), enforcement_check=lambda p: "")
es = send_log.entries(st)
assert [e["step"] for e in es] == ["fu1", "fu2", "old", "first"], es
lines = [line for path in logs.glob("*.md") for line in path.read_text().splitlines()]
assert len(lines) == 4, lines

# Failed sends must not be logged.
person("fail@example.com")
f._set(st, f.BATCH, {"date": today.isoformat(), "items": [{"email":"fail@example.com","step":"fu1","code":"F1"}]})
def fail(s, body): raise RuntimeError("failed")
f.send_batch(st, lambda _: None, today, imap_factory=M, sender=fail)
assert len(send_log.entries(st)) == 4

class R:
    def __init__(self): self.v = []
    def rpush(self, k, v): self.v.append(v)
    def lrange(self, k, a, b): return self.v
class RS:
    r = R()
assert send_log.record(RS(), "redis@example.com", "Subject", "fu1", "<redis@example.com>")
assert len(send_log.entries(RS())) == 1
print("all follow-up limit and logging tests passed")
tmp.cleanup()
