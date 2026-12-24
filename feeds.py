"""Product feeds: shops that block crawlers (or would rather not be crawled) can hand us the file they already make for Google
Shopping, Facebook or eponuda. One download per run instead of thousands of page visits.

Where the feeds are listed: feeds.json (public addresses) and the GitHub secret SHOP_FEEDS (same format, for private ones):
    [{"store": "Ime prodavnice", "key": "imeprodavnice", "url": "https://…/feed.xml"}]
Only add a feed with the shop's permission. A listed shop appears on the site like any other from the next run.
Formats, recognised by content: Google Merchant XML (RSS or Atom), eponuda-style XML, CSV and TSV.

    python feeds.py <address or file>     # check a feed before adding it"""
import csv, gzip, io, json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = "Mozilla/5.0 (compatible; babl-cene/1.0; +https://cene.babl.cc)"
MAX_BYTES = 200_000_000
# our field → names used by Google Merchant, Facebook, eponuda and Serbian shop systems (lower case, without the "g:" prefix)
NAMES = {"n": ("title", "name", "naziv", "product_name", "productname"), "u": ("link", "url", "product_url", "producturl", "link_proizvoda"),
         "price": ("price", "cena", "regular_price", "mpcena", "retail_price"), "sale": ("sale_price", "akcijska_cena", "special_price", "web_cena", "discount_price"),
         "old": ("old_price", "stara_cena", "oldprice", "regularna_cena"), "low": ("lowest_price_30", "najniza_cena_30", "lowest_price"),
         "cat": ("product_type", "category", "kategorija", "categories", "google_product_category"),
         "im": ("image_link", "image", "slika", "image_url", "imageurl", "picture"), "av": ("availability", "stock", "instock", "lager", "dostupnost", "in_stock"),
         "cond": ("condition", "stanje")}
FIELD = {a: f for f, names in NAMES.items() for a in reversed(names)}
RANK = {a: i for names in NAMES.values() for i, a in enumerate(names)}

def listed():
    out, seen = [], set()
    try: src = json.loads((HERE / "feeds.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): src = []
    try: src = list(src) + list(json.loads(os.environ.get("SHOP_FEEDS") or "[]"))
    except ValueError: print("feeds: the SHOP_FEEDS secret is not valid JSON – ignored")
    for f in src:
        if not isinstance(f, dict) or not f.get("store") or not str(f.get("url", "")).startswith("https://"): continue
        k = re.sub(r"[^a-z0-9]", "", str(f.get("key") or f["store"]).lower())
        if k and k not in seen: seen.add(k); out.append(dict(store=f["store"], key=k, url=f["url"]))
    return out

def _price(v):
    m = re.search(r"\d[\d.,\s]*", str(v or "").replace("\u00a0", " "))
    if not m: return 0
    s = re.sub(r"\s", "", m.group(0)).rstrip(".,")
    dec = re.search(r"[.,](\d{1,2})$", s)
    if dec: s = s[:dec.start()]
    s = re.sub(r"[.,]", "", s)
    return int(s) if s else 0

def _foreign(v): return bool(re.search(r"\b(EUR|USD|BAM|HRK)\b|€|\$", str(v or "")))

def _item(raw):
    """One article from {field name: text}; None when it is out of stock, used, or lacks a name, address or dinar price."""
    got = {}
    for k, v in raw.items():
        k = re.sub(r"^(\{.*\}|g:)", "", str(k or "")).strip().lower().replace(" ", "_").replace("-", "_"); v = (v or "").strip()
        f = FIELD.get(k)
        if f and v and (f not in got or RANK[k] < got[f][0]): got[f] = (RANK[k], v)
    g = {f: v for f, (_, v) in got.items()}
    if re.fullmatch(r"(out[ _]of[ _]stock|outofstock|0|ne|no|false|nema.*|discontinued)", g.get("av", ""), re.I): return None
    if re.fullmatch(r"(used|refurbished|polovn\w*)", g.get("cond", ""), re.I): return None
    if _foreign(g.get("price")) or _foreign(g.get("sale")): return None
    full, sale, old = _price(g.get("price")), _price(g.get("sale")), _price(g.get("old"))
    p = sale if sale and (not full or sale < full) else full
    o = max([x for x in (full, old) if x > p], default=0)
    name = " ".join(g.get("n", "").split())
    if not name or not g.get("u", "").startswith("http") or not 100 <= p < 5_000_000: return None
    cat = re.split(r"\s*(?:>|›|/|\|)\s*", re.sub(r"&gt;", ">", g.get("cat", "")))[-1].strip()
    return dict(n=name[:220], u=re.sub(r"[?&]utm_[^#]*$", "", g["u"]), p=p, o=o or None, l=_price(g.get("low")) or None, cat=cat, cp="/" + cat, im=g.get("im", "") if g.get("im", "").startswith("http") else "", src="feed")

def parse(data):
    """bytes → articles (each address once)."""
    if data[:2] == b"\x1f\x8b": data = gzip.decompress(data)
    head = data[:3000].lstrip(b"\xef\xbb\xbf \r\n\t"); raws = []
    if head[:1] == b"<":
        if re.search(rb"<!(DOCTYPE[^>\[]*\[|ENTITY)", data[:20000], re.I): raise ValueError("feed declares its own entities – refused")
        tags = {"item", "entry", "product", "proizvod", "artikal", "offer"}
        for _, el in ET.iterparse(io.BytesIO(data)):
            if re.sub(r"^\{.*\}", "", el.tag).lower() not in tags: continue
            d = {}
            for c in el:
                t = re.sub(r"^\{.*\}", "", c.tag); d.setdefault(t, (c.text or "").strip() or c.get("href") or (c[0].text if len(c) else "") or "")
            raws.append(d); el.clear()
    else:
        t = data.decode("utf-8-sig", "replace"); first = t.split("\n", 1)[0]
        raws = list(csv.DictReader(io.StringIO(t), delimiter=max("\t;,|", key=first.count)))
    out = {}
    for r in raws:
        x = _item(r)
        if x and x["u"] not in out: out[x["u"]] = x
    return list(out.values()), len(raws)

def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=180) as r: return r.read(MAX_BYTES)

def read(feed, log=print):
    """([articles], [problems]) of one listed feed."""
    try: its, n = parse(fetch(feed["url"]))
    except Exception as e: return [], [f"{feed['store']} feed failed: {type(e).__name__} {str(e)[:80]}"]      # never the address: it may be private
    log(f"{feed['store']} feed: {len(its)} of {n} articles usable")
    return [dict(store=feed["store"], **x) for x in its], [] if its else [f"{feed['store']} feed failed: no usable articles"]

if __name__ == "__main__":
    src = sys.argv[1]; its, n = parse(fetch(src) if src.startswith("http") else Path(src).read_bytes())
    print(f"{len(its)} of {n} articles usable, {sum(1 for x in its if x['o'])} with a crossed-out price"); [print(" ", x) for x in its[:5]]
