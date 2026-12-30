"""Offline checks for the radar holds, the 09:30 send time and the signature. Run: python test_radar_holds.py"""
import os, sys, io, email, contextlib
sys.path.insert(0, ".")
os.environ.pop("REDIS_URL", None)
os.environ["GMAIL_APP_PASSWORD"] = "x"
os.environ["GMAIL_ACCOUNT"] = "kajidoricollective@gmail.com"
from datetime import datetime, date
from email.message import EmailMessage
import types
if "anthropic" not in sys.modules:
    try:
        import anthropic  # noqa
    except ImportError:
        sys.modules["anthropic"] = types.ModuleType("anthropic")  # review.py only needs it for live calls
import followups, holds, radar_auto

ME = "kajidoricollective@gmail.com"


def raw(subject, body, sender=ME, when="Tue, 15 Dec 2026 08:30:00 +0000"):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = sender, ME, subject, when
    msg.set_content(body)
    return msg.as_bytes()


class FakeImap:
    """Just enough of imaplib for followups._search and holds.load_holds."""
    def __init__(self, messages, fail=False):
        self.messages, self.fail = messages, fail
    def search(self, charset, *crit):
        if self.fail:
            raise OSError("imap down")
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.messages)))]
    def fetch(self, n, what):
        return "OK", [(b"1 (BODY[] {0}", self.messages[int(n) - 1]), b")"]
    def logout(self): pass


class Store:
    r = None
    def __init__(s): s.d = {}; s.ps = {}
    def _load(s): return s.d
    def _save(s, d): s.d = d
    def suppressed(s): return []
    def prospects(s): return list(s.ps.values())
    def put_prospect(s, p): s.ps[p["id"]] = p; return p


def mk(store, n, email_, name, loc, prov="1-900000", **extra):
    p = dict(id=str(n), code=f"P{n}", can_email=True, email=email_, location_name=name, location_id=loc, provider_id=prov,
             provider_name=name + " Limited", subject="A free review of your CQC report, " + name, body="Dear X, short, free review",
             status="drafted", radar_date="2026-12-15")
    p.update(extra)
    store.put_prospect(p)


radar_auto.time.sleep = lambda s: None
radar_auto.log_to_sam = lambda p: ""
today = date(2026, 12, 15)

# ---- key parsing and matching
assert holds.norm_key("info@royalehealthcare.co.uk") == ("email", "info@royalehealthcare.co.uk")
assert holds.norm_key("https://www.royalehealthcare.co.uk/contact") == ("domain", "royalehealthcare.co.uk")
assert holds.norm_key("https://www.cqc.org.uk/location/1-122938931") == ("cqc", "1-122938931")
assert holds.norm_key("name: Withins") == ("name", "withins")
assert holds.norm_key("name: ab") is None
assert holds.parse_lines("notes\nHOLD: 1-1234567 | warning notice\n# x\nrelease: a@b.co") == [
    ("hold", ("cqc", "1-1234567"), "warning notice"), ("release", ("email", "a@b.co"), "")]

# ---- send run with holds from Gmail
st = Store()
mk(st, 1, "info@royalehealthcare.co.uk", "Royale Healthcare", "1-16495221524")        # held by email
mk(st, 2, "info@withinsresidentialhome.co.uk", "Withins Residential Home", "1-122938931")  # held by CQC id
mk(st, 3, "manager@oakhouse.co.uk", "Oak House", "1-300000001")                         # held by domain
mk(st, 4, "hello@birchcare.co.uk", "Birch Care Home", "1-300000002")                    # held by name
mk(st, 5, "office@elmcourt.co.uk", "Elm Court", "1-300000003")                          # release overrides hold
mk(st, 6, "info@ashgrove.co.uk", "Ash Grove", "1-300000004")                            # not held: sends
mk(st, 7, "team@pinelodge.co.uk", "Pine Lodge", "1-300000005")                          # enforcement in report: skipped
mk(st, 8, "admin@larchview.co.uk", "Larch View", "1-300000006")                         # not held: sends
messages = [
    raw("RADAR HOLD 15 Dec", "hold: info@royalehealthcare.co.uk | CQC taking regulatory action\nhold: https://www.cqc.org.uk/location/1-122938931 | two warning notices\n"
        "hold: oakhouse.co.uk | enforcement live\nhold: name: Birch Care | owner asked us to wait\nhold: office@elmcourt.co.uk | temporary"),
    raw("Re: RADAR HOLD 15 Dec", "release: office@elmcourt.co.uk", when="Tue, 15 Dec 2026 08:45:00 +0000"),
    raw("RADAR HOLD spoof", "release: info@royalehealthcare.co.uk\nhold: info@ashgrove.co.uk | spoof", sender="stranger@evil.example"),
    raw("Lunch", "hold: info@larchview.co.uk | not a hold message"),
]
sent, msgs = [], []
def fake_search(m, q):
    if m.fail:
        raise OSError("imap down")
    return [] if q.startswith("in:sent") else [str(i + 1).encode() for i in range(len(m.messages))]
followups._search = fake_search
real_load = holds.load_holds
enf = lambda p: "CQC says it is taking regulatory action" if p["email"].endswith("pinelodge.co.uk") else ""
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    out = radar_auto.send_emails(st, msgs.append, today, sender=lambda p: sent.append(p["email"]),
                                 imap_factory=lambda: FakeImap(messages), enforcement_check=enf)
log = buf.getvalue()
print(out); print(log)
assert sorted(sent) == ["admin@larchview.co.uk", "info@ashgrove.co.uk", "office@elmcourt.co.uk"], sent
assert "SKIPPED Royale Healthcare (info@royalehealthcare.co.uk): on the holds list: CQC taking regulatory action" in log
assert "SKIPPED Withins Residential Home" in log and "SKIPPED Oak House" in log and "SKIPPED Birch Care Home" in log
assert "SKIPPED Pine Lodge (team@pinelodge.co.uk): live enforcement" in log
assert "ignored a RADAR HOLD message from stranger@evil.example" in log
assert "Held, not sent:" in msgs[-1] and "Royale Healthcare" in msgs[-1] and "Pine Lodge" in msgs[-1]
assert st.ps["1"].get("held_reason") and not st.ps["1"].get("auto_sent_at")
print("holds respected: ok")

# ---- the daily cap is counted after holds
st2 = Store()
radar_auto.DAILY_CAP = 2
for i in range(1, 6):
    mk(st2, i, f"a{i}@home{i}.co.uk", f"Home {i}", f"1-40000000{i}", radar_date="2026-12-15")
sent2 = []
with contextlib.redirect_stdout(io.StringIO()):
    radar_auto.send_emails(st2, lambda t: None, today, sender=lambda p: sent2.append(p["email"]),
                           imap_factory=lambda: FakeImap([raw("RADAR HOLD", "hold: a1@home1.co.uk | x")]), enforcement_check=lambda p: "")
assert len(sent2) == 2 and "a1@home1.co.uk" not in sent2, sent2
radar_auto.DAILY_CAP = 15
print("cap after holds: ok")

# ---- holds unreadable: fail closed, not marked done, tries again, one Telegram note a day
st3 = Store(); mk(st3, 1, "x@y.co.uk", "Y Care", "1-500000001")
sent3, notes = [], []
with contextlib.redirect_stdout(io.StringIO()):
    r1 = radar_auto.send_emails(st3, notes.append, today, sender=lambda p: sent3.append(1), imap_factory=lambda: FakeImap([], fail=True))
    r2 = radar_auto.send_emails(st3, notes.append, today, sender=lambda p: sent3.append(1), imap_factory=lambda: FakeImap([], fail=True))
assert r1 == r2 == "holds unreadable, nothing sent" and not sent3 and len(notes) == 1
assert radar_auto._get(st3, radar_auto.DONE, {}).get("emails") != today.isoformat()
print("fail closed: ok")

# ---- send time: nothing at 09:00 or 09:15, sends from 09:30
st4 = Store(); mk(st4, 1, "ok@fine.co.uk", "Fine Care", "1-600000001")
sent4 = []
followups.enabled = lambda: True
radar_auto.send_emails.__defaults__  # (no-op)
orig_send = radar_auto._send
radar_auto._send = lambda p: sent4.append(p["email"])
orig_imap = followups._imap
followups._imap = lambda: FakeImap([])
followups._search = lambda m, q: []
holds_orig = holds.enforcement_reason
holds.enforcement_reason = lambda p, site_get=None: ""
res = []
with contextlib.redirect_stdout(io.StringIO()):
    for hh, mm in [(9, 0), (9, 15), (9, 29), (9, 30)]:
        res.append(radar_auto.tick(st4, lambda t: None, datetime(2026, 12, 15, hh, mm, tzinfo=radar_auto.UK)))
assert res[:3] == ["waiting"] * 3 and sent4 == ["ok@fine.co.uk"], (res, sent4)
print("send time 09:30: ok", res)

# ---- enforcement heuristic on the two real reports fetched today
here = os.path.dirname(os.path.abspath(__file__))
fx = os.path.join(here, "fixtures")
if os.path.isdir(fx):
    royale = open(os.path.join(fx, "royale-overall.txt"), encoding="utf-8").read()
    withins = open(os.path.join(fx, "withins-overall.txt"), encoding="utf-8").read()
    assert holds.enforcement_in(royale) == "CQC says it is taking regulatory action"
    assert holds.enforcement_in(withins) == ""   # known gap: its warning notices are not in the report text
    print("enforcement heuristic on real reports: ok (Royale found; Withins not found, as documented)")

# ---- enforcement_reason end to end on the saved CQC pages (no network)
if os.path.isdir(fx):
    def site_get(path):
        table = {"/location/1-16495221524": "royale-location.html", "/location/1-16495221524/reports/AP31229/overall": "royale-overall.html",
                 "/location/1-122938931": "withins-location.html", "/location/1-122938931/reports/AP29016/overall": "withins-overall.html"}
        return open(os.path.join(fx, table[path]), encoding="utf-8").read()
    assert holds_orig({"location_id": "1-16495221524", "location_name": "Royale"}, site_get) == "CQC says it is taking regulatory action"
    assert holds_orig({"location_id": "1-122938931", "location_name": "Withins"}, site_get) == ""
    def broken(path): raise OSError("cqc down")
    assert holds_orig({"location_id": "1-122938931", "location_name": "Withins"}, broken) is None   # fails open, logged
    print("enforcement_reason on saved pages: ok")

# ---- signature carries the trademark sign
import review
body = review.email_body({"location_name": "Test Home", "report_date": "1 December 2026", "service_type": "Care home", "rating": "Requires improvement"},
                         {"stakes": "", "hook": "", "fixes": [{"title": "T", "steps": ["a", "b", "c"], "proof": "p"}]}, "https://x/r/1/2")
assert "Founder, Well-Led Network\u2122\nCreator" in body
assert body.count(review.CHECK_URL) == 1 and review.add_check(body) == body and "short, free review" in body
assert body.index("The full review") < body.index(review.CHECK_URL) < body.index('reply "call"')
old = body.replace(review.CHECK_LINE + "\n\n", ""); assert review.CHECK_URL not in old and review.add_check(old) == body
assert followups.build("fu1", {"service": "Test Home"}, radar_auto.date(2026, 12, 30)).count("prove-it-radar") == 1
assert "Founder, Well-Led Network\u2122\nCreator" in followups.SIGNATURE
sent_msgs = []
class SMTP:
    def __init__(s, *a, **k): pass
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def login(s, *a): pass
    def send_message(s, m): sent_msgs.append(m)
radar_auto.smtplib.SMTP_SSL = SMTP
orig_send_fn = orig_send
orig_send_fn(dict(email="t@x.co.uk", subject="S", body=body))
assert "\u2122" in sent_msgs[0].get_content()
print("signature: ok")
print("ALL OK")
