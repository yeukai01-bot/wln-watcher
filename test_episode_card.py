"""Offline checks for the Expert Sessions artwork (24 Dec 2026): one template for covers and promo graphics."""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("ADAPTLY_API_KEY", None)
from PIL import Image
import ai, episode_card as c, expert_promo as p, expert_sessions as es


def pic(w, h, colour=(200, 30, 30), exif=None):
    b = io.BytesIO(); im = Image.new("RGB", (w, h), colour)
    ex = Image.Exif()
    if exif: ex[274] = exif
    im.save(b, "JPEG", exif=ex); return b.getvalue()

def size(b): return Image.open(io.BytesIO(b)).size

LONG = "A very long headline that keeps on going well past anything a sensible person would ever put on a podcast cover"
for name, role, head, sub, ep, ph in [
    ("Al Ng", "", "Short", "", None, None), ("Dr Alexandria Featherstonehaugh-Montgomery", LONG, LONG, LONG, 128, pic(400, 900)),
    ("Keith Hickson", "Director, KH InfoSec", "Is your data safe?", "Sub", 5, pic(5712, 4284))]:
    assert size(c.episode_cover(name, role, head, sub, ep, ph)) == (1500, 1500)
    assert size(c.takeaways_cover(name, role, [LONG, "Two", "Three", "Four"], ph)) == (1500, 1500)
# the guest photo really lands in the frame, and no sample guest from the template is left behind
im = Image.open(io.BytesIO(c.episode_cover("A B", "R", "H", "", 1, pic(800, 800)))).convert("RGB")
r, g, b = im.getpixel((round(377 * 1500 / 1254), round(430 * 1500 / 1254))); assert r > 180 and g < 60, (r, g, b)
# sideways phone photos are turned the right way up; head box always gives a square inside the photo
assert c.crop_photo(pic(900, 600, exif=6)).size == (600, 600)
for face in [(0, 0, .1, .1), (.9, .9, 1, 1), (.55, .1, .7, .4), (0, 0, 1, 1)]:
    s = c.crop_photo(pic(1200, 900), face).size; assert s[0] == s[1] <= 900, s

for raw, want in [("Kevin Humphrys, CEO - Oakland Retirement Homes", "Kevin Humphrys"), ("Keith Hickson", "Keith Hickson"),
                  ("Ann Smith-Jones (RN)", "Ann Smith-Jones"), ("Dr Ken Agoh | MD", "Dr Ken Agoh"), ("Al Ng - Director", "Al Ng")]:
    assert p.card_name(raw) == want, p.card_name(raw)

# episode number: next in line, or the guest's own if already published
class R:
    content = ('<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><item><title>Data with Keith Hickson</title>'
               '<itunes:episode>5</itunes:episode></item><item><title>X</title><itunes:episode>4</itunes:episode></item></channel></rss>').encode()
    def raise_for_status(s): pass
real = p.requests.get
p.requests.get = lambda *a, **k: R()
assert p.episode_number("Keith Hickson") == 5 and p.episode_number("Anita Astle") == 6
def boom(*a, **k): raise OSError("offline")
p.requests.get = boom; assert p.episode_number("Anita Astle") is None

# whole rehearsal: "recorded test 123 ep 7"
sent, photos = [], []
class Resp:
    status_code = 200; text = ""
    def json(s): return {"data": {"contact": {}}}
es._cd = lambda *a, **k: Resp(); es._items = lambda i: []; es._answers = lambda i: "answers"; es._token = lambda: "t"
p._fields = lambda i: {}; p._pick = lambda f, *w: {"name": "Anita Astle", "job title": "Managing Director", "organisation name": "Wren Hall"}[w[0]]
p._guest_file = lambda *a, **k: pic(900, 1200); p._send_photo = lambda png, cap: photos.append((png, cap))
p._send_writeup = lambda *a: None; p._portal_pack = lambda *a, **k: 1 / 0   # a test must never reach the guest
ai.head_box = lambda b: (.3, .1, .7, .5)
ai._ask = lambda *a, **k: ('{"card_topic":"T","card_headline":"Hold your rating","card_subtitle":"S","takeaways":["a","b","c"],"writeup_title":"W","writeup_markdown":"M"}')
p.requests.get = lambda *a, **k: R()
p.run(None, sent.append, 123, True, 7)
assert len(photos) == 2 and all(size(x[0]) == (1500, 1500) for x in photos) and "artwork says Episode 7" in sent[-1], sent
p.run(None, sent.append, 123, True); assert "Episode 6 (worked out" in sent[-1]
p._guest_file = lambda *a, **k: b"not an image" * 200; ai.head_box = lambda b: None
p.run(None, sent.append, 123, True); assert len(photos) == 6      # unreadable file: initials, no crash
got = []
class T:
    def __init__(s, target, daemon): s.t = target
    def start(s): s.t()
p.threading.Thread = T; p._safe = lambda st, se, a, t=False, e=None: got.append((a, t, e))
class St: r = None
for cmd in ["recorded 5", "recorded 5 ep 9", "Recorded test 5 episode 9", "recorded test 5"]: assert p.handle(cmd, St(), None)
assert got == [(5, False, None), (5, False, 9), (5, True, 9), (5, True, None)], got
assert p.handle("recorded it", St(), None) is None
print("ALL PASS")
