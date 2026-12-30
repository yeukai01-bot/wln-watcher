"""python test_more_checks.py : the application and family checks, with no network calls."""
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    import test_prove_it as t0          # reuses its fake Redis, and proves prove_it still passes
import briefing, prove_it as pi, more_checks as m
t0.R.hdel = lambda s, k, f: s.h[k].pop(f, None)
mails, tg, docs, contacts = [], [], [], t0.contacts
briefing._brevo = lambda a, b, c=None: mails.append(c) or t0.Res()
st = t0.Store(); st.r = t0.R(); n0 = len(contacts)
a = {"id": "a" * 36, "event": "finish", "name": "Sam", "email": "sam@care.co.uk", "optin": True, "src": "x", "scores": [1] * 10,
     "role": "Owner or director", "type": "Homecare", "stage": 3, "want": 1, "tried": [0], "help": 0, "message": ""}
r = lambda **k: m.parse_app({**a, **k})["route"]
assert [r(), r(stage=2), r(stage=2, scores=[0] * 10), r(stage=1, help=2), r(stage=1), r(role="Other")] == list("APCACE")
assert m.handle_app(st, {**a, "event": "start"}, tg.append)[1] == 200 and not tg
assert m.handle_app(st, a, tg.append)[1] == 200 and "PRIORITY: New CQC application check, 50" in tg[-1] and len(contacts) == n0 + 1
assert contacts[-1]["attributes"]["LEAD_SOURCE"] == "CQC application check" and contacts[-1]["attributes"]["PROVEIT_ROUTE"] == "Registration call"
assert "3. Is any part of your business plan still copied from a template?\n   Sometimes" in tg[-1]
f = {"id": "f" * 36, "name": "Jo", "contact": "07123 456789", "consent": True, "share": False, "who": 0, "going": [0, 5], "soon": 0,
     "amount": 1, "where": 0, "pay": 3, "town": "Oxford", "fit": "visit"}
assert m.handle_family(st, f, tg.append) == ({"ok": True}, 200) and "SAFEGUARDING" in tg[-1] and "NO, reply yourself" in tg[-1]
assert "hurt or neglected" not in tg[-1] and "hurt or neglected" in mails[-1]["htmlContent"] and mails[-1]["replyTo"]["email"] == briefing.REPLY_TO
assert len(contacts) == n0 + 1                                  # never on a mailing list
for bad in ({**f, "consent": False}, {**f, "contact": "12"}, {**f, "name": ""}, {**f, "website": "x"}, None, []):
    assert m.handle_family(st, bad, tg.append)[1] == 400
assert "TEST" in (m.handle_family(st, {**f, "id": "e" * 36, "contact": "jo@example.com"}, tg.append), tg[-1])[1]
send = lambda *x: docs.append(x)
assert "asked for help: 1" in m.command("families", st, send) and "1 finished" in m.command("applications", st, send)
m.command("families csv", st, send); m.command("applications csv", st, send); assert "Jo" in docs[0][1] and "Sam" in docs[1][1]
assert "Deleted 1" in m.command("family delete 07123456789", st, send) and "for help: 0" in m.command("families", st, send)
assert m.command("assessments", st, send) is None and m.command("queue", st, send) is None
print("ok")
