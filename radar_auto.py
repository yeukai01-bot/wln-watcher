"""Radar on autopilot: first emails and printed letters go out without Yeukai pressing Send.

Added 8 Dec 2026 at Yeukai's request ("I only want to come in when I have to make a phone call").

First emails (on by default):
  * Each weekday from 09:00 UK, the wln-followups-send cron job sends every radar first email that is
    still waiting by hand: radar leads from the last RECENT_DAYS days that may be emailed (company number +
    email found), are not queued in SalesBlink, not a one-off review, not held, not suppressed, and not
    already in Gmail Sent. Same text the bot drafted (the free Report Review email), from Yeukai's Gmail.
  * At most DAILY_CAP a day, 20 seconds apart. Once sent, the existing follow-up series (followups.py)
    finds them in Gmail Sent and carries on: day 2, 7, 28, 45. Replies stop everything.
  * The morning radar message says which ones will go; "hold P2" keeps one back, "radar auto off" stops all.

Printed letters (OFF until Yeukai turns them on, because they cost money):
  * "letters auto on": each weekday from 11:00 UK, every letter waiting is posted ("post all" rules: held ones
    with a serious CQC notice stay back), within the LETTERS_CAP monthly cap. "letters auto off" stops it.

Telegram:
  radar auto        what is on and what went out today
  radar auto on|off first emails on or off
  letters auto on|off
  hold P2 / unhold P2   keep one of today's radar emails back
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import ssl
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
FLAGS = "wln:radar_auto"
DONE = "wln:radar_auto_done"   # {"emails": "YYYY-MM-DD", "letters": "YYYY-MM-DD"}
SEND_AT = (9, 0)   # the first run of the wln-followups-send cron (09:00 UK)
LETTERS_AT = (11, 0)
RECENT_DAYS = int(os.getenv("RADAR_AUTO_DAYS", "3"))
DAILY_CAP = int(os.getenv("RADAR_AUTO_CAP", "15"))


# ------------------------------------------------------------------ settings

def _get(store, key: str, default):
    if store.r:
        v = store.r.get(key)
        return json.loads(v) if v else default
    return store._load().get(key, default)


def _set(store, key: str, value) -> None:
    if store.r:
        store.r.set(key, json.dumps(value))
        return
    d = store._load()
    d[key] = value
    store._save(d)


def flags(store) -> dict:
    f = {"emails": True, "letters": False}
    f.update(_get(store, FLAGS, {}))
    return f


def set_flag(store, name: str, on: bool) -> None:
    f = flags(store)
    f[name] = on
    _set(store, FLAGS, f)


# ------------------------------------------------------------------ who goes today

def eligible(p: dict, suppressed: set, today: date) -> bool:
    if not (p.get("can_email") and p.get("email") and p.get("body") and p.get("subject")):
        return False
    if p.get("sb_queued_at") or p.get("on_request") or p.get("auto_hold") or p.get("auto_sent_at"):
        return False
    if p.get("status") not in ("drafted", None, ""):
        return False
    if p["email"].lower() in suppressed:
        return False
    try:
        day = datetime.strptime(p.get("radar_date", ""), "%Y-%m-%d").date()
    except ValueError:
        return False
    return (today - day).days <= RECENT_DAYS


def due(store, today: date) -> list[dict]:
    suppressed = set(e.lower() for e in store.suppressed())
    seen, out = set(), []
    for p in sorted(store.prospects(), key=lambda x: x.get("radar_date", ""), reverse=True):
        e = (p.get("email") or "").lower()
        if e in seen or not eligible(p, suppressed, today):
            continue
        seen.add(e)
        out.append(p)
    return out[:DAILY_CAP]


def morning_note(made: list[dict]) -> str:
    """Line added to the morning radar message."""
    go = [p["code"] for p in made if p.get("can_email") and not p.get("sb_queued_at")]
    if not go:
        return ""
    return (f"\n\nAutopilot: {', '.join(go)} go out by email automatically from your Gmail at 9:00 this morning, "
            "then the follow-ups run on their own. Reply 'hold P2' to keep one back, or 'radar auto off' to stop.")


# ------------------------------------------------------------------ sending

def _send(p: dict) -> str:
    msg = EmailMessage()
    acct = os.getenv("GMAIL_ACCOUNT", "kajidoricollective@gmail.com")
    msg["From"] = formataddr(("Yeukai Kajidori", acct))
    msg["To"] = p["email"]
    msg["Subject"] = p["subject"]
    msg["Message-ID"] = make_msgid(domain="mail.gmail.com")
    msg.set_content(p["body"])
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as smtp:
        smtp.login(acct, os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""))
        smtp.send_message(msg)
    return msg["Message-ID"]


SAM_FOLDER = os.getenv("SAM_RADAR_FOLDER", "3008")   # "CQC Report Radar"
SAM_STAGE = os.getenv("SAM_EMAILED_STAGE", "1683")   # "Emailed"


def log_to_sam(p: dict) -> str:
    """Add the lead to sam.ai (folder CQC Report Radar, stage Emailed). Returns "" when logged, or the reason not."""
    import requests

    token = os.getenv("SAM_API_TOKEN", "").strip()
    if not token:
        return "no SAM_API_TOKEN"
    name = (p.get("registered_manager") or "").split()
    body = {
        "first_name": name[0] if name else "Registered", "last_name": " ".join(name[1:]) if len(name) > 1 else "Manager",
        "full_name": p.get("registered_manager") or "", "email": p["email"], "phone": p.get("phone") or "",
        "company_name": p.get("location_name") or p.get("provider_name") or "", "website": p.get("website") or "",
        "folder_id": int(SAM_FOLDER), "stage_id": int(SAM_STAGE), "source": "CQC Report Radar",
        "notes": f"CQC report: https://www.cqc.org.uk/location/{p.get('location_id', '')}. Radar email sent automatically "
                 f"{datetime.now(UK):%d %b %Y}. Provider: {p.get('provider_name') or ''}",
    }
    try:
        res = requests.post("https://go.sam.ai/api/v1/crm/leads", json=body, timeout=40,
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        if res.status_code in (200, 201):
            return ""
        return f"HTTP {res.status_code}: {res.text[:120]}"
    except Exception as exc:
        return type(exc).__name__


def _already_sent(m, addr: str, since: date) -> bool:
    import followups

    return bool(followups._search(m, f"in:sent to:{addr} after:{since:%Y/%m/%d}"))


def send_emails(store, send, today: date, sender=None, imap_factory=None) -> str:
    import followups

    todo = due(store, today)
    done = _get(store, DONE, {})
    done["emails"] = today.isoformat()
    _set(store, DONE, done)
    if not todo:
        return "no radar emails waiting"
    sender = sender or _send
    sent, skipped, sam_fail = [], [], []
    m = (imap_factory or followups._imap)()
    try:
        for p in todo:
            try:
                since = datetime.strptime(p["radar_date"], "%Y-%m-%d").date() - timedelta(days=1)
                if _already_sent(m, p["email"], since):
                    p["auto_sent_at"], p["status"] = int(time.time()), "sent"
                    store.put_prospect(p)
                    continue
                sender(p)
            except Exception as exc:
                skipped.append(f"{p.get('code', '')} {p.get('location_name', '')} ({type(exc).__name__})")
                continue
            p["auto_sent_at"], p["status"] = int(time.time()), "sent"
            why = log_to_sam(p)
            p["sam_logged"] = not why
            store.put_prospect(p)
            if why:
                sam_fail.append(why)
            sent.append(f"{p.get('location_name', '')} ({p['email']})")
            time.sleep(20)
    finally:
        try:
            m.logout()
        except Exception:
            pass
    send(("Radar autopilot sent from your Gmail:\n" + "\n".join(sent) if sent else "Radar autopilot: nothing sent.")
         + ("\n\nNot sent: " + "; ".join(skipped) if skipped else "")
         + (f"\n\nLogged in sam.ai (CQC Report Radar, Emailed): {len(sent) - len(sam_fail)} of {len(sent)}"
            + (f". Not logged: {sam_fail[0]}" if sam_fail else "") if sent else "")
         + ("\n\nFollow-ups run on their own; Grok answers replies and sends the booking link. "
            "You hear from me when someone books." if sent else ""))
    return f"sent {len(sent)}"


def post_letters(store, send, today: date) -> str:
    import letters

    done = _get(store, DONE, {})
    done["letters"] = today.isoformat()
    _set(store, DONE, done)
    letters.list_letters(store, os.getenv("REPLIES_URL", "https://wln-replies.onrender.com"))  # builds today's batch
    msg = letters.post(store, "all")
    send("Letters autopilot: " + msg)
    return "letters done"


def tick(store, send, now: datetime | None = None) -> str:
    """Called every 15 minutes from the wln-followups-send cron job (which can reach Gmail SMTP)."""
    import followups

    now = now or datetime.now(UK)
    if now.weekday() >= 5:
        return "weekend"
    f, done, today, hm = flags(store), _get(store, DONE, {}), now.date(), (now.hour, now.minute)
    out = []
    if f["emails"] and followups.enabled() and hm >= SEND_AT and done.get("emails") != today.isoformat():
        out.append(send_emails(store, send, today))
    if f["letters"] and os.getenv("STANNP_API_KEY") and hm >= LETTERS_AT and done.get("letters") != today.isoformat():
        out.append(post_letters(store, send, today))
    return "; ".join(out) or "waiting"


# ------------------------------------------------------------------ Telegram

def _today_codes(store) -> dict:
    return {p.get("code", "").upper(): p for p in store.latest_prospects()}


def handle(text: str, store) -> str | None:
    t = text.strip().lower()
    if t == "radar auto":
        f = flags(store)
        today = datetime.now(UK).date()
        waiting = due(store, today)
        return (f"Radar autopilot. First emails: {'ON' if f['emails'] else 'OFF'}. Printed letters: {'ON' if f['letters'] else 'OFF'}.\n"
                + (("Waiting to go at 9:00: " + ", ".join(f"{p.get('code')} {p.get('location_name')}" for p in waiting))
                   if waiting else "Nothing waiting to go."))
    m = re.match(r"^(radar|letters) auto (on|off)$", t)
    if m:
        name = "emails" if m.group(1) == "radar" else "letters"
        set_flag(store, name, m.group(2) == "on")
        if name == "emails":
            return f"Radar first emails are now {'ON: they go from your Gmail at 9:00 on weekdays' if m.group(2) == 'on' else 'OFF: nothing goes until you turn them back on'}."
        return (f"Printed letters are now {'ON: each weekday at 11:00 every letter waiting is posted, within your monthly cap' if m.group(2) == 'on' else 'OFF: letters only go when you reply post all'}.")
    m = re.match(r"^(hold|unhold)\s+((?:p\d+[\s,]*)+)$", t)
    if m:
        codes = _today_codes(store)
        done, missing = [], []
        for c in re.findall(r"p\d+", m.group(2)):
            p = codes.get(c.upper())
            if not p:
                missing.append(c.upper())
                continue
            p["auto_hold"] = m.group(1) == "hold"
            store.put_prospect(p)
            done.append(f"{c.upper()} {p.get('location_name', '')}")
        verb = "Held back (will not be emailed automatically)" if m.group(1) == "hold" else "Back on autopilot"
        return (f"{verb}: " + ", ".join(done) if done else "Nothing changed.") + (f"\nNot on today's list: {', '.join(missing)}" if missing else "")
    return None
