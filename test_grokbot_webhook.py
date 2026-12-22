"""Local test for the Grok Bot webhook POST from the morning radar. Uses a local mock HTTP server only."""
import json, os, sys, threading, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["STATE_FILE"] = "/tmp/wln_state_webhook_test.json"
if os.path.exists(os.environ["STATE_FILE"]):
    os.remove(os.environ["STATE_FILE"])

import prospects
from store import Store

RECEIVED = []
MODE = {"status": 200, "sleep": 0}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        RECEIVED.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
        if MODE["sleep"]:
            time.sleep(MODE["sleep"])
        self.send_response(MODE["status"])
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/hook"
SECRET = "local-test-secret-not-real"

made = [
    {"id": "aaa111", "code": "P1", "location_name": "Oak House", "email": "info@oakhouse.test", "location_id": "1-A",
     "rating": "Inadequate", "report_date": "20 September 2026", "weak_key_questions": ["Safe: Inadequate"],
     "provider_name": "Oak Ltd", "can_email": True, "radar_date": "2026-12-21", "subject": "s", "body": "draft body"},
    {"id": "bbb222", "code": "P2", "location_name": "Elm Care", "email": "", "location_id": "1-B",
     "rating": "Requires improvement", "can_email": False, "radar_date": "2026-12-21"},
]

# 1. unset env vars: skip quietly
for k in ("GROKBOT_WEBHOOK_URL", "GROKBOT_WEBHOOK_SECRET"):
    os.environ.pop(k, None)
assert prospects.notify_grokbot(made, "2026-12-21", "") is False
os.environ["GROKBOT_WEBHOOK_URL"] = URL  # only one set: still skip
assert prospects.notify_grokbot(made, "2026-12-21", "") is False
os.environ.pop("GROKBOT_WEBHOOK_URL")
os.environ["GROKBOT_WEBHOOK_SECRET"] = SECRET
assert prospects.notify_grokbot(made, "2026-12-21", "") is False
assert RECEIVED == []
print("PASS unset env vars skip without posting")

# 2. happy path
os.environ["GROKBOT_WEBHOOK_URL"] = URL
csv = "https://wln-replies.onrender.com/radar/2026-12-21/abc123.csv"
assert prospects.notify_grokbot(made, "2026-12-21", csv) is True
assert len(RECEIVED) == 1
r = RECEIVED[0]
h = {k.lower(): v for k, v in r["headers"].items()}
assert h["authorization"] == f"Bearer {SECRET}", h.get("authorization")
assert h["content-type"].startswith("application/json")
b = r["body"]
assert b["date"] == "2026-12-21" and b["csv_url"] == csv and b["count"] == 2
assert b["source"] == "wln-morning-watcher" and b["event"] == "cqc_radar_daily_list"
p1, p2 = b["providers"]
assert p1["name"] == "Oak House" and p1["email"] == "info@oakhouse.test" and p1["cqc_location_id"] == "1-A" and p1["rating"] == "Inadequate"
assert p1["weak_key_questions"] == ["Safe: Inadequate"] and p1["can_email"] is True
assert p2["name"] == "Elm Care" and p2["email"] == "" and p2["cqc_location_id"] == "1-B"
assert "body" not in p1 and "subject" not in p1  # draft email text is not sent
json.dumps(b)
print("PASS payload, Content-Type and Authorization header")

# 3. csv link derived when not passed, same token as the Telegram summary
os.environ["APPROVALS_KEY"] = "k"
link = prospects.radar_csv_link("2026-12-21")
assert link.startswith("https://wln-replies.onrender.com/radar/2026-12-21/") and link.endswith(".csv")
prospects.notify_grokbot([], "2026-12-21")
assert RECEIVED[-1]["body"]["csv_url"] == link and RECEIVED[-1]["body"]["count"] == 0 and RECEIVED[-1]["body"]["providers"] == []
print("PASS empty day posts count 0 with csv_url")

# 4. HTTP error is a warning, returns False, no raise
MODE["status"] = 500
assert prospects.notify_grokbot(made, "2026-12-21", csv) is False
MODE["status"] = 200
print("PASS HTTP 500 handled")

# 5. connection refused
os.environ["GROKBOT_WEBHOOK_URL"] = "http://127.0.0.1:9/hook"
assert prospects.notify_grokbot(made, "2026-12-21", csv) is False
print("PASS connection error handled")

# 6. timeout
os.environ["GROKBOT_WEBHOOK_URL"] = URL
prospects.GROKBOT_WEBHOOK_TIMEOUT = 1
MODE["sleep"] = 3
t0 = time.time()
assert prospects.notify_grokbot(made, "2026-12-21", csv) is False
assert time.time() - t0 < 2.5
MODE["sleep"] = 0
prospects.GROKBOT_WEBHOOK_TIMEOUT = 25
print("PASS timeout handled")

# 7. end to end through prospects.run with the radar faked: webhook posted, Telegram unchanged
import telegram_io as telegram
sent = []
telegram.send_message = lambda t: sent.append(t)
telegram.send_document = lambda *a, **k: sent.append(("doc",) + a)
recent = (datetime.now(timezone.utc)).strftime("%Y-%m-%d")
LOCS = {
    "1-A": {"locationId": "1-A", "providerId": "P-A", "name": "Oak House", "registrationStatus": "Registered", "type": "Social Care Org",
            "region": "South East", "postalAddressTownCity": "Reading", "mainPhoneNumber": "0118", "website": "www.oakhouse.test",
            "gacServiceTypes": [{"name": "Residential homes"}],
            "regulatedActivities": [{"contacts": [{"personGivenName": "Ann", "personFamilyName": "Lee", "personRoles": ["Registered Manager"]}]}],
            "currentRatings": {"overall": {"rating": "Inadequate", "reportDate": recent}}},
    "1-B": {"locationId": "1-B", "providerId": "P-B", "name": "Elm Care", "registrationStatus": "Registered", "type": "Social Care Org",
            "region": "North West", "website": "elm.test", "currentRatings": {"overall": {"rating": "Requires improvement", "reportDate": recent}}},
}
PROVS = {"P-A": {"name": "Oak Ltd", "companiesHouseNumber": "01234567"}, "P-B": {"name": "Elm Partnership"}}
def radar_get(path, params=None):
    if path.startswith("changes"):
        return {"changes": list(LOCS), "totalPages": 1}
    if path.startswith("locations/"):
        return LOCS[path.split("/")[1]]
    if path.startswith("providers/"):
        return PROVS.get(path.split("/")[1], {})
prospects._get = radar_get
prospects.site_recent = lambda period="week": ({"1-A": {"name": "Oak House", "rating": "Inadequate", "type": "Care home"},
                                                "1-B": {"name": "Elm Care", "rating": "Requires improvement", "type": "Homecare service"}}, {})
prospects.site_detail = lambda lid: {"published": "20 September 2026", "weak": ["Safe: Inadequate"]}
prospects.find_email = lambda site: {"www.oakhouse.test": "info@oakhouse.test", "elm.test": "hello@elm.test"}.get(site, "")
prospects.draft_email = lambda p: (f"Support after your report, {p['location_name']}", "Dear Ann, body")
os.environ["CQC_API_KEY"] = "x"
os.environ["APPROVALS_KEY"] = "k"

before = len(RECEIVED)
store = Store()
prospects.run(store, telegram)
new = RECEIVED[before:]
assert len(new) == 1, len(new)
b = new[0]["body"]
assert b["count"] == 2 and {p["name"] for p in b["providers"]} == {"Oak House", "Elm Care"}
assert "/radar/" in b["csv_url"] and b["date"] in b["csv_url"]
assert any("2 services" in m for m in sent) and any("sam.ai import file" in m for m in sent)
assert b["csv_url"] in " ".join(m for m in sent if isinstance(m, str))
assert sum(1 for m in sent if isinstance(m, str) and m.startswith(("P1.", "P2."))) == 2
print("PASS prospects.run posts the list and Telegram messages are unchanged")

# 8. webhook down during run: Telegram still sent, run does not raise
os.environ["GROKBOT_WEBHOOK_URL"] = "http://127.0.0.1:9/hook"
LOCS["1-C"] = dict(LOCS["1-A"], locationId="1-C", name="Ash Lodge")
prospects.site_recent = lambda period="week": ({"1-C": {"name": "Ash Lodge", "rating": "Inadequate", "type": "Care home"}}, {})
sent.clear()
prospects.run(store, telegram)
assert any("1 services" in m for m in sent), sent[:1]
print("PASS webhook failure does not stop the radar or Telegram")

# 9. no new reports: posts an empty list
prospects.site_recent = lambda period="week": ({}, {})
os.environ["GROKBOT_WEBHOOK_URL"] = URL
before = len(RECEIVED)
sent.clear()
prospects.run(store, telegram)
assert len(RECEIVED) == before + 1 and RECEIVED[-1]["body"]["count"] == 0
assert any("no new" in m for m in sent)
print("PASS no-new day posts count 0")

srv.shutdown()
print("ALL WEBHOOK TESTS PASSED")
