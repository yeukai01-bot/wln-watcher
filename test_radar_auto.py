import os, sys, json
sys.path.insert(0, ".")
os.environ.pop("REDIS_URL", None)
os.environ["GMAIL_APP_PASSWORD"]="x"
from datetime import datetime, date
import radar_auto
class S:
    r=None
    def __init__(s): s.d={}; s.ps={}
    def _load(s): return s.d
    def _save(s,d): s.d=d
    def suppressed(s): return ["no@x.com"]
    def prospects(s): return list(s.ps.values())
    def put_prospect(s,p): s.ps[p["id"]]=p; return p
    def latest_prospects(s): return list(s.ps.values())
st=S()
base=dict(can_email=True, subject="A free review", body="Dear X ... short, free review", status="drafted", radar_date="2026-12-08")
for i,(e,extra) in enumerate([("a@x.com",{}),("b@x.com",{"sb_queued_at":1}),("no@x.com",{}),("c@x.com",{"radar_date":"2026-11-01"}),("d@x.com",{"can_email":False}),("e@x.com",{})]):
    p=dict(base,id=str(i),email=e,code=f"P{i+1}",location_name=f"S{i}"); p.update(extra); st.put_prospect(p)
print(radar_auto.handle("hold P6", st))
today=date(2026,12,8)
print([p["email"] for p in radar_auto.due(st,today)])
sent=[]; msgs=[]
class M:
    def logout(s): pass
import followups
followups._search=lambda m,q: []
radar_auto.time.sleep=lambda s: None
print(radar_auto.send_emails(st, msgs.append, today, sender=lambda p: sent.append(p["email"]), imap_factory=lambda: M()))
print(sent, msgs)
print(radar_auto.due(st,today))
print(radar_auto.tick(st, msgs.append, datetime(2026,12,8,10,45,tzinfo=radar_auto.UK)))
print(radar_auto.handle("letters auto on", st)); print(radar_auto.handle("radar auto", st))
print(radar_auto.morning_note([{"code":"P1","can_email":True},{"code":"P2","can_email":False}]))
import telegram_io
long="Letters\n\n"+"\n".join("L%d. x"%i*1 + " "*120 for i in range(80))
os.environ["TELEGRAM_BOT_TOKEN"]="t"; os.environ["TELEGRAM_CHAT_ID"]="c"
sizes=[]
class R:
    def raise_for_status(s): pass
telegram_io.requests.post=lambda url,data,timeout: sizes.append(len(data["text"])) or R()
telegram_io.send_message(long); print("chunks",sizes)
