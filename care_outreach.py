"""Automatic emails for Thames Valley Care Finder (30 Dec 2026). Families come from /family-care (more_checks.py).

Families who left an email address:
  1. straight away: their plan. If they ticked "pass my details on", it carries a button to confirm.
  2. two days later, 10:00 UK: one check-in. That is the last automatic email.
  Nothing automatic goes to a family worried about someone being hurt: the person causing harm may read that inbox.
Care services that have claimed their listing (added with "provider add"):
  get an enquiry only after the family has pressed the confirm button. Three at most, rated Good or Outstanding, covering
  that town and type of care, whoever has waited longest first. Paying for a Featured place never changes this order.
Yeukai: urgent families at once, everyone else in one round-up at 08:30. Every enquiry is also copied to the Care Finder mailbox.

OFF for real families until Yeukai sends "family emails on". Test entries always go to his own inbox.
Telegram: family emails [on|off], family numbers, providers, provider remove <email>,
          provider add Name | email | Oxford, Witney | home care, live-in | Good
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import threading
from datetime import datetime, timedelta

import more_checks as mc
import prove_it as pi

PROV, FLAG, ROUND, COUNTS = "wln:care_providers", "wln:family_emails", "wln:family_roundup", "wln:family_counts"
SITE = "https://thamesvalleycarefinder.co.uk"
BASE = os.getenv("REPLIES_URL", "https://wln-replies.onrender.com").rstrip("/")
MAILBOX = "team@thamesvalleycarefinder.co.uk"
TOWNS = {"Abingdon": "home-care-abingdon", "Banbury": "home-care-banbury", "Didcot": "home-care-didcot"}
ALL_TOWNS = ("Abingdon,Amersham,Ascot,Aylesbury,Banbury,Beaconsfield,Bicester,Bourne End,Bracknell,Buckingham,Chesham,Chipping Norton,"
             "Cowley,Crowthorne,Didcot,Faringdon,Gerrards Cross,Henley-on-Thames,High Wycombe,Hungerford,Iver,Kidlington,Maidenhead,"
             "Marlow,Milton Keynes,Newbury,Newport Pagnell,Olney,Oxford,Princes Risborough,Reading,Slough,Thame,Thatcham,Wallingford,"
             "Wantage,Windsor,Witney,Wokingham,Woodstock").split(",")
TYPE = {"Visiting home care": "home care", "Council assessment first": "home care", "Live-in care": "live-in care",
        "Supported living": "supported living"}
_lock = threading.Lock()


def worried(r: dict) -> bool:
    return mc.GOING[5] in r["going"]


def is_on(store) -> bool:
    return bool(store.r and store.r.get(FLAG) == "on")


def token(rid: str) -> str:
    return hmac.new(os.getenv("APPROVALS_KEY", "").encode(), f"family:{rid}".encode(), hashlib.sha256).hexdigest()[:32]


def town_url(town: str) -> str:
    return f"{SITE}/{TOWNS.get(town, town.lower().replace(' ', '-'))}" if town in ALL_TOWNS else f"{SITE}/search_results"


def _mail(r: dict, to: str, name: str, subject: str, blocks: list[str], tag: str, at: datetime | None = None, reply: str = "") -> str:
    """Sends through Brevo and returns its message id. Test entries go to Yeukai's inbox, now."""
    import briefing

    if r["test"]:
        to, subject, at = briefing.REPLY_TO, f"TEST: {subject}", None
    body = "".join(b if b.startswith("<") else f"<p>{b}</p>" for b in blocks)
    msg = {"sender": {"name": "Thames Valley Care Finder", "email": briefing.SENDER["email"]}, "to": [{"email": to, "name": name}],
           "replyTo": {"email": reply or briefing.REPLY_TO}, "subject": subject, "tags": [tag],
           "htmlContent": f'<div style="font:16px/1.6 Arial,sans-serif;color:#1f2937;max-width:600px">{body}</div>'}
    if at:
        msg["scheduledAt"] = at.isoformat(timespec="seconds")
    res = briefing._brevo("POST", "/smtp/email", msg)
    if res.status_code >= 300:
        raise RuntimeError(f"Brevo said {res.status_code}")
    return str((res.json() or {}).get("messageId") or "")


SIGN = ("Yeukai Kajidori<br>Thames Valley Care Finder<br><span style='font-size:14px;color:#4b5563'>Run by the Well-Led Network, a trading name of "
        "The Kajidori Collective Ltd. Free for families, with no referral fees.</span>")
BTN = '<p><a href="{u}" style="display:inline-block;background:#1b4d3e;color:#ffffff;font-weight:bold;text-decoration:none;padding:14px 24px;border-radius:24px">{t}</a></p>'


def _a(url: str, text: str) -> str:
    return f'<a href="{url}" style="color:#1b4d3e">{text}</a>'


def plan_blocks(r: dict) -> list[str]:
    me, fit, town = r["who"] == mc.WHO[5], r["fit"], r["town"]
    out = [f"Hello {html.escape(r['name'])},",
           "Thank you for using Thames Valley Care Finder. Arranging care is a lot to take in, so here is your plan in one place."]
    why = {"Visiting home care": "A care worker visits at agreed times, for as little or as much as is needed. You can start small and add more later.",
           "Live-in care": "One care worker lives in the home and helps through the day. Ask each service who covers their breaks and what happens at night.",
           "Supported living": "Someone has their own home or tenancy, with support staff to help them live the life they want. The council is usually involved, so an assessment comes first.",
           "Council assessment first": "The council can work out with you how much help is needed. It's free, whatever your savings.",
           "Care home": f"We list care at home, not care homes. You can {_a('https://www.cqc.org.uk/care-services', 'search every care home on the CQC website')}."}[fit]
    out.append(f"<p><b>What may fit: {fit}</b><br>{why}</p>")
    steps = []
    if mc.GOING[1] in r["going"]:
        steps.append("Speak to the ward before discharge. Ask who is planning it and what support will be in place on day one.")
    if r["soon"] == mc.SOON[0]:
        steps.append("Ring three services today and ask the earliest day they could start." + ("" if r["pay"] == mc.PAY[1] else " Ring the council too, and say it's urgent."))
    elif fit in ("Visiting home care", "Live-in care"):
        steps.append("Shortlist three services and read what CQC says about each one before you ring." if r["soon"] == mc.SOON[1]
                     else ("Write down what matters most to you, for whoever helps later." if me else "Ask them what matters most to them, and write it down for whoever helps later."))
    if r["pay"] == mc.PAY[1]:
        steps.append(f"Turn any quote into a yearly figure with our {_a(SITE + '/care-cost-guide', 'free cost guide')}.")
    else:
        steps.append(f"Ask the council for a care needs assessment. {_a(SITE + '/council-assessment-finder', 'Find the right council here')}.")
    if mc.GOING[3] in r["going"]:
        steps.append("Whoever does the caring can ask the council for a carer's assessment. That's free too.")
    out.append("<p><b>What to do first</b></p><ol>" + "".join(f"<li>{s}</li>" for s in steps) + "</ol>")
    if fit in ("Visiting home care", "Live-in care", "Supported living"):
        out.append(f"<p>{_a(town_url(town), 'See CQC-registered services near ' + html.escape(town) if town in ALL_TOWNS else 'Search for services near you')}</p>")
    out.append("<p><b>Ask every service</b></p><ul><li>Can we meet the people who will visit?</li><li>What happens if a care worker is off sick?</li>"
               "<li>What are your full fees, in writing?</li><li>What did CQC ask you to improve, and what have you done about it?</li></ul>")
    if r["share"] and fit in TYPE and town in ALL_TOWNS:
        out += ["<p><b>Would you like local services to contact you?</b><br>You said we could pass your details on. Press the button to confirm, and we'll send "
                "your name, contact details, town, how soon you need help and the type of care to up to three services rated Good or Outstanding. "
                "If we have no match near you yet, we'll tell you.</p>", BTN.format(u=f"{BASE}/family-care/yes/{r['id']}/{token(r['id'])}", t="Yes, pass my details on")]
    out += ["If you're stuck on anything, just reply to this email. This is a starting point, not a care assessment.", f"<p>{SIGN}</p>"]
    return out


def checkin_blocks(r: dict) -> list[str]:
    return [f"Hello {html.escape(r['name'])},", "I wanted to see how you're getting on. Have you managed to speak to anyone yet?",
            f"If you have, I hope it went well. If not, pick just one service from {_a(town_url(r['town']), 'the list')} and ring them today. One call is enough to get started.",
            "If something is getting in the way, reply and tell me what it is.",
            "This is the last automatic email you'll get from us. If you'd like us to delete your details, reply \"delete\".", f"<p>{SIGN}</p>"]


def email_family(store, r: dict) -> str:
    if r.get("site") == "sw":   # the plan email names Thames Valley pages and services
        return "skipped: South West, personal reply only"
    if not r["email"]:
        return "skipped: phone number only"
    if worried(r):
        return "skipped: safeguarding worry, personal reply only"
    if not (r["test"] or is_on(store)):
        return "skipped: family emails are off"
    if not os.getenv("APPROVALS_KEY"):
        return "failed: APPROVALS_KEY is not set"
    _mail(r, r["email"], r["name"], "Your care plan, and what to do first", plan_blocks(r), "family-plan")
    at = (datetime.now(pi.UK) + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    r["checkin_id"] = _mail(r, r["email"], r["name"], "Did you manage to speak to anyone?", checkin_blocks(r), "family-checkin", at)
    store.r.hset(mc.FAM_KEY, r["id"], json.dumps(r))
    return "ok"


def forget(r: dict) -> None:
    """Stops the check-in when a family's details are deleted."""
    if r.get("checkin_id"):
        import briefing
        from urllib.parse import quote

        try:
            briefing._brevo("DELETE", f"/smtp/email/{quote(r['checkin_id'], safe='')}")
        except Exception as exc:
            print("[family] check-in not cancelled:", type(exc).__name__)


# ---------------------------------------------------------------- care services
def providers(store) -> list[dict]:
    return [json.loads(v) for v in store.r.hvals(PROV)] if store.r else []


def matches(store, r: dict) -> list[dict]:
    kind = TYPE.get(r["fit"])
    ok = [p for p in providers(store) if kind in p["types"] and r["town"] in p["towns"] and p["rating"] in ("Good", "Outstanding")]
    return sorted(ok, key=lambda p: (p.get("last", ""), p["name"]))[:3]


def provider_blocks(p: dict, r: dict) -> list[str]:
    kind = TYPE[r["fit"]]
    return [f"Hello {html.escape(p['name'])} team,", f"A family near {html.escape(r['town'])} is looking for {kind}, and has asked for local services to get in touch.",
            f"<p><b>{html.escape(r['name'])}</b><br>{html.escape(r['contact'])}<br>Needed: {r['soon'].lower()}</p>",
            "They've been in touch with us today or very recently, and up to two other services have the same details.",
            "There's no fee for this enquiry. Please use these details only to answer it, and delete them if you don't end up working together.",
            "If you can't help with this one, reply and let me know.", f"<p>{SIGN}</p>"]


def confirm(store, rid: str, tok: str, notify) -> str | None:
    """The family pressed the button. Returns the message to show them, or None when the link is not valid."""
    if not store.r or not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(token(rid), tok):
        return None
    with _lock:
        raw = next((v for v in store.r.hvals(mc.FAM_KEY) if json.loads(v)["id"] == rid), None)
        r = json.loads(raw) if raw else None
        if not r or not r["share"] or worried(r):
            return None
        if r.get("confirmed"):
            return "We already have this. There's nothing else you need to do."
        r["confirmed"] = datetime.now(pi.UK).isoformat(timespec="seconds")
        store.r.hset(mc.FAM_KEY, rid, json.dumps(r))
    found = [{"name": "Example Care", "email": "example", "id": ""}] if r["test"] else matches(store, r)
    sent, failed = [], []
    for p in found:
        try:
            _mail(r, p["email"], p["name"], f"A family near {r['town']} is looking for {TYPE[r['fit']]}", provider_blocks(p, r), "care-enquiry", reply=r["email"])
            sent.append(p["name"])
            if p.get("id"):
                p["last"], p["count"] = r["confirmed"], p.get("count", 0) + 1
                store.r.hset(PROV, p["id"], json.dumps(p))
        except Exception as exc:
            failed.append(f"{p['name']} ({type(exc).__name__})")
    r["sent_to"] = sent
    store.r.hset(mc.FAM_KEY, rid, json.dumps(r))
    head = "TEST: " if r["test"] else ""
    notify(f"{head}{r['name']} near {r['town']} confirmed they want services to contact them ({TYPE[r['fit']]}, {r['soon'].lower()}).\n"
           + (f"Sent to: {', '.join(sent)}" if sent else f"No claimed service covers {r['town']} for this yet. Please reply to them: {r['contact']}")
           + (f"\nNot sent: {', '.join(failed)}" if failed else ""))
    return (f"We've passed your details to {len(sent)} local service{'s' if len(sent) != 1 else ''}, and they'll contact you directly." if sent
            else "We don't have a match near you yet, so we'll reply to you ourselves within one working day.")


def confirm_page(message: str = "", ask: bool = False) -> str:
    inner = ('<h1>Pass your details to local services?</h1><p>We\'ll send your name, contact details, town, how soon you need help and the type of care to up to three '
             'services rated Good or Outstanding. It\'s free.</p><form method="post"><button>Yes, pass my details on</button></form>'
             if ask else f"<h1>{'Thank you' if message else 'This link has expired'}</h1><p>{html.escape(message) or 'Please reply to our email and we will help you.'}</p>")
    return ('<!DOCTYPE html><html lang="en-GB"><head><meta charset="utf-8"><title>Thames Valley Care Finder</title><meta name="robots" content="noindex">'
            '<meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#f8f7f4;color:#1f2937;font:17px/1.6 Arial,sans-serif}'
            'main{max-width:600px;margin:auto;padding:40px 18px}h1{font:600 30px/1.2 Georgia,serif}button{background:#1b4d3e;color:#fff;border:0;border-radius:26px;font:700 17px Arial;padding:16px 28px;cursor:pointer}'
            f'</style></head><body><main><p><b>Thames Valley Care Finder</b></p>{inner}</main></body></html>')


# ---------------------------------------------------------------- a new family
def handle(store, payload, notify, ip: str = "") -> tuple[dict, int]:
    import briefing

    r = mc.parse_family(payload)
    if not r or re.search(r"https?:|www\.|[/@<>\d]", r["name"]):   # links or numbers in the name box are junk
        return {"ok": False}, 400
    dup = False
    if store.r:
        if store.r.exists(pi.SEEN + r["id"]):
            return {"ok": True, "repeat": True}, 200
        if ip:
            k = "wln:family_ip:" + hashlib.sha256(ip.encode()).hexdigest()[:20]
            n = store.r.incr(k)
            if n == 1:
                store.r.expire(k, 3600)
            if n > 6:
                return {"ok": False}, 429
        who = "wln:family_seen:" + hashlib.sha256(re.sub(r"\s", "", r["contact"]).encode()).hexdigest()[:24]
        dup = bool(store.r.exists(who)) and not worried(r) and not r["test"]   # same person again within a day: keep it, stay quiet
        store.r.setex(who, 86400, "1")
    urgent = worried(r) or r["soon"] == mc.SOON[0]
    r["listed"] = urgent or dup or r["test"]
    out = {}

    def attempt(label, fn):
        try:
            out[label] = fn() or "ok"
        except Exception as exc:
            out[label] = f"failed: {type(exc).__name__}"
            print(f"[family] {label} {out[label]}")

    def copy():
        text = mc.fam_text(r)
        res = briefing._brevo("POST", "/smtp/email", {
            "sender": briefing.SENDER, "to": [{"email": briefing.REPLY_TO if urgent or r["test"] else MAILBOX}],
            "replyTo": {"email": r["email"] or briefing.REPLY_TO, "name": r["name"]}, "subject": text.split("\n")[0] + f": {r['name']}",
            "htmlContent": f'<div style="font:16px/1.5 Arial,sans-serif">{html.escape(text).replace(chr(10), "<br>")}</div>', "tags": ["family-lead"]})
        if res.status_code >= 300:
            raise RuntimeError(str(res.status_code))

    if store.r:
        attempt("store", lambda: store.r.hset(mc.FAM_KEY, r["id"], json.dumps(r)) and None)
    if not dup:
        attempt("copy", copy)
        attempt("family_email", lambda: email_family(store, r))
    problems = [f"{k} {v}" for k, v in out.items() if v.startswith("failed")]
    if urgent or r["test"] or problems:
        attempt("telegram", lambda: notify(mc.fam_alert(r) + ("\n\nPlease check: " + "; ".join(problems) if problems else "")))
    saved = any(out.get(k) == "ok" for k in ("store", "copy", "telegram"))
    if saved and store.r:
        store.r.setex(pi.SEEN + r["id"], 7 * 86400, "1")
    return ({"ok": saved, **({"detail": out} if r["test"] else {})}, 200 if saved else 503)


def roundup(store, notify, now: datetime | None = None) -> str:
    """Called every ten minutes. One message a day at 08:30 UK, only when there are new families."""
    import briefing

    now = now or datetime.now(pi.UK)
    if not store.r or (now.hour, now.minute) < (8, 30):
        return "waiting"
    with _lock:
        if store.r.get(ROUND) == now.date().isoformat():
            return "done"
        store.r.set(ROUND, now.date().isoformat())
    new = sorted((r for r in map(json.loads, store.r.hvals(mc.FAM_KEY)) if not r.get("listed", True)), key=lambda r: r["at"])
    if not new:
        return "none"
    text = f"Care Finder round-up: {len(new)} new famil{'y' if len(new) == 1 else 'ies'}.\n\n" + "\n\n".join(
        f"{r['name']}, {r['contact']}\n{r['fit']} near {r['town']}{' (South West site)' if r.get('site') == 'sw' else ''}, {r['soon'].lower()}. "
        + ("Confirmed, services contacted: " + ", ".join(r["sent_to"]) if r.get("sent_to") else "Confirmed, no service match: please reply" if r.get("confirmed")
           else "Not confirmed yet" if r["share"] and r["email"] else "Wants a reply from you") for r in new)
    notify(text)
    briefing._brevo("POST", "/smtp/email", {"sender": briefing.SENDER, "to": [{"email": briefing.REPLY_TO}], "subject": text.split("\n")[0],
                    "htmlContent": f'<div style="font:16px/1.5 Arial,sans-serif">{html.escape(text).replace(chr(10), "<br>")}</div>', "tags": ["family-roundup"]})
    for r in new:
        r["listed"] = True
        store.r.hset(mc.FAM_KEY, r["id"], json.dumps(r))
    return f"sent {len(new)}"


def in_background(store, notify) -> None:
    def go():
        try:
            roundup(store, notify)
        except Exception as exc:
            print("[family round-up] failed:", type(exc).__name__, exc)

    threading.Thread(target=go, daemon=True).start()


def count(store, p) -> None:
    """A finished plan, counted with no personal details: month, town and type of care only."""
    town, fit = (p or {}).get("town"), mc.FITS.get((p or {}).get("fit"))
    if store.r and fit and town in ALL_TOWNS and p.get("src") != "test":
        store.r.hincrby(COUNTS, f"{datetime.now(pi.UK):%Y-%m}|{town}|{fit}", 1)


# ---------------------------------------------------------------- Telegram
def command(text: str, store) -> str | None:
    raw, t = text.strip(), text.strip().lower()
    if not re.match(r"^(family emails|family numbers|providers$|provider (add|remove) )", t) or not store.r:
        return None
    if t.startswith("family emails"):
        if t in ("family emails on", "family emails off"):
            store.r.set(FLAG, t.rsplit(" ", 1)[1])
        return f"Automatic family emails are {'ON' if is_on(store) else 'OFF'}."
    if t == "family numbers":
        by: dict = {}
        for k, v in store.r.hgetall(COUNTS).items():
            m, town, _ = k.split("|")
            by.setdefault(m, {})[town] = by.setdefault(m, {}).get(town, 0) + int(v)
        return "\n\n".join(f"{m}: {sum(x.values())} care plans finished\n" + "\n".join(f"{a}: {b}" for a, b in sorted(x.items(), key=lambda y: -y[1])[:12])
                           for m, x in sorted(by.items(), reverse=True)[:3]) or "No care plans finished yet."
    if t == "providers":
        ps = sorted(providers(store), key=lambda p: p["name"])
        return "\n\n".join(f"{p['name']}, {p['email']}\n{', '.join(p['towns'])}. {', '.join(p['types'])}. {p['rating']}. Enquiries sent: {p.get('count', 0)}" for p in ps) or \
            "No claimed services yet. Add one like this:\nprovider add Name | email | Oxford, Witney | home care, live-in | Good"
    if t.startswith("provider remove "):
        hit = next((p for p in providers(store) if p["email"] == t[16:].strip()), None)
        if hit:
            store.r.hdel(PROV, hit["id"])
        return f"Removed {hit['name']}." if hit else "No service with that email."
    f = [x.strip() for x in raw[13:].split("|")]
    if len(f) != 5 or not f[0] or not pi.EMAIL.match(f[1]):
        return "Please use: provider add Name | email | Oxford, Witney | home care, live-in | Good"
    asked = [x.strip() for x in f[2].split(",") if x.strip()]
    towns = [a for a in ALL_TOWNS if a.lower() in [x.lower() for x in asked]]
    types = [n for n, k in (("home care", "home"), ("live-in care", "live"), ("supported living", "supported")) if k in f[3].lower()]
    if len(towns) != len(asked) or not types or f[4].title() not in ("Good", "Outstanding", "Requires Improvement", "Not Yet Rated"):
        return "Not added. Check the towns match the Care Finder, the care is home care, live-in or supported living, and the rating is Good, Outstanding, Requires Improvement or Not yet rated."
    p = {"id": hashlib.sha256(f[1].lower().encode()).hexdigest()[:16], "name": f[0][:80], "email": f[1].lower(), "towns": towns, "types": types, "rating": f[4].title()}
    store.r.hset(PROV, p["id"], json.dumps(p))
    return f"Added {p['name']}: {', '.join(towns)}, {', '.join(types)}, {p['rating']}." + ("" if p["rating"] in ("Good", "Outstanding") else " Enquiries only go to services rated Good or Outstanding.")
