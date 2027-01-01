"""Send log for the Render radar job.

Render cannot write to the bot's computer. Every confirmed send is written to Render logs and
Redis, and actual Gmail sends are also copied into a private Gmail label by IMAP append (no email
is sent). If the requested directory exists on this machine, write there as well.
"""
import email
import imaplib
import json
import os
import ssl
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
KEY = "wln:auto_sent"
LOCAL = Path("/workspace/well-led-network/team/auto-sent")
LABEL = "WLN auto-sent"


def clean(v):
    return " ".join(str(v or "").split()).replace("|", "/")


def entries(store):
    if store.r:
        return [json.loads(x) for x in store.r.lrange(KEY, 0, -1)]
    return store._load().get(KEY, [])


def followup_count_for(store, addr):
    addr = str(addr or "").strip().lower()
    return sum(1 for e in entries(store) if e.get("recipient") == addr and e.get("step") != "first")


def record(store, recipient, subject, step, message_id=None, persist_gmail=False):
    now = datetime.now(UK)
    day = now.strftime("%Y-%m-%d")
    reason = "CQC radar first email" if step == "first" else (
        "CQC radar one-off check-in" if step == "old" else "CQC radar follow-up " + step)
    parts = [now.strftime("%H:%M") + " UK", "Render wln-followups-send", clean(recipient),
             clean(subject), reason]
    if message_id:
        parts.append("Message-ID " + clean(message_id))
    line = " | ".join(parts)
    entry = {"id": uuid.uuid4().hex, "date": day, "recipient": str(recipient).strip().lower(),
             "subject": str(subject or ""), "step": step, "line": line,
             "message_id": message_id if isinstance(message_id, str) else ""}
    errors = []
    try:
        print("[auto-sent] " + day + " | " + line, flush=True)
    except Exception as exc:
        errors.append("stdout: " + type(exc).__name__)
    try:
        if store.r:
            store.r.rpush(KEY, json.dumps(entry, ensure_ascii=False))
        else:
            d = store._load()
            d.setdefault(KEY, []).append(entry)
            store._save(d)
    except Exception as exc:
        errors.append("store: " + type(exc).__name__)
    try:
        import fcntl
        if LOCAL.is_dir():
            with open(LOCAL / ".auto-send.lock", "a", encoding="utf-8") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    with open(LOCAL / (day + ".md"), "a", encoding="utf-8") as f:
                        f.write(line + "\n")
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)
    except Exception as exc:
        errors.append("local file: " + type(exc).__name__)
    if persist_gmail:
        m = None
        try:
            account = os.getenv("GMAIL_ACCOUNT", "kajidoricollective@gmail.com")
            m = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ssl.create_default_context(), timeout=60)
            m.login(account, os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""))
            mailbox = '"' + LABEL + '"'
            typ, _ = m.select(mailbox)
            if typ != "OK":
                typ, _ = m.create(mailbox)
                if typ != "OK":
                    raise RuntimeError("could not create log label")
            msg = EmailMessage()
            msg["From"] = account
            msg["Subject"] = "WLN auto-sent " + day
            msg["Date"] = formatdate(localtime=False)
            msg["Message-ID"] = "<" + entry["id"] + "@wln-auto-sent.local>"
            msg.set_content(day + " | " + line + "\n")
            typ, _ = m.append(mailbox, r"(\Seen)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            if typ != "OK":
                raise RuntimeError("could not append log")
        except Exception as exc:
            errors.append("Gmail log: " + type(exc).__name__)
        finally:
            if m is not None:
                try:
                    m.logout()
                except Exception:
                    pass
    if errors:
        print("[auto-sent error] " + "; ".join(errors), flush=True)
        return False
    return True
