"""Could You Prove It Tomorrow? The free 15-question inspection readiness assessment.

Page:    GET  /prove-it          (assets/prove_it.html; add ?src=signature, ?src=linkedin... to track where people come from)
Answers: POST /prove-it/submit   event "start" (details given) or "finish" (all 15 questions answered)

Every finished assessment goes to three places, each tried separately so one failure never loses a lead:
  1. Redis (wln:prove_it), for the Telegram commands below. The free Render store can be wiped, so it is not the only copy.
  2. An email to kajidoricollective@gmail.com through Brevo with every answer: the permanent record.
  3. A Telegram alert with every answer. Ratings below Good are marked PRIORITY.
Once connected, it also goes to the growth portal (Muse's follow-up queue) as a signed webhook: see portal_hook.py.
Only people who tick the marketing box are added to the Brevo list "Assessment Leads".
Entries using an @example.com address are tests: marked TEST, never added to Brevo or counted.

Telegram commands:  assessments (numbers and latest leads)   assessments csv (every response as a spreadsheet file)
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
KEY = "wln:prove_it"            # hash: attempt id -> record
SEEN = "wln:prove_it_done:"     # + attempt id, so a retry never alerts twice
EMAIL = re.compile(r"^[^\s@<>\"',;]+@[^\s@<>\"',;]+\.[A-Za-z]{2,}$")
ID = re.compile(r"^[A-Za-z0-9-]{16,40}$")
LIST_NAME, FOLDER = "Assessment Leads", "Well-Led Network"
ATTRS = ("PROVEIT_SCORE", "PROVEIT_RATING", "PROVEIT_HELP", "PROVEIT_ROUTE", "PROVEIT_AT")

QUESTIONS = [
    ("Oversight", "Could you name your service's top three risks today, each with an owner?"),
    ("Evidence", "Does your latest audit show what changed as a result?"),
    ("Oversight", "Do the same issues keep coming back in your audits?"),
    ("Evidence", "Do your care plans match the care being given this week?"),
    ("Everyday practice", "Is competence checked in practice before staff are allocated to someone?"),
    ("Everyday practice", "Do supervisions sometimes end without one agreed change to follow up?"),
    ("Everyday practice", "Could any team member explain how to raise a safeguarding concern?"),
    ("Oversight", "Do you look for patterns across incidents and complaints?"),
    ("Evidence", "Can you show what changed because of feedback from people you support?"),
    ("Oversight", "Would standards slip if you were away for two weeks?"),
]
# Version 1 (29 Dec 2026, first two hours) asked these three the other way round.
V1 = {2: "Do you check that completed actions actually worked?",
      5: "Do your supervision records show what staff now do differently?",
      9: "Would the service run to the same standard if you were away for two weeks?"}
REVERSED = {2, 5, 9}            # version 2: "Yes" is the bad answer, so No scores 2
REV_ANSWER = {2: "No", 1: "Sometimes", 0: "Yes, or not sure"}
DECIDES = {"Registered Manager", "Nominated Individual", "Owner or director"}
AREAS = ("Oversight", "Evidence", "Everyday practice")
ANSWER = {2: "Yes", 1: "Partly", 0: "No, or not sure"}
WANT = ["Feel ready if CQC calls", "Move from Requires Improvement to Good", "Protect the good rating we have",
        "A service that relies on me less", "A stronger base for growth"]
TRIED = ["Buying policies or templates", "More audits", "Staff training", "A mock inspection or consultant",
         "Doing it all myself", "Nothing yet"]
HELP = ["Tools I can use myself", "A group with live sessions", "One-to-one support for my service"]
DUE = ["Yes, I think so", "No, or not sure", "We've just had one"]
ROUTES = {"S": "Inspection Readiness Sprint", "A": "Strategy Call (RI to Good)", "B": "Readiness Consultation", "C": "Well-Led Inner Circle",
          "E": "Share with their director, plus the WhatsApp group"}


def answers(r: dict) -> list[tuple[str, str]]:
    """The ten scored questions with the words this person saw and chose."""
    v1 = r.get("v", 1) == 1
    return [((V1.get(i, q) if v1 else q), (REV_ANSWER if i in REVERSED and not v1 else ANSWER)[r["scores"][i]])
            for i, (_, q) in enumerate(QUESTIONS)]


def _clean(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _pick(options: list[str], i) -> str:
    return options[i] if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(options) else ""


def page() -> str:
    return (Path(__file__).parent / "assets" / "prove_it.html").read_text(encoding="utf-8")


def base(p: dict) -> dict | None:
    """Who sent it, checked. Shared with more_checks.py."""
    if not isinstance(p, dict) or _clean(p.get("website"), 10):   # honeypot
        return None
    rid, email = str(p.get("id", "")), _clean(p.get("email"), 160).lower()
    name, event = _clean(p.get("name"), 60), p.get("event")
    if not ID.match(rid) or not EMAIL.match(email) or not name or event not in ("start", "finish"):
        return None
    rec = {"id": rid, "event": event, "name": name, "email": email, "optin": p.get("optin") is True,
           "source": re.sub(r"[^a-z0-9_-]", "", str(p.get("src", "")).lower())[:30] or "direct",
           "test": email.endswith("@example.com"), "at": datetime.now(UK).isoformat(timespec="seconds")}
    return rec


def parse(p: dict) -> dict | None:
    """The record we keep, or None when the submission is not usable. Scores are worked out here, not trusted."""
    rec = base(p)
    if not rec or rec["event"] == "start":
        return rec
    a = p.get("scores")
    if not isinstance(a, list) or len(a) != 10 or any(type(x) is not int or x not in (0, 1, 2) for x in a):
        return None
    rec["scores"], rec["score"], rec["v"] = a, sum(a) * 5, 2 if p.get("v") == 2 else 1
    rec["areas"] = {}
    for area in AREAS:
        got = [a[i] for i, q in enumerate(QUESTIONS) if q[0] == area]
        rec["areas"][area] = int(sum(got) / (len(got) * 2) * 100 + 0.5)
    rec.update(role=_clean(p.get("role"), 40), type=_clean(p.get("type"), 40), rating=_clean(p.get("rating"), 40),
               want=_pick(WANT, p.get("want")), help=_pick(HELP, p.get("help")), message=_clean(p.get("message"), 1000),
               due=_pick(DUE, p.get("due")))
    tried = p.get("tried") if isinstance(p.get("tried"), list) else []
    rec["tried"] = [t for t in (_pick(TRIED, i) for i in tried[:6]) if t]
    below = rec["rating"] in ("Requires Improvement", "Inadequate")
    if below or rec["help"] == HELP[2]:
        rec["route"] = "E" if rec["role"] not in DECIDES else "A" if below else "B"
    else:
        rec["route"] = "C"
    if rec["due"] == DUE[0] and not below and rec["help"] != HELP[0] and rec["role"] in DECIDES:
        rec["route"] = "S"   # an inspection is expected and they want more than tools
    return rec


def as_text(r: dict) -> str:
    head = ("TEST: " if r["test"] else "") + ("PRIORITY: " if r["route"] in "AS" else "")
    lines = [f"{head}New assessment, {r['score']} out of 100", f"{r['name']}, {r['email']}",
             f"{r['role']}, {r['type']}, rated {r['rating']}", "",
             *([f"Expecting an inspection in the next three months: {r['due']}"] if r.get("due") else []),
             f"Wants most: {r['want'] or 'not given'}", f"Already tried: {', '.join(r['tried']) or 'not given'}",
             f"Help that would suit: {r['help'] or 'not given'}", f"In their words: {r['message'] or 'nothing added'}",
             f"Sent to: {ROUTES[r['route']]}", f"Came from: {r['source']}",
             f"Marketing emails: {'yes' if r['optin'] else 'no, personal reply only'}", "",
             ", ".join(f"{k} {v}%" for k, v in r["areas"].items()), ""]
    lines += [f"{i}. {q}\n   {a}" for i, (q, a) in enumerate(answers(r), 1)]
    return "\n".join(lines)


def _email_copy(r: dict, text: str | None = None) -> str:
    import briefing

    if not briefing._key():
        return "failed: BREVO_API_KEY is not set"
    text = text or as_text(r)
    res = briefing._brevo("POST", "/smtp/email", {
        "sender": briefing.SENDER, "to": [{"email": briefing.REPLY_TO}],
        "replyTo": {"email": r["email"] or briefing.REPLY_TO, "name": r["name"]}, "subject": text.split("\n")[0] + f": {r['name']}",
        "htmlContent": f'<div style="font:16px/1.5 Arial,sans-serif">{html.escape(text).replace(chr(10), "<br>")}</div>',
        "tags": ["prove-it-lead"]})
    return "ok" if res.status_code < 300 else f"failed: Brevo said {res.status_code}"


def _list_id(store) -> int:
    from registrants import _brevo

    cached = store.r.get("wln:prove_it_list") if store.r else None
    if cached:
        return int(cached)

    def find(path, field, name):
        for offset in range(0, 1000, 50):
            r = _brevo("GET", f"{path}?limit=50&offset={offset}")
            r.raise_for_status()
            rows = r.json().get(field) or []
            hit = next((x["id"] for x in rows if x.get("name") == name), None)
            if hit or len(rows) < 50:
                return hit
        return None

    lid = find("/contacts/lists", "lists", LIST_NAME)
    if not lid:
        fid = find("/contacts/folders", "folders", FOLDER)
        if not fid:
            r = _brevo("POST", "/contacts/folders", {"name": FOLDER})
            r.raise_for_status()
            fid = r.json()["id"]
        r = _brevo("POST", "/contacts/lists", {"name": LIST_NAME, "folderId": fid})
        r.raise_for_status()
        lid = r.json()["id"]
    for a in ATTRS:   # 400 just means the field already exists
        _brevo("POST", f"/contacts/attributes/normal/{a}", {"type": "text"})
    if store.r:
        store.r.set("wln:prove_it_list", str(lid))
    return lid


def _marketing(store, r: dict) -> str:
    if r["test"]:
        return "skipped: test entry"
    if not r["optin"]:
        return "skipped: no opt-in"
    from registrants import _brevo

    res = _brevo("POST", "/contacts", {"email": r["email"], "updateEnabled": True, "listIds": [_list_id(store)],
                 "attributes": {"FIRSTNAME": r["name"], "LEAD_SOURCE": r.get("lead_source", "Prove It assessment"), "PROVEIT_SCORE": str(r["score"]),
                                "PROVEIT_RATING": r["rating"], "PROVEIT_HELP": r["help"], "PROVEIT_ROUTE": r.get("route_name") or ROUTES[r["route"]],
                                "PROVEIT_AT": r["at"]}})
    return "ok" if res.status_code < 300 else f"failed: Brevo said {res.status_code}"


def handle(store, payload, notify, ip: str = "", parse_fn=None, text_fn=None, alert_fn=None, key: str = KEY,
           marketing: bool = True, portal: str = "") -> tuple[dict, int]:
    text_fn = text_fn or as_text
    r = (parse_fn or parse)(payload)
    if not r:
        return {"ok": False}, 400
    if store.r and ip:   # stop a script flooding Telegram
        k = "wln:prove_it_ip:" + hashlib.sha256(ip.encode()).hexdigest()[:20]
        n = store.r.incr(k)
        if n == 1:
            store.r.expire(k, 3600)
        if n > 40:
            return {"ok": False}, 429
    if store.r and store.r.exists(SEEN + r["id"]):
        return {"ok": True, "repeat": True}, 200
    out = {}

    def attempt(label, fn):
        try:
            out[label] = fn() or "ok"
        except Exception as exc:
            out[label] = f"failed: {type(exc).__name__}"
            print(f"[prove-it] {label} {out[label]}")

    if store.r:
        attempt("store", lambda: store.r.hset(key, r["id"], json.dumps(r)) and None)
    if r["event"] == "start":
        return {"ok": True}, 200
    attempt("email", lambda: _email_copy(r, text_fn(r)))
    if marketing:
        attempt("brevo", lambda: _marketing(store, r))
    if portal:   # growth portal follow-up queue: off until it is connected in Render, see portal_hook.py
        import portal_hook

        attempt("portal", lambda: portal_hook.enqueue(store, r, notify, portal))
    problems = [f"{k} {v}" for k, v in out.items() if v.startswith("failed")]
    attempt("telegram", lambda: notify((alert_fn or text_fn)(r) + ("\n\nPlease check: " + "; ".join(problems) if problems else "")))
    saved = any(out.get(k) == "ok" for k in ("store", "email", "telegram"))
    if saved and store.r:
        store.r.setex(SEEN + r["id"], 7 * 86400, "1")
    return ({"ok": saved, **({"detail": out} if r["test"] else {})}, 200 if saved else 503)


def _cell(v) -> str:
    v = str(v)
    return "'" + v if v[:1] in "=+-@\t\r" else v


def command(text: str, store, send_document) -> str | None:
    t = text.strip().lower()
    if t not in ("assessments", "assessments csv"):
        return None
    rows = [json.loads(v) for v in store.r.hvals(KEY)] if store.r else []
    rows = sorted((r for r in rows if not r.get("test")), key=lambda r: r["at"], reverse=True)
    done = [r for r in rows if r["event"] == "finish"]
    if t == "assessments csv":
        if not done:
            return "No finished assessments yet."
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(["Date", "Name", "Email", "Role", "Service", "Rating", "Inspection expected", "Score", *AREAS, "Wants most", "Already tried",
                    "Help wanted", "Message", "Sent to", "Came from", "Marketing opt-in", *[f"Question {i}" for i in range(1, 11)]])
        for r in done:
            w.writerow([_cell(x) for x in [r["at"][:16].replace("T", " "), r["name"], r["email"], r["role"], r["type"], r["rating"], r.get("due", ""),
                        r["score"], *[r["areas"][a] for a in AREAS], r["want"], ", ".join(r["tried"]), r["help"], r["message"],
                        ROUTES[r["route"]], r["source"], "yes" if r["optin"] else "no", *[f"{q} {a}" for q, a in answers(r)]]])
        send_document("assessment-leads.csv", f.getvalue(), "Every finished assessment")
        return f"Sent: {len(done)} finished assessments."
    since = (datetime.now(UK) - timedelta(days=7)).isoformat()
    wk = [r for r in rows if r["at"] >= since]
    wd = [r for r in wk if r["event"] == "finish"]
    lines = [f"Last 7 days: {len(wk)} started, {len(wd)} finished.", f"All time: {len(rows)} started, {len(done)} finished.", ""]
    lines += [f"{r['at'][:10]} {r['name']}, {r['email']}, {r['rating']}, {r['score']}/100, {ROUTES[r['route']]}" for r in done[:10]]
    return "\n".join(lines + ["", "assessments csv sends every answer as a spreadsheet file."])
