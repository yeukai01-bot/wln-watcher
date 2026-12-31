"""Sends finished assessments to the growth portal (Muse's follow-up queue) as a signed webhook.

Off until PORTAL_WEBHOOK_SECRET is set in Render. PORTAL_WEBHOOK_URL (https only) is optional and replaces the address below.
While off, nothing is sent and nothing is queued. The email copy and Telegram alert never depend on this file.

Each delivery is a POST of JSON, signed so the portal can check it came from here:
  X-WLN-Event       assessment.completed
  X-WLN-Delivery    the submission id, the same on every retry, so the portal can ignore repeats
  X-WLN-Timestamp   unix seconds
  X-WLN-Signature   sha256=<hex HMAC-SHA256 of "<timestamp>.<raw body>" using the shared secret>

Any 2xx reply means delivered. No reply, 408, 425, 429 and 5xx are tried again: 8 tries over about 45 hours.
Any other reply (including a redirect) means the portal refused it, so it stops at once. Yeukai gets a Telegram message
when a delivery stops, and it is held until "portal retry". What someone answered is deleted from the queue once
delivered; the log keeps only the submission id, type, result and time, never a name or email.

Telegram commands:  portal (status)   portal test (sends one made-up entry)   portal retry (tries the stopped ones again)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

ENDPOINT = "https://growth.sponsorpaycheck.co.uk/api/prove-it/assessment-completed"   # Muse, 31 Dec 2026
QUEUE, LOG, BUSY = "wln:portal_queue", "wln:portal_log", "wln:portal_busy"
WAITS = [60, 300, 1800, 7200, 21600, 43200, 86400]   # after try 1, 2, ... ; the 8th failure stops it
RETRY = {408, 425, 429}
UK = ZoneInfo("Europe/London")


def _cfg() -> tuple[str, str] | None:
    url, secret = os.getenv("PORTAL_WEBHOOK_URL", "").strip() or ENDPOINT, os.getenv("PORTAL_WEBHOOK_SECRET", "").strip()
    return (url, secret) if url.startswith("https://") and len(secret) >= 32 else None


def band(score: int) -> str:
    return "0-44" if score < 45 else "45-74" if score < 75 else "75-100"   # the three colours on the results dial


def payload(r: dict, assessment_type: str = "prove_it") -> dict:
    """The agreed fields. The optional free-text message is left out: it can hold details about people."""
    import prove_it

    return {"submission_id": r["id"], "assessment_type": assessment_type, "is_test": bool(r["test"]),
            "first_name": r["name"], "email": r["email"], "role": r["role"],
            "organisation": r.get("organisation") or None,   # the page does not ask for this yet
            "score": r["score"], "band": band(r["score"]),
            "answers": {"scored": [{"question": q, "answer": a} for q, a in prove_it.answers(r)],
                        "service_type": r["type"], "cqc_rating": r["rating"], "inspection_expected": r.get("due") or None,
                        "wants_most": r["want"] or None, "already_tried": r["tried"], "help_wanted": r["help"] or None},
            "source": r["source"], "marketing_consent": bool(r["optin"]), "submitted_at": r["at"]}


def sign(secret: str, stamp: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _log(store, job: dict, result: str) -> None:
    store.r.lpush(LOG, json.dumps({"at": datetime.now(UK).isoformat(timespec="seconds"), "id": job["id"], "type": job["type"],
                                   "test": job["test"], "try": job["tries"], "result": result}))
    store.r.ltrim(LOG, 0, 199)


def _post(url: str, secret: str, job: dict) -> tuple[str, bool]:
    """(what happened, worth trying again)"""
    body, stamp = job["body"].encode(), str(int(time.time()))
    try:
        res = requests.post(url, data=body, timeout=20, allow_redirects=False, headers={
            "Content-Type": "application/json", "User-Agent": "WLN-Assessments/1.0", "X-WLN-Event": "assessment.completed",
            "X-WLN-Delivery": job["id"], "X-WLN-Timestamp": stamp, "X-WLN-Signature": sign(secret, stamp, body)})
    except requests.RequestException as exc:
        return f"no reply ({type(exc).__name__})", True
    if 200 <= res.status_code < 300:
        return "delivered", False
    return f"HTTP {res.status_code}", res.status_code >= 500 or res.status_code in RETRY


def _try(store, job: dict, notify) -> str:
    url, secret = _cfg()
    result, again = _post(url, secret, job)
    job["tries"] += 1
    _log(store, job, result)
    if result == "delivered":
        store.r.hdel(QUEUE, job["id"])
        return result
    job["last"] = result
    if again and job["tries"] <= len(WAITS):
        job["next"] = time.time() + WAITS[job["tries"] - 1]
    else:
        job["stopped"] = True
    store.r.hset(QUEUE, job["id"], json.dumps(job))
    if job.get("stopped"):
        notify(f"An assessment did not reach the growth portal: {result}, after {job['tries']} "
               f"{'try' if job['tries'] == 1 else 'tries'}. Nothing is lost: you already have the lead in your alert and email. "
               f"Submission {job['id'][:8]}. Once the portal is fixed, send: portal retry")
    return result


def flush(store, notify, only: str | None = None) -> None:
    """Send whatever is due. One run at a time, so nothing goes twice."""
    if not (store.r and _cfg()):
        return
    me = uuid.uuid4().hex
    for _ in range(30 if only else 1):   # a new lead waits for a run in progress; the 10-minute check does not
        if store.r.set(BUSY, me, nx=True, ex=180):
            break
        time.sleep(1)
    else:
        return
    try:
        for raw in store.r.hvals(QUEUE):
            job = json.loads(raw)
            if job.get("stopped") or job["next"] > time.time() or (only and job["id"] != only):
                continue
            store.r.expire(BUSY, 180)
            _try(store, job, notify)
    finally:
        if store.r.get(BUSY) == me:
            store.r.delete(BUSY)


def in_background(store, notify, only: str | None = None) -> None:
    if not _cfg():
        return

    def run():
        try:
            flush(store, notify, only)
        except Exception as exc:
            print(f"[portal] {type(exc).__name__}")

    threading.Thread(target=run, daemon=True).start()


def enqueue(store, r: dict, notify, assessment_type: str = "prove_it") -> str:
    """Save it first, then send in the background, so the person never waits and a restart cannot lose it."""
    if not _cfg():
        return "skipped: portal not connected"
    if not store.r:
        return "failed: no memory store"
    body = json.dumps(payload(r, assessment_type), ensure_ascii=False, separators=(",", ":"))
    store.r.hset(QUEUE, r["id"], json.dumps({"id": r["id"], "type": assessment_type, "test": bool(r["test"]), "body": body,
                                             "tries": 0, "next": 0}))
    in_background(store, notify, r["id"])
    return "ok"


def fictional() -> dict:
    """A made-up entry in the shape prove_it.parse gives."""
    import prove_it

    r = prove_it.parse({"id": str(uuid.uuid4()), "event": "finish", "v": 2, "name": "Test Entry", "email": "test.entry@example.com",
                        "optin": False, "src": "portal-test", "scores": [1, 1, 0, 2, 1, 1, 2, 0, 1, 1], "role": "Registered Manager",
                        "type": "Homecare", "rating": "Good", "want": 0, "tried": [1], "help": 1, "due": 1})
    r["organisation"] = "Fictional Care Ltd (test)"
    return r


def command(text: str, store, notify) -> str | None:
    t = text.strip().lower()
    if t not in ("portal", "portal test", "portal retry"):
        return None
    if not _cfg():
        return "The growth portal is not connected yet. It needs PORTAL_WEBHOOK_SECRET (32 characters or more) in Render."
    if not store.r:
        return "The memory store is not available, so I can't check the portal queue."
    if t == "portal test":
        r = fictional()
        enqueue(store, r, notify)
        return f"Sending one made-up entry, marked is_test, submission {r['id'][:8]}. Send portal in a minute to see the result."
    jobs = [json.loads(v) for v in store.r.hvals(QUEUE)]
    stopped = [j for j in jobs if j.get("stopped")]
    if t == "portal retry":
        for j in stopped:
            j.update(tries=0, next=0)
            j.pop("stopped")
            store.r.hset(QUEUE, j["id"], json.dumps(j))
        in_background(store, notify)
        return f"Trying {len(stopped)} again." if stopped else "Nothing has stopped, so there is nothing to retry."
    lines = [f"Growth portal: {len(jobs) - len(stopped)} waiting, {len(stopped)} stopped.", ""]
    for v in store.r.lrange(LOG, 0, 9):
        e = json.loads(v)
        lines.append(f"{e['at'][:16].replace('T', ' ')} {e['type']}{' TEST' if e['test'] else ''} {e['id'][:8]}, try {e['try']}: {e['result']}")
    return "\n".join(lines if len(lines) > 2 else lines + ["Nothing sent yet."])
