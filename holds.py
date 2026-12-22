"""Radar holds: providers the first-email autopilot must not email.

Lead Generation (which has Gmail but no Render access) writes holds; the autopilot (radar_auto.send_emails)
reads them from Gmail just before it sends and skips every match, logging each skip.

HOW TO HOLD A PROVIDER
  Create a Gmail DRAFT (or an email to yourself) in kajidoricollective@gmail.com whose subject starts with
  "RADAR HOLD" and whose body has one line per hold, in this format:

      hold: <key> | <reason>

  <key> is any of:
      an email address              info@royalehealthcare.co.uk
      an email domain               royalehealthcare.co.uk   (also matches sub-domains)
      a CQC location or provider id 1-16495221524            (a CQC URL containing the id also works)
      a name                        name: Withins            (case-insensitive part of the service or provider name)
  <reason> is free text, shown in the log and in Telegram.
  Lines that do not start with "hold:" or "release:" are ignored, so the body may carry notes.

  To lift a hold before it expires, add a line:   release: <key>
  in a newer message with the same subject, or trash the message that holds it.
  A hold message is read for HOLD_DAYS (default 14) days after it was written, and only when it was sent from
  the radar Gmail account itself (drafts and emails to self qualify; mail from anyone else is ignored).
  Several messages are fine: they are read oldest first, so a later release overrides an earlier hold.

Emergency fallback: env var RADAR_HOLDS, comma separated keys (same key forms, no reasons).

AUTOMATIC ENFORCEMENT HOLD
  Before sending, the autopilot also reads the provider's latest CQC report page and skips the lead if it says
  CQC is taking regulatory action, has served a warning notice, imposed or proposed conditions, suspension or
  cancellation of registration, or placed the service in special measures. Best effort only: warning notices that
  the report text does not mention are not seen, so Lead Generation's own check stays the safety net.
"""
from __future__ import annotations

import email
import email.utils
import os
import re
from datetime import datetime, timezone
from email import policy

HOLD_SUBJECT = "RADAR HOLD"
HOLD_DAYS = int(os.getenv("RADAR_HOLD_DAYS", "14"))
LINE_RX = re.compile(r"^\s*(hold|release)\s*:\s*(.+?)\s*$", re.I)
CQC_ID_RX = re.compile(r"\b1-\d{6,}\b")
DOMAIN_RX = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}$")


def norm_key(raw: str) -> tuple[str, str] | None:
    """('email'|'domain'|'cqc'|'name', value) for one hold key, or None when it is unusable."""
    k = (raw or "").strip().strip("<>").strip()
    if not k:
        return None
    low = k.lower()
    if low.startswith("name:"):
        v = low[5:].strip()
        return ("name", v) if len(v) >= 4 else None
    m = CQC_ID_RX.search(low)
    if m:
        return ("cqc", m.group(0))
    if "@" in low:
        e = re.search(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", low)
        return ("email", e.group(0)) if e else None
    d = re.sub(r"^https?://", "", low).split("/")[0]
    d = re.sub(r"^www\.", "", d)
    if DOMAIN_RX.match(d):
        return ("domain", d)
    return ("name", low) if len(low) >= 4 else None


def parse_lines(text: str) -> list[tuple[str, tuple[str, str], str]]:
    """[(action, key, reason)] from a hold message body."""
    out = []
    for line in (text or "").splitlines():
        m = LINE_RX.match(line)
        if not m:
            continue
        key_part, _, reason = m.group(2).partition("|")
        key = norm_key(key_part)
        if key:
            out.append((m.group(1).lower(), key, reason.strip()))
    return out


def apply(holds: dict, parsed) -> dict:
    for action, key, reason in parsed:
        if action == "hold":
            holds[key] = reason or "held by Lead Generation"
        else:
            holds.pop(key, None)
    return holds


def env_holds() -> dict:
    holds = {}
    for raw in os.getenv("RADAR_HOLDS", "").split(","):
        key = norm_key(raw)
        if key:
            holds[key] = "held in RADAR_HOLDS"
    return holds


def _body(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_type() == "text/html":
        text = re.sub(r"<(br|/p|/div|/li)[^>]*>", "\n", text, flags=re.I)
        text = re.sub(r"<[^>]+>", "", text)
    return text


def load_holds(m) -> tuple[dict, int]:
    """Read every RADAR HOLD message in Gmail (m is the IMAP connection from followups._imap).
    Returns (holds, number of hold messages read). Raises on any IMAP problem, so the caller can fail closed."""
    import followups

    account = (followups.ACCOUNT or "").lower()
    nums = followups._search(m, f"subject:(RADAR HOLD) newer_than:{HOLD_DAYS}d")
    msgs = []
    for n in nums:
        typ, data = m.fetch(n, "(BODY.PEEK[])")
        if typ != "OK" or not data or not data[0]:
            raise RuntimeError("could not read a RADAR HOLD message")
        msg = email.message_from_bytes(data[0][1], policy=policy.default)
        subject = re.sub(r"^(?:(?:re|fwd?)\s*:\s*)+", "", str(msg.get("Subject", "")).strip(), flags=re.I)
        if not subject.upper().startswith(HOLD_SUBJECT):
            continue
        sender = email.utils.parseaddr(str(msg.get("From", "")))[1].lower()
        if account and sender != account:
            print(f"[radar hold] ignored a RADAR HOLD message from {sender or 'unknown'} (not the radar account)")
            continue
        try:
            when = email.utils.parsedate_to_datetime(str(msg.get("Date", "")))
        except Exception:
            when = datetime.now(timezone.utc)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        msgs.append((when, _body(msg)))
    holds = env_holds()
    for _when, body in sorted(msgs, key=lambda x: x[0]):
        apply(holds, parse_lines(body))
    return holds, len(msgs)


def match(p: dict, holds: dict) -> str:
    """The reason this prospect is held, or '' when it is not."""
    mail = (p.get("email") or "").lower()
    dom = mail.split("@")[-1] if "@" in mail else ""
    ids = {str(p.get("location_id") or "").lower(), str(p.get("provider_id") or "").lower()} - {""}
    names = " ".join([(p.get("location_name") or ""), (p.get("provider_name") or "")]).lower()
    for (kind, value), reason in holds.items():
        if kind == "email" and mail == value:
            return reason
        if kind == "domain" and dom and (dom == value or dom.endswith("." + value)):
            return reason
        if kind == "cqc" and value in ids:
            return reason
        if kind == "name" and value in names:
            return reason
    return ""


# ------------------------------------------------------------------ automatic enforcement check

ENFORCEMENT = [
    (re.compile(r"we are taking (?:further )?(?:regulatory|enforcement) action", re.I), "CQC says it is taking regulatory action"),
    (re.compile(r"warning notices?\b.{0,100}\b(?:served|issued|sent)\b|\b(?:served|issued|sent)\b.{0,60}warning notices?", re.I | re.S),
     "a warning notice has been served"),
    (re.compile(r"special measures", re.I), "special measures"),
    (re.compile(r"(?:imposed|imposing|proposal to impose|intention to impose)\b.{0,40}conditions?|urgent conditions?", re.I | re.S),
     "conditions on registration"),
    (re.compile(r"suspen(?:d|ded|sion)\b.{0,40}registration|registration\b.{0,40}suspen(?:d|ded|sion)|urgent suspension", re.I | re.S),
     "registration suspended"),
    (re.compile(r"(?:proposal|intention|notice)\b.{0,30}to cancel\b|cancel(?:l)?ing (?:the )?registration", re.I | re.S),
     "proposal to cancel registration"),
]


def enforcement_in(text: str) -> str:
    for rx, label in ENFORCEMENT:
        if rx.search(text or ""):
            return label
    return ""


def enforcement_reason(p: dict, site_get=None):
    """'' when nothing found, a short reason when the CQC report says enforcement is live, or None when the
    CQC site could not be read (the caller logs that and carries on: this check is best effort)."""
    try:
        import review

        if site_get is None:
            import prospects

            site_get = prospects._site
        lid = p.get("location_id")
        if not lid:
            return None
        page = site_get(f"/location/{lid}")
        base = review.report_base(page, lid)
        if not base:
            return None
        text = review._main_text(site_get(base))
        return enforcement_in(text)
    except Exception as exc:
        print(f"[radar hold] enforcement check unavailable for {p.get('location_name')}: {type(exc).__name__}")
        return None
