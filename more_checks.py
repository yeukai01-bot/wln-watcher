"""Two more free assessments, built on prove_it.py (same storage, email copy, alerts and flood limit).

  /application-check   "Will your CQC application come back?"  people applying to register with CQC
  /family-care         "What kind of care would help?"          families, for Thames Valley Care Finder

Family answers can say something about a person's health, so: nothing is saved unless the family asks for help and
ticks the consent box, the Telegram alert leaves out what is going on at home, and nobody is added to a mailing list.
Test entries: an @example.com address, or a phone number starting 07700 900.

Telegram: applications, applications csv, families, families csv, family delete <email or phone>.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

import prove_it as pi

APP_KEY, FAM_KEY = "wln:application_check", "wln:family_care"

# ---------------------------------------------------------------- applying to CQC
APP_Q = [
    ("Plan", "Can you say in two sentences who you'll support and what care you'll give?"),
    ("Plan", "Have you worked out your income and costs for the first 12 months?"),
    ("Plan", "Is any part of your business plan still copied from a template?"),
    ("People", "Is your Registered Manager chosen and ready to apply?"),
    ("People", "Could your manager explain how they'd keep people safe, without reading the policy?"),
    ("People", "Are the DBS checks CQC asks for already done?"),
    ("People", "Do you know how you'll recruit, train and check your first staff?"),
    ("Paperwork", "Do any of your documents describe your service differently from the others?"),
    ("Paperwork", "Does every document show your business name, who is responsible and its dates?"),
    ("Paperwork", "Are you planning to send anything to CQC later because it isn't ready?"),
]
APP_REV = {2, 7, 9}
APP_AREAS = ("Plan", "People", "Paperwork")
STAGE = ["Just exploring the idea", "Preparing my first application", "Ready to submit soon",
         "My application came back or was refused", "Already registered, making a change"]
APP_WANT = ["Know if this is right for me", "Submit an application I'm confident in", "Fix my application and send it again",
            "Feel ready for the CQC interview", "Be ready to support my first people"]
APP_TRIED = ["Buying policies or templates", "Paying a consultant", "Working it out from the CQC website",
             "Asking in Facebook or WhatsApp groups", "Training courses", "Nothing yet"]
APP_HELP = ["Tools I can use myself", "A group with live sessions", "One-to-one support"]
APP_DECIDES = {"Owner or director", "Nominated Individual", "Registered Manager or applying to be"}
APP_ROUTES = {"A": "Registration call", "P": "Scoped Pack Check", "C": "Well-Led Inner Circle",
              "E": "Share with the person applying, plus the WhatsApp group"}


def parse_app(p) -> dict | None:
    r = pi.base(p)
    if not r or r["event"] == "start":
        return r
    a = p.get("scores")
    if not isinstance(a, list) or len(a) != 10 or any(type(x) is not int or x not in (0, 1, 2) for x in a):
        return None
    stage, helped = pi._pick(STAGE, p.get("stage")), pi._pick(APP_HELP, p.get("help"))
    r.update(scores=a, score=sum(a) * 5, role=pi._clean(p.get("role"), 40), type=pi._clean(p.get("type"), 40), rating=stage,
             want=pi._pick(APP_WANT, p.get("want")), help=helped, message=pi._clean(p.get("message"), 1000),
             lead_source="CQC application check", areas={})
    r["tried"] = [t for t in (pi._pick(APP_TRIED, i) for i in (p.get("tried") if isinstance(p.get("tried"), list) else [])[:6]) if t]
    for area in APP_AREAS:
        got = [a[i] for i, q in enumerate(APP_Q) if q[0] == area]
        r["areas"][area] = int(sum(got) / (len(got) * 2) * 100 + 0.5)
    r["route"] = ("E" if r["role"] not in APP_DECIDES else "A" if stage == STAGE[3] else "P" if stage == STAGE[2] and r["score"] >= 45
                  else "A" if helped == APP_HELP[2] else "C")
    r["route_name"] = APP_ROUTES[r["route"]]
    return r


def app_answers(r: dict) -> list[tuple[str, str]]:
    return [(q, (pi.REV_ANSWER if i in APP_REV else pi.ANSWER)[r["scores"][i]]) for i, (_, q) in enumerate(APP_Q)]


def app_text(r: dict) -> str:
    head = ("TEST: " if r["test"] else "") + ("PRIORITY: " if r["route"] in "AP" else "")
    return "\n".join([f"{head}New CQC application check, {r['score']} out of 100", f"{r['name']}, {r['email']}",
                      f"{r['role']}, {r['type']}", f"Where they are: {r['rating'] or 'not given'}", "",
                      f"Wants most: {r['want'] or 'not given'}", f"Already tried: {', '.join(r['tried']) or 'not given'}",
                      f"Help that would suit: {r['help'] or 'not given'}", f"In their words: {r['message'] or 'nothing added'}",
                      f"Sent to: {r['route_name']}", f"Came from: {r['source']}",
                      f"Marketing emails: {'yes' if r['optin'] else 'no, personal reply only'}", "",
                      ", ".join(f"{k} {v}%" for k, v in r["areas"].items()), ""]
                     + [f"{i}. {q}\n   {a}" for i, (q, a) in enumerate(app_answers(r), 1)])


# ---------------------------------------------------------------- families
WHO = ["My mum", "My dad", "My partner", "My grown-up son or daughter", "Someone else", "Myself"]
GOING = ["Everyday things are getting harder", "Coming home from hospital", "Worry about being alone",
         "The person who helps most is worn out", "Unhappy with the care in place now", "Worried someone is being hurt or neglected"]
SOON = ["In the next few days", "In the next few weeks", "Planning ahead"]
AMOUNT = ["A few hours a week", "Visits every day", "Someone there most of the day and night", "Not sure yet"]
WHERE = ["At home, where they are now", "Their own place, with support nearby", "Open to moving to a care home", "Not sure yet"]
PAY = ["Council help, if possible", "Own savings or income", "A bit of both", "No idea yet"]
FITS = {"visit": "Visiting home care", "live": "Live-in care", "sl": "Supported living", "ask": "Council assessment first", "home": "Care home"}


def parse_family(p) -> dict | None:
    if not isinstance(p, dict) or pi._clean(p.get("website"), 10):
        return None
    rid, name, contact = str(p.get("id", "")), pi._clean(p.get("name"), 60), pi._clean(p.get("contact"), 160)
    digits = re.sub(r"\D", "", contact)
    mail = bool(pi.EMAIL.match(contact))
    if not pi.ID.match(rid) or not name or p.get("consent") is not True or not (mail or 10 <= len(digits) <= 15):
        return None
    going = p.get("going") if isinstance(p.get("going"), list) else []
    return {"id": rid, "event": "finish", "name": name, "contact": contact.lower() if mail else contact,
            "email": contact.lower() if mail else "", "share": p.get("share") is True,
            "source": re.sub(r"[^a-z0-9_-]", "", str(p.get("src", "")).lower())[:30] or "direct",
            "test": contact.lower().endswith("@example.com") or digits.startswith("07700900"),
            "at": datetime.now(pi.UK).isoformat(timespec="seconds"), "who": pi._pick(WHO, p.get("who")),
            "going": [g for g in (pi._pick(GOING, i) for i in going[:6]) if g], "soon": pi._pick(SOON, p.get("soon")),
            "amount": pi._pick(AMOUNT, p.get("amount")), "where": pi._pick(WHERE, p.get("where")), "pay": pi._pick(PAY, p.get("pay")),
            "site": "sw" if p.get("site") == "sw" else "tv",   # which Care Finder they came from
            "town": pi._clean(p.get("town"), 40) if p.get("town") != "other" else "Somewhere else", "fit": FITS.get(p.get("fit"), "")}


SITE_NAME = {"sw": "South West", "tv": "Thames Valley"}


def _fam_head(r: dict) -> list[str]:
    head = "TEST: " if r["test"] else ""
    if GOING[5] in r["going"]:
        head += "SAFEGUARDING WORRY, reply today: "
    elif r["soon"] == SOON[0]:
        head += "URGENT: "
    return [f"{head}{SITE_NAME.get(r.get('site'), 'Thames Valley')} Care Finder: a family has asked for help finding care", f"{r['name']}, {r['contact']}",
            f"Looking for: {r['who']}. Nearest town: {r['town']}", f"Needed: {r['soon']}", f"May suit: {r['fit']}",
            "You can pass their details to up to three local services: " + ("YES" if r["share"] else "NO, reply yourself only"),
            f"Came from: {r['source']}"]


def fam_alert(r: dict) -> str:
    return "\n".join(_fam_head(r) + ["", "Their answers are in the email copy."])


def fam_text(r: dict) -> str:
    return "\n".join(_fam_head(r) + ["", f"What's going on: {', '.join(r['going'])}", f"Help wanted: {r['amount']}",
                                     f"Where they'd like to live: {r['where']}", f"Paying for it: {r['pay']}", "",
                                     "They agreed that we can use these answers to help them. Delete them when they no longer need help, "
                                     "or after 12 months at the latest."])


# ---------------------------------------------------------------- shared
def page(name: str) -> str:
    return (Path(__file__).parent / "assets" / f"{name}.html").read_text(encoding="utf-8")


def handle_app(store, payload, notify, ip=""):
    return pi.handle(store, payload, notify, ip, parse_fn=parse_app, text_fn=app_text, key=APP_KEY)


def handle_family(store, payload, notify, ip=""):
    import care_outreach

    return care_outreach.handle(store, payload, notify, ip)


def _csv(head: list, rows: list) -> str:
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(head)
    for r in rows:
        w.writerow([pi._cell(x) for x in r])
    return f.getvalue()


def command(text: str, store, send_document) -> str | None:
    t = text.strip().lower()
    gone = re.match(r"^family delete (.+)$", t)
    if t not in ("applications", "applications csv", "families", "families csv") and not gone:
        return None
    fam = t.startswith("famil")
    raw = [json.loads(v) for v in store.r.hvals(FAM_KEY if fam else APP_KEY)] if store.r else []
    if gone:
        import care_outreach

        want = re.sub(r"\s", "", gone.group(1))
        hits = [r for r in raw if re.sub(r"\s", "", r["contact"].lower()) == want]
        for r in hits:
            store.r.hdel(FAM_KEY, r["id"])
            care_outreach.forget(r)
        return (f"Deleted {len(hits)} from the families list. Delete the email copy in Gmail too." if hits else "No family found with that email or phone number.")
    rows = sorted((r for r in raw if not r.get("test")), key=lambda r: r["at"], reverse=True)
    done = [r for r in rows if r["event"] == "finish"]
    when = lambda r: r["at"][:16].replace("T", " ")
    if t.endswith("csv"):
        if not done:
            return "Nothing to send yet."
        if fam:
            out = _csv(["Date", "Name", "Contact", "Can share with services", "Looking for", "Town", "Needed", "May suit", "What's going on",
                        "Help wanted", "Where", "Paying", "Came from"],
                       [[when(r), r["name"], r["contact"], "yes" if r["share"] else "no", r["who"], r["town"], r["soon"], r["fit"],
                         ", ".join(r["going"]), r["amount"], r["where"], r["pay"], r["source"]] for r in done])
        else:
            out = _csv(["Date", "Name", "Email", "Role", "Service", "Stage", "Score", *APP_AREAS, "Wants most", "Already tried", "Help wanted",
                        "Message", "Sent to", "Came from", "Marketing opt-in", *[f"Question {i}" for i in range(1, 11)]],
                       [[when(r), r["name"], r["email"], r["role"], r["type"], r["rating"], r["score"], *[r["areas"][a] for a in APP_AREAS],
                         r["want"], ", ".join(r["tried"]), r["help"], r["message"], r["route_name"], r["source"], "yes" if r["optin"] else "no",
                         *[f"{q} {a}" for q, a in app_answers(r)]] for r in done])
        send_document("families.csv" if fam else "application-leads.csv", out, "Every family who asked for help" if fam else "Every finished application check")
        return f"Sent: {len(done)}."
    if fam:
        lines = [f"Families who asked for help: {len(done)}", ""] + [
            f"{r['at'][:10]} {r['name']}, {r['contact']}, {r['town']}, {r['soon'].lower()}, {'can share' if r['share'] else 'do not share'}" for r in done[:10]]
        return "\n".join(lines + ["", "families csv sends the full list."])
    lines = [f"Application checks: {len(rows)} started, {len(done)} finished.", ""] + [
        f"{r['at'][:10]} {r['name']}, {r['email']}, {r['rating']}, {r['score']}/100, {r['route_name']}" for r in done[:10]]
    return "\n".join(lines + ["", "applications csv sends every answer."])
