"""Weekly shop scout (GitHub Actions, runs on its own): finds online shops that sell tech in Serbia and the rest of Europe and checks
whether they let us read them. Nothing here ever works around a refusal: a robots.txt "no", a 403/429 or a bot check ends the visit
and is recorded as such.

Candidates
  1. shop_scout_seeds.txt – shops added by hand (one domain per line, optional country code after a space), and shops visitors
     suggested on /proveri.html (table feedback, kind = shop)
  2. the public Tranco list of the 1,000,000 most visited sites (tranco-list.eu), filtered to European country domains
  3. shops already in the table are rechecked on a schedule (ready weekly, blocked every 60 days, not a shop every 180 days)
Per shop (at most ~12 requests, 1 at a time per shop, our own user agent): robots.txt → home page → sitemap → up to 4 product pages
(until one shows a price) → the public product API of WooCommerce / Shopify shops.

Status
  ready        robots allows us, a sitemap lists product pages and a product page shows its price in the HTML → can be added
  needs_work   a tech shop that allows us, but without a product sitemap or with prices only after JavaScript
  blocked      403/429/bot check · robots_disallow · not_tech · not_shop · unreachable
Output: Supabase table shop_scout, the job summary, shop_scout.csv (artifact) and a weekly e-mail with the new candidates.
"""
import csv, datetime as dt, gzip, io, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request, urllib.robotparser, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = "babl-build/1.0 (+https://cene.babl.cc/kako-radimo.html; price comparison, one visit per page)"
CFG = {"max_domains": 4000, "max_minutes": 150, "threads": 24, "timeout": 12, "tranco_top": 1000000, "min_products": 100}
try: CFG.update(json.loads((HERE / "config.json").read_text(encoding="utf-8")).get("shop_scout", {}))
except Exception: pass

# country domains: Serbia and the region first (they are checked first), then the rest of Europe. Kosovo is part of Serbia: no separate entry.
REGION = {"rs": "RS", "ba": "BA", "me": "ME", "mk": "MK", "hr": "HR", "al": "AL", "bg": "BG", "ro": "RO", "hu": "HU", "si": "SI"}
EUROPE = {"de": "DE", "at": "AT", "ch": "CH", "it": "IT", "fr": "FR", "es": "ES", "pt": "PT", "pl": "PL", "cz": "CZ", "sk": "SK", "nl": "NL", "be": "BE",
          "lu": "LU", "dk": "DK", "se": "SE", "no": "NO", "fi": "FI", "ie": "IE", "gr": "GR", "lt": "LT", "lv": "LV", "ee": "EE", "uk": "GB", "cy": "CY", "mt": "MT"}
TLD = {**REGION, **EUROPE}
RECHECK = {"ready": 7, "needs_work": 7, "blocked": 60, "robots_disallow": 60, "unreachable": 30, "not_tech": 180, "not_shop": 180}

def fold(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("đ", "d").replace("ß", "ss"))
    return "".join(c for c in s if not unicodedata.combining(c))

# a shop: cart / checkout words in the languages of the region and Europe, or schema.org offers
SHOP_RX = re.compile(r"add.to.cart|addtocart|add_to_cart|u korpu|dodaj u korpu|korpa|kosarica|u kosaricu|kosnica|кошничка|warenkorb|in den warenkorb|panier|"
                     r"carrello|carrito|koszyk|do koszyka|kosar|kosarba|cos de cumparaturi|adauga in cos|winkelwagen|winkelmand|varukorg|ostoskori|"
                     r"kosik|do kosiku|karfa|\"@type\"\s*:\s*\"(?:product|offer)\"|og:type\"\s*content=\"product|woocommerce|shopify|prestashop|magento", re.I)
# tech: product words in the same languages (stems, folded); a tech shop names several different ones on its home page
TECH = ["laptop", "notebook", "televiz", "fernseher", "telewizor", "televisor", "tv ", "smartphone", "mobiln", "mobitel", "telefon", "handy", "monitor",
        "frizider", "hladnjak", "kuhlschrank", "lodowk", "frigo", "refrigera", "ves masin", "perilica", "waschmaschine", "pralk", "lavatric", "lavadora",
        "lave-linge", "mosogep", "usisivac", "usisavac", "staubsauger", "odkurzacz", "aspira", "porszivo", "slusalic", "kopfhorer", "sluchawk", "cuffie",
        "auricular", "ecouteur", "headphone", "konzol", "console", "playstation", "xbox", "tablet", "printer", "stampac", "drucker", "drukark", "router",
        "ruter", "procesor", "processor", "grafick", "grafikkart", "ssd", "klima", "air condition", "bojler", "mikrotalas", "mikrowelle", "microonde",
        "aparat za kafu", "kaffeemaschine", "espresso", "smartwatch", "pametni sat", "gaming", "racunar", "computer", "komputer", "elektronik", "electronic",
        "bela tehnika", "haushaltsger", "elettrodomestic", "electrodomestic", "electromenager", "agd", "rtv"]
CHALLENGE = re.compile(r"cf-chl|challenge-platform|just a moment|attention required|captcha|px-captcha|_incapsula_|datadome|access denied|"
                       r"request unsuccessful|bot detection|are you a robot|perimeterx", re.I)
PRODUCT_SM = re.compile(r"product|proizvod|artikal|artikl|produkt|produit|prodotto|producto|item|catalog|p-\d|sku", re.I)
PRODUCT_LD = re.compile(r'"@type"\s*:\s*\[?\s*"Product"|itemtype="https?://schema\.org/Product"|property="og:type"\s+content="product', re.I)
PRICE_RX = re.compile(r'"price"\s*:\s*"?\d|itemprop="price"|property="(?:product|og):price:amount"|"lowPrice"\s*:|data-price="\d', re.I)
CODE_RX = re.compile(r'"(?:gtin\d*|ean|mpn)"\s*:\s*"?[0-9A-Z]|itemprop="(?:gtin\d*|mpn)"', re.I)
PLATFORMS = {"woocommerce": r"woocommerce|wp-content", "shopify": r"cdn\.shopify|shopify", "magento": r"mage/cookies|x-magento|magento",
             "prestashop": r"prestashop", "opencart": r"route=product/|catalog/view/theme", "shopware": r"shopware", "oxid": r"oxid",
             "next.js": r"__next_data__|/_next/static", "nuxt": r"__nuxt__|/_nuxt/", "salesforce": r"demandware", "sap": r"hybris|/_ui/"}

def get(url, limit=1_500_000):
    """One GET with our user agent. Returns (status, final_url, text). Never retries a refusal."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xml;q=0.9,*/*;q=0.5", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=CFG["timeout"]) as r:
            raw = r.read(limit)
            if r.headers.get("Content-Encoding") == "gzip" or url.endswith(".gz"):
                try: raw = gzip.decompress(raw)
                except Exception: pass
            return r.status, r.geturl(), raw.decode(r.headers.get_content_charset() or "utf-8", "ignore")
    except urllib.error.HTTPError as e:
        try: body = e.read(200_000).decode("utf-8", "ignore")
        except Exception: body = ""
        return e.code, url, body
    except Exception as e:
        return 0, url, str(e)[:200]

def robots_for(base):
    st, _, txt = get(base + "/robots.txt", 500_000)
    rp = urllib.robotparser.RobotFileParser()
    if st == 200: rp.parse(txt.splitlines())
    elif st in (401, 403): rp.disallow_all = True          # a refused robots.txt: we take it as "no" (cautious; RFC 9309 would allow)
    else: rp.parse([])                                     # no robots.txt = no rules
    sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", txt) if st == 200 else []
    return rp, sitemaps, st

def classify(html):
    """(is_shop, tech_score, platform) from a home page."""
    h = fold(html)
    shop = bool(SHOP_RX.search(h))
    tech = sum(1 for w in TECH if w in h)
    plat = ",".join(k for k, rx in PLATFORMS.items() if re.search(rx, h)) or ""
    return shop, tech, plat

def sitemap_products(base, rp, listed):
    """Product-page URLs from the shop's sitemaps (robots-allowed only): (count, sample urls)."""
    seen, queue, urls = set(), list(listed) or [base + "/sitemap.xml", base + "/sitemap_index.xml"], []
    fetched = 0
    while queue and fetched < 4:
        sm = queue.pop(0)
        if sm in seen or not rp.can_fetch(UA, sm): continue
        seen.add(sm); fetched += 1
        st, _, xml = get(sm, 8_000_000)
        if st != 200 or "<loc>" not in xml: continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
        if "<sitemapindex" in xml:
            kids = sorted(locs, key=lambda u: (0 if PRODUCT_SM.search(u.rsplit("/", 1)[-1]) else 1, len(u)))
            queue = kids[:6] + queue
            continue
        good = [u for u in locs if PRODUCT_SM.search(sm.rsplit("/", 1)[-1]) or (re.search(r"/[^/]*\d[^/]*$", u) and u.count("-") >= 2)]
        urls += good
        if len(urls) >= 3000: break
    step = max(1, len(urls) // 300)                     # an even spread, not just the first (often one category's) addresses
    return len(urls), urls[::step][:300]

# what the shop sells: its product addresses, sorted with the site's own category tree (taxonomy.py), tech brands and
# product words in other languages. A tech shop has at least MIN_SHARE of its sampled products in tech.
TECH_GROUPS = {"tv", "pc", "tel", "game", "bt", "mka", "klima"}
MIN_SHARE, MIN_SAMPLE = 0.40, 20
BRANDS = re.compile(r"\b(samsung|lg|sony|philips|panasonic|bosch|siemens|gorenje|beko|whirlpool|electrolux|aeg|candy|hisense|tcl|xiaomi|redmi|apple|"
                    r"iphone|ipad|macbook|huawei|honor|oppo|realme|motorola|nokia|lenovo|asus|acer|hp|dell|msi|gigabyte|logitech|razer|corsair|kingston|"
                    r"sandisk|seagate|canon|nikon|epson|brother|tefal|rowenta|krups|delonghi|dyson|braun|jbl|marshall|garmin|amd|intel|nvidia|geforce|"
                    r"radeon|tp link|tplink|ubiquiti|playstation|xbox|nintendo|vivax|tesla|fox|hyundai|midea|haier|liebherr|miele|sencor|eta)\b")
FOREIGN = re.compile(r"laptop|notebook|fernseher|televis|telewizor|smartphone|waschmaschine|geschirrsp|kuhlschrank|staubsauger|kopfhorer|monitor|drucker|"
                     r"tastatur|grafikkart|prozessor|mainboard|lodowk|pralk|zmywark|odkurzacz|sluchawk|lavatric|lavastovigli|frigorifer|aspirapolver|"
                     r"lavadora|frigorific|aspirador|lave linge|refrigerateur|aspirateur|mosogep|hutoszekreny|porszivo|frigider|televizor|klimatiz")
_TX = None
def tech_share(urls):
    """(products that could be read, share of them that are tech) from product addresses."""
    global _TX
    if _TX is None:
        import importlib.util
        sp = importlib.util.spec_from_file_location("taxonomy", HERE / "taxonomy.py"); _TX = importlib.util.module_from_spec(sp); sp.loader.exec_module(_TX)
    n = t = 0
    for u in urls:
        p = fold(urllib.parse.unquote(re.sub(r"^https?://[^/]+", "", u)))
        words = re.sub(r"\b\d+\b", " ", re.sub(r"[-_/.+%]+|\b(html?|php|aspx?)\b", " ", p))
        if len(re.findall(r"[a-z]{3,}", words)) < 2: continue        # an address of numbers only says nothing
        n += 1
        if _TX.classify(words, "").split("/")[0] in TECH_GROUPS or BRANDS.search(words) or FOREIGN.search(words): t += 1
    return n, (t / n if n else 0.0)

def productish(u, base):
    """A product address: not the home page, a blog or info page, and a last part with at least two words."""
    path = re.sub(r"^https?://[^/]+", "", u).split("?")[0].rstrip("/")
    if not path or re.search(r"/(blog|news|vesti|kategorij|category|categories|kontakt|contact|about|o-nama|privatnost|privacy|uslovi|terms)\b", path, re.I): return False
    last = path.rsplit("/", 1)[-1]
    return len(re.findall(r"[a-zA-Z]{2,}", last)) >= 2

PAGE_TRIES = 4      # product pages opened per shop at most
def product_score(u):
    """How much an address looks like one product: a model code (letters and digits together) and several words in its last part."""
    last = re.sub(r"\.\w{2,4}$", "", urllib.parse.unquote(re.sub(r"[?#].*$", "", u)).rstrip("/").rsplit("/", 1)[-1])
    w = [x for x in re.split(r"[-_]+", last) if x]
    return min(len(w), 6) + 3 * any(re.search(r"\d", x) and re.search(r"[a-z]", x, re.I) and len(x) >= 4 for x in w)

def check(domain, country, source, rank=None):
    out = {"domain": domain, "country": country, "source": source, "rank": rank, "status": "unreachable", "platform": "", "tech_score": 0,
           "products": 0, "tech_share": None, "sample_url": "", "price_found": False, "codes_found": False, "note": ""}
    base = "https://" + domain
    rp, sitemaps, rst = robots_for(base)
    if rst == 0:
        base = "https://www." + domain if not domain.startswith("www.") else base
        rp, sitemaps, rst = robots_for(base)
        if rst == 0: out["note"] = "no answer"; return out
    if not rp.can_fetch(UA, base + "/"):
        out.update(status="robots_disallow", note="robots.txt does not allow automated visits"); return out
    time.sleep(1)
    st, final, html = get(base + "/")
    if st in (401, 403, 429, 503) or (st == 200 and CHALLENGE.search(html[:20000]) and len(html) < 60000):
        out.update(status="blocked", note=f"home page answered {st}" + (" with a bot check" if CHALLENGE.search(html[:20000]) else "")); return out
    if st != 200: out["note"] = f"home page {st}"; return out
    host = re.sub(r"^https?://([^/]+).*", r"\1", final); base = "https://" + host
    shop, tech, plat = classify(html)
    out.update(platform=plat, tech_score=tech)
    if not shop: out.update(status="not_shop"); return out
    if tech < 4: out.update(status="not_tech"); return out
    time.sleep(1)
    n, sample = sitemap_products(base, rp, sitemaps)
    out["products"] = n
    tn, share = tech_share(sample)
    if tn >= MIN_SAMPLE:
        out["tech_share"] = round(share, 2)
        if share < MIN_SHARE:
            out.update(status="not_tech", note=f"{share:.0%} of {tn} sampled products are tech"); return out
    prods = [u for u in sample if productish(u, base)]
    # the most product-like addresses first (a model code or several words in the last part): one blog or brand page in the
    # sitemap must not decide for the whole shop (Dec 2026: eklik.rs, spektar.rs, tehnokrug.rs and ctshop.rs were judged that way)
    prods.sort(key=lambda u: -product_score(u))
    pages = [u for u in prods if rp.can_fetch(UA, u)]
    if prods and not pages:
        out.update(status="robots_disallow", note="robots.txt does not allow product pages"); return out
    top = pages[:max(4, len(pages) // 2)]; tries = [top[k * len(top) // PAGE_TRIES] for k in range(min(PAGE_TRIES, len(top)))]
    page = tries[0] if tries else ""
    for u in dict.fromkeys(tries):
        time.sleep(1)
        pst, _, phtml = get(u)
        if pst in (401, 403, 429, 503) or (pst == 200 and CHALLENGE.search(phtml[:20000]) and len(phtml) < 60000):
            out.update(status="blocked", sample_url=u, note=f"product page answered {pst}"); return out
        if pst != 200 or not PRODUCT_LD.search(phtml): continue          # a category or blog page: try the next address
        out.update(sample_url=u, price_found=bool(PRICE_RX.search(phtml)), codes_found=bool(CODE_RX.search(phtml)))
        if out["price_found"]: break
    if page and not out["sample_url"]: out["sample_url"] = page
    # shops on WooCommerce or Shopify publish their products as public JSON: readable even when the pages are drawn by JavaScript
    if not out["price_found"]:
        for name, path in (("woocommerce", "/wp-json/wc/store/v1/products?per_page=5"), ("shopify", "/products.json?limit=5")):
            if name not in plat or not rp.can_fetch(UA, base + path): continue
            time.sleep(1); ast, _, body = get(base + path)
            if ast == 200 and re.search(r'"prices?"\s*:', body): out.update(api=name, price_found=True); break
    if out["tech_share"] is None:                  # what it sells could not be read from its products: never "ready"
        out.update(status="needs_work", note="no product sitemap" if not n else "products could not be identified from their addresses")
    elif out["price_found"] and (n >= CFG["min_products"] or out.get("api")):
        out["status"] = "ready"
        if out.pop("api", None): out["note"] = "public product API"
    else:
        out["status"] = "needs_work"
        out["note"] = "price only after JavaScript" if page and not out["price_found"] else "few products in sitemap"
    out.pop("api", None)
    return out

# ---------------------------------------------------------------- candidates
def tranco(top):
    """[(rank, domain)] from the latest Tranco list (public, CC BY), European country domains only."""
    req = urllib.request.Request("https://tranco-list.eu/top-1m.csv.zip", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r: z = zipfile.ZipFile(io.BytesIO(r.read()))
    out = []
    with z.open(z.namelist()[0]) as f:
        for line in io.TextIOWrapper(f, "utf-8"):
            rk, d = line.strip().split(",", 1)
            if int(rk) > top: break
            tld = d.rsplit(".", 1)[-1]
            if tld in TLD or d.endswith(".co.uk") or d.endswith(".com.hr") or d.endswith(".co.rs") or d.endswith(".in.rs"): out.append((int(rk), d))
    return out

def excluded():
    """Domains that are not tech retailers although they sell some tech (phone operators, news, rentals …): shop_scout_exclude.txt."""
    f = HERE / "shop_scout_exclude.txt"
    if not f.exists(): return set()
    return {re.sub(r"^https?://|/.*$|^www\.", "", l.split("#", 1)[0].strip().lower()) for l in f.read_text(encoding="utf-8").splitlines() if l.split("#", 1)[0].strip()}

def seeds():
    out = []
    f = HERE / "shop_scout_seeds.txt"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line: continue
            parts = line.split()
            d = re.sub(r"^https?://", "", parts[0]).strip("/").lower()
            cc = parts[1].upper() if len(parts) > 1 else TLD.get(d.rsplit(".", 1)[-1], "")
            out.append((d, cc))
    return out

def suggested(db, log=print):
    """Shops visitors proposed on "Proveri link" (table feedback, kind = shop): [(domain, country)]. Only plain public domain names."""
    if not db.enabled(): return []
    try: rows = db.select("feedback", "select=store&kind=eq.shop")
    except Exception as e: log("reading suggested shops failed:", e); return []
    ds = {re.sub(r"^www\.", "", (r.get("store") or "").strip().lower()) for r in rows}
    return sorted((d, TLD.get(d.rsplit(".", 1)[-1], "")) for d in ds if re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", d))

def known_hosts():
    """Shops already on the site (Serbian stores and the shops abroad), read from the site itself."""
    hosts = set()
    for u in ("https://cene.babl.cc/share/lk/meta.json", "https://cene.babl.cc/share/lk-ab/meta.json"):
        st, _, t = get(u)
        if st == 200:
            try: hosts |= {h.replace("www.", "") for h in json.loads(t).get("hosts", [])}
            except Exception: pass
    return hosts

def plan(prev, today, log, extra=()):
    """The domains to visit this run, Serbia and the region first, within max_domains."""
    def due(d):
        p = prev.get(d)
        if not p: return True
        days = RECHECK.get(p.get("status"), 30)
        return (today - dt.date.fromisoformat(p["last_checked"])).days >= days
    cands, seen = [], set()
    for d, cc in list(seeds()) + list(extra):
        if d not in seen: seen.add(d); cands.append((0, d, cc or "", "seed", None))
    try:
        tr = tranco(CFG["tranco_top"]); log(f"tranco: {len(tr)} European country domains in the top {CFG['tranco_top']:,}")
    except Exception as e:
        tr = []; log(f"tranco list failed: {e!r}")
    for rk, d in tr:
        if d in seen: continue
        seen.add(d); tld = d.rsplit(".", 1)[-1]; cc = TLD.get(tld, "GB" if d.endswith(".uk") else "")
        cands.append((1 if tld in REGION else 2, d, cc, "tranco", rk))
    for d, p in prev.items():                       # earlier finds that are due again, even if they left the lists
        if d not in seen: seen.add(d); cands.append((1 if p.get("country") in REGION.values() else 2, d, p.get("country") or "", p.get("source") or "seed", p.get("rank")))
    skip = excluded()
    cands = [c for c in cands if due(c[1]) and c[1].replace("www.", "") not in skip]
    cands.sort(key=lambda c: (c[0], c[4] or 0))
    return cands[:CFG["max_domains"]]

# ---------------------------------------------------------------- run
def main():
    t0 = time.time(); today = dt.date.today(); log = lambda *a: print(*a, flush=True)
    sys.path.insert(0, str(HERE)); import db
    prev = {}
    if db.enabled():
        try: prev = {r["domain"]: r for r in db.select("shop_scout", "select=domain,country,source,rank,status,first_seen,status_since,last_checked")}
        except Exception as e: log("reading shop_scout failed:", e)
    known = known_hosts(); log(f"{len(known)} shops already on the site, {len(prev)} in the scout table")
    todo = plan(prev, today, log, suggested(db, log)); log(f"checking {len(todo)} domains")
    rows, deadline = [], t0 + CFG["max_minutes"] * 60
    with ThreadPoolExecutor(CFG["threads"]) as ex:
        futs = {}
        for c in todo:
            futs[ex.submit(check, c[1], c[2], c[3], c[4])] = c
        for i, f in enumerate(as_completed(futs)):
            try: r = f.result()
            except Exception as e: c = futs[f]; r = {"domain": c[1], "country": c[2], "source": c[3], "rank": c[4], "status": "unreachable", "note": repr(e)[:200]}
            p = prev.get(r["domain"], {})
            r["known"] = r["domain"].replace("www.", "") in known
            r["first_seen"] = p.get("first_seen") or today.isoformat()
            r["status_since"] = p.get("status_since") if p.get("status") == r["status"] and p.get("status_since") else today.isoformat()
            r["last_checked"] = today.isoformat()
            rows.append(r)
            if (i + 1) % 250 == 0: log(f"{i + 1}/{len(todo)} checked")
            if time.time() > deadline:
                log("time limit reached – the rest waits for next week"); ex.shutdown(wait=False, cancel_futures=True); break
    if db.enabled() and rows:
        for k in range(0, len(rows), 500): db.upsert("shop_scout", rows[k:k + 500], ["domain"])
    cnt = {}
    for r in rows: cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    new = sorted([r for r in rows if r["status"] in ("ready", "needs_work") and (r.get("tech_share") or 0) >= MIN_SHARE and not r["known"] and r["status_since"] == today.isoformat()],
                 key=lambda r: (r["status"] != "ready", r["country"] not in REGION.values(), r["country"], -(r["products"] or 0)))
    log("statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(cnt.items())) + f"; new candidates {len(new)}")
    with open(HERE / "shop_scout.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["domain", "country", "status", "tech_share", "platform", "products", "price_found", "codes_found", "tech_score", "sample_url", "note", "source", "rank", "known"], extrasaction="ignore")
        w.writeheader(); w.writerows(sorted(rows, key=lambda r: (r["status"], r["country"] or "", r["domain"])))
    md = [f"## Shop scout {today}", "", "| status | shops |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(cnt.items())] + ["",
          f"### New candidates ({len(new)})", "", "| shop | country | status | products in sitemap | price in HTML | EAN/MPN | platform | note |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['domain']} | {r['country']} | {r['status']} | {r['products']} | {'yes' if r['price_found'] else 'no'} | {'yes' if r['codes_found'] else 'no'} | {r['platform']} | {r['note']} |" for r in new[:300]]
    if os.environ.get("GITHUB_STEP_SUMMARY"): Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("\n".join(md), encoding="utf-8")
    send_mail(db, today, cnt, new, log)

def send_mail(db, today, cnt, new, log):
    if not (db.enabled() and db.BREVO_KEY): log("e-mail: BREVO_API_KEY not set – skipped"); return
    senders = [s for s in db._brevo("GET", "senders").get("senders", []) if s.get("active")]
    if not senders: log("e-mail: no active Brevo sender"); return
    to = os.environ.get("REPORT_EMAIL") or senders[0]["email"]
    e = db._esc
    rows = "".join(f'<tr><td style="padding:4px 8px"><a href="https://{e(r["domain"])}">{e(r["domain"])}</a></td><td>{e(r["country"])}</td><td><b style="color:{"#16a34a" if r["status"] == "ready" else "#b45309"}">'
                   f'{"spremno" if r["status"] == "ready" else "treba rada"}</b></td><td style="text-align:right">{round((r.get("tech_share") or 0) * 100)}%</td><td style="text-align:right">{r["products"]}</td><td>{"da" if r["price_found"] else "ne"}</td><td>{"da" if r["codes_found"] else "ne"}</td>'
                   f'<td>{e(r["platform"])}</td><td style="color:#6b7280">{e(r["note"])}</td></tr>' for r in new[:150])
    summary = ", ".join(f"{k}: {v}" for k, v in sorted(cnt.items()))
    html = (f'<div style="font:14px/1.45 Arial;max-width:900px"><p style="font:700 20px Arial;margin:0">babl <span style="color:#16a34a">cene</span> · nove prodavnice tehnike</p>'
            f'<p>Ove nedelje proverene prodavnice: {e(summary)}.</p>'
            + (f'<p><b>{len(new)} novih prodavnica tehnike koje dozvoljavaju čitanje</b> („spremno“ = mapa sajta sa proizvodima i cena u HTML-u; „treba rada“ = dozvoljeno, ali bez mape proizvoda ili sa cenom tek posle JavaScript-a).</p>'
               '<table style="border-collapse:collapse;font-size:13px"><tr style="text-align:left;color:#6b7280"><th style="padding:4px 8px">prodavnica</th><th>zemlja</th><th>stanje</th><th>tehnika</th><th>proizvoda u mapi</th><th>cena u HTML</th><th>EAN/MPN</th><th>platforma</th><th>napomena</th></tr>'
               + rows + "</table>" if new else "<p>Nema novih prodavnica ove nedelje.</p>")
            + '<p style="font-size:12px;color:#9ca3af">Proverava se samo ono što prodavnica dozvoljava (robots.txt); prodavnice koje odbiju posetu se ne zaobilaze. Cela lista: tabela shop_scout u Supabase-u i shop_scout.csv u GitHub Actions.</p></div>')
    db._brevo("POST", "smtp/email", {"sender": {"name": "babl cene", "email": senders[0]["email"]}, "to": [{"email": to}],
                                     "subject": f"babl cene · nove prodavnice tehnike ({len(new)}) · {today}", "htmlContent": f"<html><body>{html}</body></html>"})
    log(f"e-mail sent ({len(new)} new candidates)")

if __name__ == "__main__":
    main()
