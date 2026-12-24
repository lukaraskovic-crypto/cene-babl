"""
Builds the website (site/index.html + data*.js + cats.js) after every run.
Serbian (latinica) by default, English toggle; works on phones; no server needed.

    python3 pw_site.py            # rebuild from the latest run folder
"""
import json, re, os, importlib.util, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
SITE = Path(os.environ.get("SITE_DIR", HERE / "site"))
REPO = os.environ.get("GITHUB_REPOSITORY", "lukaraskovic-crypto/cene-babl")
STORE_OF = {"gigatron": "Gigatron", "winwin": "WinWin", "bigbang": "Big Bang", "ananas": "Ananas",
            "pcpractic": "PC Practic", "eurotehna": "Eurotehna", "tehnomedia": "Tehnomedia", "inelektronik": "Inelektronik",
            "jakov": "Jakov", "istyle": "iSTYLE", "shoppster": "Shoppster", "emmezeta": "Emmezeta", "uspon": "Uspon", "laptopcentar": "Laptop Centar", "gstore": "G Store"}
try:     # the smaller shops read by the generic reader
    _spec = importlib.util.spec_from_file_location("catalog", HERE / "catalog.py"); _c = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_c)
    STORE_OF.update(_c.GEN_KEYS)
except Exception:
    pass

def _cfg_get(k):
    try: return json.loads((HERE / "config.json").read_text(encoding="utf-8")).get(k)
    except Exception: return None

def _eur_rate():
    try: return float(json.loads((HERE / "config.json").read_text(encoding="utf-8")).get("eur_rsd", 117.2))
    except Exception: return 117.2

def _usd_rate():
    """Dinars per US dollar: the EUR rate over the ECB's USD per EUR (state/abroad_fx.json, fetched by the abroad job)."""
    try: usd = float(json.loads((HERE / "state" / "abroad_fx.json").read_text(encoding="utf-8")).get("USD") or 0)
    except Exception: usd = 0
    return round(_eur_rate() / (usd if 0.8 < usd < 1.6 else 1.10), 2)

def _history(db_path, days=370):   # a year of price changes: the article panel shows 30/90/180/365 days
    if not db_path.exists(): return {}, {}
    import importlib.util
    spec = importlib.util.spec_from_file_location("catalog", HERE / "catalog.py"); cat = importlib.util.module_from_spec(spec); spec.loader.exec_module(cat)
    h = cat.History(db_path)
    return h.series(days), h.meta()

# ---------------------------------------------------------------- the same product in different shops
CODE_JUNK = re.compile(r"^(\d+(GB|TB|MB|MAH|W|WH|L|BTU|KG|HZ|MHZ|GHZ|MM|CM|V|PA|K|MP|INCH|RPM|DB)|\d+GB\d+(GB|TB)?|\d+(GB|TB)?\d+(GB|TB)|\d+X\d+|(I[3579]|U[579]|R[3579]|C[357])\d+[A-Z]*|\d+|DDR\d.*|USB\d.*|WIFI\d*|PCIE\d*|RTX\d+.*|GTX\d+.*|RX\d+.*"
    # spec words that look like model codes (Dec 2026 check on the live data: "600X600DPI" chained every HP laser printer together)
    r"|WIN\d+.*|W1[01][A-Z]*|(AC|AX|BE|N)\d{3,4}|LGA\d+|CLASS\d+|GEN\d.*|HDR\d+|DVB.*|\d+(X\d+)+[A-Z]*|I[3579]N\d+|INSTA360"
    r"|RJ\d+|GU\d+|\dIN1|IP\d\d[A-Z]?|CL\d\d|S1\d{3}|[XBHZA]\d{3}[A-Z]{0,2}|RS\d{3}|\dRX\d+|PD\d+W|8P8C|LR\d+|RG\d+|GT\d{3,4}|\d+U\d)$")
GENERIC = set("""LAPTOP NB NOTEBOOK SBS FRIZIDER FRIŽIDER KOMBINOVANI MASINA MAŠINA ZA PRANJE SUSENJE SUŠENJE SUDOVA VESA VEŠA TELEVIZOR TV SMART LED QLED OLED
MOBILNI TELEFON TABLET MONITOR GAMING GEJMING BEZICNI BEŽIČNI BEZICNE BEŽIČNE ZICNI ŽIČNI USISIVAC USISIVAČ ROBOT STAPNI ŠTAPNI APARAT KAFU ESPRESSO MIKSER UGRADNA UGRADNI
RERNA PLOCA PLOČA SPORET ŠPORET KLIMA UREDJAJ UREĐAJ INVERTER BOJLER SLUSALICE SLUŠALICE ZVUCNIK ZVUČNIK B-ROBA BROBA KUCISTE KUĆIŠTE STAMPAC ŠTAMPAČ RACUNAR RAČUNAR
DESKTOP PC ALL-IN-ONE AIO SET PAMETNI SAT NOVO NOVI NOVA REFURBISHED OUTLET MIKROTALASNA FRITEZA BLENDER PEGLA PARNA GREJALICA RADIJATOR PRECISCIVAC PREČIŠĆIVAČ
VAZDUHA ODVLAZIVAC ODVLAŽIVAČ KAMERA AKCIONA DRON KONZOLA IGRA SSD HDD MIS MIŠ TASTATURA PROJEKTOR SOUNDBAR ZAMRZIVAC ZAMRZIVAČ VINSKA VITRINA NAPA SUDOMASINA SUDOMAŠINA
KAFE APARATI DUAL INCH MFP MF LASERSKI MULTIFUNKCIJSKI MULTIFUNKCIONALNI PRINTER BLUETOOTH TWS AUTO RADIO TONER LASER KERTRIDZ KERTRIDŽ
INK CARTRIDGE""".split())
def _brand(n):
    for t in re.findall(r"[A-Za-zČĆŽŠĐčćžšđ0-9-]+", n)[:4]:
        u = t.upper()
        if u in GENERIC or re.search(r"\d", u) or len(u) < 2: continue
        return u
    return ""
def _brands(names):
    """Brand words, learned from the data: the first non-generic word of at least 3 articles in at least 2 shops."""
    cnt, shops = {}, {}
    for n, st in names:
        b = _brand(n)
        if b: cnt[b] = cnt.get(b, 0) + 1; shops.setdefault(b, set()).add(st)
    return {b for b in cnt if cnt[b] >= 3 and len(shops[b]) >= 2 and b not in GENERIC}
def _brand2(n, BR):
    """The article's brand: the first known brand word among its first six words ("MFP HP LaserJet …" → HP); a brand glued to
    the series name counts too ("HPLaserJet" → HP). "" when none is found (then brands never block a match)."""
    for t in re.findall(r"[A-Za-zČĆŽŠĐčćžšđ0-9-]+", n)[:6]:
        u = t.upper()
        if u in GENERIC: continue
        if u in BR: return u
        for L in range(2, 7):
            if len(u) - L < 5: break
            if u[:L] in BR: return u[:L]
    return ""
def _shorts(n):    # short model codes (4–5 characters, a letter and 2+ digits): M141A, CH690, V218 …
    out = set()
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", n):
        c = re.sub(r"[^A-Za-z0-9]", "", t).upper()
        if 4 <= len(c) <= 5 and re.search(r"[A-Z]", c) and len(re.findall(r"\d", c)) >= 2 and not CODE_JUNK.match(c) \
                and not re.match(r"^\d+[A-Z]{1,4}$", c): out.add(c)
    return out
PLATFORM = re.compile(r"\b(PS4|PS5|XBOX ONE|XBOX SERIES|XBOX|NINTENDO SWITCH 2|SWITCH 2|NINTENDO SWITCH|SWITCH|NSW)\b", re.I)
def _platform(n):
    m = PLATFORM.search(n); return m.group(1).upper() if m else ""
def _codes(n):     # model codes: letters + digits, at least 6 characters; "/" separates (i7/16/512GB/5060 is four specs, not a code)
    out = set()
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-.+]*", n):
        c = re.sub(r"[^A-Za-z0-9]", "", t).upper()
        if len(c) >= 6 and re.search(r"[A-Z]", c) and len(re.findall(r"\d", c)) >= 2 and not CODE_JUNK.match(c) \
                and not re.match(r"^\d+[A-Z]{1,4}$", c): out.add(c)          # "300TWS" (Wave/Live 300TWS), "55UHD": series words, not models
    return out

def match_groups(allit):
    """Group listings that are the same product: same model code (or one code = the other plus a short region/colour suffix,
    QE55Q80DATXXH ~ QE55Q80DAT), and no conflicting brand. Returns (group id per item, 0 = no match; cheapest offer at another shop)."""
    codes = [_codes(a["name"]) for a in allit]
    BR = _brands([(a["name"], a["store"]) for a in allit])
    brands = [_brand2(a["name"], BR) for a in allit]
    full, pref = {}, {}
    for i, cs in enumerate(codes):
        for c in cs:
            full.setdefault(c, []).append(i)
            if len(c) >= 9:
                for L in range(max(8, len(c) - 4), len(c)): pref.setdefault(c[:L], []).append(i)
    par = list(range(len(allit)))
    def find(x):
        while par[x] != x: par[x] = par[par[x]]; x = par[x]
        return x
    for i, cs in enumerate(codes):
        for c in cs:
            cand = list(full.get(c, ())) + list(pref.get(c, ()))
            for L in range(max(8, len(c) - 4), len(c)): cand += full.get(c[:L], ())
            if len(cand) > 60: continue                       # a code shared by that many listings is not a model code
            for j in cand:
                if j == i: continue
                if brands[i] and brands[j] and brands[i] != brands[j]: continue
                a, b = find(i), find(j)
                if a != b: par[a] = b
    # short codes (M141a, CH690 …): only together with the same brand, a similar price (within 1.5×) and no other code that
    # disagrees; only articles with exactly ONE short code (toner lists "M111a/M141a" are compatibility lists, not models), only codes
    # that at most 4 brands use (B760, H610M … are chipsets), never across game platforms (PS4 vs PS5 edition of a game)
    shorts = [_shorts(a["name"]) for a in allit]
    sbr = {}
    for i, sc in enumerate(shorts):
        if len(sc) == 1:
            for c in sc: sbr.setdefault(c, set()).add(brands[i])
    bucket = {}
    for i, sc in enumerate(shorts):
        if not brands[i] or len(sc) != 1 or any(len(sbr[c]) > 4 for c in sc): continue
        for c in sc: bucket.setdefault((brands[i], c), []).append(i)
    plat = {}
    for a in bucket.values():
        if len(a) < 2 or len(a) > 25: continue
        for x in range(len(a)):
            for y in range(x + 1, len(a)):
                i, j = a[x], a[y]
                pi, pj = allit[i]["p"] or 0, allit[j]["p"] or 0
                if max(pi, pj) > 1.5 * max(1, min(pi, pj)): continue
                if codes[i] and codes[j] and not (codes[i] & codes[j]): continue
                if i not in plat: plat[i] = _platform(allit[i]["name"])
                if j not in plat: plat[j] = _platform(allit[j]["name"])
                if plat[i] != plat[j]: continue
                ri, rj = find(i), find(j)
                if ri != rj: par[ri] = rj
    roots = [find(i) for i in range(len(allit))]
    size = {}
    for r in roots: size[r] = size.get(r, 0) + 1
    gid, mg = {}, []
    for r in roots:
        if size[r] < 2 or size[r] > 80: mg.append(0); continue    # huge groups are chained mistakes – drop them
        mg.append(gid.setdefault(r, len(gid) + 1))
    by = {}
    for i, g in enumerate(mg):
        if g: by.setdefault(g, []).append(i)
    cheaper = []
    for i, a in enumerate(allit):
        g = mg[i]; best = None
        for j in by.get(g, ()):
            b = allit[j]
            if b["store"] != a["store"] and b["p"] and b["p"] >= a["p"] * 0.35 and (best is None or b["p"] < best[0]): best = (b["p"], b["store"])   # 3x cheaper = another product
        cheaper.append(best if best and best[0] < a["p"] else None)
    return mg, cheaper

FIRST = 6000       # articles in the first data file: enough for the front page; the rest loads in the background
CH = 15000         # articles in each further file

def _drops(extra, allit):
    """Today's price drops (site_extra.json rows: store, category, name, …, address last) as catalogue articles."""
    want = {(d[0], d[2]) for d in extra.get("drops") or [] if len(d) > 2}
    return [a for a in allit if (a["store"], a["name"]) in want]

def first_rows(allit, promo, ik, dropped):
    """The catalogue with the articles of the front page first: confirmed reductions, price drops, then the other discounts,
    dearer ones first; everything else keeps its order. The page can then open after one small file instead of the whole catalogue."""
    def rank(a):
        k = ik(a); i = promo.get(k) or {}; v = i.get("v", "") if i.get("p") == a["p"] else ""
        return 0 if v.startswith("REAL CUT") else 1 if k in dropped else 2 if v else 3
    r = [(rank(a), n) for n, a in enumerate(allit)]
    r.sort(key=lambda z: (z[0], -(allit[z[1]]["p"] or 0) if z[0] < 3 else z[1]))
    return [allit[n] for _, n in r]

def bounds(n):
    """Start of every data file and the end: 0, FIRST, FIRST + CH, …"""
    b = [0]
    while b[-1] < n: b.append(min(n, FIRST if b[-1] == 0 else b[-1] + CH))
    return b if len(b) > 1 else [0, 0]

def script_tags(n, v=""):
    """The page's data scripts: the header and the first file block the page, the others are loaded by the page itself (loadRest)."""
    q = f"?v={v}" if v else ""
    more = json.dumps([f"data-{k}.js{q}" for k in range(1, n)])
    return (f'<script src="data.js{q}"></script><script src="data-0.js{q}"></script><script>window.MORE={more};'
            f'if(location.hash==="#admin")document.write(\'<script src="cats.js{q}"><\\/script>\')</script>')

def shell(site, n):
    """index.html around data files that are already there (daily.yml, mode "site")."""
    import shutil
    site = Path(site); site.mkdir(parents=True, exist_ok=True)
    (site / "index.html").write_text(PAGE.replace("<!--DATA-->", script_tags(n)), encoding="utf-8")
    (site / "i18n").mkdir(exist_ok=True)
    for f_ in (HERE / "i18n").glob("*.js"):
        if f_.name != "validate.js": shutil.copy(f_, site / "i18n" / f_.name)

def quiz(date, rows, C, state=None):
    """"Pravi popust ili ne?": five of today's advertised discounts, the same for everybody all day (kept in state/quiz.json).
    Only clear cases with a price history of our own: a confirmed cut of at least 8 %, or a price that is not below the 30-day low."""
    import random
    f = state or HERE / "state" / "quiz.json"
    try:
        old = json.loads(f.read_text(encoding="utf-8"))
        if old.get("d") == date and len(old.get("q") or []) == 5: return old
    except (OSError, ValueError): pass
    def ok(r):
        h = r[C["hist"]] or []
        return (8000 <= r[C["price"]] <= 400000 and r[C["old"]] >= r[C["price"]] * 1.08 and r[C["old"]] <= r[C["price"]] * 2.5 and r[C["low30"]] and len(h) >= 2
                and len(r[C["name"]]) <= 90 and not re.match(r"b-roba|refurb|polov", r[C["name"]], re.I) and str(r[C["tx"]]).split("/")[0] not in ("ost", "dod", ""))
    real, fake = [], []
    for r in rows:
        if not ok(r): continue
        v, p, lo, seen = r[C["verdict"]], r[C["price"]], r[C["low30"]], [x[1] for x in r[C["hist"]]]
        if v.startswith("REAL CUT") and p <= lo * 0.92 and max(seen) >= p * 1.08: real.append(r)
        elif v.startswith(("FAKE", "PRICE RAISED")) and p >= lo and min(seen) <= p: fake.append(r)
    rnd = random.Random(date); rnd.shuffle(real); rnd.shuffle(fake)
    n_real = rnd.choice((2, 3)); out, tips, stores = [], set(), {}
    for src, n in ((real, n_real), (fake, 5 - n_real)):
        for r in src:
            if n == 0: break
            if r[C["tx"]] in tips or stores.get(r[C["store"]], 0) >= 2: continue
            tips.add(r[C["tx"]]); stores[r[C["store"]]] = stores.get(r[C["store"]], 0) + 1; n -= 1
            out.append(dict(s=r[C["store"]], n=r[C["name"]], u=r[C["url"]], p=r[C["price"]], o=r[C["old"]], l=r[C["low30"]], h=r[C["hist"]][-30:], r=1 if src is real else 0))
    if len(out) < 5: return None
    rnd.shuffle(out); g = {"d": date, "no": (dt.date.fromisoformat(date) - dt.date(2026, 12, 23)).days, "q": out}
    try: f.parent.mkdir(exist_ok=True); f.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
    except OSError: pass
    return g

def build(run_dir, date):
    run_dir = Path(run_dir)
    load = lambda n, d=None: json.loads((run_dir / n).read_text(encoding="utf-8")) if (run_dir / n).exists() else d
    items = load("items.json", [])
    allit = load("all_items.json", []) or items
    extra = load("site_extra.json", {})
    raw = load("raw.json", {}) or {}
    hist, meta = _history(HERE / "history.sqlite")
    ik = lambda x: (x["store"], x.get("u") or "") if x.get("u") and x["store"] != "Big Bang" else (x["store"], x["name"])
    promo = {ik(i): i for i in items}       # verdicts belong to one listing (URL), not to every listing with the same name
    try: pspecs = json.loads((HERE / "state" / "specs.json").read_text(encoding="utf-8"))   # specifications read from product pages
    except Exception: pspecs = {}

    allit = first_rows(allit, promo, ik, {ik(d) for d in _drops(extra, allit)})     # what a visitor sees first is in the first data file
    groups, cheaper = match_groups(allit)     # same product across shops (and listings of one shop) by brand + model code
    short = lambda d: d[5:] if d else ""
    rows = []
    for n_, a in enumerate(allit):
        i = promo.get(ik(a), {})
        if i and i.get("p") != a["p"]: i = {}
        cheapest = cheaper[n_]
        key = f"{a['store']}|{a.get('u','')}|{a['name']}"
        h = hist.get(key, [])
        since, seen = (meta.get(key) or [date, date])
        rows.append([
            a["store"], a.get("cat", ""), a["name"], a["p"], a.get("o") or 0, i.get("l_used") or a.get("l") or 0,
            i.get("v", ""), i.get("mv", ""), (i.get("mkt") or 0), a.get("u", ""),
            cheapest[0] if cheapest and cheapest[1] != a["store"] else 0, cheapest[1] if cheapest and cheapest[1] != a["store"] else "",
            h[-60:], short(since), short(seen), a.get("nl") or 0, {k: v for k, v in (pspecs.get(a.get("u", "")) or {}).items() if not k.startswith("_")} or 0,
            groups[n_],
        ])
    try:     # the same products abroad (abroad.py): per row the model code whose foreign prices exist, 0 when none
        _sp = importlib.util.spec_from_file_location("abroad", HERE / "abroad.py"); _ab = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(_ab)
        abc = _ab.site_build(SITE, allit, groups)
    except Exception as e:
        print("abroad prices failed:", e); abc = [0] * len(allit)
    for r_, c_ in zip(rows, abc): r_.append(c_)
    try:     # one category tree for all shops (taxonomy.py): "group/sub" per row + the labels
        _tp = importlib.util.spec_from_file_location("taxonomy", HERE / "taxonomy.py"); _tx = importlib.util.module_from_spec(_tp); _tp.loader.exec_module(_tx)
        for r_, a in zip(rows, allit): r_.append(_tx.classify(a["name"], a.get("cat", "")))
        tx_labels = {l: {k: (_tx.LABELS[l][k.split("/")[0]] + " › " + v) for k, v in _tx.LABELS[l].items() if "/" in k} for l in ("sr", "en")}
    except Exception as e:
        print("category tree failed:", e); tx_labels = {}
        for r_ in rows: r_.append("")
    now = dt.datetime.now(ZoneInfo("Europe/Belgrade"))
    data = {"date": date, "updated": now.strftime("%Y-%m-%d %H:%M"), "repo": REPO, "eur": _eur_rate(), "usd": _usd_rate(), "ext": (_cfg_get("extension_url") or ""),
            "summary": extra.get("summary", []), "problems": extra.get("problems", []), "watch": extra.get("watch", []), "drops": extra.get("drops", []),
            "report": (run_dir / "report.txt").read_text(encoding="utf-8") if (run_dir / "report.txt").exists() else "",
            "cols": ["store", "cat", "name", "price", "old", "low30", "verdict", "market_verdict", "market_low", "url", "xs_price", "xs_store", "hist", "since", "seen", "listings", "specs", "mg", "ab", "tx"], "tx": tx_labels}
    C_ = {c: i for i, c in enumerate(data["cols"])}
    data["tot"] = {"n": len(rows), "s": len({r[0] for r in rows}), "real": sum(1 for r in rows if r[6].startswith("REAL CUT")),
                   "fake": sum(1 for r in rows if r[6].startswith(("FAKE", "PRICE RAISED")))}     # known before the whole catalogue is loaded
    try: data["quiz"] = quiz(date, rows, C_)
    except Exception as e: print("quiz skipped:", repr(e))
    SITE.mkdir(parents=True, exist_ok=True)
    for old_ in list(SITE.glob("data*.js")) + list(SITE.glob("img-*.js")): old_.unlink()
    import sitedata   # repeated texts → numbers, shop URLs → prefix number + rest (decoded by the page)
    data["enc"], rows_ = sitedata.encode(data["cols"], rows)
    B = bounds(len(rows_)); parts = [rows_[a:b] for a, b in zip(B, B[1:])]
    # product photos for the "Slike" switch: one img-N.js per data-N.js (same row order), loaded by the page only when photos are on.
    # No photo at this shop → the same model's photo from another shop. Stored as "<prefix number>:<rest>" like the shop URLs.
    try: IM = json.loads((HERE / "state" / "images.json").read_text(encoding="utf-8"))
    except Exception: IM = {}
    gim = {}
    for n_, a in enumerate(allit):
        im = IM.get(a.get("u", ""))
        if im and groups[n_] and groups[n_] not in gim: gim[groups[n_]] = im
    ims = [IM.get(a.get("u", "")) or gim.get(groups[n_], "") for n_, a in enumerate(allit)]
    _, enc_im = sitedata.encode(["url"], [[u] for u in ims])
    data["img"] = {"pfx": _["url"], "n": len(parts) if any(ims) else 0, "off": B[:-1]}
    (SITE / "data.js").write_text("window.DATA=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";window.DATA.rows=[];", encoding="utf-8")
    for k, part in enumerate(parts):
        (SITE / f"data-{k}.js").write_text("window.DATA.rows.push(..." + json.dumps(part, ensure_ascii=False, separators=(",", ":")) + ");", encoding="utf-8")
        if data["img"]["n"]:
            (SITE / f"img-{k}.js").write_text(f"(window.IMGS=window.IMGS||[])[{k}]=" + json.dumps([x[0] for x in enc_im[B[k]:B[k + 1]]], separators=(",", ":")) + ";", encoding="utf-8")
    print(f"photos for the main page: {sum(1 for x in ims if x)} of {len(ims)} articles")
    # categories found by the full-catalogue crawl + what is currently excluded (for the owner's admin tab)
    try: excl = json.loads((HERE / "categories.json").read_text(encoding="utf-8")).get("exclude", {})
    except Exception: excl = {}
    cats = {STORE_OF[k[5:]]: v for k, v in raw.items() if k.startswith("cats_") and k[5:] in STORE_OF}
    (SITE / "cats.js").write_text("window.CATS=" + json.dumps({"found": cats, "exclude": excl}, ensure_ascii=False, separators=(",", ":")) + ";", encoding="utf-8")
    v = now.strftime("%Y%m%d%H%M")      # a new address per build: browsers and Cloudflare keep .js files for hours, the page for minutes
    page = PAGE.replace("<!--DATA-->", script_tags(len(parts), v))
    (SITE / "index.html").write_text(page, encoding="utf-8")
    import shutil   # interface translations (loaded by the page on demand)
    (SITE / "i18n").mkdir(exist_ok=True)
    for f_ in (HERE / "i18n").glob("*.js"):
        if f_.name != "validate.js": shutil.copy(f_, SITE / "i18n" / f_.name)
    try:     # search-engine pages (p/, k/, prodavnica/, sitemap.xml) – never block the website itself
        sspec = importlib.util.spec_from_file_location("seo", HERE / "seo.py"); seo = importlib.util.module_from_spec(sspec); sspec.loader.exec_module(seo)
        seo.build(SITE)
    except Exception as e: print("seo pages failed:", e)
    return SITE / "index.html"

PAGE = (HERE / "site_template.html").read_text(encoding="utf-8") if (HERE / "site_template.html").exists() else ""

if __name__ == "__main__":
    runs = sorted((HERE / "runs").glob("20*"))
    if not runs: raise SystemExit("no runs yet")
    print(build(runs[-1], runs[-1].name))
