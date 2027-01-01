"""The reply service: lets Yeukai approve topics by replying on Telegram.

Telegram sends each message Yeukai types to /telegram/<WEBHOOK_SECRET>. Only messages from
TELEGRAM_CHAT_ID are accepted. Replies understood:
  "1 3"       approve topics 1 and 3 from the latest morning list
  "queue"     show what is approved and waiting to be published
  "cancel 2"  withdraw topic 2 if it has not been published yet
  "help"      show these instructions

The scheduled Claude publishing task reads approved topics from /approvals and reports back to
/approvals/<id>/done (both need the APPROVALS_KEY). Nothing here publishes anything.
"""
from __future__ import annotations

import hmac
import os
import re
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, abort, jsonify, request

import ai
import telegram_io as telegram
from store import Store

app = Flask(__name__)
store = Store()

HELP = (
    "How to use this chat:\n"
    "Reply with topic numbers from this morning's list, e.g. 1 3, to approve them for publishing.\n"
    "queue shows what is waiting.\n"
    "cancel 2 withdraws topic 2 if it has not gone live.\n"
    "later 940 8 Jan keeps an approved article back until that date, then it goes out as normal. now 940 lets it go straight away. "
    "show 940 sends you the full draft to read.\n"
    "write <link> asks for an article on any page you have found, e.g. write https://www.cqc.org.uk/news/... You can add a note after the link.\n"
    "Approved topics are written, checked and published at the next publishing run, and you get the live link here.\n\n"
    "Expert Sessions (Clustdoc guests):\n"
    "On-topic applications are approved automatically 24 hours after submitting, and sent both booking links.\n"
    "guests shows applications waiting for your decision.\n"
    "guest approve 123 or guest decline 123 decides one (123 is the Clustdoc number in the alert).\n"
    "recorded 123 after a session: posts, graphics, guest pack and write-up are all done for you.\n"
    "Any recorded session that isn't on the podcast is reported every day until it is live. episodes shows them all; "
    "episode skip lisa brown stops asking about one.\n"
    "When a guest books you get an alert; their Guest Brief (questions ready) comes the Tuesday before at 4pm.\n"
    "briefs lists booked sessions; brief 123 resends that guest's brief.\n"
    "waitlist shows the waiting list; waitlist add 123 / waitlist remove 123 change it. A guest who emails back "
    "\"waiting list\" is added automatically. A cancelled slot is emailed to everyone on it.\n"
    "Approved guests who don't book get a reminder email after 3 days and a last one after 7; at 10 days you're "
    "told to give them a call. Any email reply from them pauses the reminders and comes to you here.\n"
    "approved shows every approved guest and whether they've booked. guest booked 123 (booked another way), "
    "guest stop 123 (no more reminders), guest restart 123 (start the reminders again).\n\n"
    "Report radar (CQC outreach):\n"
    "Each service comes with a free Report Review. Read it, then tap Open email: it opens in Gmail, ready to send. You press Send.\n"
    "sent P1 P3 records that you sent those.\n"
    "leads shows today's radar list and what has been sent.\n"
    "remove name@example.com stops the radar ever drafting to that address again.\n"
    "Follow-ups (weekdays, from your Gmail, as replies in the same thread: day 2, day 7, day 28): the list comes at 08:30, "
    "they go at 10:30. hold F2 keeps one back today; fu stop F2 ends that series; fu preview F1 shows the email; "
    "fu shows the status; fu check works out today's list now; fu pause / fu resume. A reply, bounce or remove stops them.\n"
    "review <CQC link> writes a free Report Review, email and video for any service, e.g. review https://www.cqc.org.uk/location/1-123456789\n\n"
    "Radar autopilot: radar auto (status), radar auto on/off (first emails from your Gmail at 9:00 on weekdays), "
    "hold P2 / unhold P2 (keep one of today's back), letters auto on/off (post every waiting letter at 11:00, within the cap).\n\n"
    "Printed letters (Stannp, sent with the radar list each morning):\n"
    "letters shows the letters waiting, each with a link to the exact PDF.\n"
    "post all (or post L1 L3) prints and posts them through Stannp. Nothing is posted without this reply; held ones only go if you name them.\n"
    "skip L2 drops one for good. A monthly cap (LETTERS_CAP on Render) stops posting once reached.\n\n"
    "published 3 <link> [short link] marks topic 3 as live if it was published by hand.\n\n"
    "Weekly Well-Led Briefing (Brevo, Tuesdays 07:30): drafted Monday morning and sent here first.\n"
    "briefing shows this week's; briefing hold stops it; briefing go puts it back on; briefing setup shows the member sync link.\n\n"
    "Self-Check scores: readers who click their total at welllednetwork.com/self-check-score arrive here; 0 to 12 means call them within 24 hours.\n\n"
    "Bookings (Trafft and SAM.AI):\n"
    "New bookings, cancellations and reschedules arrive here as they happen, with a reminder before each call. "
    "SAM.AI bookings are picked up from your Google Calendar within about 10 minutes (UK daytime).\n"
    "bookings lists the calls coming up in the next two weeks.\n"
    "Every Enrolment Call booking also brings a call brief: what CQC found, what is likely underneath, how to open, questions, the offer that fits and the close.\n"
    "brief <CQC link or service name> writes one on request.\n\n"
    "LinkedIn (Sendpilot):\n"
    "New LinkedIn replies arrive here within about 10 minutes (UK daytime), each with a drafted answer and a code like L3.\n"
    "li send L3 sends the draft exactly as shown. li say L3 <your words> sends your own. li skip L3 leaves it.\n"
    "li lists replies still waiting. Nothing is sent on LinkedIn without one of these replies.\n"
    "Radar services whose registered manager is found on LinkedIn are added to the CQC Radar campaign automatically.\n\n"
    "Email (SalesBlink):\n"
    "New email replies arrive here within about 10 minutes, each with a drafted answer and a code like E3.\n"
    "sb send E3 sends the draft exactly as shown. sb say E3 <your words> sends your own. sb skip E3 leaves it.\n"
    "sb lists replies still waiting. Nothing is emailed without one of these replies. "
    "Anyone who asks to be removed is blocked straight away and you are told.\n\n"
    "Gmail replies (kajidoricollective):\n"
    "When a real person emails the inbox, an alert arrives here with who they are, what they want and a link to the email. "
    "Automated mail is ignored. gmail key shows the key for the Make scenario.\n\n"
    "Cold email agent (NotiQ):\n"
    "Only replies worth your time arrive here: HOT LEAD (a real buying signal) or NEEDS YOU (sensitive, or asks for you). "
    "Out of office, no thanks, thank-yous and Tuesday requests stay quiet; the agent handles them and they are counted in the Monday review. "
    "You are also told if a sending inbox disconnects. notiq key shows the webhook link to paste into NotiQ.\n\n"
    "Free assessment (Could You Prove It Tomorrow?): every finished one is sent here with all the answers. assessments shows the "
    "numbers and latest leads, assessments csv sends them all as a spreadsheet file.\n\n"
    "Call-me requests (Grace rings people who ask): callme shows the status, callme pause stops calls, callme resume restarts. "
    "The Well-Led 1,000 (referral campaign): refer shows the status, refer report the weekly report, refer pending "
    "rewards waiting, refer codes <cards|vip|toolkit> CODE1 CODE2 loads reward codes, refer setup the Viral Loops webhook link."
)


def _key_ok() -> bool:
    expected = os.getenv("APPROVALS_KEY", "")
    given = request.headers.get("X-Key") or request.args.get("key", "")
    return bool(expected) and hmac.compare_digest(expected, given)


def _draft_in_background(aid: str) -> None:
    a = store.get_approval(aid)
    if not a or a.get("draft"):
        return
    try:
        md, check, problem = ai.draft_and_check(a)
    except Exception as exc:  # report, never crash the web service
        md, check, problem = None, None, f"Drafting failed: {type(exc).__name__}: {str(exc)[:200]}"
    a = store.get_approval(aid) or a
    if md:
        a["draft"] = md
        a["fact_check"] = {k: check.get(k) for k in ("supported", "unsupported", "controversy_flags")} if check else None
        hold = ai.needs_hold(check)
        if hold:
            a["status"] = "held"  # out of the publishing queue until checked
            a["problem"] = hold
        store.put_approval(a)
        flags = [f for f in (check or {}).get("controversy_flags", []) if f]
        telegram.send_document(
            f"{a['date']}-{a['number']}.md", md,
            f"Draft ready for approved topic {a['number']}: {a['headline']}\n"
            + (f"Flags: {'; '.join(flags)}\n" if flags else "")
            + (f"HELD, not queued for publishing: {hold}. Check the source and rewrite before it goes anywhere.\n" if hold else "Reply cancel " + str(a["number"]) + " if you want to stop it."),
        )
    else:
        a["problem"] = problem
        a["status"] = "failed"  # never leave a draftless item waiting in the publishing queue
        store.put_approval(a)
        telegram.send_message(f"Topic {a['number']} ({a['headline']}): {problem}\nIt has been taken out of the queue. Check the link and send write <link> again.")


def handle_text(text: str) -> str:
    try:
        import radar_auto

        ra = radar_auto.handle(text, store)
    except ImportError:
        ra = None
    if ra is not None:
        return ra
    try:
        import prove_it

        pi = prove_it.command(text, store, telegram.send_document)
        if pi is not None:
            return pi
        import portal_hook

        ph = portal_hook.command(text, store, telegram.send_message)
        if ph is not None:
            return ph
        import care_outreach

        co = care_outreach.command(text, store)
        if co is not None:
            return co
        import more_checks

        mc = more_checks.command(text, store, telegram.send_document)
        if mc is not None:
            return mc
        import callme

        cm = callme.command(text, store)
    except ImportError:
        cm = None
    if cm is not None:
        return cm
    try:
        import followups

        fu = followups.handle(text, store)
    except ImportError:
        fu = None
    if fu is not None:
        return fu
    import linkedin_sp

    li = linkedin_sp.handle(text, store)
    if li is not None:
        return li
    import sb_replies

    sb = sb_replies.handle(text, store)
    if sb is not None:
        return sb
    try:
        import expert_sessions

        ex = expert_sessions.handle(text, store)
    except ImportError:
        ex = None
    if ex is not None:
        return ex
    try:
        import episode_watch

        ew = episode_watch.handle(text, store)
    except ImportError:
        ew = None
    if ew is not None:
        return ew
    try:
        import expert_promo

        ep = expert_promo.handle(text, store, telegram.send_message)
    except ImportError:
        ep = None
    if ep is not None:
        return ep
    try:
        import expert_brief

        eb = expert_brief.handle(text, store, telegram.send_message)
    except ImportError:
        eb = None
    if eb is not None:
        return eb
    try:
        import referral

        rf = referral.handle(text, store, telegram.send_message)
    except ImportError:
        rf = None
    if rf is not None:
        return rf
    import briefing

    bf = briefing.handle(text, store)
    if bf is not None:
        return bf
    t = text.strip().lower()
    latest = store.latest()
    if t in ("help", "/start", "/help", "?"):
        return HELP
    if t in ("queue", "/queue", "list"):
        waiting = store.approvals("approved")
        if not waiting:
            return "Nothing is waiting to be published."
        return "Waiting to be published:\n" + "\n".join(
            f"{a['number']} ({a['date']}): {a['headline']}" + ("" if a.get("draft") else "  [draft in progress]")
            + (f"  [held until {_nice_date(a['not_before'])}]" if held_back(a) else "")
            for a in waiting
        )
    br = re.match(r"^brief\s+(.+)$", text.strip(), re.I | re.S)
    if br:
        import call_brief
        call_brief.on_request(br.group(1).strip(), store, telegram)
        return "Writing a call brief now. It takes a minute or two and will arrive here."
    if t in ("bookings", "booking", "calls", "/bookings"):
        import bookings
        return bookings.list_text(store)
    if t in ("leads", "prospects", "radar"):
        lst = store.latest_prospects()
        if not lst:
            return "No radar list yet."
        return "Today's radar list:\n" + "\n".join(
            f"{p['code']} {p['location_name']} ({p['rating']}): {p['status']}" + ("" if p.get("can_email") else ", call or write") for p in lst)
    pub = re.match(r"^(published|live)\s+(\d+)\s+(https?://\S+)(?:\s+(\S+))?\s*$", text.strip(), re.I)
    if pub:
        return mark_published(int(pub.group(2)), pub.group(3), pub.group(4) or "")
    if t in ("letters", "letter", "post", "/letters"):
        import letters
        return letters.list_letters(store, _base_url())
    pl = re.match(r"^post\s+(.+)$", t)
    if pl:
        import letters
        return letters.post(store, pl.group(1))
    sk = re.match(r"^(skip|noletter)\s+(.+)$", t)
    if sk:
        import letters
        return letters.skip(store, sk.group(2))
    s = re.match(r"^(sent|done|send)\s+(.+)$", t)
    if s:
        return mark_codes_sent(s.group(2))
    rm = re.match(r"^(remove|suppress|unsubscribe)\s+(\S+@\S+)$", t)
    if rm:
        store.add_suppressed(rm.group(2).strip(".,;"))
        return f"Done. {rm.group(2)} will never be emailed by the radar."
    rv = re.match(r"^review\s+.*?(1-\d{5,})", t)
    if rv:
        import prospects

        threading.Thread(target=prospects.review_one, args=(rv.group(1), store, telegram), daemon=True).start()
        return (f"Working on a free Report Review for CQC location {rv.group(1)}. It takes a few minutes, "
                "longer if a personal video is being made. I will send it here.")
    w = re.match(r"^(write|draft|article)\s+(https?://\S+)\s*(.*)$", text.strip(), re.I | re.S)
    if w:
        url = w.group(2).rstrip(".,;:!?)]}'\"")
        return request_article(url, w.group(3).strip().lstrip(".,;: ").strip())
    lt = re.match(r"^later\s+(\d+)\s+(.+)$", t)
    if lt:
        return hold_until(int(lt.group(1)), lt.group(2))
    nw = re.match(r"^now\s+(\d+)$", t)
    if nw:
        return release_now(int(nw.group(1)))
    sh = re.match(r"^show\s+(\d+)$", t)
    if sh:
        return show_draft(int(sh.group(1)))
    m = re.match(r"^(cancel|stop|withdraw)\s+(\d+)$", t)
    if m:
        n = int(m.group(2))
        for a in store.approvals("approved"):
            if a["number"] == n and latest and a["date"] == latest["date"]:
                a["status"] = "cancelled"
                store.put_approval(a)
                return f"Cancelled topic {n}: {a['headline']}. It will not be published."
        return f"I could not find an approved, unpublished topic {n} from the latest list."
    anyway = re.fullmatch(r"approve anyway\s+([\d\s,]+)", t)
    nums = [int(x) for x in re.findall(r"\d+", t)]
    if nums and (anyway or re.fullmatch(r"[\d\s,and&+.]+", t)):
        if not latest or not latest.get("topics"):
            return "There is no morning list to approve from yet."
        by_num = {x["number"]: x for x in latest["topics"]}
        already = {(a["date"], a["number"]) for a in store.approvals() if a.get("status") in ("approved", "published")}
        done, missing = [], []
        for n in dict.fromkeys(nums):
            topic = by_num.get(n)
            if not topic:
                missing.append(str(n))
                continue
            if (latest["date"], n) in already:
                done.append(f"{n} (already approved)")
                continue
            if topic.get("hold") and not anyway:
                missing.append(f"{n} (HELD: {topic['hold']}. Not queued. Reply 'approve anyway {n}' only once the draft has been checked and rewritten)")
                continue
            a = store.put_approval({**topic, "date": latest["date"], "status": "approved", "approved_at": int(time.time())})
            done.append(f"{n}: {topic['headline']}")
            if not topic.get("draft"):
                threading.Thread(target=_draft_in_background, args=(a["id"],), daemon=True).start()
        msg = ""
        held = [m for m in missing if "HELD" in m]
        missing = [m for m in missing if "HELD" not in m]
        if held:
            msg += "\n".join(held) + "\n\n"
        if done:
            msg += "Approved for publishing:\n" + "\n".join(done) + "\n\nThey will go live at the next publishing run and I will send you the links."
        if missing:
            msg += ("\n\n" if msg else "") + f"Not on {latest['date']}'s list: {', '.join(missing)}"
        return msg
    if re.fullmatch(r"(yes|yep|ok|okay|thanks|thank you|cheers|got it|done|great|perfect|noted)[.! ]*", (text or "").strip().lower()):
        return "Noted, thank you. Type help any time to see what I can do."
    if t in ("gmail key", "/gmailkey"):
        import gmail_alerts
        return ("Paste this into the Make scenario's HTTP header as Authorization: Bearer <key>\n\n"
                + gmail_alerts.inbound_key())
    if t in ("notiq key", "/notiqkey"):
        import notiq_alerts
        return ("Paste this link into NotiQ, API & MCP, Webhooks (events: reply.received and account.disconnected):\n\n"
                + notiq_alerts.webhook_url())
    return "I did not understand that. " + HELP


def _nice_date(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%a %d %b %Y")


def held_back(a: dict) -> bool:
    """True while an approved article is being kept back until a later date."""
    return bool(a.get("not_before")) and a["not_before"] > datetime.now(ZoneInfo("Europe/London")).strftime("%Y-%m-%d")


def _waiting(number: int) -> dict | None:
    found = [a for a in store.approvals("approved") if a["number"] == number]
    return found[-1] if found else None  # most recent if two days share a number


def hold_until(number: int, when: str) -> str:
    today = datetime.now(ZoneInfo("Europe/London")).date()
    m = re.fullmatch(r"(?:until\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*(?:\s+(\d{4}))?", when.strip())
    try:
        day = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3) or today.year}", "%d %b %Y").date()
        if not m.group(3) and day < today:
            day = day.replace(year=today.year + 1)
    except (AttributeError, ValueError):
        return "I couldn't read that date. Write it like: later 940 8 Jan"
    if day <= today:
        return "That date isn't in the future, so nothing was changed."
    a = _waiting(number)
    if not a:
        return f"No approved topic {number} is waiting. Reply queue to see the list."
    a["not_before"] = day.isoformat()
    store.put_approval(a)
    return (f"Held until {_nice_date(a['not_before'])}: {a['headline']}\nIt goes out at the first publishing run "
            f"from that day. Reply now {number} to let it go sooner, or show {number} to read it.")


def release_now(number: int) -> str:
    a = _waiting(number)
    if not a:
        return f"No approved topic {number} is waiting. Reply queue to see the list."
    a.pop("not_before", None)
    store.put_approval(a)
    return f"No longer held: {a['headline']}\nIt will go live at the next publishing run."


def show_draft(number: int) -> str:
    a = _waiting(number)
    if not a:
        return f"No approved topic {number} is waiting. Reply queue to see the list."
    draft = a.get("draft") or ""
    if not draft:
        return f"The draft for {number} isn't written yet."
    parts = []
    while draft:
        cut = draft[:3800]
        if len(draft) > 3800 and "\n" in cut:
            cut = cut[:cut.rfind("\n")]
        parts.append(cut)
        draft = draft[len(cut):].lstrip("\n")
    for p in parts[:-1]:
        telegram.send_message(p)
    return parts[-1]


def mark_published(number: int, url: str, short: str) -> str:
    """Records an approved topic as live when it was published by hand, so it leaves the queue."""
    waiting = [a for a in store.approvals("approved") if a["number"] == number]
    if not waiting:
        return f"No approved topic {number} is waiting. Reply queue to see the list."
    a = waiting[-1]  # most recent if two days share a number
    a["status"], a["live_url"], a["short_url"] = "published", url, short
    a["note"] = "Published"
    store.put_approval(a)
    return f"Marked as live: {a['headline']}\n{url}" + (f"\nShort link: {short}" if short else "")


def mark_codes_sent(which: str) -> str:
    lst = store.latest_prospects()
    if not lst:
        return "There is no radar list yet."
    by_code = {p["code"].lower(): p for p in lst}
    if which.strip() in ("all", "everything", "them all"):
        codes = [p["code"].lower() for p in lst if p.get("can_email")]
    else:
        codes = [c if c.startswith("p") else "p" + c for c in re.findall(r"p?\d+", which)]
    done, missing = [], []
    for c in dict.fromkeys(codes):
        p = by_code.get(c)
        if not p:
            missing.append(c.upper())
            continue
        p["status"] = "sent"
        p["sent_at"] = int(time.time())
        store.put_prospect(p)
        done.append(f"{p['code']} {p['location_name']}")
    msg = ("Recorded as sent:\n" + "\n".join(done)) if done else "Nothing recorded."
    if missing:
        msg += "\n\nNot on today's radar list: " + ", ".join(missing)
    return msg


SAM_COLUMNS = ["First Name", "Last Name", "Company", "Email", "Phone", "Website", "City", "Region", "Lead Source",
               "CQC Rating", "Last Inspection Date", "KLOE Finding", "CQC Provider ID", "CQC Report URL", "Service Type",
               "Company Number", "Contact Route", "Notes"]


def radar_token(day: str) -> str:
    import hashlib

    return hmac.new(os.getenv("APPROVALS_KEY", "").encode(), f"radar:{day}".encode(), hashlib.sha256).hexdigest()[:24]


def prospects_csv(items: list[dict]) -> str:
    import csv
    import io
    from datetime import datetime as _dt

    suppressed = set(store.suppressed())
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(SAM_COLUMNS)
    for p in items:
        if p.get("email", "") in suppressed:
            continue
        first, _, last = (p.get("registered_manager") or "").partition(" ")
        if not first:  # sam.ai needs a name, and matches duplicates on it
            first, last = "Manager", p.get("location_name", "")
        try:
            iso = _dt.strptime(p.get("report_date", ""), "%d %B %Y").strftime("%Y-%m-%d")
        except ValueError:
            iso = ""
        route = "Email allowed (limited company)" if p.get("can_email") else "Call or write"
        notes = (f"CQC report radar {p.get('code', '')}. Registered manager: {p.get('registered_manager') or 'not listed'}. "
                 f"Provider: {p.get('provider_name', '')}. {'Single site service. ' if p.get('single_site') else ''}{p.get('note', '')}"
                 + (f"\nReview: {p['review_url']}" if p.get("review_url") else "")
                 + (f"\nVideo: {p['video_url']}" if p.get("video_url") else "")
                 + f"\n\nDraft email\nSubject: {p.get('subject', '')}\n\n{p.get('body', '')}")
        wr.writerow([first, last, p.get("location_name", ""), p.get("email", "") if p.get("can_email") else "",
                     p.get("phone", ""), p.get("website", ""), p.get("town", ""), p.get("region", ""), "CQC report radar",
                     p.get("rating", ""), iso, "; ".join(p.get("weak_key_questions") or []), p.get("provider_id", ""),
                     p.get("cqc_page", ""), p.get("service_type", ""), p.get("companies_house", ""), route, notes])
    return buf.getvalue()


@app.get("/radar/<day>/<token>.csv")
def radar_csv(day: str, token: str):
    """Today's radar list as a CSV laid out for the sam.ai Import Wizard (Leads, folder CQC Report Radar)."""
    from flask import Response

    if not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(token, radar_token(day)):
        abort(404)
    items = [p for p in store.prospects() if p.get("radar_date") == day]
    return Response(prospects_csv(items), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=cqc-radar-{day}.csv",
                             "Access-Control-Allow-Origin": "https://go.sam.ai"})  # lets the sam.ai import page read it


def _base_url() -> str:
    return (os.getenv("REPLIES_URL") or os.getenv("RENDER_EXTERNAL_URL") or "https://wln-replies.onrender.com").rstrip("/")


@app.get("/letter/<pid>/<token>")
def letter_preview(pid: str, token: str):
    """Shows Yeukai the exact PDF that Stannp will print (letter plus review), before he replies 'post'."""
    from flask import Response
    import letter_pdf
    import letters

    p = store.get_prospect(pid)
    if not p or not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(token, letters.preview_token(pid)):
        abort(404)
    letters.ensure_address(p)
    pdf, _ = letter_pdf.build_pdf(p)
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=letter-{pid}.pdf"})


@app.get("/m/<pid>")
def open_email(pid: str):
    """One tap from Telegram: opens the drafted email ready to send. Yeukai presses Send.
    Gmail compose is used by default because the review makes the email longer than many mail apps
    accept through a mailto link. Set GMAIL_ACCOUNT to "" in Render to go back to mailto."""
    from urllib.parse import quote, urlencode

    from flask import redirect

    p = store.get_prospect(pid)
    if not p or not p.get("can_email") or p.get("email", "") in set(store.suppressed()):
        abort(404)
    account = os.getenv("GMAIL_ACCOUNT", "kajidoricollective@gmail.com")
    if account:
        q = urlencode({"authuser": account, "view": "cm", "fs": "1", "to": p["email"], "su": p["subject"], "body": p["body"]}, quote_via=quote)
        return redirect(f"https://mail.google.com/mail/?{q}", code=302)
    url = f"mailto:{p['email']}?subject={quote(p['subject'])}&body={quote(p['body'])}"
    return redirect(url, code=302)


@app.get("/r/<pid>/<token>")
def review_page(pid: str, token: str):
    """The free one page Report Review, as sent to the service. Printable."""
    import review

    p = store.get_prospect(pid)
    if not p or not p.get("review") or not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(token, review.token(pid)):
        abort(404)
    return review.page_html(p)


@app.get("/v/<pid>")
def video(pid: str):
    """Personal video link used in an email when Sendspark had not finished rendering by send time."""
    from flask import redirect

    import sendspark

    p = store.get_prospect(pid)
    if not p or not p.get("video_queued"):
        abort(404)
    got = sendspark.link(p.get("email", ""))
    if got:
        return redirect(got, code=302)
    return ("<p style='font-family:sans-serif;max-width:520px;margin:40px auto'>Your video is still being prepared. "
            "Please try again in a few minutes.</p>"), 200


@app.get("/radar/latest.csv")
def radar_latest_csv():
    """Newest radar day as a sam.ai import file, for the scheduled import task (needs the X-Key header)."""
    from flask import Response

    if not _key_ok():
        abort(403)
    items = store.latest_prospects()
    day = items[0].get("radar_date", "latest") if items else "latest"
    return Response(prospects_csv(items), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=cqc-radar-{day}.csv"})


def _page_title(url: str) -> str:
    import requests
    from bs4 import BeautifulSoup

    try:
        import sources

        r = requests.get(url, headers=sources.BROWSER_UA, timeout=30)
        if r.status_code >= 400:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        h1 = soup.find("h1")
        title = (h1.get_text(" ", strip=True) if h1 else "") or (soup.title.get_text(strip=True) if soup.title else "")
        return title[:200]
    except Exception:
        return ""


def request_article(url: str, note: str) -> str:
    """Yeukai asks for an article on a page he found. It is added to today's list and approved at once."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    today = datetime.now(ZoneInfo("Europe/London")).strftime("%Y-%m-%d")
    latest = store.latest() or {"date": today, "topics": []}
    if latest.get("date") != today:
        latest = {"date": today, "topics": []}
    number = max([x["number"] for x in latest["topics"]] + [0]) + 1
    title = _page_title(url)
    if not title or re.search(r"couldn.t find|not found|page not found|error 404", title, re.I):
        return (f"I could not open that page: {url}\nPlease check the link (copy it straight from the address bar) and send write <link> again.")
    topic = {
        "number": number, "headline": f"Article on: {title}", "angle": note or "Explain what this means for adult social care providers in England and what to do now.",
        "product": "", "lead_magnet": "", "key_date": "", "source": "Requested by Yeukai", "source_title": title,
        "url": url, "draft": None,
    }
    latest["topics"].append(topic)
    store.save_latest(latest)
    a = store.put_approval({**topic, "date": today, "status": "approved", "approved_at": int(time.time())})
    threading.Thread(target=_draft_in_background, args=(a["id"],), daemon=True).start()
    return (f"Got it. Topic {number}: {title}\nI am drafting it now and will send the draft here. "
            f"It will go live at the next publishing run. Reply cancel {number} to stop it.")


@app.post("/telegram/<secret>")
def telegram_webhook(secret: str):
    if not hmac.compare_digest(secret, os.getenv("WEBHOOK_SECRET", "\x00")):
        abort(404)
    update = request.get_json(silent=True) or {}
    msg = update.get("message") or update.get("edited_message") or {}
    chat = str((msg.get("chat") or {}).get("id", ""))
    if not msg.get("text") or chat != os.getenv("TELEGRAM_CHAT_ID"):
        return "ok"  # ignore anyone else who finds the bot
    telegram.send_message(handle_text(msg["text"]))
    return "ok"


@app.get("/approvals")
def list_approvals():
    if not _key_ok():
        abort(403)
    return jsonify([a for a in store.approvals("approved") if not held_back(a)])


@app.post("/approvals/<aid>/done")
def mark_done(aid: str):
    if not _key_ok():
        abort(403)
    a = store.get_approval(aid)
    if not a:
        abort(404)
    body = request.get_json(silent=True) or {}
    a["status"] = "published" if body.get("live_url") else body.get("status", "failed")
    a["live_url"] = body.get("live_url", "")
    a["short_url"] = body.get("short_url", "")
    a["note"] = body.get("note", "")
    store.put_approval(a)
    if a["status"] == "published":
        telegram.send_message(
            f"Live: {a['headline']}\n{a['live_url']}" + (f"\nShort link: {a['short_url']}" if a["short_url"] else "")
            + (f"\n{a['note']}" if a["note"] else "")
        )
    else:
        telegram.send_message(f"Not published: {a['headline']}\n{a['note']}")
    if a["status"] == "published" and a.get("expert_app_id"):
        try:
            import expert_promo

            expert_promo.on_writeup_published(store, a, telegram.send_message)
        except Exception as exc:
            print("expert promo stage 7 failed:", exc)
    return jsonify({"ok": True})


@app.get("/auto-sent")
def auto_sent_logs():
    if not _key_ok():
        abort(403)
    import send_log
    return jsonify(send_log.entries(store))


@app.get("/prospects")
def list_prospects():
    if not _key_ok():
        abort(403)
    status = request.args.get("status", "approved_to_send")
    suppressed = set(store.suppressed())
    return jsonify([p for p in store.prospects(status) if p.get("email", "") not in suppressed])


@app.post("/prospects/<pid>/sent")
def mark_sent(pid: str):
    if not _key_ok():
        abort(403)
    p = store.get_prospect(pid)
    if not p:
        abort(404)
    body = request.get_json(silent=True) or {}
    ok = body.get("status", "sent") == "sent"
    p["status"] = "sent" if ok else "send_failed"
    p["sent_at"] = int(time.time())
    p["note"] = body.get("note", "")
    store.put_prospect(p)
    telegram.send_message(
        (f"Sent: {p['code']} {p['location_name']} ({p['email']})" if ok else f"Could not send {p['code']} {p['location_name']}: {p['note']}"))
    return jsonify({"ok": True})


@app.post("/suppress")
def suppress():
    if not _key_ok():
        abort(403)
    body = request.get_json(silent=True) or {}
    emails = body.get("emails") or [body.get("email", "")]
    for e in emails:
        store.add_suppressed(e)
    if any(emails):
        telegram.send_message("Asked not to be contacted again, now blocked: " + ", ".join(e for e in emails if e))
    return jsonify({"ok": True, "suppressed": len(store.suppressed())})


TRAFFT_EVENTS = {"booked", "canceled", "rescheduled", "reminder", "status"}


@app.post("/trafft/<event>")
def trafft_webhook(event: str):
    """Trafft booking webhooks (Integrations > Webhooks). Sends each event to Telegram."""
    import bookings

    event = event.lower()
    if event not in TRAFFT_EVENTS:
        abort(404)
    expected = os.getenv("TRAFFT_TOKEN", "")
    if expected:
        given = (request.headers.get("Authorization") or "").replace("Bearer", "").strip()
        if not hmac.compare_digest(expected, given):
            abort(403)
    payload = request.get_json(silent=True, force=True)
    if payload is None:
        payload = request.form.to_dict() or {"body": request.get_data(as_text=True)[:5000]}
    try:
        bookings.handle(store, event, payload, telegram.send_message)
    except Exception as exc:  # never make Trafft retry forever; tell Yeukai instead
        telegram.send_message(f"A Trafft {event} update arrived but could not be read ({type(exc).__name__}). "
                              f"Check the booking in Trafft: {bookings.ADMIN}")
    return jsonify({"ok": True})


@app.get("/ew/registrants")
def everwebinar_registrants():
    """Recent webinar registrants and the last raw payload (needs the X-Key header)."""
    import registrants

    if not _key_ok():
        abort(403)
    raw = store.r.get(registrants.LAST_RAW) if store.r else None
    return jsonify({"registrants": registrants.recent(store), "last_raw": raw})


@app.post("/ew")
@app.post("/ew/<path:event>")
def everwebinar_webhook(event: str = "registered"):
    """EverWebinar / WebinarJam Custom Webhook: each new registrant -> SAM.AI lead + Telegram alert."""
    import registrants

    expected = os.getenv("EW_TOKEN", "")
    if expected:
        given = (request.headers.get("Authorization") or "").replace("Bearer", "").strip()
        if not hmac.compare_digest(expected, given):
            abort(403)
    payload = request.get_json(silent=True, force=True)
    if payload is None:
        payload = request.form.to_dict() or request.args.to_dict() or {"body": request.get_data(as_text=True)[:5000]}
    try:
        return jsonify(registrants.handle(store, event.lower(), payload, telegram.send_message))
    except Exception as exc:  # never make EverWebinar retry forever; tell Yeukai instead
        telegram.send_message(f"A webinar registration arrived but could not be read ({type(exc).__name__}). "
                              "Check Registrants in EverWebinar: https://app.webinarjam.com/my-registrants")
        return jsonify({"ok": True})


ALLOWED_ORIGINS = {"https://www.welllednetwork.com", "https://welllednetwork.com", "null"}


@app.route("/selfcheck/score", methods=["POST", "OPTIONS", "GET"])
def selfcheck_score():
    """The Self-Check score page (welllednetwork.com/self-check-score) -> Telegram alert + Brevo fields."""
    import selfcheck_score as sc

    origin = request.headers.get("Origin", "")
    cors = {"Access-Control-Allow-Origin": origin if origin in ALLOWED_ORIGINS else "https://www.welllednetwork.com",
            "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type",
            "Vary": "Origin"}
    if request.method == "OPTIONS":
        return ("", 204, cors)
    if request.method == "GET":
        return (jsonify({"ok": True, "service": "self-check score"}), 200, cors)
    payload = request.get_json(silent=True, force=True)
    if payload is None:
        payload = request.form.to_dict()
    try:
        result = sc.handle(store, payload, telegram.send_message)
    except Exception as exc:  # the reader must never see an error; tell Yeukai instead
        telegram.send_message(f"A Self-Check score arrived but could not be processed ({type(exc).__name__}).")
        result = {"ok": True}
    return (jsonify(result), 200, cors)


@app.get("/prove-it")
def prove_it_page():
    """Free assessment "Could You Prove It Tomorrow?". See prove_it.py."""
    import prove_it

    return (prove_it.page(), 200, {"Content-Type": "text/html; charset=utf-8"})


@app.post("/prove-it/submit")
def prove_it_submit():
    import prove_it

    if (request.content_length or 0) > 20000:
        abort(413)
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    result, code = prove_it.handle(store, request.get_json(silent=True), telegram.send_message, ip, portal="prove_it")
    return (jsonify(result), code)


CARE_FINDER_ORIGINS = {"https://southwestcarefinder.co.uk", "https://southwest-care-finder.pages.dev"}


def _care_finder_cors(res):
    """South West Care Finder is a separate site on Cloudflare, so its forms need permission to post here."""
    origin = request.headers.get("Origin", "")
    res = app.make_response(res)
    if origin in CARE_FINDER_ORIGINS:
        res.headers.update({"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Methods": "POST, OPTIONS",
                            "Access-Control-Allow-Headers": "Content-Type", "Vary": "Origin"})
    return res


def _check_submit(fn):
    if (request.content_length or 0) > 20000:
        abort(413)
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    result, code = fn(store, request.get_json(silent=True), telegram.send_message, ip)
    return (jsonify(result), code)


@app.get("/application-check")
def application_check_page():
    """Free check "Will your CQC application come back?". See more_checks.py."""
    import more_checks

    return (more_checks.page("application_check"), 200, {"Content-Type": "text/html; charset=utf-8"})


@app.post("/application-check/submit")
def application_check_submit():
    import more_checks

    return _check_submit(more_checks.handle_app)


@app.get("/family-care")
def family_care_page():
    """Free family helper for Thames Valley Care Finder. See more_checks.py."""
    import more_checks

    return (more_checks.page("family_care"), 200, {"Content-Type": "text/html; charset=utf-8"})


@app.route("/family-care/submit", methods=["POST", "OPTIONS"])
def family_care_submit():
    import more_checks

    return _care_finder_cors(("", 204) if request.method == "OPTIONS" else _check_submit(more_checks.handle_family))


@app.route("/care-finder/claim", methods=["POST", "OPTIONS"])
def care_finder_claim():
    """A care service claims its South West Care Finder listing. See care_claims.py."""
    import care_claims

    return _care_finder_cors(("", 204) if request.method == "OPTIONS" else _check_submit(care_claims.handle))


@app.post("/consultants/new")
def consultant_new():
    """Told by the consultant sign-up site when someone registers. See care_claims.py."""
    import care_claims

    return _check_submit(care_claims.handle_consultant)


@app.post("/care-finder/notice")
def care_finder_notice():
    """A listing update or review is waiting in the admin screen. See care_claims.py."""
    import care_claims

    if (request.content_length or 0) > 1000:
        abort(413)
    result, code = care_claims.notice(store, request.get_json(silent=True), telegram.send_message)
    return (jsonify(result), code)


@app.post("/admin-code")
def admin_code():
    """Sends Yeukai the sign-in code for his private admin screen. See care_claims.py."""
    import care_claims

    if (request.content_length or 0) > 200:
        abort(413)
    result, code = care_claims.send_admin_code(store, request.get_json(silent=True), telegram.send_message)
    return (jsonify(result), code)


@app.post("/family-care/count")
def family_care_count():
    """A finished family plan, counted by town with no personal details."""
    import care_outreach

    if (request.content_length or 0) > 500:
        abort(413)
    p = request.get_json(silent=True)
    care_outreach.count(store, p if isinstance(p, dict) else {})
    return ("", 204)


@app.route("/family-care/yes/<rid>/<tok>", methods=["GET", "POST"])
def family_care_yes(rid, tok):
    """The confirm button in a family's plan email. Opening the link changes nothing; pressing the button does."""
    import care_outreach as co

    html_type = {"Content-Type": "text/html; charset=utf-8", "Referrer-Policy": "no-referrer"}
    if request.method == "GET":
        good = bool(os.getenv("APPROVALS_KEY")) and hmac.compare_digest(co.token(rid).encode(), tok.encode())
        return (co.confirm_page(ask=good), 200 if good else 404, html_type)
    msg = co.confirm(store, rid, tok, telegram.send_message)
    return (co.confirm_page(msg or ""), 200 if msg else 404, html_type)


@app.route("/call-me", methods=["GET", "POST", "OPTIONS"])
def call_me():
    """Call-me form: GET shows the page, POST asks Grace (Dialora) to ring the person. See callme.py."""
    import callme

    origin = request.headers.get("Origin", "")
    cors = {"Access-Control-Allow-Origin": origin if origin in ALLOWED_ORIGINS else "https://www.welllednetwork.com",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type",
            "Vary": "Origin"}
    if request.method == "OPTIONS":
        return ("", 204, cors)
    if request.method == "GET":
        return (callme.page("/call-me"), 200, {"Content-Type": "text/html; charset=utf-8"})
    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form.to_dict()
    try:
        result = callme.handle(store, payload, telegram.send_message)
    except Exception as exc:  # the person must never see an error; tell Yeukai instead
        try:
            telegram.send_message(f"A call-me request arrived but failed ({type(exc).__name__}: {exc}). Details: {payload}")
        except Exception:
            pass
        result = {"ok": True, "message": "Thank you. We've got your request and will call you shortly."}
    return (jsonify(result), 200, cors)


@app.route("/tt/scorecard", methods=["GET", "POST", "OPTIONS"])
def tt_scorecard():
    """Free practice lesson: the in-page scorecard (GET) and 'Email this report' (POST). See scorecard.py."""
    import scorecard

    origin = request.headers.get("Origin", "")
    cors = {"Access-Control-Allow-Origin": origin if origin in ALLOWED_ORIGINS else "https://www.welllednetwork.com",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type",
            "Vary": "Origin", "Cache-Control": "no-store"}
    if request.method == "OPTIONS":
        return ("", 204, cors)
    if request.method == "GET":
        result, code = scorecard.get(request.args.get("session_id", ""), request.args.get("email", ""))
        return (jsonify(result), code, cors)
    payload = request.get_json(silent=True, force=True) or request.form.to_dict() or {}
    try:
        result, code = scorecard.email(store, str(payload.get("session_id", "")), str(payload.get("email", "")),
                                       str(payload.get("name", ""))[:80])
    except Exception as exc:
        telegram.send_message(f"Scorecard email failed ({type(exc).__name__}).")
        result, code = {"ok": False, "status": "unavailable"}, 200
    return (jsonify(result), code, cors)


@app.route("/wln/members/<token>", methods=["POST", "OPTIONS"])
def wln_members(token: str):
    """Well-Led Network webhooks (New signup, Member removed, Account suspended) and the one-off member
    import: keeps the Brevo list behind the weekly briefing in step with the community."""
    import briefing

    origin = request.headers.get("Origin", "")
    cors = {"Access-Control-Allow-Origin": origin if origin in ALLOWED_ORIGINS else "https://www.welllednetwork.com",
            "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type",
            "Vary": "Origin"}
    if request.method == "OPTIONS":
        return ("", 204, cors)
    if not hmac.compare_digest(token, briefing.member_token()):
        abort(404)
    payload = request.get_json(silent=True, force=True)
    if payload is None:
        payload = request.form.to_dict()
    event = request.headers.get("X-Event") or request.args.get("event", "")
    try:
        result = briefing.on_member_event(store, event, payload, telegram.send_message)
    except Exception as exc:  # never make the community retry; tell Yeukai instead
        telegram.send_message(f"A Well-Led Network member update could not be passed to Brevo ({type(exc).__name__}: {str(exc)[:150]}).")
        result = {"ok": True}
    return (jsonify(result), 200, cors)


@app.post("/vl/<token>")
def viral_loops_webhook(token: str):
    """The Well-Led 1,000 (Viral Loops campaign 150443): participation, milestone and reward webhooks."""
    import referral

    if not hmac.compare_digest(token, referral.token()):
        abort(404)
    payload = request.get_json(silent=True, force=True) or {}
    try:
        result = referral.on_webhook(store, payload, telegram.send_message)
    except Exception as exc:  # never make Viral Loops retry forever; tell Yeukai instead
        telegram.send_message(f"The Well-Led 1,000: a Viral Loops update could not be handled ({type(exc).__name__}: {str(exc)[:150]}).")
        result = {"ok": True}
    return jsonify(result)


@app.get("/wl1000/count")
def wl1000_count():
    """Public, cached member count for the progress bar on welllednetwork.com/refer (Brevo 'WLN Members')."""
    import briefing

    origin = request.headers.get("Origin", "")
    cors = {"Access-Control-Allow-Origin": origin if origin in ALLOWED_ORIGINS else "https://www.welllednetwork.com",
            "Vary": "Origin", "Cache-Control": "public, max-age=900"}
    n = store.r.get("wl1000:count_cache") if store.r else None
    if n is None:
        n = briefing.list_count(store)
        if n is not None and store.r:
            store.r.set("wl1000:count_cache", str(n), ex=3600)
    return (jsonify({"members": int(n) if n is not None else None, "goal": 1000}), 200, cors)


@app.get("/briefing/<week>/<token>")
def briefing_preview(week: str, token: str):
    """The scheduled weekly briefing exactly as members will see it."""
    import json as _json

    import briefing

    if not hmac.compare_digest(token, briefing.preview_token(week)):
        abort(404)
    raw = store.r.get(briefing.K_WEEK + week) if store.r else None
    if not raw:
        abort(404)
    rec = _json.loads(raw)
    page = briefing.render(rec["briefing"], rec["url"])
    page = page.replace('{{ contact.FIRSTNAME | default : "there" }}', "Yeukai").replace("{{ unsubscribe }}", "#")
    return page


@app.post("/gmail/inbound")
def gmail_inbound():
    """Make posts each new kajidoricollective inbox email here (from, subject, thread in the query; text as body)."""
    import gmail_alerts

    given = (request.headers.get("Authorization") or "").replace("Bearer", "").strip()
    if not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(gmail_alerts.inbound_key(), given):
        abort(403)
    sender = request.args.get("from", "")
    subject = request.args.get("subject", "")
    thread = request.args.get("thread", "")
    body = request.get_data(as_text=True)[:8000]
    try:  # replies from approved Expert Session guests: waiting list, pause follow-ups
        import expert_sessions

        expert_sessions.on_guest_reply(store, sender, subject, body, telegram.send_message)
    except Exception as exc:
        print("[expert guest reply failed]", exc)
    try:
        result = gmail_alerts.handle(sender, subject, body, thread, telegram.send_message)
    except Exception as exc:  # never make Make retry forever
        result = f"error: {type(exc).__name__}"
    return jsonify({"ok": True, "result": result})


@app.post("/notiq/<key>")
def notiq_webhook(key: str):
    """NotiQ webhooks: replies to the cold email agent and disconnected inboxes -> Telegram."""
    import notiq_alerts

    if not os.getenv("APPROVALS_KEY") or not hmac.compare_digest(notiq_alerts.webhook_key(), key):
        abort(403)
    payload = request.get_json(silent=True, force=True) or {}
    try:
        result = notiq_alerts.handle(store, payload, telegram.send_message)
    except Exception as exc:  # never make NotiQ retry forever; tell Yeukai instead
        result = f"error: {type(exc).__name__}"
        try:
            telegram.send_message("A NotiQ email reply arrived but could not be read. Check the inbox: "
                                  "https://app.notiq.io/inbox")
        except Exception:
            pass
    return jsonify({"ok": True, "result": result})


@app.get("/trafft/last")
def trafft_last():
    """The last raw Trafft payload, for checking the field names (needs the X-Key header)."""
    import bookings

    if not _key_ok():
        abort(403)
    v = store.r.get(bookings.LAST_RAW) if store.r else None
    return app.response_class(v or "{}", mimetype="application/json")


@app.get("/")
def health():
    # The wln-keep-awake cron pings this every 10 minutes: use it to look for new SAM.AI bookings.
    try:
        import cal_watch

        cal_watch.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # and for new LinkedIn replies in Sendpilot
        import linkedin_sp

        linkedin_sp.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # and for new email replies in SalesBlink
        import sb_replies

        sb_replies.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # and for free practice room tasters finished in Tough Tongue
        import practice_rooms

        practice_rooms.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # and for Expert Session guest applications in Clustdoc that are due for approval
        import expert_sessions

        expert_sessions.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # recorded Expert Sessions that are not on the podcast yet: asks daily until each one is live
        import episode_watch

        episode_watch.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # Expert Session days (Wed 5pm, Thu 9am, Thu 5pm): reminders before and after each recording slot
        import expert_promo

        expert_promo.thursday_prompt(store, telegram.send_message)
    except Exception:
        pass
    try:  # Expert Session bookings in the calendar: booked alert, Tuesday Guest Brief, Thursday reminder
        import expert_brief

        expert_brief.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # assessments waiting to reach the growth portal: try the due ones again
        import portal_hook

        portal_hook.in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # Care Finder families: one round-up a day at 08:30 UK
        import care_outreach

        care_outreach.in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # weekday radar follow-ups from Gmail: list at 08:30 UK, sends at 10:30
        import followups

        followups.check_in_background(store, telegram.send_message)
    except Exception:
        pass
    try:  # call-me requests made outside calling hours: ring them once hours open
        import callme

        threading.Thread(target=callme.flush, args=(store, telegram.send_message), daemon=True).start()
    except Exception:
        pass
    return "Well-Led Network reply service is running."


@app.post("/tt/ping")
def tough_tongue_ping():
    """Tough Tongue calls this when a session is scored. The payload is not trusted:
    it only triggers a fresh read of Tough Tongue through the API key."""
    import practice_rooms

    practice_rooms.check_in_background(store, telegram.send_message)
    return "ok"


@app.get("/practice-leads")
def practice_leads():
    """Recent practice room leads for the daily follow-up task (needs the X-Key header)."""
    import practice_rooms

    if not _key_ok():
        abort(403)
    return jsonify(practice_rooms.leads(store))


@app.get("/practice-rooms/check")
def practice_rooms_check():
    """Run the practice room check now (needs the X-Key header). Returns what it found."""
    import practice_rooms

    if not _key_ok():
        abort(403)
    return jsonify({"result": practice_rooms.check(store, telegram.send_message)})


@app.get("/expert-sessions/check")
def expert_sessions_check():
    """Run the Expert Sessions approval check now (needs the X-Key header)."""
    import expert_sessions

    if not _key_ok():
        abort(403)
    return jsonify({"result": expert_sessions.check(store, telegram.send_message, force=True)})


@app.post("/ezystage/webhook/<secret>")
def ezystage_webhook(secret: str):
    """EzyStage webinar events (e.g. webinar.ended). Only nudges the Expert Session webinar check to run now;
    the payload is not trusted, every status is read back from the EzyStage API."""
    if not hmac.compare_digest(secret, os.getenv("EZYSTAGE_WEBHOOK_SECRET", "\x00")):
        abort(403)
    data = request.get_json(silent=True) or {}
    obj = data.get("data") if isinstance(data.get("data"), dict) else data
    wid = str((obj.get("webinar") or {}).get("id") if isinstance(obj.get("webinar"), dict)
              else obj.get("webinarId") or obj.get("id") or "")
    import threading
    import expert_sessions

    def run():
        try:
            print("[ezystage webhook]", data.get("type") or data.get("event"),
                  expert_sessions.watch_webinars(store, telegram.send_message, only=wid or None))
        except Exception as exc:
            print("[ezystage webhook failed]", exc)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"ok": True})


@app.get("/expert-sessions/bookings")
def expert_bookings_check():
    """Run the Expert Session booking and Guest Brief check now (needs the X-Key header)."""
    import expert_brief

    if not _key_ok():
        abort(403)
    return jsonify({"result": expert_brief.check(store, telegram.send_message, force=True)})


@app.get("/calendar/check")
def calendar_check():
    """Run the SAM.AI booking check now (needs the X-Key header). Returns what it found."""
    import cal_watch

    if not _key_ok():
        abort(403)
    return jsonify({"result": cal_watch.check(store, telegram.send_message, force=True)})


def register_webhook() -> None:
    """On Render, point the Telegram bot at this service so replies arrive here."""
    import requests

    base, token, secret = os.getenv("RENDER_EXTERNAL_URL"), os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("WEBHOOK_SECRET")
    if not (base and token and secret):
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/setWebhook",
            data={"url": f"{base}/telegram/{secret}", "allowed_updates": '["message","edited_message"]'},
            timeout=20,
        )
    except Exception as exc:
        print("webhook registration failed:", exc)


register_webhook()
