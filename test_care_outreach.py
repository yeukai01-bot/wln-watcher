"""python test_care_outreach.py : family emails, provider enquiries and the round-up, with no network calls."""
import contextlib, io, json, os
os.environ["APPROVALS_KEY"] = "k"
with contextlib.redirect_stdout(io.StringIO()):
    import test_prove_it as t0
import briefing, more_checks as m, care_outreach as c
from datetime import datetime
R = t0.R
R.hdel = lambda s, k, f: s.h[k].pop(f, None)
R.hgetall = lambda s, k: dict(s.h.get(k, {}))
def hincrby(s, k, f, n): s.h.setdefault(k, {}); s.h[k][f] = int(s.h[k].get(f, 0)) + n
R.hincrby = hincrby
mails, tg = [], []
def brevo(a, b, body=None):
    mails.append((a, b, body)); return t0.Res({"messageId": "<x@y>"})
briefing._brevo = brevo
st = t0.Store(); st.r = R()
f = {"id": "f" * 36, "name": "Jo", "contact": "jo@family.co.uk", "consent": True, "share": True, "who": 0, "going": [0], "soon": 1, "amount": 1, "where": 0, "pay": 3, "town": "Oxford", "fit": "visit"}
to = lambda i: mails[i][2]["to"][0]["email"]
# off: copy to the Care Finder mailbox only, no alert, nothing to the family
assert m.handle_family(st, f, tg.append) == ({"ok": True}, 200) and len(mails) == 1 and to(0) == c.MAILBOX and not tg
assert c.roundup(st, tg.append, datetime(2026, 12, 31, 8, 0)) == "waiting" and c.roundup(st, tg.append, datetime(2026, 12, 31, 8, 40)) == "sent 1" and "1 new family" in tg[-1]
assert c.roundup(st, tg.append, datetime(2026, 12, 31, 9)) == "done" and c.roundup(st, tg.append, datetime(2027, 1, 1, 9)) == "none"
assert "ON" in c.command("family emails on", st)
mails.clear(); tg.clear()
# same person again within a day: kept, but silent
m.handle_family(st, {**f, "id": "a" * 36}, tg.append); assert not mails and not tg
g = {**f, "id": "b" * 36, "contact": "bo@family.co.uk"}
m.handle_family(st, g, tg.append); assert [to(i) for i in range(3)] == [c.MAILBOX, "bo@family.co.uk", "bo@family.co.uk"]
assert "scheduledAt" not in mails[1][2] and "T10:00:00" in mails[2][2]["scheduledAt"] and "/family-care/yes/" + "b" * 36 in mails[1][2]["htmlContent"]
# providers: only Good or Outstanding, right town and type, three at most, longest wait first
for n, town, kind, rate in (("A", "Oxford", "home care", "Good"), ("B", "Oxford", "home care", "Outstanding"), ("C", "Oxford, Witney", "home care", "Good"), ("D", "Oxford", "home care", "Good"),
                            ("E", "Oxford", "home care", "Requires Improvement"), ("F", "Witney", "home care", "Good"), ("G", "Oxford", "live-in", "Good")):
    assert c.command(f"provider add {n} | {n}@care.co.uk | {town} | {kind} | {rate}", st).startswith("Added")
assert "Not added" in c.command("provider add Z | z@care.co.uk | Paris | home care | Good", st)
mails.clear(); tg.clear()
assert c.confirm(st, "b" * 36, "wrong", tg.append) is None and not mails
assert "3 local services" in c.confirm(st, "b" * 36, c.token("b" * 36), tg.append) and [to(i) for i in range(3)] == ["a@care.co.uk", "b@care.co.uk", "c@care.co.uk"]
assert mails[0][2]["replyTo"]["email"] == "bo@family.co.uk" and "hard" not in mails[0][2]["htmlContent"] and "getting harder" not in mails[0][2]["htmlContent"]
assert "already" in c.confirm(st, "b" * 36, c.token("b" * 36), tg.append) and len(mails) == 3
assert c.matches(st, json.loads(st.r.h[m.FAM_KEY]["b" * 36]))[0]["name"] == "D"
# worried about harm: straight to Yeukai, nothing to the family, never to a service
mails.clear(); tg.clear()
w = {**f, "id": "c" * 36, "contact": "w@family.co.uk", "going": [5]}
m.handle_family(st, w, tg.append); assert len(mails) == 1 and to(0) == briefing.REPLY_TO and "SAFEGUARDING" in tg[-1] and c.confirm(st, "c" * 36, c.token("c" * 36), tg.append) is None
# tests go to Yeukai's inbox only
mails.clear(); m.handle_family(st, {**f, "id": "d" * 36, "contact": "t@example.com"}, tg.append); c.confirm(st, "d" * 36, c.token("d" * 36), tg.append)
assert len(mails) == 4 and all(to(i) == briefing.REPLY_TO for i in range(4)) and all(x[2]["subject"].startswith("TEST") for x in mails) and not any("scheduledAt" in x[2] for x in mails)
for bad in ("http://spam.com", "Call 0800", "a/b"): assert m.handle_family(st, {**f, "id": "e" * 36, "name": bad}, tg.append)[1] == 400
for i in range(7): last = m.handle_family(st, {**f, "id": f"{i}" * 36, "contact": f"p{i}@family.co.uk"}, tg.append, "1.2.3.4")[1]
assert last == 429
for fit in m.FITS:
    for who in (0, 5):
        for soon in (0, 1, 2):
            for pay in (0, 1): assert "None" not in "".join(c.plan_blocks(m.parse_family({**f, "fit": fit, "who": who, "soon": soon, "pay": pay, "going": [0, 1, 3]})))
mails.clear(); assert "Deleted 1" in m.command("family delete bo@family.co.uk", st, None) and mails[0][0] == "DELETE"
c.count(st, {"town": "Oxford", "fit": "visit"}); c.count(st, {"town": "<b>", "fit": "visit"}); assert "1 care plans" in c.command("family numbers", st) and "Oxford: 1" in c.command("family numbers", st)
assert c.command("families", st) is None and c.command("queue", st) is None
print("ok")
