"""Alerts from the Cloudflare sites: consultant sign-ups (end of file) and listing claims from South West Care Finder (southwestcarefinder.co.uk, on Cloudflare).

The site keeps every claim in its own Cloudflare database (table "claims"). This tells Yeukai about it: Telegram plus an
email copy he can reply to. Nothing changes on the site until a claim has been checked against CQC and approved.
Test entries: an @example.com address, or a phone number starting 07700 900.
"""
from __future__ import annotations

import re
from datetime import datetime

import prove_it as pi

KEY = "wln:care_claims"
FREE = {"gmail.com", "googlemail.com", "hotmail.com", "hotmail.co.uk", "outlook.com", "live.co.uk", "yahoo.com", "yahoo.co.uk", "icloud.com", "aol.com"}


def parse(p) -> dict | None:
    if not isinstance(p, dict) or pi._clean(p.get("website"), 10):
        return None
    rid, email = str(p.get("id", "")), pi._clean(p.get("email"), 160).lower()
    r = {k: pi._clean(p.get(k), n) for k, n in {"service": 200, "name": 80, "role": 60, "phone": 30, "about": 1200, "towns": 300, "funding": 200, "prices": 300}.items()}
    digits = re.sub(r"\D", "", r["phone"])
    if not pi.ID.match(rid) or not r["service"] or not r["name"] or not pi.EMAIL.match(email) or not 10 <= len(digits) <= 15:
        return None
    if re.search(r"https?:|www\.|[/@<>\d]", r["name"]):
        return None
    return {**r, "id": rid, "event": "finish", "email": email, "featured": p.get("featured") is True,
            "test": email.endswith("@example.com") or digits.startswith("07700900"), "at": datetime.now(pi.UK).isoformat(timespec="seconds")}


def text(r: dict) -> str:
    service = r["service"] if " " in r["service"] else f"https://southwestcarefinder.co.uk/service/{r['service']}"
    return "\n".join([("TEST: " if r["test"] else "") + ("FEATURED ENQUIRY: " if r["featured"] else "") + "South West Care Finder listing claim",
                      service, f"{r['name']}, {r['role']}", f"{r['email']}, {r['phone']}",
                      "Check first: personal email address, so ring the number on CQC" if r["email"].split("@")[1] in FREE
                      else "Check first: does the email match the service's website?", "",
                      f"About: {r['about'] or 'nothing added'}", f"Areas: {r['towns'] or 'not given'}", f"Ways to pay: {r['funding'] or 'not given'}",
                      f"Prices: {r['prices'] or 'not given'}"])


def handle(store, payload, notify, ip: str = "") -> tuple[dict, int]:
    return pi.handle(store, payload, notify, ip, parse_fn=parse, text_fn=text, key=KEY, marketing=False)


# Consultant sign-ups (well-led-consultants.pages.dev). The site keeps every answer in its own database, then its server tells us.
CONSULTANTS = "wln:consultants"


def parse_consultant(p) -> dict | None:
    if not isinstance(p, dict):
        return None
    rid, email = str(p.get("id", "")), pi._clean(p.get("email"), 160).lower()
    r = {k: pi._clean(p.get(k), n) for k, n in {"name": 80, "business": 120, "phone": 30, "link": 200, "help": 500, "area": 300,
                                                "insurance": 40, "price": 200, "associate": 40}.items()}
    if not pi.ID.match(rid) or not r["name"] or not r["help"] or not pi.EMAIL.match(email) or re.search(r"https?:|www\.|[<>]", r["name"]):
        return None
    return {**r, "id": rid, "event": "finish", "email": email, "at": datetime.now(pi.UK).isoformat(timespec="seconds"),
            "test": email.endswith("@example.com") or re.sub(r"\D", "", r["phone"]).startswith("07700900")}


def consultant_text(r: dict) -> str:
    return "\n".join([("TEST: " if r["test"] else "") + "New consultant sign-up", r["name"] + (f", {r['business']}" if r["business"] else ""),
                      f"{r['email']}, {r['phone']}", f"Link: {r['link'] or 'not given'}", "", f"Helps with: {r['help']}",
                      f"Works in: {r['area'] or 'not given'}", f"Insurance: {r['insurance'] or 'not given'}", f"Usually charges: {r['price'] or 'not given'}",
                      f"Associate work: {r['associate'] or 'not given'}", "", "To check: background, references and insurance. Their full answers are saved."])


def handle_consultant(store, payload, notify, ip: str = "") -> tuple[dict, int]:
    return pi.handle(store, payload, notify, ip, parse_fn=parse_consultant, text_fn=consultant_text, key=CONSULTANTS, marketing=False)


# Sign-in codes for the private admin screen (wln-admin.pages.dev). They only ever go to Yeukai's own Telegram and email.
def send_admin_code(store, payload, notify) -> tuple[dict, int]:
    code = str(payload.get("code", "")) if isinstance(payload, dict) else ""
    if not re.fullmatch(r"[0-9]{8}", code):
        return {"ok": False}, 400
    if store.r:   # stop anyone filling his Telegram with made-up codes
        n = store.r.incr("wln:admin_codes")
        if n == 1:
            store.r.expire("wln:admin_codes", 3600)
        if n > 20:
            return {"ok": False}, 429
    text = f"Your WLN admin sign-in code is {code[:4]} {code[4:]}\nIt works for 10 minutes. If you didn't ask for it, ignore this message and don't share the code."
    sent = 0
    for label, send in (("telegram", lambda: notify(text)), ("email", lambda: _email_code(text))):
        try:
            send()
            sent += 1
        except Exception as exc:
            print(f"[admin-code] {label} failed: {type(exc).__name__}")
    return ({"ok": sent > 0}, 200 if sent else 503)


def _email_code(text: str) -> None:
    import briefing

    res = briefing._brevo("POST", "/smtp/email", {"sender": briefing.SENDER, "to": [{"email": briefing.REPLY_TO}],
                          "subject": "Your WLN admin sign-in code", "textContent": text})
    if res.status_code >= 300:
        raise RuntimeError(f"Brevo said {res.status_code}")
