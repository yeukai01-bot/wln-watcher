import care_claims as c
import more_checks as mc

OK = {"id": "a" * 20, "service": "abc-care-exeter", "name": "Jo Test", "role": "Registered Manager", "email": "jo@example.com", "phone": "07700 900123", "featured": True}
r = c.parse(OK)
assert r and r["test"] and "FEATURED ENQUIRY" in c.text(r) and "/service/abc-care-exeter" in c.text(r)
for bad in ({"website": "x"}, {"email": "no"}, {"phone": "12"}, {"name": "http://x"}, {"service": ""}, {"id": "../x"}):
    assert c.parse({**OK, **bad}) is None, bad
f = {"id": "b" * 20, "name": "Jo", "contact": "jo@example.com", "consent": True, "who": 0, "going": [0], "soon": 1, "amount": 0, "where": 0, "pay": 0, "town": "Exeter", "fit": "visit"}
assert "South West Care Finder: a family" in mc.fam_alert(mc.parse_family({**f, "site": "sw"}))
assert "Thames Valley Care Finder: a family" in mc.fam_alert(mc.parse_family(f))
import care_outreach as co
assert co.email_family(None, mc.parse_family({**f, "site": "sw"})).startswith("skipped: South West")
import web
t = web.app.test_client()
h = {"Origin": "https://southwestcarefinder.co.uk"}
assert t.options("/care-finder/claim", headers=h).headers["Access-Control-Allow-Origin"] == h["Origin"]
assert "Access-Control-Allow-Origin" not in t.options("/family-care/submit", headers={"Origin": "https://evil.example"}).headers
assert t.post("/care-finder/claim", json={}, headers=h).status_code == 400
k = {"id": "c" * 20, "name": "Jo Test", "email": "jo@example.com", "phone": "07700 900123", "help": "Training", "associate": "Yes, I'm interested"}
assert "New consultant sign-up" in c.consultant_text(c.parse_consultant(k)) and c.parse_consultant({**k, "help": ""}) is None
assert "Prices: 32 an hour" in c.text(c.parse({**OK, "prices": "32 an hour"}))
assert t.post("/consultants/new", json={}).status_code == 400
class S:
    r = None
got = []
c._email_code = lambda text: got.append(text)
assert c.send_admin_code(S, {"code": "12345678"}, got.append) == ({"ok": True}, 200) and len(got) == 2 and "1234 5678" in got[0]
def broken(_): raise RuntimeError
c._email_code = broken
assert c.send_admin_code(S, {"code": "12345678"}, broken)[1] == 503
for bad in ({"code": "1234567"}, {"code": "http://x"}, {}, None, {"code": "12345678 pay me"}):
    assert c.send_admin_code(S, bad, got.append)[1] == 400
got.clear()
assert c.notice(S, {"kind": "review", "site": "sw", "service": "A Care, Bath"}, got.append)[1] == 200 and "A Care, Bath has a new review" in got[0]
for bad in ({}, None, {"kind": "x", "site": "sw", "service": "A"}, {"kind": "review", "site": "zz", "service": "A"}, {"kind": "review", "site": "sw", "service": "see http://x"}):
    assert c.notice(S, bad, got.append)[1] == 400
assert got[0] == "South West Care Finder\nA Care, Bath has a new review to check.\n\nOpen your admin screen: https://wln-admin.pages.dev/reviews?site=sw"
# every kind the consultant directory sends
for kind, where in {"enquiry": "enquiries", "page": "consultants", "featured": "consultants", "ending": "consultants", "late": "consultants", "ended": "consultants", "problem": "consultants"}.items():
    got.clear()
    assert c.notice(S, {"kind": kind, "site": "con", "service": "Ann Test"}, got.append)[1] == 200, kind
    assert got[0].startswith("Consultant directory\nAnn Test ") and got[0].endswith("https://wln-admin.pages.dev/" + where), got
for bad in ({"kind": "review", "site": "con", "service": "A"}, {"kind": "enquiry", "site": "sw", "service": "A"}, {"kind": ["enquiry"], "site": "con", "service": "A"}, {"kind": "enquiry", "site": "con", "service": "http://x"}):
    assert c.notice(S, bad, got.append)[1] == 400, bad
print("ok")
