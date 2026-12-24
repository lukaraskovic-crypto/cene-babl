"""
Search-engine pages for cene.babl.cc, written next to the website after every build (also in "site" mode):

    p/<name>-<id>.html     one page per article worth finding (confirmed reductions, other advertised discounts, price drops)
    k/<category>.html      category pages (confirmed reductions first, then the cheapest)
    prodavnica/<store>.html, popusti.html, crni-petak.html, podaci.html (+ podaci.csv/json, data for journalists: press.py)
    sitemap.xml, robots.txt, seo.css

Every page is plain HTML (readable without JavaScript) and links to the live site (/#a=<id>) for the full tool.
    python seo.py site        # rebuild the pages from site/data*.js

Languages: Serbian (Latin) at the root, every other language under /<code>/ (en, cir = Serbian Cyrillic, hu, ru, uk, sk, ro, rue, sq, bs, hr,
bg, mk, rom, zh, tr, ar, fa, es). Texts come from i18n/<code>.json (machine-translated except sr/en; cir is transliterated from sr).
Other languages get the hub pages, all store pages, the biggest categories and the top articles (config: seo_pages_other, seo_cats_other).
"""
import json, re, os, sys, html, unicodedata, datetime as dt
from pathlib import Path

BASE = (os.environ.get("SITE_URL") or "https://cene.babl.cc").rstrip("/")
ROBOTS_BLOCK = ["AhrefsBot", "SemrushBot", "MJ12bot", "DotBot", "BLEXBot", "DataForSeoBot", "Barkrowler",
                "SeekportBot", "serpstatbot", "Bytespider", "ImagesiftBot", "magpie-crawler", "omgili", "Timpibot"]
MAX_PAGES = 5000
STICKY_MAX = 15000    # extra product pages kept only because Google already has them (see "sticky" below); keeps the sitemap under 50,000 URLs
MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "avg", "sep", "okt", "nov", "dec"]
e = lambda s: html.escape(str(s if s is not None else ""), quote=True)

# model pages (one page per product with every shop's price): title, description lead, heading of the shops table
MT = {"sr": "{name} – cena od {low} din u {n} {shops} | babl cene", "en": "{name} – price from {low} RSD at {n} shops | babl cene"}
MD = {"sr": "Uporedi cene: {name} od {low} din u {n} {shops}, uz istoriju cene i proveru popusta.",
      "en": "Compare prices: {name} from {low} RSD at {n} Serbian shops, with price history and a discount check."}
OFF_H = {"sr": "Cene u prodavnicama", "en": "Prices at the shops", "cir": "Цене у продавницама"}
IMG = {}
_MAGCACHE = re.compile(r"/media/catalog/product/cache/[0-9a-f]{32}/")
def img_alts(src, extra=()):
    """Backup photos tried in turn when one fails to load: a Magento shop's original file (its resized "cache" copy is
    sometimes gone), then the same model's photo from other shops."""
    out = []
    if src and _MAGCACHE.search(src): out.append(_MAGCACHE.sub("/media/catalog/product/", src))
    out += [x for x in extra if x and x != src]
    return list(dict.fromkeys(out))[:3]
def ph(src, cls, alt="", alts=()):
    """A product photo that is NOT loaded by default: img.js loads it only when the visitor turns photos on (from the shop's own server, no referrer).
    In lists an article without a photo gets an empty frame of the same size, so the rows stay aligned."""
    if not src: return '<span class="th thx" hidden></span>' if cls == "th" else ""
    da = f' data-alt="{e(" ".join(alts))}"' if alts else ""
    return f'<img class="{cls}" data-src="{e(src)}"{da} alt="{e(alt)}" loading="lazy" referrerpolicy="no-referrer" hidden>'
def nf(n): return f"{int(round(n)):,}".replace(",", ".")
def fold(s): return unicodedata.normalize("NFD", str(s or "").lower().replace("đ", "d")).encode("ascii", "ignore").decode()
def slug(s, n=70): return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", fold(s))).strip("-")[:n].strip("-") or "x"

def hid(store, url, name):
    """Same id as the website's hid() (djb2 over UTF-16 code units, base 36)."""
    s = f"{store}|{'' if store == 'Big Bang' else (url or '')}|{name}"
    b = s.encode("utf-16-le"); h = 5381
    for i in range(0, len(b), 2): h = (h * 33 + (b[i] | b[i + 1] << 8)) & 0xFFFFFFFF
    d = "0123456789abcdefghijklmnopqrstuvwxyz"; o = ""
    while True:
        h, r = divmod(h, 36); o = d[r] + o
        if not h: return o

def VG(v):
    v = v or ""
    if not v: return "none"
    for pre, g in (("REAL CUT", "real"), ("PRICE RAISED", "raised"), ("FAKE", "fake"), ("No real", "nochange")):
        if v.startswith(pre): return g
    return "other"


# ------------------------------------------------------------------ languages
HERE = Path(__file__).resolve().parent
try:       # search-focused texts and landing pages (guides.py); the build never depends on it
    sys.path.insert(0, str(Path(__file__).resolve().parent)); import guides; _GL = guides.footer_links()
except Exception: guides, _GL = None, ""
INDEX_LANGS = ("sr", "en", "cir")   # only these are offered to search engines; the machine-translated rest stays for visitors but is noindex and out of the sitemap
LANGS = ["sr", "en", "cir", "hu", "ru", "uk", "sk", "ro", "rue", "sq", "bs", "hr", "bg", "mk", "rom", "zh", "tr", "ar", "fa", "es"]
NATIVE = {"sr": "Srpski", "en": "English", "cir": "Ћирилица", "hu": "Magyar", "ru": "Русский", "uk": "Українська", "sk": "Slovenčina", "ro": "Română",
          "rue": "Руски", "sq": "Shqip", "bs": "Bosanski", "hr": "Hrvatski", "bg": "Български", "mk": "Македонски", "rom": "Romani", "zh": "中文",
          "tr": "Türkçe", "ar": "العربية", "fa": "فارسی", "es": "Español"}
HREFLANG = {"sr": "sr-Latn", "cir": "sr-Cyrl"}
OGLOC = {"sr": "sr_RS", "cir": "sr_RS", "en": "en_GB", "hu": "hu_HU", "ru": "ru_RU", "uk": "uk_UA", "sk": "sk_SK", "ro": "ro_RO", "sq": "sq_AL", "bs": "bs_BA",
         "hr": "hr_HR", "bg": "bg_BG", "mk": "mk_MK", "zh": "zh_CN", "tr": "tr_TR", "ar": "ar_AR", "fa": "fa_IR", "es": "es_ES"}
RTL = {"ar", "fa"}

_C1 = dict(zip("abvgdđežzijklmnoprstćufhcčšABVGDĐEŽZIJKLMNOPRSTĆUFHCČŠ", "абвгдђежзијклмнопрстћуфхцчшАБВГДЂЕЖЗИЈКЛМНОПРСТЋУФХЦЧШ"))
_C2 = {"lj": "љ", "nj": "њ", "dž": "џ", "Lj": "Љ", "Nj": "Њ", "Dž": "Џ", "LJ": "Љ", "NJ": "Њ", "DŽ": "Џ"}
_KEEP = re.compile(r"^(babl|cene\.babl\.cc|pametno\.rs|Gigatron|WinWin|Big|Bang|Ananas|PC|Practic|Eurotehna|Tehnomedia|Inelektronik|Dr|Techno|CT|Shop|Jakov|iSTYLE|Shoppster|Emmezeta|Uspon|Laptop|Centar|G|Store|Tehnomanija|Google|Instagram|Viber|iPad|Air|Max|Xiaomi|OLED\w*|e-mail|email|Top)$", re.I)
def last_change(a, today):
    """Sitemap lastmod of a product page = the day its price last changed (not every build's date: Google stops trusting a
    lastmod that changes daily without the page changing)."""
    try:
        since = today                                     # walk back over the run of points at today's price
        for d, p in reversed(year_dates(a.get("hist") or [], today)):
            if p != a["price"]: break
            since = d
        return min(since, today).isoformat()
    except Exception: return today.isoformat()

def _cw(w):
    if _KEEP.match(w) or re.search(r"\d", w) or re.search(r"[qwxy]", w, re.I) or (len(w) > 1 and w == w.upper()): return w
    o, i = "", 0
    while i < len(w):
        if w[i:i + 2] in _C2: o += _C2[w[i:i + 2]]; i += 2; continue
        o += _C1.get(w[i], w[i]); i += 1
    return o
def cyr(s):
    """Serbian Latin → Cyrillic for running text; tags, {placeholders}, entities, URLs and brand/model words stay as they are."""
    parts = re.split(r"(<[^>]*>|\{\w+\}|&[a-z#0-9]+;|https?://\S+|babl cene|e-mail|B-roba)", str(s))
    return "".join(p if i % 2 else re.sub(r"[A-Za-z0-9ČĆŽŠĐčćžšđ]+(?:\.[A-Za-z]+)*", lambda m: _cw(m.group(0)), p) for i, p in enumerate(parts))
MT["cir"] = cyr(MT["sr"]); MD["cir"] = cyr(MD["sr"])
def shops_word(n, l):     # Serbian plural: 2, 3, 4, 22 … prodavnice; 5, 11, 12 … prodavnica
    w = "prodavnice" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "prodavnica"
    return cyr(w) if l == "cir" else w
def _deep(o, f): return f(o) if isinstance(o, str) else [_deep(x, f) for x in o] if isinstance(o, list) else {k: _deep(v, f) for k, v in o.items()} if isinstance(o, dict) else o
def _merge(base, o):
    if not isinstance(base, dict) or not isinstance(o, dict): return base if o is None else o
    return {k: _merge(base.get(k), o.get(k)) if k in o else base[k] for k in base}

_TEXT = {}
def texts():
    """{lang: {"seo": {...}, "mail": {...}}} for every language with a text file (English fills gaps)."""
    if _TEXT: return _TEXT
    rd = lambda c: json.loads((HERE / "i18n" / f"{c}.json").read_text(encoding="utf-8"))
    en = rd("en"); _TEXT["sr"] = rd("sr"); _TEXT["en"] = en; _TEXT["cir"] = _deep(_TEXT["sr"], cyr)
    for c in LANGS:
        if c in _TEXT: continue
        try: _TEXT[c] = _merge(en, rd(c))
        except Exception: pass
    return _TEXT

pre = lambda l: "" if l == "sr" else l + "/"
home = lambda l: "/" if l == "sr" else f"/?lang={l}"
app = lambda l, aid: ("/" if l == "sr" else f"/?lang={l}") + f"#a={aid}"
F = lambda s, **k: s.format(**k)

def dfmt(S, d): return F(S["date"], d=d.day, m=S["months"][d.month - 1], y=d.year)
def dshort(S, d): return f"{d.day}. {S['months'][d.month - 1]}" if "{d}." in S["date"] else F(S["date"], d=d.day, m=S["months"][d.month - 1], y="").strip(" ,.年")

def why(a, S):
    g, l = a["g"], (nf(a["low30"]) + " " + S["cur"] if a["low30"] else "")
    pc = lambda x: f"{round(x * 100)}%"
    if g == "real" and a["low30"]: return F(S["why_real"], p=pc(1 - a["price"] / a["low30"]), l=l)
    if g == "raised" and a["low30"]: return F(S["why_raised"], c=pc(a["claimed"]), p=pc(a["price"] / a["low30"] - 1), l=l)
    if g == "fake" and a["low30"]: return F(S["why_fake"], c=pc(a["claimed"]), l=l)
    if g == "nochange" and a["low30"]: return F(S["why_nochange"], l=l)
    return ""

def load(site):
    t = (site / "data.js").read_text(encoding="utf-8")
    data = json.loads(re.match(r"window\.DATA=(\{.*\});window\.DATA\.rows=\[\];$", t.strip(), re.S).group(1))
    rows = []
    for f in sorted(site.glob("data-*.js"), key=lambda p: int(re.findall(r"\d+", p.name)[0])):
        s = f.read_text(encoding="utf-8").strip()
        rows += json.loads(re.match(r"window\.DATA\.rows\.push\(\.\.\.(\[.*\])\);$", s, re.S).group(1))
    import sitedata
    return data, sitedata.decode(data, rows)

def cat_name(c):
    c = re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", re.sub(r"\.html$", "", str(c or "").split(" · seller")[0]))).strip().lower()
    return c[:1].upper() + c[1:] if c else ""

def year_dates(hist, today):
    """History points carry MM-DD; give them a year (a month after today's month belongs to last year)."""
    out = []
    for d, p in hist:
        try: m, dd = int(d[:2]), int(d[3:5])
        except Exception: continue
        y = today.year - (1 if m > today.month else 0)
        out.append((dt.date(y, m, dd), p))
    return out

def svg(hist, S, low=None, good=None):
    """The babl signature: the price as a step line, a dashed line at the lowest price of the 30 days before the sale (low),
    and a dot on today's price – green when it is below that line (good=True), red when it is not."""
    if len(hist) < 2: return ""
    ps = [p for _, p in hist] + ([low] if low else []); mn, mx = min(ps) * 0.97, max(ps) * 1.03; W, H, L, B = 640, 180, 64, 22
    x = lambda i: L + i / (len(hist) - 1) * (W - L - 8); y = lambda p: H - B - (p - mn) / ((mx - mn) or 1) * (H - B - 8)
    d = f"M{x(0):.1f},{y(hist[0][1]):.1f}" + "".join(f" H{x(i):.1f} V{y(hist[i][1]):.1f}" for i in range(1, len(hist)))
    grid = "".join(f'<text x="0" y="{y(v) + 4:.1f}">{nf(v)}</text><line x1="{L}" x2="{W}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>' for v in (mn, (mn + mx) / 2, mx))
    a, b = dshort(S, hist[0][0]), dshort(S, hist[-1][0])
    lo = (f'<line class="lo" x1="{L}" x2="{W - 8}" y1="{y(low):.1f}" y2="{y(low):.1f}"/>') if low else ""
    dot = f'<circle class="now {"g" if good else "b" if good is not None else ""}" cx="{x(len(hist) - 1):.1f}" cy="{y(hist[-1][1]):.1f}" r="5.5"/>'
    return (f'<svg class="ch" viewBox="0 0 {W} {H}" role="img" aria-label="{e(F(S["chart_aria"], a=a, b=b))}" direction="ltr">{grid}{lo}'
            f'<path d="{d}"/>{dot}<text x="{L}" y="{H - 4}">{e(a)}</text><text x="{W - 8}" y="{H - 4}" text-anchor="end">{e(b)}</text></svg>')

CSS = """:root{--bg:#F6F7F3;--s:#fff;--t:#13201A;--m:#5B6B62;--p:#1F6B45;--b:#DCE3DD;--good:#1F6B45;--goodbg:#E3F3EA;--bad:#B3261E;--badbg:#FBEAE8;--warn:#8A5A00;--warnbg:#FBF1DC}
@media (prefers-color-scheme:dark){:root{--bg:#0E1512;--s:#17211C;--t:#E8F0EA;--m:#9AACA1;--p:#5CC48A;--b:#28362E;--good:#5CC48A;--goodbg:#173326;--bad:#F2B8B5;--badbg:#3A1D1B;--warn:#E8C27A;--warnbg:#33290F}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:16px/1.55 Manrope,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--p)}.w{max-width:880px;margin:0 auto;padding:0 16px}header{background:var(--s);border-bottom:1px solid var(--b)}
header .w{display:flex;align-items:center;flex-wrap:wrap;gap:4px 14px;min-height:56px;padding-top:8px;padding-bottom:8px}.wm{font-weight:800;font-size:21px;letter-spacing:-.03em;color:var(--t);text-decoration:none;white-space:nowrap;display:flex;align-items:baseline;gap:6px}.wm b{color:var(--p)}.wm span{font-weight:500;color:var(--m)}.wm .mk{font:800 15px/26px Manrope,sans-serif;font-style:normal;width:26px;height:26px;border-radius:7px;background:var(--p);color:#CDEBD9;text-align:center;align-self:center;margin-right:2px}
header nav{margin-left:auto;display:flex;flex-wrap:wrap;gap:4px 14px;font-size:14px}header nav a{white-space:nowrap}main{padding:22px 0 40px}.bc{font-size:13px;color:var(--m)}.bc a{color:var(--m)}
h1{font-size:28px;line-height:1.2;letter-spacing:-.02em;margin:8px 0 12px}h2{font-size:18px;margin:28px 0 10px}.pr{font-size:40px;font-weight:800;letter-spacing:-.02em;color:var(--t)}.pr,.p,td,dd,.was{font-variant-numeric:tabular-nums}.hero{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:24px;align-items:start}.hero .pimg{width:100%;height:auto}.hero:not(:has(.pic img:not([hidden]))){grid-template-columns:1fr}@media(max-width:700px){.hero{grid-template-columns:1fr}.hero>.pic{order:2}}.ch .lo{stroke:var(--m);stroke-dasharray:5 5;stroke-width:1.5}.ch .now{fill:var(--m)}.ch .now.g{fill:var(--good)}.ch .now.b{fill:var(--bad)}.was{color:var(--m);text-decoration:line-through;margin-left:10px}
.tag{display:inline-block;font-size:13px;font-weight:700;border-radius:99px;padding:3px 10px;margin:6px 6px 0 0}.good{color:var(--good);background:var(--goodbg)}.bad{color:var(--bad);background:var(--badbg)}.warn{color:var(--warn);background:var(--warnbg)}
.box{background:var(--s);border:1px solid var(--b);border-radius:12px;padding:14px 16px;margin:14px 0}dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:0}dt{font-size:13px;color:var(--m)}dd{margin:0;font-weight:700}
.btn{display:inline-block;padding:9px 16px;border-radius:99px;border:1px solid var(--b);background:var(--s);text-decoration:none;font-weight:700;margin:6px 8px 0 0}.btn.pri{background:var(--p);color:var(--s);border-color:var(--p)}
.ch{width:100%;height:auto}.ch path{fill:none;stroke:var(--p);stroke-width:2.4}.ch line{stroke:var(--b)}.ch text{font-size:11px;fill:var(--m)}
.l{list-style:none;padding:0;margin:0;counter-reset:n}.l li{background:var(--s);border:1px solid var(--b);border-radius:12px;padding:10px 14px;margin:8px 0;display:flex;gap:12px;justify-content:space-between;align-items:baseline}
.l li>div:first-child{min-width:0;overflow-wrap:anywhere}li>div:not(.p){flex:1;min-width:0;overflow-wrap:anywhere}.l .n{font-weight:600}.l .m{font-size:13px;color:var(--m)}.l .p{font-weight:800;white-space:nowrap;text-align:right}.l .p .m{display:block}ol.l li{counter-increment:n}ol.l li::before{content:counter(n);flex:none;align-self:center;font-weight:800;color:var(--p);min-width:1.4em}.cl{columns:2 220px;font-size:15px}.cl a{display:block;padding:2px 0}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid var(--b);padding:6px 4px;text-align:left}footer{border-top:1px solid var(--b);color:var(--m);font-size:13px;padding:18px 0 40px}.lg{margin-top:10px;line-height:1.9}.lg a{margin-right:10px;white-space:nowrap}[dir=rtl] .was{margin-left:0;margin-right:10px}[dir=rtl] .l .p{text-align:left}[dir=rtl] .pr,[dir=rtl] .p{direction:ltr;unicode-bidi:isolate}
img[data-src][hidden],.thx[hidden],#imgsw[hidden]{display:none!important}li>span.thx{display:block;width:72px;min-width:72px;height:72px;flex:none;align-self:center}#imgsw{margin-left:8px;border:1px solid var(--b);background:var(--s);color:var(--t);border-radius:999px;padding:3px 10px;font:inherit;font-size:13px;cursor:pointer}#imgsw::before{content:"\\25A2  "}#imgsw.on{background:var(--p);color:#fff;border-color:var(--p)}#imgsw.on::before{content:"\\2713  "}.l li img.th{width:72px;height:72px;object-fit:contain;flex:none;align-self:center;border-radius:8px;background:#fff}.pimg{display:block;max-width:min(100%,420px);max-height:420px;object-fit:contain;margin:8px 0 12px;border-radius:6px;background:#fff}
/* December 2026: the same look as the app (DESIGN.md) – green band, plain paper, rules instead of cards */
:root{--bg:#fff}@media (prefers-color-scheme:dark){:root{--bg:#0E1512;--s:#0E1512}}
header{background:#1F6B45;border:0}@media (prefers-color-scheme:dark){header{background:#143F2A}}header a,header .wm,header .wm b,header .wm span{color:#fff}.wm span{opacity:.8}.wm .mk{background:#fff;color:#1F6B45;border-radius:5px}header nav a{font-weight:600;text-underline-offset:4px;text-decoration-thickness:1px}
#imgsw{border:0;background:none;color:#fff;border-radius:4px;font-weight:600}#imgsw.on{background:rgba(255,255,255,.16)}
h1{font-size:clamp(26px,5vw,38px);letter-spacing:-.03em;line-height:1.12;margin:14px 0 14px}h2{font-size:22px;letter-spacing:-.02em;margin:36px 0 10px}.pr{font-size:48px;letter-spacing:-.04em;line-height:1.1}
.tag,.good,.bad,.warn{background:none;padding:0;border-radius:0}.tag.good{background:var(--good);color:var(--bg);padding:1px 8px;border-radius:3px}
.box{border:0;border-top:3px solid var(--t);border-radius:0;padding:14px 0;background:none}.btn{border-radius:6px}.ch path{stroke:var(--t)}
.l li{border:0;border-top:1px solid var(--b);border-radius:0;padding:13px 0;margin:0;background:none}footer{border-top:3px solid var(--t);margin-top:40px;padding-top:18px}main.w{padding-top:22px}"""

# anonymous page-view log for these static pages (same rules as the main site: no cookies, no IPs, no persistent id; DNT/GPC respected)
IMGBTN = {"sr": "Slike", "cir": "Слике", "bs": "Slike", "hr": "Slike", "rom": "Slike", "mk": "Слики", "bg": "Снимки", "ru": "Фото", "uk": "Фото", "rue": "Фото",
          "en": "Photos", "hu": "Képek", "sk": "Obrázky", "ro": "Imagini", "sq": "Foto", "tr": "Görseller", "zh": "图片", "ar": "صور", "fa": "تصاویر"}
# photos are off by default; the switch is remembered on this device. Only when on are the images requested (from the shops, no referrer).
IMGJS = r"""(()=>{ const K='babl_img'; let on=false; try{ on=localStorage.getItem(K)==='1'; }catch(e){}
const imgs=()=>[...document.querySelectorAll('img[data-src]')];
const fail=i=>{ const alt=(i.dataset.alt||'').split(' ').filter(Boolean); if(alt.length){ i.dataset.alt=alt.slice(1).join(' '); i.src=alt[0]; return; }
  if(i.classList.contains('th')) i.style.visibility='hidden'; else i.hidden=true; };   // in lists keep the frame, so the rows stay aligned
const apply=()=>{ imgs().forEach(i=>{ if(on){ i.onerror=()=>fail(i); if(!i.src) i.src=i.dataset.src; i.hidden=false; } else i.hidden=true; });
  document.querySelectorAll('.thx').forEach(x=>{ x.hidden=!on; });
  const b=document.getElementById('imgsw'); if(b){ b.setAttribute('aria-pressed',on?'true':'false'); b.classList.toggle('on',on); } };
const init=()=>{ const b=document.getElementById('imgsw'); if(!b) return; if(!imgs().length){ b.hidden=true; return; } b.hidden=false;
  b.onclick=()=>{ on=!on; try{ localStorage.setItem(K,on?'1':'0'); }catch(e){} apply(); }; apply(); };
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',init); else init(); })();
"""

TJS = r"""(()=>{ try{ if(!/babl\.cc$/.test(location.hostname)||localStorage.getItem('notrack')==='1'||navigator.doNotTrack==='1'||navigator.globalPrivacyControl) return; }catch(e){ return; }
let sid=''; try{ sid=sessionStorage.getItem('sid')||''; }catch(e){}
if(!sid){ sid=(Math.random().toString(36).slice(2)+Date.now().toString(36)).replace(/[^a-z0-9]/g,'').slice(0,24); try{ sessionStorage.setItem('sid',sid); }catch(e){} }
const BOT=(()=>{ const u=navigator.userAgent||''; const m=u.match(/Googlebot|Google-InspectionTool|GoogleOther|AdsBot-Google|Storebot-Google|bingbot|YandexBot|Baiduspider|PetalBot|AhrefsBot|SemrushBot|MJ12bot|DotBot|DuckDuckBot|Applebot|facebookexternalhit|GPTBot|OAI-SearchBot|ChatGPT-User|ClaudeBot|PerplexityBot|Bytespider|Amazonbot|HeadlessChrome|Lighthouse|Chrome-Lighthouse|\b[a-z]+bot\/\d|crawler|spider/i); return m?m[0]:(navigator.webdriver?'webdriver':''); })();   // search-engine bots that run JavaScript: one 'bot' row, not a visitor
if(BOT){ try{ fetch('https://hxtdrtsqigvuvhaszxna.supabase.co/rest/v1/rpc/log_events',{method:'POST',keepalive:true,headers:{apikey:'sb_publishable_DPAXHrrEuhxB1ABfXQ7UrQ_azF6yuZ5','Content-Type':'application/json'},body:JSON.stringify({rows:[{sid,ev:'bot',q:location.pathname.slice(0,120),item:BOT.slice(0,40)}]})}).catch(()=>{}); }catch(e){} return; }
let ref=''; try{ ref=document.referrer?new URL(document.referrer).hostname:''; }catch(e){}
const LP=location.pathname.match(/^\/(en|cir|hu|ru|uk|sk|ro|rue|sq|bs|hr|bg|mk|rom|zh|tr|ar|fa)\//), pth=LP?location.pathname.slice(LP[0].length-1):location.pathname, kind=pth.startsWith('/p/')?'p':pth.startsWith('/k/')?'k':pth.startsWith('/prodavnica/')?'store':pth.replace(/^\/|\.html$/g,'')||'home';
let fs=null; try{ fs=localStorage.getItem('fs'); if(!fs) localStorage.setItem('fs',new Date().toISOString().slice(0,10)); }catch(e){}
const send=rows=>{ try{ fetch('https://hxtdrtsqigvuvhaszxna.supabase.co/rest/v1/rpc/log_events',{method:'POST',keepalive:true,headers:{apikey:'sb_publishable_DPAXHrrEuhxB1ABfXQ7UrQ_azF6yuZ5','Content-Type':'application/json'},body:JSON.stringify({rows})}).catch(()=>{}); }catch(e){} };
const m=matchMedia('(max-width:760px)').matches, t0=Date.now();
send([{sid,ev:'page',q:pth.slice(0,120),ref:ref||'direct',lang:LP?LP[1]:'sr',mobile:m,item:(document.querySelector('h1')||{}).textContent?.slice(0,150),data:{kind,new:!fs}}]);
let done=false; const leave=()=>{ if(done) return; done=true; send([{sid,ev:'leave',q:pth.slice(0,120),lang:'sr',mobile:m,data:{sec:Math.min(3600,Math.round((Date.now()-t0)/1000)),kind}}]); };
addEventListener('pagehide',leave); addEventListener('visibilitychange',()=>{ if(document.visibilityState==='hidden') leave(); });
document.addEventListener('click',e=>{ const a=e.target.closest('a[href^="http"]'); if(!a) return; let h=''; try{ h=new URL(a.href).hostname; }catch(_){}
  if(h&&!/babl\.cc$/.test(h)) send([{sid,ev:'out',store:h.replace(/^www\./,''),item:(document.querySelector('h1')||{}).textContent?.slice(0,150),lang:'sr',mobile:m,data:{from:kind}}]); },true); })();"""


BF_SEASON = dt.date.today().month == 11   # "Crni petak" in the menu only in November

VCLS = {"real": "good", "raised": "bad", "fake": "bad", "nochange": "warn"}

CSS_V = __import__("hashlib").md5(CSS.encode()).hexdigest()[:8]   # new stylesheet address when the CSS changes (Cloudflare and browsers keep /seo.css)

def fit_title(fmt, name, limit=70):
    """Google shows about 60 characters. Shorten until the title fits: first the site name, then words from the end of the
    product name, keeping its first word (the brand) and its model code (the longest word with a digit)."""
    t = fmt(name)
    if len(t) <= limit: return t
    full = fmt; fmt = lambda nm: full(nm).replace(" | babl cene", "")
    words = name.split()
    while len(fmt(" ".join(words))) > limit:
        code = max(range(len(words)), key=lambda i: (any(c.isdigit() for c in words[i]), len(words[i])))   # the model code stays
        rest = [i for i in range(1, len(words)) if i != code]
        if rest: words.pop(rest[-1])
        else: break
    return fmt(" ".join(words).rstrip(",;-–/"))
def fit_desc(d, limit=158):
    d = " ".join((d or "").split())
    if len(d) <= limit: return d
    cut = d[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:-–")
    return cut + "…"

def og_img(image, size=None):
    """og:image + Twitter card; size=None when the picture's size isn't known (a shop's product photo)."""
    wh = f'<meta property="og:image:width" content="{size[0]}"><meta property="og:image:height" content="{size[1]}">' if size else ""
    return f'<meta property="og:image" content="{e(image)}">{wh}<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{e(image)}">'

def page(l, S, title, desc, path, body, crumbs=(), ld=None, og_type="website", alts=(), image=None, image_size=(1080, 1350)):
    """path is relative to the language root (e.g. "p/x.html"); alts = the languages that also have this page."""
    url = BASE + "/" + pre(l) + path
    desc = fit_desc(desc)
    if not image: image, image_size = BASE + OG_DEFAULT, (1200, 630)
    bc = (f'<div class="bc"><a href="{home(l)}">babl cene</a>' + "".join(f' › <a href="{e(h)}">{e(t)}</a>' if h else f" › {e(t)}" for t, h in crumbs) + "</div>") if crumbs else ""
    lds = [ld] if ld else []
    if crumbs:
        items = [{"@type": "ListItem", "position": 1, "name": "babl cene", "item": BASE + "/" + pre(l)}]
        for k, (t, h) in enumerate(crumbs, 2): items.append({"@type": "ListItem", "position": k, "name": t, **({"item": BASE + h} if h else {})})
        lds.append({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items})
    ldh = "".join('<script type="application/ld+json">' + json.dumps(x, ensure_ascii=False).replace("</", "<\\/") + "</script>" for x in lds)
    alts = [a for a in LANGS if a in set(alts) | {l}]
    hl = "".join(f'<link rel="alternate" hreflang="{HREFLANG.get(a, a)}" href="{BASE}/{pre(a)}{path}">' for a in alts if a in INDEX_LANGS) + (f'<link rel="alternate" hreflang="x-default" href="{BASE}/{path}">' if "sr" in alts else "")
    if l not in INDEX_LANGS: hl = ""
    sw = '<div class="lg">' + e(S["lang"]) + ": " + "".join(f'<a href="/{pre(a)}{path}" lang="{HREFLANG.get(a, a)}"{" aria-current=page" if a == l else ""}>{e(NATIVE[a])}</a> ' for a in alts) + "</div>" if len(alts) > 1 else ""
    p = pre(l)
    return f"""<!doctype html><html lang="{HREFLANG.get(l, l)}" dir="{'rtl' if l in RTL else 'ltr'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{e(url)}">{hl}{'' if l in INDEX_LANGS else '<meta name="robots" content="noindex,follow">'}
<meta property="og:type" content="{og_type}"><meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{e(url)}"><meta property="og:site_name" content="babl cene"><meta property="og:locale" content="{OGLOC.get(l, 'sr_RS')}">{og_img(image, image_size)}<meta name="twitter:title" content="{e(title)}"><meta name="twitter:description" content="{e(desc)}">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap"><meta name="theme-color" content="#1F6B45"><link rel="alternate" type="application/rss+xml" title="babl cene" href="/rss.xml"><link rel="stylesheet" href="/seo.css?v={CSS_V}">{ldh}<script defer src="/t.js"></script><script defer src="/img.js"></script><script defer src="https://www.rampify.dev/tracker.js" data-site-id="a0cb7aa7-e5cc-4c3c-9c50-e163821917ab"></script></head><body>
<header><div class="w"><a class="wm" href="{home(l)}" dir="ltr"><i class="mk">b</i><b>babl</b><span>cene</span></a><nav><a href="/{p}top10.html">{e(S["nav_top10"])}</a><a href="/{p}popusti.html">{e(S["nav_real"])}</a>{('<a href="/' + p + 'crni-petak.html">' + e(S["nav_bf"]) + "</a>") if BF_SEASON else ""}<button id="imgsw" type="button" hidden aria-pressed="false">{e(IMGBTN.get(l, IMGBTN["en"]))}</button></nav></div></header>
<main class="w">{bc}{body}</main><footer class="w">{e(S["note"])}{(" " + e(S["auto"])) if S.get("auto") else ""} <a href="{home(l)}">{e(S["foot_search"])}</a> · <a href="/sitemap.xml">{e(S["foot_sitemap"])}</a>{_GL if l == "sr" else ""}{(' · <a href="/' + p + 'podaci.html">' + e(S["foot_press"]) + "</a>") if l in ("sr", "en") else ""}{(' · <a href="/' + p + 'kako-radimo.html">' + e(HOW[l]["foot"]) + "</a>") if l in HOW else ""}{sw}</footer></body></html>"""

def li(a, l, S, own=None):
    """own: the set of article ids that have a page in this language (others link to the live site)."""
    tag = f' <span class="tag {VCLS[a["g"]]}">{e(S["verdict"][a["g"]])}</span>' if a["g"] in VCLS else ""
    has = a.get("path") and (own is None or a["id"] in own)
    nm = f'<a href="/{pre(l)}{a["path"]}">{e(a["name"])}</a>' if has else f'<a href="{app(l, a["id"])}">{e(a["name"])}</a>'
    old = f' <s>{nf(a["old"])}</s>' if a["old"] > a["price"] else ""
    return f'<li>{ph(a.get("img"), "th", alts=a.get("img_alts") or ())}<div><div class="n">{nm}</div><div class="m">{e(a["store"])}{(" · " + e(a["cat"])) if a["cat"] else ""}{tag}</div></div><div class="p">{nf(a["price"])} {e(S["cur"])}<span class="m">{old}</span></div></li>'

def raised_before(a, today):
    """The price went up >= 8% in the last 30 days and the "sale" price is not really below the earlier low."""
    if not a["old"] > a["price"]: return False
    pts = [(today - d).days for d, _ in year_dates(a["hist"], today)]
    lo, peak = None, 0
    for (d, p), ago in zip(year_dates(a["hist"], today), pts):
        if ago > 30: continue
        if lo is None or p < lo: lo, peak = p, 0
        elif p > peak: peak = p
    return bool(lo and peak >= lo * 1.08 and a["price"] >= lo * 0.97)

def confirmed_by_us(a, today):
    """Our own record shows a clearly higher price (>= 5% above today's) on an earlier day in the last 30 days, so the cut is
    one we saw happen – not only the shop's stated 30-day low (e.g. WinWin TCL 75RM7L: 159.999 every day since 10 Nov,
    stated low first 159.999, later 361.733)."""
    return any(0 < (today - d).days <= 30 and p >= a["price"] * 1.05 for d, p in year_dates(a["hist"], today))

def top_deals(arts, today, n):
    seen, out = set(), []
    for a in sorted([a for a in arts if a["g"] == "real" and a["low30"] and a["price"] >= 5000 and a["low30"] <= a["price"] * 2.5 and a.get("seen", "") in ("", today.strftime("%m-%d")) and not (a["xs"] and a["xs"] < a["price"] * 0.98)
                     and not raised_before(a, today) and confirmed_by_us(a, today)], key=lambda a: -(a["low30"] - a["price"])):
        k = re.sub(r"[^a-z0-9]", "", fold(a["name"]))[:40]
        if k in seen: continue
        seen.add(k); out.append(a)
    return diverse(out, n)

def diverse(items, n, per_store=3, per_cat=2):
    """Keep the order, but at most per_store items from one shop and per_cat from one category; fill up from the rest if short."""
    out, rest, st, ct = [], [], {}, {}
    for a in items:
        s, c = a.get("store", ""), slug(a.get("cat") or "x", 40)
        if st.get(s, 0) < per_store and ct.get(c, 0) < per_cat:
            out.append(a); st[s] = st.get(s, 0) + 1; ct[c] = ct.get(c, 0) + 1
        else: rest.append(a)
        if len(out) >= n: return out
    return out + rest[:n - len(out)]

# ------------------------------------------------------------------ "Kako radimo": how the site works + share of confirmed discounts per store
HOW = {
 "sr": dict(title="Kako radimo – izvori cena, pravila i provereni popusti po prodavnicama", crumb="Kako radimo",
   desc="Odakle babl cene uzima cene, kako proverava popuste, kako poredi cene u inostranstvu i koliki je udeo pravih sniženja u svakoj prodavnici.",
   h1="Kako radimo",
   intro="babl cene je nezavisan pregled cena elektronike i bele tehnike u Srbiji. Ovde je sve što radimo, bez sitnih slova.",
   sec=[("Odakle su cene", ["Cene preuzimamo sa javnih stranica {n} prodavnica u Srbiji, svakog jutra u 4:00 i još tri puta dnevno (10:40, 14:40 i 18:40).",
                            "Uzimamo samo ono što prodavnica javno objavljuje. Sajt koji nas blokira ili ne dozvoljava preuzimanje (robots.txt, provera da niste robot) ne zaobilazimo – takvu prodavnicu izostavljamo.",
                            "Svaku promenu cene čuvamo, pa za svaki artikal vidite istoriju cene."]),
        ("Kako proveravamo popust", ["Kad prodavnica oglasi popust, mora da navede najnižu cenu iz prethodnih 30 dana. Tu cenu poredimo sa današnjom.",
                            "Bar 5 % niže = pravo sniženje. Isto = nije ispod 30-dnevnog minimuma. Više = cena iznad 30-dnevnog minimuma.",
                            "Kada prodavnica tu cenu ne objavi ili je očigledno pogrešna, koristimo našu istoriju cena pre sniženja. Ako je istorija kraća od 7 dana, artikal ne ocenjujemo."]),
        ("Isti proizvod u drugim prodavnicama i u inostranstvu", ["Isti model prepoznajemo po marki i šifri modela. Gde šifre nema, poredimo naziv (marka, sve reči naziva i vrsta proizvoda, i na stranim jezicima) – takvi rezultati su posebno označeni.",
                            "Cene u inostranstvu ({a} prodavnica u susednim zemljama i EU) preračunavamo u dinare i dodajemo procenu troškova uvoza: dostava, 10 % carine na iznos preko 50 €, 20 % PDV i 3 € poštanskih troškova.",
                            "„Ruke u vis“ označava proizvode koji su u inostranstvu, sa svim tim troškovima, bar 20 % jeftiniji."]),
        ("Šta ne radimo", ["Nijedna prodavnica ne plaća za mesto u rezultatima, za ocenu ili za redosled.",
                            "Ne prodajemo ništa i ne primamo porudžbine – kupujete direktno u prodavnici.",
                            "Ocene samo porede objavljene cene. Nisu tvrdnja o namerama prodavnice niti pravna ocena. Podaci mogu kasniti ili imati greške – proverite cenu u prodavnici pre kupovine."])],
   idx_h="Udeo pravih sniženja po prodavnicama", idx_p="Među današnjim oglašenim popustima koje možemo da proverimo: koliki deo je stvarno ispod najniže cene iz prethodnih 30 dana. Prikazane su prodavnice sa bar {m} proverenih popusta. Stanje: {d}.",
   cols=("Prodavnica", "Provereno", "Pravo sniženje", "Nije ispod minimuma", "Iznad minimuma"),
   ext_h="Dodatak za Chrome", ext_p="Dok gledaš proizvod u nekoj od prodavnica koje pratimo, dodatak u uglu ekrana pokaže da li je popust stvaran. Adresu stranice ne šalje nikome – proverava je u tvom pregledaču.", ext_a="Dodaj u Chrome", ext_priv="Privatnost dodatka",
   store_line="Od {n} oglašenih popusta koje smo danas proverili: {r} pravih sniženja, {f} nije ispod 30-dnevnog minimuma, {x} iznad njega.", more="Kako proveravamo", foot="Kako radimo"),
 "en": dict(title="How we work – price sources, rules and confirmed discounts by store", crumb="How we work",
   desc="Where babl cene gets its prices, how discounts are checked, how prices abroad are compared and the share of confirmed discounts at each store.",
   h1="How we work",
   intro="babl cene is an independent price check for electronics and appliances in Serbia. This is everything we do, without small print.",
   sec=[("Where the prices come from", ["We read the public pages of {n} stores in Serbia every morning at 4:00 and three more times a day (10:40, 14:40 and 18:40, Belgrade time).",
                            "We only take what a store publishes. When a site blocks us or does not allow automated reading (robots.txt, bot checks), we do not work around it – that store is left out.",
                            "We keep every price change, so each product shows its price history."]),
        ("How we check a discount", ["A store advertising a discount must state the lowest price of the previous 30 days. We compare that price with today's.",
                            "At least 5% lower = confirmed discount. The same = not below the 30-day low. Higher = above the 30-day low.",
                            "When the store does not publish that price, or it is obviously wrong, we use our own price history from before the reduction. With less than 7 days of history we do not rate the product."]),
        ("The same product at other stores and abroad", ["We recognise the same model by brand and model code. Where there is no code we compare the name (brand, every word and the product type, also in other languages) – such matches are labelled.",
                            "Prices abroad ({a} stores in neighbouring countries and the EU) are converted to dinars with an estimate of import costs: delivery, 10% duty above 50 EUR, 20% VAT and 3 EUR postal handling.",
                            "“Ruke u vis” marks products that are at least 20% cheaper abroad with all those costs included."]),
        ("What we don't do", ["No store pays for a place in the results, for a rating or for the order.",
                            "We sell nothing and take no orders – you buy directly from the store.",
                            "Ratings only compare published prices. They are not a claim about a store's intentions or a legal assessment. Data can be delayed or wrong – check the price with the store before buying."])],
   idx_h="Share of confirmed discounts by store", idx_p="Of today's advertised discounts that we can check: the share that is really below the lowest price of the previous 30 days. Stores with at least {m} checked discounts. As of {d}.",
   cols=("Store", "Checked", "Confirmed", "Not below the low", "Above the low"),
   ext_h="Chrome extension", ext_p="While you look at a product in one of the stores we track, the extension shows in the corner whether the discount is real. It sends the page address to no one – the check runs in your browser.", ext_a="Add to Chrome", ext_priv="Extension privacy",
   store_line="Of {n} advertised discounts we checked today: {r} confirmed, {f} not below the 30-day low, {x} above it.", more="How we check", foot="How we work"),
}
HOW["cir"] = _deep(HOW["sr"], cyr)
HOW_MIN = 20     # checked discounts a store needs to appear in the table

def disc_share(v):
    """Advertised discounts with a verdict at one store → (checked, real, not below, raised)."""
    g = [a["g"] for a in v if a["g"] in ("real", "fake", "nochange", "raised")]
    return len(g), sum(x == "real" for x in g), sum(x in ("fake", "nochange") for x in g), sum(x == "raised" for x in g)

def how_page(l, S, H, bystore, upd, n_abroad):
    pc = lambda k, n: f"{round(k * 100 / n)} %" if l != "en" else f"{round(k * 100 / n)}%"
    rows = sorted(((s_,) + disc_share(v) for s_, v in bystore.items()), key=lambda z: (-(z[2] / z[1]) if z[1] else 0, -z[1]))
    rows = [z for z in rows if z[1] >= HOW_MIN]
    p = pre(l)
    body = f"<h1>{e(H['h1'])}</h1><p>{e(H['intro'])}</p>"
    for h, ps in H["sec"]:
        body += f"<h2>{e(h)}</h2>" + "".join(f"<p>{e(F(x, n=len(bystore), a=n_abroad))}</p>" for x in ps)
    if rows:
        body += (f'<h2 id="popusti">{e(H["idx_h"])}</h2><p>{e(F(H["idx_p"], m=HOW_MIN, d=upd))}</p><div style="overflow-x:auto"><table><thead><tr>' + "".join(f"<th>{e(c)}</th>" for c in H["cols"]) + "</tr></thead><tbody>"
                 + "".join(f'<tr><td><a href="/{p}prodavnica/{slug(s_)}.html">{e(s_)}</a></td><td>{n}</td><td><b>{pc(r, n)}</b></td><td>{pc(f, n)}</td><td>{pc(x, n)}</td></tr>' for s_, n, r, f, x in rows)
                 + "</tbody></table></div>")
    try: ext = (json.loads((HERE / "config.json").read_text(encoding="utf-8")).get("extension_url") or "").strip()
    except Exception: ext = ""
    if ext: body += f'<h2>{e(H["ext_h"])}</h2><p>{e(H["ext_p"])} <a href="{e(ext)}" target="_blank" rel="noopener">{e(H["ext_a"])}</a> · <a href="/dodatak-privatnost.html">{e(H["ext_priv"])}</a></p>'
    return page(l, S, H["title"], H["desc"], "kako-radimo.html", body, [(H["crumb"], "")])

def how_line(l, v):
    H = HOW.get(l)
    if not H: return ""
    n, r, f, x = disc_share(v)
    if n < 5: return ""
    pc = lambda k: f"{round(k * 100 / n)}%" if l == "en" else f"{round(k * 100 / n)} %"
    return f'<p class="m">{e(F(H["store_line"], n=n, r=pc(r), f=pc(f), x=pc(x)))} <a href="/{pre(l)}kako-radimo.html#popusti">{e(H["more"])}</a></p>'

# Shop category names often come without č ć š ž đ ("Slusalice", "Kucista"). The display name gets them back word by word;
# the address (slug) is unchanged. Only words written without any diacritics are touched.
_DIA = {"racunari": "računari", "racunar": "računar", "racunara": "računara", "racunarska": "računarska", "racunarske": "računarske",
        "racunarski": "računarski", "kucni": "kućni", "kucna": "kućna", "kucne": "kućne", "kucista": "kućišta", "kuciste": "kućište",
        "kuca": "kuća", "kucu": "kuću", "slusalice": "slušalice", "slusalica": "slušalica", "mrezna": "mrežna", "mrezni": "mrežni",
        "mrezne": "mrežne", "zvucnici": "zvučnici", "zvucnik": "zvučnik", "frizideri": "frižideri", "frizider": "frižider",
        "usisivaci": "usisivači", "usisivac": "usisivač", "uredjaji": "uređaji", "uredjaja": "uređaja", "uredjaj": "uređaj",
        "stampaci": "štampači", "stampac": "štampač", "masine": "mašine", "masina": "mašina", "masinice": "mašinice", "ves": "veš",
        "susilice": "sušilice", "susilica": "sušilica", "misevi": "miševi", "mis": "miš", "punjaci": "punjači", "punjac": "punjač",
        "maticne": "matične", "ploce": "ploče", "ploca": "ploča", "graficke": "grafičke", "decija": "dečija", "decje": "dečje",
        "igracke": "igračke", "zastitna": "zaštitna", "zastitne": "zaštitne", "zastita": "zaštita", "nosaci": "nosači", "nosac": "nosač",
        "cetkice": "četkice", "licna": "lična", "preciscivaci": "prečišćivači", "ovlazivaci": "ovlaživači", "sporeti": "šporeti",
        "sporet": "šporet", "kertridzi": "kertridži", "rucni": "ručni", "rucna": "ručna", "baste": "bašte", "basta": "bašta",
        "dzojstici": "džojstici", "cuvanje": "čuvanje", "ciscenje": "čišćenje", "sisanje": "šišanje", "citaci": "čitači", "citac": "čitač",
        "elektricni": "električni", "elektricne": "električne", "elektricna": "električna", "bezicni": "bežični", "bezicne": "bežične",
        "bezicna": "bežična", "zamrzivaci": "zamrzivači", "zamrzivac": "zamrzivač", "tasne": "tašne", "kuhinjsko": "kuhinjsko",
        "grejaci": "grejači", "grejac": "grejač", "skeneri": "skeneri", "mikrotalasne": "mikrotalasne", "rasveta": "rasveta",
        "pojacala": "pojačala", "pojacalo": "pojačalo", "drzaci": "držači", "drzac": "držač", "hladnjaci": "hladnjaci",
        "kucnu": "kućnu", "licnu": "ličnu", "negu": "negu", "telefonske": "telefonske", "racunare": "računare"}

def nice_cat(name):
    """'Laptop racunari' -> 'Laptop računari', 'Klima uredjaji' -> 'Klima uređaji'; names that already have diacritics stay as they are."""
    def fix(m):
        w = m.group(0)
        if fold(w) != w.lower(): return w
        r = _DIA.get(w.lower())
        if not r: return w
        return r.upper() if w.isupper() and len(w) > 1 else (r[0].upper() + r[1:]) if w[0].isupper() else r
    return re.sub(r"[A-Za-z]+", fix, str(name or ""))

def real_cat(name):
    """A shop category name worth a page: has a word of at least two letters ('0 0', '-' and bare numbers are dropped)."""
    return bool(re.search(r"[^\W\d_]{2}", str(name or "")))

def distinct_cats(keys, catname):
    """Keeps one category per product type for the short link lists ('Laptopovi' and 'Laptop računari' are both laptops):
    the first, i.e. the biggest, of each taxonomy type. Categories the tree can't place are all kept."""
    try: import taxonomy
    except Exception: return list(keys)
    out, seen = [], set()
    for k in keys:
        t = taxonomy.classify(catname[k], catname[k])
        if t.endswith("/ost"): out.append(k); continue
        if t in seen: continue
        seen.add(t); out.append(k)
    return out

def upd_label(upd):
    """'2026-12-18 19:32' -> '2026-12-18 19:32 CET' (CEST in summer): the build runs in Belgrade time."""
    try:
        from zoneinfo import ZoneInfo
        t = dt.datetime.strptime(upd, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Europe/Belgrade"))
        return f"{upd} {t.tzname()}"
    except Exception: return upd

OG_DEFAULT = "/share/og.png"     # static/og.png, 1200x630 brand card for pages without a picture of their own; under /share/ because
                                  # Cloudflare lets every link-preview bot (Viber, WhatsApp…) fetch /share/ without a challenge

def build(site, log=print):
    site = Path(site)
    data, rows = load(site)
    C = {c: i for i, c in enumerate(data["cols"])}
    today = dt.date.fromisoformat(data["date"]); upd = upd_label(data.get("updated", data["date"]))
    try: CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except Exception: CFG = {}
    N_ART, N_CAT = int(CFG.get("seo_pages_other", 300)), int(CFG.get("seo_cats_other", 120))
    TX = texts(); langs = [l for l in LANGS if l in TX]
    global IMG
    try: IMG = json.loads((HERE / "state" / "images.json").read_text(encoding="utf-8"))   # product photos (from the crawl), shown only when switched on
    except Exception: IMG = {}
    arts = []
    for r in rows:
        if not r[C["price"]]: continue
        a = dict(store=r[C["store"]], name=r[C["name"]], price=r[C["price"]], old=r[C["old"]] or 0, low30=r[C["low30"]] or 0, url=r[C["url"]] or "",
                 g=VG(r[C["verdict"]]), cat=cat_name(r[C["cat"]]), xs=r[C["xs_price"]] or 0, xss=r[C["xs_store"]] or "", hist=r[C["hist"]] or [],
                 specs=r[C["specs"]] if isinstance(r[C["specs"]], dict) else {}, seen=r[C["seen"]] if "seen" in C else "")
        a["id"] = hid(a["store"], a["url"], a["name"]); a["img"] = IMG.get(a["url"], ""); a["mg"] = r[C["mg"]] if "mg" in C else 0
        a["claimed"] = 1 - a["price"] / a["old"] if a["old"] > a["price"] else 0
        hp = [p for _, p in a["hist"]]
        a["drop"] = (hp[0] - a["price"]) / hp[0] if len(hp) > 1 and hp[0] else 0
        arts.append(a)
    # no photo at this shop: borrow one from the same product at another shop (same group = same brand + model code, see pw_site.match_groups)
    gimg = {}
    for a in arts:
        if a["mg"] and a["img"] and a["img"] not in gimg.setdefault(a["mg"], []): gimg[a["mg"]].append(a["img"])
    n_b = 0
    for a in arts:
        g_ = gimg.get(a["mg"], []) if a["mg"] else []
        if not a["img"] and g_: a["img"] = g_[0]; n_b += 1
        a["img_alts"] = img_alts(a["img"], g_)
    log(f"product photos: {sum(1 for a in arts if a['img'])} of {len(arts)} articles ({n_b} borrowed from the same model at another shop)")
    # which articles get their own page: confirmed reductions, other advertised discounts, then the biggest price drops
    pri = lambda a: (0 if a["g"] == "real" else 1 if a["g"] in VCLS else 2, -a["drop"], -a["price"])
    pick = sorted([a for a in arts if a["price"] >= 3000 and (a["g"] in VCLS or a["drop"] >= 0.05)], key=pri)[:MAX_PAGES]
    for a in pick: a["path"] = f"p/{slug(a['name'])}-{a['id']}.html"
    old = {}
    try:   # keep the product pages Google already knows (live sitemap) while the article still exists: their URLs stay, instead of turning into 404s the next day
        import urllib.request
        get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "babl-build"}), timeout=40).read().decode("utf-8", "replace")
        live = get(BASE + "/sitemap.xml")
        if "<sitemapindex" in live:      # sitemap.xml is an index: read the product sitemaps it lists
            live = "".join(get(u) for u in re.findall(r"<loc>([^<]*sitemap-products[^<]*)</loc>", live))
        old = {m.group(2): m.group(1) for m in re.finditer(r"<loc>" + re.escape(BASE) + r"/(p/[^<]*-([0-9a-z]+)\.html)</loc>", live)}
        have = {a["id"] for a in pick}
        keep = sorted([a for a in arts if a["id"] in old and a["id"] not in have], key=lambda a: -a["price"])[:STICKY_MAX]
        for a in pick + keep:
            if a["id"] in old: a["path"] = old[a["id"]]
        pick = pick + keep
        log(f"sticky product pages: {len(keep)} kept from the live sitemap ({len(old)} listed there)")
    except Exception as ex: log(f"sticky pages skipped: {ex!r}")
    # ONE page per product, not per shop listing (Dec 2026: Google indexed 26 of ~460 crawled pages – the same TV at 10 shops
    # was 10 near-identical pages). Listings of the same model (pw_site.match_groups → mg) share one page that lists every
    # shop's price; its address comes from the model code, so it stays the same when shops, names or discounts change.
    groups = {}
    for a in arts:
        if a["mg"]: groups.setdefault(a["mg"], []).append(a)
    try:     # "Cena u regionu i svetu" block (abroad.py; written to site/abroad/ by the same build)
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("abroad", HERE / "abroad.py"); _ab = _iu.module_from_spec(_sp); _sp.loader.exec_module(_ab)
        ABR = lambda a, l: _ab.section_html(site, [b["name"] for b in a["offers"]], l, e, nf) if l in ("sr", "en") else ""
    except Exception as ex:
        log("abroad block unavailable:", ex); ABR = lambda a, l: ""
    for a in arts: a["offers"] = sorted(groups.get(a["mg"]) or [a], key=lambda b: b["price"])
    try: import pw_site as _pw
    except Exception: _pw = None
    def model_id(members):
        if not _pw: return ""
        cnt = {}
        for b in members:
            for c in (_pw._codes(b["name"]) or _pw._shorts(b["name"])): cnt[c] = cnt.get(c, 0) + 1
        if not cnt: return ""
        c = max(cnt, key=lambda k: (cnt[k], len(k), k))
        return "m" + hid("model", "", c)
    lead_of, redirect = {}, {}
    pick2, seen_g = [], set()
    for a in pick:
        g = a["mg"]
        if not g or len({b["store"] for b in a["offers"]}) < 2: pick2.append(a); continue
        if g in seen_g:                                    # another shop's listing of a model that already has its page
            lead = lead_of[g]; a["path"] = lead["path"]
            if a["id"] in old: redirect[old[a["id"]]] = lead["path"]
            continue
        seen_g.add(g); lead_of[g] = a
        mid = model_id(a["offers"])
        if mid:
            prev = a["path"] if a["id"] in old else ""
            a["path"] = old.get(mid) or f"p/{slug(a['name'])}-{mid}.html"
            if prev and prev != a["path"]: redirect[prev] = a["path"]
        pick2.append(a)
    for a in arts:                                         # listings without a page of their own link to their model's page
        if not a.get("path") and a["mg"] in lead_of: a["path"] = lead_of[a["mg"]]["path"]
    for b in arts:                                         # old per-listing pages Google knows → forward to the model page
        if b["id"] in old and b["mg"] in lead_of and old[b["id"]] != lead_of[b["mg"]]["path"]: redirect.setdefault(old[b["id"]], lead_of[b["mg"]]["path"])
    log(f"product pages: {len(pick)} listings → {len(pick2)} pages ({len(lead_of)} models with several shops, {len(redirect)} old addresses forwarded)")
    pick = pick2
    bycat = {}
    for a in arts:
        if a["cat"] and real_cat(a["cat"]): bycat.setdefault(slug(a["cat"], 60), []).append(a)
    cats = {k: v for k, v in bycat.items() if len(v) >= 15}
    catname = {k: nice_cat(max({a["cat"] for a in v}, key=lambda c: (sum(1 for a in v if a["cat"] == c), c != fold(c)))) for k, v in cats.items()}
    bystore = {}
    for a in arts: bystore.setdefault(a["store"], []).append(a)
    # what each language gets
    # machine-translated languages (noindex) get no product or category pages: Google crawled thousands of them (/bs/p/…, /bg/k/…)
    # without indexing any – crawl spent on pages that can never rank. Visitors still switch language in the app itself.
    ART = {l: (pick if l == "sr" else pick[:N_ART] if l in INDEX_LANGS else []) for l in langs}
    OWN = {l: {b["id"] for a in ART[l] for b in a["offers"]} for l in langs}
    big = sorted(cats, key=lambda k: -len(cats[k]))
    CAT = {l: (list(cats) if l == "sr" else big[:N_CAT] if l in INDEX_LANGS else []) for l in langs}
    alt_art = lambda aid: [l for l in langs if aid in OWN[l]]
    alt_cat = lambda k: [l for l in langs if k in CAT[l]]

    # clean old pages, write new ones
    import shutil
    for l in LANGS:
        if l == "sr": continue
        if (site / l).is_dir(): shutil.rmtree(site / l)
    for d in ("p", "k", "prodavnica"):
        (site / d).mkdir(parents=True, exist_ok=True)
        for f in (site / d).glob("*.html"): f.unlink()
    (site / "seo.css").write_text(CSS, encoding="utf-8")
    (site / "t.js").write_text(TJS, encoding="utf-8")
    (site / "img.js").write_text(IMGJS, encoding="utf-8")
    for f in (HERE / "static").glob("*"): shutil.copy(f, site / f.name)
    if (HERE / "static" / "og.png").exists(): (site / "share").mkdir(exist_ok=True); shutil.copy(HERE / "static" / "og.png", site / "share" / "og.png")
    (site / "i18n").mkdir(exist_ok=True)
    for f in (HERE / "i18n").glob("*.js"):
        if f.name != "validate.js": shutil.copy(f, site / "i18n" / f.name)
    (site / "manifest.webmanifest").write_text(json.dumps({"name": "babl cene – provera popusta", "short_name": "babl cene", "start_url": "/?utm_source=pwa",
        "display": "standalone", "background_color": "#F6F7F3", "theme_color": "#1F6B45", "lang": "sr",
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"}, {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}, ensure_ascii=False), encoding="utf-8")
    urls = [(BASE + "/", data["date"])]
    def W(l, path, s, mod=None):
        f = site / (pre(l) + path); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(s, encoding="utf-8")
        if l in INDEX_LANGS: urls.append((BASE + "/" + pre(l) + path, mod or data["date"]))
    bf = dt.date(today.year, 11, 1); bf += dt.timedelta(days=(4 - bf.weekday()) % 7 + 21)       # 4th Friday of November
    real_all = sorted([a for a in arts if a["g"] == "real" and a["low30"]], key=lambda a: a["price"] / a["low30"])
    top = top_deals(arts, today, 10)
    n_pages = 0

    for l in langs:
        S = TX[l]["seo"]; p = pre(l); own = OWN[l]; cur = S["cur"]; L_ = lambda a: li(a, l, S, own)
        for a in ART[l]:
            ck = slug(a["cat"], 60) if a["cat"] else ""
            hist = year_dates(a["hist"], today); hp = [x for _, x in hist] + [a["price"]]
            same = [b for b in cats.get(ck, []) if b is not a and b.get("path")][:8] if ck in cats else []
            w = why(a, S)
            tag = f'<span class="tag {VCLS[a["g"]]}">{e(S["verdict"][a["g"]])}</span>' if a["g"] in VCLS else ""
            fig = [(S["art_crossed"], nf(a["old"]) + " " + cur if a["old"] > a["price"] else "–"), (S["art_low"], nf(a["low30"]) + " " + cur if a["low30"] else "–"),
                   (S["art_min"], nf(min(hp)) + " " + cur if len(hp) > 1 else "–"), (S["art_xs"], f"{nf(a['xs'])} {cur} ({e(a['xss'])})" if a["xs"] else "–")]
            spec = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in list(a["specs"].items())[:12])
            tbl = "".join(f"<tr><td>{e(dfmt(S, d))}</td><td>{nf(x)} {e(cur)}</td></tr>" for d, x in reversed(hist[-12:]))
            catl = f"/{p}k/{ck}.html" if ck in CAT[l] else (f"/k/{ck}.html" if ck in cats else "")
            SUM = ((cyr(x) if l == "cir" else x) if guides and l in INDEX_LANGS and (x := guides.summary(a, hist, today, l == "en")) else "")
            hc = hist + ([(today, a["price"])] if not hist or hist[-1][1] != a["price"] else [])
            body = (f"<h1>{e(a['name'])}</h1><div class=\"hero\"><div><div>{e(a['store'])}{(' · ' + e(a['cat'])) if a['cat'] else ''}</div>"
                    f'<div style="margin:12px 0"><span class="pr">{nf(a["price"])} {e(cur)}</span>'
                    + (f'<span class="was">{nf(a["old"])} {e(cur)}</span> <b style="color:var(--bad)">−{round(a["claimed"] * 100)}%</b>' if a["claimed"] else "") + f"<br>{tag}</div>"
                    + (f'<div class="box"><b>{e(S["art_why"])}</b><br>{e(w)}</div>' if w else "")
                    + f'<p><a class="btn pri" href="{app(l, a["id"])}">{e(S["art_track"])}</a>' + (f'<a class="btn" href="{e(a["url"])}" rel="nofollow noopener" target="_blank">{e(S["art_shop"])}</a>' if a["url"] else "") + "</p></div>"
                    + f'<div class="pic">{ph(a.get("img"), "pimg", a["name"], a.get("img_alts") or ())}</div></div>'
                    + (f"{svg(hc, S, a['low30'] or None, (a['price'] < a['low30']) if a['low30'] else None)}" if len(hc) > 1 else "")
                    + (f'<p class="sum">{e(SUM)}</p>' if SUM else "")
                    + '<div class="box"><dl>' + "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in fig) + "</dl></div>"
                    + (f"<h2>{e(OFF_H.get(l, OFF_H['en']))}</h2><table class='offers'>" + "".join(
                        f"<tr><td>{e(b['store'])}</td><td><b>{nf(b['price'])} {e(cur)}</b>" + (f" <s>{nf(b['old'])}</s>" if b['old'] > b['price'] else "")
                        + (f' <span class="tag {VCLS[b["g"]]}">{e(S["verdict"][b["g"]])}</span>' if b["g"] in VCLS else "") + "</td><td>"
                        + (f'<a href="{e(b["url"])}" rel="nofollow noopener" target="_blank">{e(S["art_shop"])}</a>' if b["url"] else "") + "</td></tr>"
                        for b in a["offers"]) + "</table>" if len(a["offers"]) > 1 else "")
                    + ABR(a, l)
                    + (f"<h2>{e(S['art_hist'])}</h2><table>{tbl}</table>" if len(hist) > 1 else "")
                    + (f"<h2>{e(S['art_spec'])}</h2><table>{spec}</table>" if spec else "")
                    + (f'<h2>{e(F(S["art_similar"], cat=a["cat"]))}</h2><ul class="l">' + "".join(L_(b) for b in same) + "</ul>"
                       + (f'<p><a href="{catl}">{e(F(S["art_allcat"], cat=a["cat"]))}</a></p>' if catl else "") if same else "")
                    + f'<p class="bc">{e(F(S["art_updated"], d=upd))}</p>')
            ofs = a["offers"]; n_sh = len({b["store"] for b in ofs}); lo_p = ofs[0]["price"]; hi_p = ofs[-1]["price"]
            title = fit_title(lambda nm: (F(MT[l], name=nm, low=nf(lo_p), n=n_sh, shops=shops_word(n_sh, l)) if n_sh > 1 and l in MT else F(S["art_title"], name=nm, price=nf(a["price"]), store=a["store"])), a["name"])
            desc = (F(S["art_desc"], name=a["name"][:90], price=nf(a["price"]), store=a["store"]) + " " + (S["verdict"][a["g"]] + ". " if a["g"] in VCLS else "")
                    + (F(S["art_desc_low"], low=nf(a["low30"])) + " " if a["low30"] else "") + S["art_desc_end"])[:300]
            offer = ({"@type": "AggregateOffer", "lowPrice": lo_p, "highPrice": hi_p, "offerCount": len(ofs), "priceCurrency": "RSD"} if n_sh > 1 else
                     {"@type": "Offer", "price": a["price"], "priceCurrency": "RSD", "availability": "https://schema.org/InStock",
                      "url": a["url"] or BASE + "/" + p + a["path"], "seller": {"@type": "Organization", "name": a["store"]}})
            if n_sh > 1 and l in MD: desc = (F(MD[l], name=a["name"][:90], low=nf(lo_p), n=n_sh, shops=shops_word(n_sh, l)) + " " + desc)[:300]
            ld = {"@context": "https://schema.org", "@type": "Product", "name": a["name"], "category": a["cat"] or None, "url": BASE + "/" + p + a["path"],
                  "image": a.get("img") or None, "offers": offer}
            ld = {k: v for k, v in ld.items() if v is not None}
            crumbs = ([(a["cat"], catl)] if catl else []) + [(a["name"][:60], "")]
            W(l, a["path"], page(l, S, title, desc, a["path"], body, crumbs, ld, "product", alt_art(a["id"]),
                             image=a.get("img") or None, image_size=None), last_change(a, today))

        for k in CAT[l]:
            v = cats[k]; nm = catname[k]
            real = sorted([a for a in v if a["g"] == "real"], key=lambda a: a["price"] / (a["low30"] or a["price"]))[:30]
            cheap = sorted([a for a in v if a["g"] != "real"], key=lambda a: a["price"])[:40]
            stores = sorted({a["store"] for a in v})
            body = (f"<h1>{e(F(S['cat_h1'], cat=nm))}</h1><p>{e(F(S['cat_intro'], n=nf(len(v)), stores=', '.join(stores)))}</p>"
                    + (f'<h2>{e(F(S["cat_real"], n=len(real)))}</h2><ul class="l">' + "".join(L_(a) for a in real) + "</ul>" if real else "")
                    + f'<h2>{e(S["cat_cheap"])}</h2><ul class="l">' + "".join(L_(a) for a in cheap) + "</ul>"
                    + f'<p><a class="btn pri" href="{home(l)}#q={e(nm)}">{e(F(S["cat_search"], cat=nm))}</a></p>')
            desc = F(S["cat_desc"], cat=nm, n=nf(len(v))) + " " + (F(S["cat_desc_real"], r=len(real)) + " " if real else "") + S["cat_desc_end"]
            W(l, f"k/{k}.html", page(l, S, F(S["cat_title"], cat=nm), desc[:300], f"k/{k}.html", body, [(nm, "")], alts=alt_cat(k)))

        for s_, v in bystore.items():
            real = sorted([a for a in v if a["g"] == "real"], key=lambda a: a["price"] / (a["low30"] or a["price"]))[:40]
            flag = [a for a in v if a["g"] in ("fake", "raised")]
            sc = sorted({slug(a["cat"], 60) for a in v if a["cat"] and slug(a["cat"], 60) in CAT[l]})
            body = (f"<h1>{e(F(S['store_h1'], store=s_))}</h1><p>{e(F(S['store_intro'], store=s_, n=nf(len(v)), r=len(real), f=len(flag)))}</p>" + how_line(l, v)
                    + (f'<h2>{e(S["store_real"])}</h2><ul class="l">' + "".join(L_(a) for a in real) + "</ul>" if real else "")
                    + (f'<h2>{e(S["store_cats"])}</h2><div class="cl">' + "".join(f'<a href="/{p}k/{c}.html">{e(catname[c])}</a>' for c in sc) + "</div>" if sc else ""))
            p_ = f"prodavnica/{slug(s_)}.html"
            W(l, p_, page(l, S, F(S["store_title"], store=s_), F(S["store_desc"], store=s_, r=len(real), n=nf(len(v))), p_, body, [(s_, "")], alts=langs))
        if l in HOW:
            try:
                try: import abroad as _abm; n_ab = len(_abm.SOURCES)
                except Exception: n_ab = 20
                W(l, "kako-radimo.html", how_page(l, S, HOW[l], bystore, upd, n_ab)); n_pages += 1
            except Exception as ex: log(f"kako-radimo skipped ({l}): {ex!r}")

        if l == "sr":
            for frm, to in redirect.items():
                f = site / frm
                if f.exists(): continue
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(f'<!doctype html><html lang="sr"><head><meta charset="utf-8"><title>babl cene</title><link rel="canonical" href="{BASE}/{to}">'
                             f'<meta http-equiv="refresh" content="0;url=/{to}"></head><body><a href="/{to}">{BASE}/{to}</a></body></html>', encoding="utf-8")
        if guides and l == "sr": guides.pages(W, page, S, arts, cats, catname, bystore, L_, upd, log)
        if guides and l == "sr": guides.home_block(site, arts, top, real_all, cats, catname, bystore, L_, upd, log)
        if l == "sr":
            try: import lookup; lookup.build(site, arts, data["date"], log)
            except Exception as ex: log(f"lookup skipped: {ex!r}")
        body = (f"<h1>{e(S['real_h1'])}</h1><p>{e(F(S['real_intro'], n=nf(len(real_all)), d=upd))}</p><ul class='l'>" + "".join(L_(a) for a in real_all[:120]) + "</ul>"
                + f'<h2>{e(S["real_bycat"])}</h2><div class="cl">' + "".join(f'<a href="/{p}k/{k}.html">{e(catname[k])}</a>' for k in distinct_cats([k for k in big if k in CAT[l][:80] or (l == "sr" and k in big[:80])], catname)) + "</div>"
                + f'<h2>{e(S["real_bystore"])}</h2><div class="cl">' + "".join(f'<a href="/{p}prodavnica/{slug(s_)}.html">{e(s_)}</a>' for s_ in sorted(bystore)) + "</div>")
        W(l, "popusti.html", page(l, S, F(S["real_title"], n=nf(len(real_all))), F(S["real_desc"], n=nf(len(real_all))), "popusti.html", body, [(S["nav_real"], "")], alts=langs))

        body = (f"<h1>{e(F(S['bf_h1'], y=today.year))}</h1><p>{F(S['bf_p'], d=bf.day, y=bf.year)}</p>"
                f'<div class="box"><b>{e(S["bf_box"])}</b><ol>' + "".join(f"<li>{F(x, home=home(l))}</li>" if "{home}" in x else f"<li>{x}</li>" for x in S["bf_steps"]) + "</ol></div>"
                f"<h2>{e(S['bf_top'])}</h2><ul class='l'>" + "".join(L_(a) for a in real_all[:60]) + "</ul>"
                f'<p><a class="btn pri" href="/{p}popusti.html">{e(S["bf_all"])}</a><a class="btn" href="{home(l)}">{e(S["bf_search"])}</a></p>')
        W(l, "crni-petak.html", page(l, S, F(S["bf_title"], y=today.year), F(S["bf_desc"], y=today.year), "crni-petak.html", body, [(F(S["bf_crumb"], y=today.year), "")], alts=langs))

        body = (f"<h1>{e(S['top_h1'])}</h1><p>{e(F(S['top_intro'], d=upd))}</p><ol class='l' style='padding:0'>" + "".join(L_(a) for a in top) + "</ol>"
                f"<p><a class='btn pri' href='/{p}popusti.html'>{e(S['top_all'])}</a></p>")
        W(l, "top10.html", page(l, S, S["top_title"], S["top_desc"], "top10.html", body, [(S["top_crumb"], "")], alts=langs,
                                 image=f"{BASE}/share/top10-square.jpg?d={today.isoformat()}"))   # link preview on Facebook/Viber shows the day's Top 10
        n_pages += len(ART[l]) + len(CAT[l]) + len(bystore) + 3

    # RSS (Serbian) + the data for the owner's morning e-mail
    S = TX["sr"]["seo"]
    items_xml = "".join(
        f"<item><title>{e(a['name'][:90])} – {nf(a['price'])} din (−{round((1 - a['price'] / a['low30']) * 100)}%, {e(a['store'])})</title>"
        f"<link>{BASE}/{(a['path'] + '?utm_source=rss') if a.get('path') else ('?utm_source=rss#a=' + a['id'])}</link><guid isPermaLink=\"false\">{a['id']}-{a['price']}</guid>"
        f"<description>{e(why(a, S))}</description><pubDate>{dt.datetime.now(dt.timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>" for a in top_deals(arts, today, 20))
    (site / "rss.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{e(S["rss_title"])}</title>'
                                  f'<link>{BASE}/</link><description>{e(S["rss_desc"])}</description><language>sr</language>{items_xml}</channel></rss>', encoding="utf-8")
    (site / "top10.json").write_text(json.dumps([{k: a[k] for k in ("store", "name", "price", "low30", "url", "id")} | {"path": a.get("path", ""), "img": a.get("img") or ""} for a in top], ensure_ascii=False), encoding="utf-8")
    try:       # material for the daily social videos (social/daily/make_daily.py): deal of the day + "fake discount of the day"
        def own_check(x):
            """Our own proof for "Lažni popust": the price before today's offer started is known for the WHOLE 30 days before it
            (we tracked the article from before that window), and today's price is NOT lower than the lowest of those 30 days.
            Returns None when our record can't prove it – then the article is never called a fake discount."""
            pts = sorted(year_dates(x["hist"], today))
            if len(pts) < 2: return None
            start = today                                   # the day the current price began (walk back over today's price)
            for d, p in reversed(pts):
                if p != x["price"]: break
                start = d
            if start <= today - dt.timedelta(days=30):      # same price for 30+ days of our own record: nothing in the window was lower
                return dict(low=x["price"], low_date=(today - dt.timedelta(days=30)).isoformat(), peak=x["price"], peak_date=start.isoformat(),
                            since=start.isoformat(), real=0.0, first=x["price"], first_date=(today - dt.timedelta(days=30)).isoformat())
            w0 = start - dt.timedelta(days=30)
            before = [(d, p) for d, p in pts if d <= w0]
            if not before: return None                      # we did not know the price yet at the start of the window → not sure
            window = [before[-1]] + [(d, p) for d, p in pts if w0 < d < start]
            lo_d, lo = min(window, key=lambda z: (z[1], z[0]))
            if x["price"] < lo: return None                 # lower than every price in the 30 days: a real reduction, never "lažni"
            pk_d, pk = max(window, key=lambda z: z[1])
            return dict(low=lo, low_date=max(lo_d, w0).isoformat(), peak=pk, peak_date=max(pk_d, w0).isoformat(), since=start.isoformat(),
                        real=0.0, first=window[0][1], first_date=w0.isoformat())
        fakes = []
        for x in arts:
            if x["price"] < 10000 or x["old"] <= x["price"] or x["claimed"] < 0.25: continue
            if x["g"] not in ("fake", "raised", "nochange"): continue    # the site's own verdict must say "not below the 30-day low" too
            s = own_check(x)
            if not s: continue
            fakes.append(x | {"story": s})
        fakes.sort(key=lambda x: (-x["claimed"], -x["price"]))
        fakes = diverse(fakes, 30, per_store=4, per_cat=1)      # different shops and kinds of products to choose from (make_daily.py rotates)
        _pk = lambda x: {k: x[k] for k in ("store", "name", "price", "old", "low30", "cat", "id", "claimed")} | {"path": x.get("path", ""), "hist": x["hist"][-40:], "story": x.get("story"), "img": x.get("img") or ""}
        n_real = sum(1 for x in arts if x["g"] == "real"); n_bad = sum(1 for x in arts if x["g"] in ("raised", "fake", "nochange"))
        (site / "share").mkdir(exist_ok=True)
        (site / "share" / "daily.json").write_text(json.dumps({"date": today.isoformat(), "n_articles": len(arts), "n_real": n_real, "n_not_real": n_bad,
            "deals": [_pk(x) for x in top_deals(arts, today, 25)], "fakes": [_pk(x) for x in fakes[:30]]}, ensure_ascii=False), encoding="utf-8")
    except Exception as ex: log(f"daily.json skipped: {ex!r}")

    try:       # "data for journalists" page (podaci.html, en/podaci.html, podaci.csv/json); see press.py
        sys.path.insert(0, str(HERE)); import press; press.pages(site, W, log)
    except Exception as ex: log(f"press page skipped: {ex!r}")
    # sitemap.xml = index of small sitemaps (main pages first, then products in chunks of 2,000)
    main_u = [x for x in urls if "/p/" not in x[0]]; prod_u = [x for x in urls if "/p/" in x[0]]
    parts = [("sitemap-pages.xml", main_u)] + [(f"sitemap-products-{i // 2000 + 1}.xml", prod_u[i:i + 2000]) for i in range(0, len(prod_u), 2000)]
    for name, us in parts:
        sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        sm += [f"<url><loc>{e(u)}</loc><lastmod>{d}</lastmod></url>" for u, d in us] + ["</urlset>"]
        (site / name).write_text("\n".join(sm), encoding="utf-8")
    (site / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(f"<sitemap><loc>{BASE}/{name}</loc><lastmod>{data['date']}</lastmod></sitemap>" for name, _ in parts) + "\n</sitemapindex>", encoding="utf-8")
    # Scrapers and SEO-tool crawlers that only take bandwidth and inflate the visitor count. Search engines
    # (Google, Bing, Yandex, DuckDuckGo, Apple) and AI search/answer bots stay allowed – they bring visitors.
    blocked = "".join(f"User-agent: {b}\nDisallow: /\n\n" for b in ROBOTS_BLOCK)
    (site / "robots.txt").write_text(f"{blocked}User-agent: *\nAllow: /\n\nSitemap: {BASE}/sitemap.xml\n", encoding="utf-8")
    log(f"seo pages: {n_pages} in {len(langs)} languages ({len(pick)} articles in Serbian, {N_ART} in the others), {len(cats)} categories, {len(bystore)} stores, sitemap {len(urls)} URLs")
    return len(urls)

if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "site")
