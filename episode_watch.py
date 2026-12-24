"""Recorded, but is it on the podcast? (24 Dec 2026, after Lisa Brown's session sat unpublished for a week.)

Once a day, from 10am UK, this lists every Expert Session webinar that has ended on EzyStage and compares it with
the live podcast feed. It reads EzyStage directly, so a session is followed however it was booked, and whether or
not anyone replied 'recorded 123'. Each session still missing is reported on Telegram EVERY day until its episode
is live, then it stops by itself.

Telegram:  episodes                     every recorded session and whether it is on the podcast
           episode skip lisa brown      stop asking about one session (it will not be published)
           episode restart lisa brown   start asking again
"""
from __future__ import annotations

import re
import threading
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

import requests

import expert_sessions as es

UK = es.UK
FEED = "https://feed.pod.co/well-led-network-expert-sessions"
SKIP = "wln:episode_skip"          # hash webinar id -> guest name
DAY = "wln:episode_watch"          # + :YYYYMMDD, set once that day's check has worked
FIRST_ASK = timedelta(hours=12)    # leave the recording day itself alone
MIN_MINUTES = 5                    # shorter than this was a test or a false start


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def guest_name(title: str) -> str:
    """'Expert Session: Lisa Brown (Supported Living Property Network)' -> 'Lisa Brown'."""
    m = re.match(r"^\s*(?:well-led network\s+)?expert session\s*[:\-\u2013]\s*(.+)$", title or "", re.I)
    if not m:
        return ""
    return re.split(r"\s*[(,|\u2013\u2014]|\s+-\s+", m.group(1).strip())[0].strip()


def recorded() -> list[dict]:
    """Every Expert Session webinar that really took place. Raises if EzyStage can't be read."""
    out, cursor = [], None
    for _ in range(10):
        q = {"tab": "past", "q": "Expert Session", "limit": 50}
        if cursor:
            q["cursor"] = cursor
        data = es._ez("/v1/webinars", **q)
        for w in data.get("webinars") or []:
            name = guest_name(w.get("title") or "")
            if not name or _norm(name) == "test" or w.get("isTest") or not w.get("endedAt"):
                continue
            if w.get("liveMinutes") is not None and w["liveMinutes"] < MIN_MINUTES:
                continue
            out.append({"id": w["id"], "name": name, "start": es._aware(w.get("startedAt") or w["startsAt"]),
                        "ended": es._aware(w["endedAt"])})
        cursor = data.get("nextCursor")
        if not cursor:
            break
    return sorted(out, key=lambda s: s["start"])


def published() -> list[tuple[str, datetime]]:
    """(title, published) for every live episode. Raises if the feed can't be read or is empty."""
    r = requests.get(FEED, timeout=30)
    r.raise_for_status()
    eps = [(_norm(i.findtext("title")), parsedate_to_datetime(i.findtext("pubDate")))
           for i in ET.fromstring(r.content).iter("item") if i.findtext("pubDate")]
    if not eps:
        raise RuntimeError("the podcast feed came back with no episodes")
    return eps


def is_live(session: dict, eps: list) -> bool:
    """An episode counts only if it names the guest and came out after THIS recording (guests can come back)."""
    who = f" {_norm(session['name'])} "
    return any(who in f" {title} " and when >= session["start"] for title, when in eps)


def _day(d: datetime) -> str:
    return d.astimezone(UK).strftime("%a %-d %b")


def check(store, send, now: datetime | None = None) -> str:
    now = now or datetime.now(UK)
    if not store.r or not es._ez_ready() or not 10 <= now.hour < 20:
        return "not due"
    key = f"{DAY}:{now:%Y%m%d}"
    if store.r.get(key):
        return "done today"
    try:
        sessions, eps = recorded(), published()
    except Exception as exc:
        # try again on the next run; if it still fails by 5pm, say so rather than go quiet
        if now.hour >= 17 and store.r.set(key + ":err", "1", nx=True, ex=86400):
            send("I couldn't check today whether every recorded Expert Session is on the podcast: "
                 f"{str(exc)[:200]}")
        return f"failed: {str(exc)[:200]}"
    if not store.r.set(key, "1", nx=True, ex=2 * 86400):
        return "done today"
    skip = store.r.hgetall(SKIP)
    late = [s for s in sessions if s["id"] not in skip and now - s["ended"] >= FIRST_ASK and not is_live(s, eps)]
    if not late:
        return "all published"
    lines = []
    for s in late:
        n = max((now.date() - s["ended"].astimezone(UK).date()).days, 1)
        lines.append(f"{s['name']}: recorded {_day(s['start'])}, {n} day{'s' if n != 1 else ''} ago")
    first = late[0]["name"]
    send("Recorded, but NOT on the podcast yet:\n" + "\n".join(lines)
         + f"\n\nTo sort it, open Claude and say: publish the {first} podcast episode.\n"
         + "I'll ask every day until it's live. "
         + f"Not publishing it? Reply: episode skip {first.lower()}")
    return f"asked about {len(late)}"


def _status(store) -> str:
    try:
        sessions, eps = recorded(), published()
    except Exception as exc:
        return f"I couldn't check just now: {str(exc)[:200]}"
    if not sessions:
        return "No recorded Expert Sessions found on EzyStage."
    skip = store.r.hgetall(SKIP) if store.r else {}
    return "Recorded Expert Sessions:\n" + "\n".join(
        f"{s['name']} ({_day(s['start'])}): "
        + ("on the podcast" if is_live(s, eps) else "skipped" if s["id"] in skip else "NOT on the podcast")
        for s in sessions)


def handle(text: str, store) -> str | None:
    t = text.strip()
    if t.lower() == "episodes":
        return _status(store)
    m = re.match(r"^episode\s+(skip|restart)\s+(.+)$", t, re.I)
    if not m:
        return None
    if not store.r:
        return "No memory store."
    what, who = m.group(1).lower(), _norm(m.group(2))
    try:
        found = [s for s in recorded() if _norm(s["name"]) == who]
    except Exception as exc:
        return f"I couldn't reach EzyStage, so nothing changed: {str(exc)[:200]}"
    if not found:
        return f"I can't find a recorded Expert Session for '{m.group(2)}'. Send: episodes to see the names."
    s = found[-1]                                   # their latest session
    if what == "skip":
        store.r.hset(SKIP, s["id"], s["name"])
        return f"OK, I won't ask about {s['name']}'s {_day(s['start'])} session again."
    store.r.hdel(SKIP, s["id"])
    return f"OK, I'll ask about {s['name']}'s {_day(s['start'])} session every day until it's on the podcast."


def check_in_background(store, send) -> None:
    def go():
        try:
            print("[episode watch]", check(store, send))
        except Exception as exc:
            print("[episode watch failed]", exc)
    threading.Thread(target=go, daemon=True).start()
