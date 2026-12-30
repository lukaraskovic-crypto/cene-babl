"""
Prices of the same product outside Serbia (Dec 2026).

For every product we sell that has a real model code, find the same model abroad and estimate what it would cost delivered to
Serbia: shop price + delivery + 10 % customs duty (over 50 EUR) + 20 % VAT + Pošta fees. The estimate is deliberately cautious
(foreign VAT is not deducted, although an export invoice or a tax-free refund can remove it).
"Ruke u vis" = the cheapest delivered estimate is at least 20 % below the lowest Serbian price.

Two ways to find a product in a shop:
  • kind "shop" – the shop's own search page (allowed by its robots.txt), then the product page's JSON-LD;
  • kind "map"  – the shop's sitemap (listed in robots.txt): every product address is matched against our model codes locally,
                  and only the matching product pages are opened. This finds every article of ours the shop has, without searching.
eBay is read through its official Browse API (only when EBAY_CLIENT_ID / EBAY_CLIENT_SECRET are set).

Rules: only addresses each site's robots.txt allows, 2–7 s between requests per site. A site that answers with a bot check, 403 or
429 is skipped or stopped for that run – never worked around. Sites that refuse GitHub's servers are removed from SOURCES.

    python bf_watch.py --only abroad      # the parallel job (reads state/abroad_terms.json, writes runs/<date>/abroad_new.json)
    abroad_probe.json (repo root)          # candidate shops to test from GitHub's servers; the job logs one line per shop
"""
import json, re, os, time, random, asyncio, datetime as dt, urllib.request, urllib.parse, base64
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
STATE = HERE / "state"
TODAY = dt.datetime.now(ZoneInfo("Europe/Belgrade")).date().isoformat()
try: CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
except Exception: CFG = {}

EUR_RSD = float(CFG.get("eur_rsd", 117.2))           # NBS middle rate is held almost flat; config can override
RUKE = float(CFG.get("abroad_ruke", 0.20))           # "Ruke u vis" when the delivered estimate is this much below the Serbian price
MIN_RSD = int(CFG.get("abroad_min_price", 5000))     # cheaper products are not worth importing
RECHECK_FOUND, RECHECK_NONE = int(CFG.get("abroad_recheck_days", 7)), int(CFG.get("abroad_recheck_none_days", 14))
MAX_TERMS = int(CFG.get("abroad_max_terms", 60000))   # search shops work through it in order within their time limit; sitemap shops match all of it
SHARDS = 32

# zone: reg = region (Serbia's neighbours), glob = other countries, web = online shops that ship to Serbia.
# Only shops that answer GitHub's servers stay here (checked on the run of 11 Dec 2026).
SOURCES = [
    # Serbia's neighbours – sitemap shops (probe of 12 Dec 2026: reachable from GitHub, sitemap allowed, product pages priced)
    dict(id="hgs", zone="reg", cc="HR", site="hgspot.hr", kind="map", base="https://www.hgspot.hr", cur="EUR", ship=15),
    dict(id="mik", zone="reg", cc="HR", site="mikronis.hr", kind="map", base="https://www.mikronis.hr", cur="EUR", ship=15),
    dict(id="lnk", zone="reg", cc="HR", site="links.hr", kind="map", base="https://www.links.hr", cur="EUR", ship=15),
    dict(id="aqu", zone="reg", cc="HU", site="aqua.hu", kind="map", base="https://www.aqua.hu", cur="HUF", ship=15),
    dict(id="ipn", zone="reg", cc="HU", site="ipon.hu", kind="map", base="https://www.ipon.hu", cur="HUF", ship=15),
    dict(id="pcx", zone="reg", cc="HU", site="pcx.hu", kind="map", base="https://www.pcx.hu", cur="HUF", ship=15),
    dict(id="itg", zone="reg", cc="RO", site="itgalaxy.ro", kind="map", base="https://www.itgalaxy.ro", cur="RON", ship=15),
    dict(id="bgj", zone="reg", cc="BG", site="jarcomputers.com", kind="map", base="https://www.jarcomputers.com", cur="EUR", ship=15),
    dict(id="bgt", zone="reg", cc="BG", site="technomarket.bg", kind="map", base="https://www.technomarket.bg", cur="EUR", ship=15),
    dict(id="stc", zone="reg", cc="MK", site="setec.mk", kind="map", base="https://www.setec.mk", cur="MKD", ship=15),
    dict(id="me", zone="reg", cc="ME", site="tehnoplus.me", kind="map", base="https://tehnoplus.me", cur="EUR", ship=15),
    dict(id="tsb", zone="reg", cc="BA", site="technoshop.ba", kind="map", base="https://www.technoshop.ba", cur="BAM", ship=15),
    dict(id="gjr", zone="reg", cc="AL", site="gjirafa50.com", kind="map", base="https://www.gjirafa50.com", cur="EUR", ship=15),
    # shop scout finds, probe of 15 Dec 2026 from GitHub: sitemap allowed, our models in it, product pages priced
    dict(id="dmd", zone="reg", cc="BA", site="domod.ba", kind="map", base="https://domod.ba", cur="BAM", ship=15),
    dict(id="emb", zone="reg", cc="HU", site="elektromarkabolt.hu", kind="map", base="https://www.elektromarkabolt.hu", cur="HUF", ship=15),
    dict(id="a2t", zone="reg", cc="RO", site="a2t.ro", kind="map", base="https://www.a2t.ro", cur="RON", ship=15),
    dict(id="f64", zone="reg", cc="RO", site="f64.ro", kind="map", base="https://www.f64.ro", cur="RON", ship=15),
    dict(id="pch", zone="reg", cc="RO", site="pchouse.ro", kind="map", base="https://www.pchouse.ro", cur="RON", ship=15),
    dict(id="knz", zone="reg", cc="SI", site="konzolko.si", kind="map", base="https://www.konzolko.si", cur="EUR", ship=15),
    # probe of 24 Dec 2026: 452 of our models at datacom (4 of 4 pages priced), 104 at preciz (2 of 4)
    dict(id="dtc", zone="reg", cc="BG", site="datacom.bg", kind="map", base="https://shop.datacom.bg", cur="EUR", ship=15),
    dict(id="prc", zone="reg", cc="HU", site="preciz.hu", kind="map", base="https://www.preciz.hu", cur="HUF", ship=15),
    # shop scout finds of 21 and 28 Dec 2026, probe of 30 Dec from GitHub (test run #19): 39–2,106 of our models each, 2–4 of 4 product pages priced
    dict(id="dst", zone="reg", cc="BA", site="dstore.ba", kind="map", base="https://dstore.ba", cur="BAM", ship=15),
    dict(id="eku", zone="reg", cc="BA", site="ekutak.ba", kind="map", base="https://ekutak.ba", cur="BAM", ship=15),
    dict(id="inf", zone="reg", cc="BA", site="infocom.ba", kind="map", base="https://infocom.ba", cur="BAM", ship=15),
    dict(id="omg", zone="reg", cc="BA", site="omegashop.ba", kind="map", base="https://omegashop.ba", cur="BAM", ship=15),
    dict(id="prm", zone="reg", cc="BA", site="procomp.ba", kind="map", base="https://procomp.ba", cur="BAM", ship=15),
    dict(id="slt", zone="reg", cc="BA", site="slot.ba", kind="map", base="https://slot.ba", cur="BAM", ship=15),
    dict(id="tmb", zone="reg", cc="BG", site="timobile.bg", kind="map", base="https://timobile.bg", cur="EUR", ship=15),
    dict(id="tfh", zone="reg", cc="HR", site="tefal.com.hr", kind="map", base="https://tefal.com.hr", cur="EUR", ship=15),
    dict(id="v22", zone="reg", cc="HU", site="220volt.hu", kind="map", base="https://220volt.hu", cur="HUF", ship=15),
    dict(id="bsm", zone="reg", cc="HU", site="bsmarkabolt.hu", kind="map", base="https://bsmarkabolt.hu", cur="HUF", ship=15),
    dict(id="mkb", zone="reg", cc="HU", site="markabolt.hu", kind="map", base="https://markabolt.hu", cur="HUF", ship=15),
    dict(id="dps", zone="reg", cc="HU", site="depostore.hu", kind="map", base="https://depostore.hu", cur="HUF", ship=15),
    dict(id="dtk", zone="reg", cc="ME", site="datika.me", kind="map", base="https://datika.me", cur="EUR", ship=15),
    dict(id="ann", zone="reg", cc="SI", site="anni.si", kind="map", base="https://anni.si", cur="EUR", ship=15),
    dict(id="pla", zone="glob", cc="CZ", site="planeo.cz", kind="map", base="https://planeo.cz", cur="CZK", ship=25),
    # the biggest EU countries
    dict(id="de", zone="glob", cc="DE", site="alternate.de", kind="map", base="https://www.alternate.de", cur="EUR", ship=25),
    dict(id="csk", zone="glob", cc="DE", site="caseking.de", kind="map", base="https://www.caseking.de", cur="EUR", ship=25),
    dict(id="fre", zone="glob", cc="FR", site="electrodepot.fr", kind="map", base="https://www.electrodepot.fr", cur="EUR", ship=25),
    dict(id="ite", zone="glob", cc="IT", site="euronics.it", kind="map", base="https://www.euronics.it", cur="EUR", ship=25),
    dict(id="esn", zone="glob", cc="ES", site="neobyte.es", kind="map", base="https://www.neobyte.es", cur="EUR", ship=25),
    dict(id="pln", zone="glob", cc="PL", site="neonet.pl", kind="map", base="https://www.neonet.pl", cur="PLN", ship=25),
    dict(id="plm", zone="glob", cc="PL", site="mediamarkt.pl", kind="map", base="https://www.mediamarkt.pl", cur="PLN", ship=25),
    dict(id="plr", zone="glob", cc="PL", site="morele.net", kind="map", base="https://www.morele.net", cur="PLN", ship=25),
    # search-page shops that work from GitHub
    dict(id="nl", zone="glob", cc="NL", site="alternate.nl", kind="shop", base="https://www.alternate.nl", search="/listing.xhtml?q={q}", cur="EUR", ship=25),
    dict(id="be", zone="glob", cc="BE", site="alternate.be", kind="shop", base="https://www.alternate.be", search="/listing.xhtml?q={q}", cur="EUR", ship=25),
]
# Probe of 12 Dec 2026 (121 shops from GitHub's servers), left out: 403/511/429 or no connection – emag.hu/.ro/.bg, alza.hu, edigital.hu,
# altex, cel, pcgarage, flanco, evomag, technopolis.bg, ardes, plesio, anhoch, ddstore.mk, cyberport, conrad, euronics.de, proshop,
# computeruniverse, galaxus, idealo (all), fnac, darty, boulanger, pccomponentes, worten, el corte ingles, eprice, trovaprezzi, yeppon,
# x-kom, komputronik, media expert; product pages 403: mediamarkt.de/.hu/.es, saturn, mediaworld, euro.com.pl, ebay.de;
# sitemaps without our codes in the addresses: ldlc, rueducommerce, otto, topachat, cdiscount, materiel.net, ceneo, amazon.de,
# aliexpress, temu; pages without a readable price: ekupi.hr/.ba/.me, elipso.hr, tehnomax.me, bestbyte.hu, expert.de,
# unieuro.it, ozone.bg. Amazon, eBay and AliExpress have official APIs (accounts needed) – eBay's is wired below.
# Probe of 15 Dec 2026, left out: smartdiszkont.hu, notebook.hu, interlink.ro, yzzy.ro (product pages without a readable price);
# powerlaptop.ro (laptop spare parts – our model codes appear on batteries and screens, not the laptops).
# Probe of 24 Dec 2026, left out: frigo.hr, technika.bg (298 and 149 of our models, but no readable price on the product pages);
# mstore.hu, tokgalaxis.hu, tefal.ro, rowenta.ro (only 3–11 of our models each).
# Probe of 30 Dec 2026, left out: min.ba, elipso.hr, konzolkiraly.hu, emeielektro.al, gamer.shop.hu, istyle.bg/.hr/.ro, klimakoncept.hr,
# megamobil.mk, klap.ro, hop.bg, techworld.hu, platinumshop.hu, prcooling.hu, protemio.hr/.hu, tesztplussz.hu, notebook.hu, expertcompany.ro,
# seria9.ro, mobiup.ro, mobishop.ba, citytel.bg (no readable price on the product pages, or none of our models priced); biro.si, grx.hu,
# laptophardware.hu, iqmobile.ba, pcarena.hu, ledikom.mk, fonezone.me (1 of 4 pages priced); dyson.hu, dyson.com.ro, heilmann.hu, contakt.ro,
# komphone.hu, piesata.ro, prestigecharge.ro (0–18 of our models); speedshop.hu, tok-shop.hu, tok-store.hu, firstphone.hu, ikiegeszitok.hu,
# pisen.ba (phone cases and accessories – our model codes match the case, not the phone).
# Removed after the run of 11 Dec 2026 – they refuse GitHub's servers (bot check, 403 or every request failing), never worked around:
# jeftinije.hr, ceneje.si, idealno.ba, anhoch.com, skroutz.gr, arukereso.hu, compari.ro, pazaruvaj.com, mimovrste.com, mediamarkt.de,
# e-tec.at, otto.de, brack.ch (connection refused), alternate.de (blocked after 87 searches); hartlauer.at and shpresa.al matched nothing.
EBAY_MARKETS = [("EBAY_DE", "ebay.de"), ("EBAY_IT", "ebay.it"), ("EBAY_US", "ebay.com")]
SRC = {s["id"]: s for s in SOURCES}
SRC.update({m.lower(): dict(id=m.lower(), zone="web", cc="", site=d, kind="ebay", ship=25) for m, d in EBAY_MARKETS})
COUNTRY = {"sr": {"HR": "Hrvatska", "SI": "Slovenija", "BA": "Bosna i Hercegovina", "ME": "Crna Gora", "MK": "Severna Makedonija", "GR": "Grčka", "AT": "Austrija", "AL": "Albanija", "CH": "Švajcarska", "NL": "Holandija", "BE": "Belgija",
                  "HU": "Mađarska", "RO": "Rumunija", "BG": "Bugarska", "DE": "Nemačka", "IT": "Italija", "US": "SAD", "GB": "V. Britanija", "CN": "Kina", "FR": "Francuska", "ES": "Španija", "PL": "Poljska", "CZ": "Češka"},
           "en": {"HR": "Croatia", "SI": "Slovenia", "BA": "Bosnia and Herzegovina", "ME": "Montenegro", "MK": "North Macedonia", "GR": "Greece", "AT": "Austria", "AL": "Albania", "CH": "Switzerland", "NL": "Netherlands", "BE": "Belgium",
                  "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria", "DE": "Germany", "IT": "Italy", "US": "USA", "GB": "UK", "CN": "China", "FR": "France", "ES": "Spain", "PL": "Poland", "CZ": "Czechia"}}
# EUR per unit of foreign currency is fetched from the ECB (frankfurter.app) in the job; these are only fallbacks
FX_FALLBACK = {"EUR": 1.0, "BAM": 1.95583, "BGN": 1.95583, "HUF": 395.0, "RON": 5.05, "MKD": 61.5, "USD": 1.10, "GBP": 0.85, "CHF": 0.94, "ALL": 98.0, "SEK": 11.2, "NOK": 11.7, "DKK": 7.46, "CZK": 25.0, "PLN": 4.25}


def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def sload(name, default=None):
    try: return json.loads((STATE / name).read_text(encoding="utf-8"))
    except Exception: return default
def ssave(name, data):
    STATE.mkdir(exist_ok=True); (STATE / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
def age_days(d):
    try: return (dt.date.fromisoformat(TODAY) - dt.date.fromisoformat(d)).days
    except Exception: return 999


# ------------------------------------------------------------------ matching (the same rule runs in the browser: JS_MATCH)
FOR = re.compile(r"\b(f[üu]r|for|pour|per|para|voor|compatible|kompatibel|passend|odgovara|kompatibilan)\b", re.I)
ACC = re.compile(r"zubeh[öo]r|ersatz|r[üu]hrbesen|halterung|wandhalter|h[üu]lle|schutzfolie|panzerglas|fernbedienung|accessor|spare part|replacement|cover\b|case\b|sleeve|\bbag\b|\bmount\b|bracket|charger|ladeger|akku\b|battery|toner|cartridge|patrone|filter\b|futrol|maska\b|torbica|nosa[čc]|dr[žz]a[čc]|za[šs]titn|folij|punja[čc]|daljinsk|rezervn|\bpart\b|\bteil\b", re.I)
def is_accessory(title, code):
    if ACC.search(title or ""): return True
    m = FOR.search(title or "")
    return bool(m and m.start() > 0 and title_has(title[m.start():], code) and not title_has(title[:m.start()], code))
USED = re.compile(r"outlet|refurb|resigil|rabljen|polovn|b-roba|second[- ]hand|gebraucht|generalüberholt|reconditionn|używan|powystaw|ricondizionat|usato|\bdemo\b|ex-display|open box|bontatlan|felújított|втора употреба", re.I)
GENERIC_CODE = re.compile(r"^\d+(VA|W|BTU|MAH|HZ|L|GB|TB)\w*$|^\d+[A-Z]{3,}$|^(SSD|HDD|USB|DDR\d?|LED|LCD|RTX|GTX|CPU|RAM|WIFI|TYPE|PORT|HDMI|CL)\d{1,4}[A-Z]?$")
EXTRA_ACC = re.compile(r"adapter|adaptér|cutter|címkevágó|vágó|kabel|cable|câble|kábel|tinta|\bink\b|ersatzteil|nastavak|dongle", re.I)
VARIANT = re.compile(r"\b(pro|ultra|plus|max|mini|lite)\b")
CAP = re.compile(r"(\d+(?:[.,]\d+)?)\s?(tb|gb)\b", re.I)
def _cap(t):
    v = [float(a.replace(",", ".")) * (1024 if u.lower() == "tb" else 1) for a, u in CAP.findall(t or "")]
    return max(v) if v else None
def same_product(our_name, brand, title, code):
    """Is the foreign listing really the product we sell? Code match is not enough: 6 TB vs 2 TB of the same HDD line, an outlet
    piece, a cutter "for TJ-4020TN", an ASUS screen for the spec text "10-point" (all seen 12 Dec 2026)."""
    if not title or GENERIC_CODE.match(code or ""): return False
    if is_accessory(title, code) and not ACC.search(our_name or ""): return False
    if EXTRA_ACC.search(title) and not EXTRA_ACC.search(our_name or ""): return False
    if USED.search(title): return False
    b = nz(brand)
    if len(b) >= 2 and b not in nz(title) and b not in {"ostalo", "other"}: return False
    va, vf = VARIANT.findall((our_name or "").lower()), VARIANT.findall(title.lower())
    if set(va) != set(vf) and (va or vf): return False          # Matrix10 Ultra ≠ Matrix10 Pro, Galaxy S25 ≠ S25+ Ultra
    a, f = _cap(our_name), _cap(title)
    if a and f and a != f: return False
    return True
def nz(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())
def code_ok(k, c):
    """k: a normalised token from a foreign title, c: our normalised model code. Same model = equal, or the same code with a
    short letters-only region/colour suffix (QE55Q60DAUXXH ~ QE55Q60DATXXH). HR3781/20 ≠ HR3781/10."""
    if not k or not c: return False
    if k == c: return True
    n = 0
    while n < min(len(k), len(c)) and k[n] == c[n]: n += 1
    if n == len(c) and re.fullmatch(r"[a-z]{1,5}", k[n:]): return True
    return n >= 8 and n >= len(c) - 4 and n >= len(k) - 5 and re.fullmatch(r"[a-z]*", k[n:]) is not None and re.fullmatch(r"[a-z]*", c[n:]) is not None
def title_has(title, code):
    c = nz(code); toks = [nz(t) for t in re.split(r"[\s,;()\[\]|_]+", title or "") if nz(t)]
    for i, t in enumerate(toks):
        for k in (t, t + (toks[i + 1] if i + 1 < len(toks) else "")):
            if code_ok(k, c): return True
    return False

# ------------------------------------------------------------------ products without a model code: brand + model words + translated type
# About 45 % of listings over 5,000 din carry no code of 6+ characters ("HISENSE 50E7S", "Gorenje VCE 08 G6AEGO", "Beko TKM 8961 B").
# They are matched by brand + every model word (a word with a digit), in the address AND the foreign title, and – when our
# name says what the product is – by that product type in the shop's language (usisivač = Staubsauger = porszívó = odkurzacz …).
TYPES = {   # Serbian stems → the same product in the languages of the shops abroad (stems, lower case, accents stripped)
    "tv": (["televizor", "tv ", "smart tv", "oled", "qled"], ["tv", "televizor", "televisor", "televisione", "fernseher", "televizio", "telewizor", "televiseur", "телевизор", "televizori"]),
    "frizider": (["frizider", "hladnjak", "kombinovani"], ["frizider", "hladnjak", "fridge", "refrigerator", "kuhlschrank", "kuhl-gefrier", "huto", "lodowk", "frigorifero", "frigorifico", "refrigerateur", "хладилник", "фрижидер"]),
    "ves": (["masina za pranje vesa", "perilica rublja", "ves masina"], ["perilica rublja", "washing machine", "waschmaschine", "mosogep", "pralka", "lavatrice", "lavadora", "lave-linge", "перална", "машина за перење", "masina za pranje vesa"]),
    "sudovi": (["sudomasina", "masina za pranje sudova", "perilica posuda"], ["perilica posuda", "dishwasher", "geschirrspul", "mosogatogep", "zmywark", "lavastoviglie", "lavavajillas", "lave-vaisselle", "съдомиялна", "машина за садови", "sudomasina", "masina za pranje sudova"]),
    "usisivac": (["usisivac", "usisavac"], ["usisivac", "usisavac", "vacuum", "staubsauger", "saugroboter", "porszivo", "odkurzacz", "aspirapolvere", "aspirador", "aspirateur", "прахосмукачка", "правосмукалка", "fshes"]),
    "laptop": (["laptop", "notebook", "prenosni racunar"], ["laptop", "notebook", "portatil", "portatile", "ordinateur portable", "лаптоп", "prijenosno racunalo", "prenosni racunar"]),
    "monitor": (["monitor"], ["monitor", "moniteur", "монитор", "monitorius"]),
    "telefon": (["mobilni", "telefon", "smartphone", "galaxy", "iphone"], ["smartphone", "telefon", "telefono", "telephone", "смартфон", "мобилен", "mobitel", "galaxy", "iphone"]),
    "slusalice": (["slusalice", "bubice"], ["slusalice", "headphone", "earbud", "kopfhorer", "fulhallgato", "sluchawk", "cuffie", "auricular", "ecouteur", "casque", "слушалки", "kufje"]),
    "kafa": (["aparat za kafu", "espreso", "espresso", "kafemat"], ["coffee", "kaffee", "kave", "ekspres", "caffe", "cafetera", "cafe", "кафемашина", "aparat za kavu", "espresso", "espreso", "kafe"]),
    "toster": (["toster"], ["toster", "toaster", "kenyerpirito", "tostapane", "tostadora", "grille-pain", "тостер"]),
    "bojler": (["bojler"], ["bojler", "water heater", "warmwasser", "speicher", "vizmelegito", "scaldabagno", "termo electrico", "chauffe-eau", "бойлер"]),
    "klima": (["klima", "inverter klima"], ["klima", "klimauredaj", "air conditioner", "klimagerat", "klimatyzator", "condizionatore", "aire acondicionado", "climatiseur", "климатик", "klime"]),
    "rerna": (["rerna", "pecnica"], ["rerna", "pecnica", "oven", "backofen", "suto", "piekarnik", "forno", "horno", "four", "фурна"]),
    "sporet": (["sporet", "stednjak"], ["sporet", "stednjak", "cooker", "herd", "tuzhely", "kuchenka", "cucina", "cocina", "cuisiniere", "печка", "шпорет"]),
    "pegla": (["pegla", "parna stanica"], ["pegla", "glacalo", "iron", "bugeleisen", "dampfbugel", "vasalo", "zelazko", "ferro", "plancha", "fer a repasser", "ютия", "пегла"]),
    "fen": (["fen za kosu", "fen "], ["fen", "susilo za kosu", "hair dryer", "haartrockner", "hajszarito", "suszarka", "asciugacapelli", "secador", "seche-cheveux", "сешоар"]),
    "stampac": (["stampac", "printer"], ["stampac", "pisac", "printer", "drucker", "nyomtato", "drukark", "stampante", "impresora", "imprimante", "принтер"]),
    "ruter": (["ruter", "router"], ["ruter", "router", "routeur", "рутер", "usmjernik"]),
    "sat": (["pametni sat", "smart watch", "smartwatch"], ["smartwatch", "smart watch", "pametni sat", "okosora", "zegarek", "orologio", "reloj", "montre", "часовник", "sat"]),
}
NOT_MAKERS = {"cpu", "gpu", "lan", "ram", "ssd", "hdd", "usb", "pc", "tv", "led", "lcd", "wifi", "mis", "set", "kabl", "adapter", "punjac", "baterija", "toner", "nosac", "presa", "ventilator", "racunar", "laptop", "monitor", "tastatura", "slusalice", "maska", "torba", "smart", "mini", "pro", "nova", "novi", "black", "white", "gaming"}
def _plain(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("đ", "dj"))
    return "".join(c for c in s if not unicodedata.combining(c))
def product_type(name):
    t = " " + _plain(name) + " "
    for k, (sr, _) in TYPES.items():
        if any(w in t for w in sr): return k
    return None
def model_words(name):
    """The words that name the model: those with a digit (2+ characters), without pure sizes like 256gb or 1100w."""
    t = re.sub(r"\b\d+([.,]\d+)?\s?(gb|tb|mb|w|l|kg|g|cm|mm|m2|m3/h|m3h|mah|hz|ghz|kw|v|inca|inch|in|soljica|sol|kom|l/min|db|bar|ml|mp|mbps|gbps|rpm|cd/m2|nm)\b", " ", _plain(name))
    t = re.sub(r'\b\d+(\.\d+)?("|\'\'|”)', " ", t)
    toks = [nz(w) for w in re.split(r"[\s,;()\[\]|_/+]+", t)]
    toks = [w for w in toks if w]
    merged, i = [], 0
    while i < len(toks):      # "TKM 8961" → tkm8961, "VCE 08" → vce08: a short series name before its number is part of the model
        if i + 1 < len(toks) and re.fullmatch(r"[a-z]{1,4}", toks[i]) and re.fullmatch(r"\d{2,5}", toks[i + 1]): merged.append(toks[i] + toks[i + 1]); i += 2
        else: merged.append(toks[i]); i += 1
    toks = merged
    out = [w for w in toks if len(w) >= 2 and any(c.isdigit() for c in w) and w not in ("4k", "8k", "5g", "4g", "3d", "2k")]
    return list(dict.fromkeys(out))
def name_key(name, brand):
    b, mw = nz(brand), model_words(name)
    strong = [w for w in mw if re.search(r"[a-z]", w) and re.search(r"\d", w) and len(w) >= 3]
    if len(b) < 2 or not (strong or len([w for w in mw if len(w) >= 3]) >= 2): return None
    return "N:" + b + ":" + "-".join(sorted(mw))
def _tokset(text):
    toks = [nz(w) for w in re.split(r"[^0-9A-Za-z]+", _plain(text)) if nz(w)]
    return set(toks) | {a + b for a, b in zip(toks, toks[1:])}
def name_matches(title, key, our_name):
    """Brand and every model word in the foreign title; the product type in the shop's language when we know it."""
    _, b, words = key.split(":", 2)
    ts = _tokset(title)
    if b not in ts and b not in nz(title): return False
    flat = nz(title)
    if not all(w in ts or (len(w) >= 5 and w in flat) for w in words.split("-") if w): return False
    for v in ("fe", "se", "edge", "neo", "pro", "ultra", "plus", "max", "mini", "lite", "slim", "compact"):
        if (re.search(rf"\b{v}\b", _plain(our_name)) is None) != (re.search(rf"\b{v}\b", _plain(title)) is None): return False
    pt = product_type(our_name)
    if pt and not any(w.strip() in " " + _plain(title) + " " for w in TYPES[pt][1]): return False
    return True
def match_names(urls, keys):
    """{name key: [addresses whose path holds the brand and every model word]}."""
    idx = {}
    for k in keys:
        words = [w for w in k.split(":", 2)[2].split("-") if w]
        if words: idx.setdefault(max(words, key=len), []).append(k)
    out = {}
    for u in urls:
        ts = _tokset(urllib.parse.unquote(urllib.parse.urlsplit(u).path))
        for t in ts & idx.keys():
            for k in idx[t]:
                _, b, words = k.split(":", 2)
                if (b in ts or b in nz(u)) and all(w in ts for w in words.split("-") if w): out.setdefault(k, []).append(u)
    return out

JS_MATCH = r"""
const nz=s=>(s||'').toLowerCase().replace(/[^a-z0-9]/g,'');
const okc=(k,c)=>{ if(!k||!c) return false; if(k===c) return true; let n=0; while(n<Math.min(k.length,c.length)&&k[n]===c[n]) n++;
  if(n===c.length&&/^[a-z]{1,5}$/.test(k.slice(n))) return true;
  return n>=8&&n>=c.length-4&&n>=k.length-5&&/^[a-z]*$/.test(k.slice(n))&&/^[a-z]*$/.test(c.slice(n)); };
const has=(t,code)=>{ const c=nz(code); const ts=(t||'').split(/[\s,;()\[\]|_]+/).map(nz).filter(Boolean);
  for(let i=0;i<ts.length;i++){ for(const k of [ts[i], ts[i]+(ts[i+1]||'')]) if(okc(k,c)) return true; } return false; };
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const challenge=t=>/Just a moment|Performing security verification|cf-chl|Attention Required/i.test(t||'');
async function get(u){ const r=await fetch(u,{credentials:'omit'}); const t=await r.text(); if(r.status===403||r.status===429||r.status===503||challenge(t.slice(0,3000))) return {blocked:r.status||1}; if(!r.ok) return {err:r.status}; return {t, url:r.url}; }
const parse=t=>new DOMParser().parseFromString(t,'text/html');
const lds=d=>[...d.querySelectorAll('script[type="application/ld+json"]')].map(s=>{ try{ return JSON.parse(s.textContent); }catch(e){ return null; } }).flatMap(o=>Array.isArray(o)?o:(o&&o['@graph'])?o['@graph']:[o]).filter(Boolean).flatMap(o=>[o,o.object,o.mainEntity].filter(x=>x&&typeof x==='object'));   // MediaMarkt: Product inside a BuyAction
const pick=(cs,code)=>{ const m=new Map(); for(const c of cs){ if(!c.u) continue; m.set(c.u,((m.get(c.u)||'')+' '+(c.t||'')).trim()); } return [...m].map(([u,t])=>({u,t})).filter(c=>has(c.t,code)).slice(0,2); };
const FOR=/\b(f[üu]r|for|pour|per|para|voor|compatible|kompatibel|passend|odgovara|kompatibilan)\b/i;
const ACC=/zubeh[öo]r|ersatz|r[üu]hrbesen|halterung|wandhalter|h[üu]lle|schutzfolie|panzerglas|fernbedienung|accessor|spare part|replacement|cover\b|case\b|sleeve|\bbag\b|\bmount\b|bracket|charger|ladeger|akku\b|battery|toner|cartridge|patrone|filter\b|futrol|maska\b|torbica|nosa[čc]|dr[žz]a[čc]|za[šs]titn|folij|punja[čc]|daljinsk|rezervn|\bpart\b|\bteil\b/i;
const num=v=>{ if(v==null) return null; const s=String(v).replace(/\s/g,''); const x=parseFloat(/,\d{1,2}$/.test(s)?s.replace(/\./g,'').replace(',','.'):s.replace(/,/g,'')); return isFinite(x)&&x>0?x:null; };
"""

# Generic shop: a search page served as HTML ("{q}" in the template) → product links whose text or address carries the code
# (or a JSON-LD ItemList) → the product page's JSON-LD Product (price, currency, sku), else product:price meta / itemprop=price.
# A search that jumps straight to the product page is read directly.
JS_SHOP = JS_MATCH + r"""
async ([q, code, search]) => {
 const prodOf=(d,u)=>{ const pr=lds(d).find(o=>/Product/.test([].concat(o['@type']||[]).join(' ')))||{};
   const h1=((d.querySelector('h1')||{}).textContent||'').replace(/\s+/g,' ').trim(); const name=pr.name||h1;
   if(!has(name+' '+(pr.sku||'')+' '+(pr.mpn||'')+' '+(pr.model||''),code)) return null;
   if(ACC.test(name)) return null;   // a part or accessory made for this model, not the model itself
   { const fi=name.search(FOR); if(fi>0&&has(name.slice(fi),code)&&!has(name.slice(0,fi),code)) return null; }   // "blade for HR3781/20"
   let of=pr.offers;
   if(!of&&Array.isArray(pr.hasVariant)){ const vs=pr.hasVariant.filter(v=>v&&v.offers); const v=vs.find(v=>has((v.name||'')+' '+(v.sku||'')+' '+(v.mpn||''),code))||(vs.length===1?vs[0]:null); of=v&&v.offers; }   // ProductGroup (Brack)
   of=of||{}; if(Array.isArray(of)) of=of.slice().sort((a,b)=>(num(a.price)||9e15)-(num(b.price)||9e15))[0]||{};
   if(/OutOfStock|Discontinued|SoldOut/i.test(of.availability||'')) return null;
   let pp=num(of.price||of.lowPrice||(of.priceSpecification||{}).price), cur=of.priceCurrency||(of.priceSpecification||{}).priceCurrency;
   if(!pp){ const m=n=>(d.querySelector(`meta[property="${n}"]`)||{}).content; pp=num(m('product:price:amount')); cur=cur||m('product:price:currency'); }
   if(!pp){ const ip=d.querySelector('[itemprop=price]'); pp=num(ip&&(ip.getAttribute('content')||ip.textContent)); cur=cur||((d.querySelector('[itemprop=priceCurrency]')||{}).content); }
   return pp?{t:String(name).slice(0,160), u, p:pp, c:cur||'', shop:'', n:+of.offerCount||1}:null; };
 const s=await get(search.replace('{q}',encodeURIComponent(q))); if(s.blocked) return {e:'BLOCK'}; if(!s.t) return {e:'ERR',s:s.err};
 const d=parse(s.t); const direct=prodOf(d,s.url); if(direct) return direct;
 const il=lds(d).find(o=>o['@type']==='ItemList'); const fil=il?(il.itemListElement||[]).map(x=>({u:x.url||(x.item||{}).url||'',t:(x.name||(x.item||{}).name||'')})):[];
 const seg=u=>{ try{ return decodeURIComponent(new URL(u,location.href).pathname.split('/').filter(Boolean).pop()||'').replace(/[-_.]/g,' '); }catch(e){ return ''; } };
 const cands=fil.concat([...d.querySelectorAll('a[href]')].map(a=>({u:a.href.split('#')[0],t:(a.textContent||'')+' '+(a.getAttribute('title')||'')})))
   .filter(c=>{ try{ return new URL(c.u,location.href).origin===location.origin; }catch(e){ return false; } }).map(c=>({u:c.u,t:c.t+' '+seg(c.u)}));
 let hits=pick(cands,code);
 if(!hits.length){   // results embedded as page data (Next.js etc.): product addresses anywhere in the source whose last part carries the code
   const raw=[...new Set([...s.t.matchAll(/["'](\/[A-Za-z0-9\-_.~%\/]{6,200})["']/g)].map(m=>m[1]))].filter(p=>!/\.(js|css|png|jpe?g|webp|svg|ico|woff2?)$/i.test(p));
   hits=pick(raw.map(p=>({u:new URL(p,location.href).href,t:seg(p)})),code); }
 if(!hits.length) return {e:'NONE'};
 for(const h of hits){ await sleep(4000+Math.random()*3000); const p=await get(h.u); if(p.blocked) return {e:'BLOCK'}; if(!p.t) continue; const r=prodOf(parse(p.t),h.u); if(r) return r; }
 return {e:'NONE'}; }
"""

JS = {"shop": JS_SHOP}


# ------------------------------------------------------------------ sitemaps: every product address of a shop, matched to our codes
import gzip, urllib.robotparser, html as _html
from concurrent.futures import ThreadPoolExecutor
UA = "Mozilla/5.0 (compatible; babl-cene-abroad/1.0; +https://cene.babl.cc)"   # sitemaps and robots.txt are read openly as ourselves
PRODUCT_HINT = re.compile(r"product|produkt|produs|proizvod|izdel|artikel|article|item|termek|termék|p-|/p/|pd|sku|goods|offer", re.I)
SKIP_MAP = re.compile(r"categor|kategor|brand|blog|news|cms|image|video|shop-?locat|filiale|static|landing|help|faq", re.I)

def http_get(url, timeout=40):
    """(status, bytes) – plain request with our own name; gzip sitemaps are unpacked."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"}), timeout=timeout) as f:
            b = f.read(80_000_000)
            if f.headers.get("Content-Encoding") == "gzip" or url.endswith(".gz") or b[:2] == b"\x1f\x8b":
                try: b = gzip.decompress(b)
                except Exception: pass
            return f.status, b
    except urllib.error.HTTPError as e: return e.code, b""
    except Exception as e: return 0, str(e)[:80].encode()

def robots(base):
    st, b = http_get(base + "/robots.txt")
    rp = urllib.robotparser.RobotFileParser(); rp.parse(b.decode("utf-8", "replace").splitlines() if st == 200 else [])
    maps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", b.decode("utf-8", "replace")) if st == 200 else []
    return st, rp, maps or [base + "/sitemap.xml"]

def sitemap_urls(maps, max_urls=800_000, max_files=80, minutes=6, pause=1.0):
    """Product-looking addresses from the sitemaps (an index is followed; category/blog/image maps are skipped)."""
    seen, urls, files, end = set(), [], 0, time.time() + minutes * 60
    queue = sorted(set(maps), key=lambda u: (not PRODUCT_HINT.search(u), u))
    while queue and files < max_files and len(urls) < max_urls and time.time() < end:
        m = queue.pop(0)
        if m in seen: continue
        seen.add(m); st, b = http_get(m); files += 1; time.sleep(pause)
        if st != 200: continue
        t = b.decode("utf-8", "replace")
        locs = [_html.unescape(x.strip()) for x in re.findall(r"<loc>\s*(.*?)\s*</loc>", t, re.S)]
        if "<sitemapindex" in t[:3000]:
            kids = [u for u in locs if not SKIP_MAP.search(u.rsplit("/", 1)[-1])]
            queue = sorted(set(queue + kids) - seen, key=lambda u: (not PRODUCT_HINT.search(u), u))
        else: urls += locs
    return urls, files

def code_index(codes):
    return {nz(c): c for c in codes if len(nz(c)) >= 6}

def match_urls(urls, idx):
    """{our code: [addresses whose path carries it]} – exact, or the code plus a short letters-only suffix (as in code_ok)."""
    out = {}
    for u in urls:
        path = urllib.parse.unquote(urllib.parse.urlsplit(u).path).lower()
        toks = [t for t in re.split(r"[^a-z0-9]+", path) if t]
        found = set()
        for i, t in enumerate(toks):
            for k in (t, t + (toks[i + 1] if i + 1 < len(toks) else ""), "".join(toks[i:i + 3])):
                if k in idx: found.add(idx[k]); continue
                for j in range(1, 6):
                    if len(k) - j >= 6 and k[-j:].isalpha() and k[:-j] in idx: found.add(idx[k[:-j]]); break
        for c in found: out.setdefault(c, []).append(u)
    return out

def read_product(html_text, code, our_name=""):
    """The product page's own price (JSON-LD Product, product:price meta or itemprop=price) if it is this model, new and in stock."""
    objs = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html_text, re.S | re.I):
        try: o = json.loads(m.group(1).strip())
        except Exception: continue
        for x in (o if isinstance(o, list) else o.get("@graph", [o]) if isinstance(o, dict) else []):
            if isinstance(x, dict): objs += [y for y in (x, x.get("object"), x.get("mainEntity")) if isinstance(y, dict)]
    pr = next((o for o in objs if "Product" in " ".join(o.get("@type") if isinstance(o.get("@type"), list) else [str(o.get("@type", ""))])), {})
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.S | re.I)
    name = pr.get("name") or (re.sub(r"<[^>]+>|\s+", " ", h1.group(1)).strip() if h1 else "")
    ids = " ".join(str(pr.get(x) or "") for x in ("sku", "mpn", "model", "gtin13"))
    if code.startswith("N:"):
        if not name_matches(name, code, our_name) or is_accessory(name, ""): return None
    elif not (title_has(name + " " + ids, code)) or is_accessory(name, code): return None
    of = pr.get("offers")
    if not of and isinstance(pr.get("hasVariant"), list):
        vs = [v for v in pr["hasVariant"] if isinstance(v, dict) and v.get("offers")]
        v = next((v for v in vs if not code.startswith("N:") and title_has(f"{v.get('name','')} {v.get('sku','')} {v.get('mpn','')}", code)), vs[0] if len(vs) == 1 else None)
        of = v and v["offers"]
    of = of or {}
    if isinstance(of, list): of = sorted(of, key=lambda o: _num((o or {}).get("price")) or 9e15)[0] if of else {}
    if re.search(r"OutOfStock|Discontinued|SoldOut", str(of.get("availability", "")), re.I): return None
    if re.search(r"Used|Refurbished|Damaged", str(of.get("itemCondition", "")), re.I): return None
    ps = of.get("priceSpecification") if isinstance(of.get("priceSpecification"), dict) else {}
    p, cur = _num(of.get("price") or of.get("lowPrice") or ps.get("price")), of.get("priceCurrency") or ps.get("priceCurrency")
    if not p:
        mm = lambda n: (re.search(r'<meta[^>]+property="' + n + r'"[^>]+content="([^"]+)"', html_text) or [None, None])[1]
        p, cur = _num(mm("product:price:amount")), cur or mm("product:price:currency")
    if not p:
        m = re.search(r'itemprop="price"[^>]*content="([^"]+)"', html_text); p = _num(m and m.group(1))
    return dict(t=str(name)[:160], p=p, c=cur or "", shop="", n=1) if p else None

def _num(v):
    if v is None: return None
    s_ = re.sub(r"\s", "", str(v))
    try: x = float(s_.replace(".", "").replace(",", ".") if re.search(r",\d{1,2}$", s_) else s_.replace(",", ""))
    except Exception: return None
    return x if x > 0 else None

def _map_source(s, terms, cache, new, limit, stats, pause=(2, 4)):
    """kind "map": sitemap → our codes in product addresses → open only those pages (robots.txt allowing), oldest results first."""
    st = stats[s["id"]] = dict(todo=0, found=0, none=0, err=0, state="ok")
    for wait in (0, 90, 240):          # a 429/403/timeout on robots.txt is often momentary (12 Dec: ipon, pcx, itgalaxy) – ask again later, then give up
        time.sleep(wait)
        rst, rp, maps = robots(s["base"])
        if rst in (200, 404): break
    if rst not in (200, 404): st["state"] = f"robots.txt answered {rst} three times – skipped"; return
    urls, nf = sitemap_urls(maps)
    hits = match_urls(urls, code_index([t["k"] for t in terms if not t["k"].startswith("N:")]))
    hits.update(match_names(urls, [t["k"] for t in terms if t["k"].startswith("N:")]))
    by = {t["k"]: t for t in terms}
    todo = [k for k in hits if k in by and _due((cache.get(k) or {}).get(s["id"]))]
    st["todo"] = len(todo); log(f"abroad {s['id']}: {len(urls)} product addresses in {nf} sitemaps, {len(hits)} of our products there, {len(todo)} due")
    blocks = 0
    for k in sorted(todo, key=lambda k: -by[k]["p"]):
        if time.time() > limit: st["state"] = "time limit"; break
        r = None
        for u in [u for u in hits[k] if rp.can_fetch("*", u)][:2]:
            code_, b = http_get(u)
            if code_ in (403, 429, 503): blocks += 1; break
            blocks = 0
            r = read_product(b.decode("utf-8", "replace"), k, by[k].get("n", "")) if code_ == 200 else None
            time.sleep(random.uniform(*pause))
            if r: r["u"] = u; break
        if blocks >= 3: st["state"] = "blocked – stopped for today"; break
        if r and not r.get("c"): r["c"] = s.get("cur", "EUR")       # pages that omit the currency (aqua.hu, links.hr)
        new.setdefault(k, {})[s["id"]] = dict(r or {"e": "NONE"}, d=TODAY)
        st["found" if r else "none"] += 1


# ------------------------------------------------------------------ probe: which candidate shops can we use from GitHub's servers?
def probe(out_dir=None, path=None, workers=12):
    """For every candidate in abroad_probe.json: robots.txt, sitemaps, how many of OUR products are in them, and whether a
    product page opens and gives a price. One line per shop in probe.log (posted to ops_log by the workflow)."""
    cands = json.loads(Path(path or HERE / "abroad_probe.json").read_text(encoding="utf-8"))
    terms = sload("abroad_terms.json", []) or []
    if not terms:
        try: terms = terms_from_live_site()
        except Exception as e: log("probe: no product list –", e)
    idx = code_index([t["k"] for t in terms]); by = {t["k"]: t for t in terms}
    lines = []
    def one(c):
        base = c["base"].rstrip("/"); t0 = time.time()
        try:
            rst, rp, maps = robots(base)
            hst, hb = http_get(base + "/")
            bot = bool(re.search(r"Just a moment|security verification|Attention Required|captcha", hb[:4000].decode("utf-8", "replace"), re.I))
            urls, nf = sitemap_urls(maps, max_urls=1_500_000, max_files=50, minutes=5, pause=0.6)
            hits = match_urls(urls, idx)
            allowed = {k: [u for u in v if rp.can_fetch("*", u)] for k, v in hits.items()}
            ok_n, tried, sample, pst = 0, 0, "", ""
            for k in sorted([k for k in allowed if allowed[k]], key=lambda k: -by[k]["p"])[:4]:
                code_, b = http_get(allowed[k][0]); tried += 1; pst += str(code_) + " "
                r = read_product(b.decode("utf-8", "replace"), k, by[k].get("n", "")) if code_ == 200 else None
                if r: ok_n += 1; sample = sample or f"{k} {r['p']} {r['c']}"
                time.sleep(2)
            line = (f"{c['cc']} {base.split('//')[-1]}: home {hst}{' BOTCHECK' if bot else ''}, robots {rst}, {nf} maps, {len(urls)} urls, "
                    f"ours {len(hits)} (allowed {sum(1 for v in allowed.values() if v)}), pages {pst.strip()} → {ok_n}/{tried} priced"
                    f"{' e.g. ' + sample if sample else ''} [{int(time.time() - t0)}s]")
        except Exception as e: line = f"{c['cc']} {base}: probe failed {str(e)[:100]}"
        log(line); lines.append(line)
    with ThreadPoolExecutor(workers) as ex: list(ex.map(one, cands))
    lines.sort()
    Path("probe.log").write_text(f"probe of {len(cands)} shops against {len(idx)} of our model codes\n" + "\n".join(lines) + "\n", encoding="utf-8")
    if out_dir: (Path(out_dir) / "abroad_probe.txt").write_text("\n".join(lines), encoding="utf-8")
    return lines


# ------------------------------------------------------------------ terms: which codes to look up (written by the site build)
_PW = []
def _pw():
    if not _PW:
        import importlib.util
        spec = importlib.util.spec_from_file_location("pw_site_ab", HERE / "pw_site.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        _PW.append(m)
    return _PW[0]
SLASH = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9][A-Za-z0-9\-.+]*)/([A-Za-z0-9]{1,3})(?![A-Za-z0-9/])")
def codes_q(n, pw=None):
    """{code: how the name writes it}. A short "/20"-style variant after a model code belongs to it (Philips HR3781/20 ≠ HR3781/10)."""
    pw = pw or _pw(); out = {}
    for c in pw._codes(n): out[c] = c
    for m in SLASH.finditer(n):
        c = re.sub(r"[^A-Za-z0-9]", "", m.group(1)).upper()
        if c in out: out.pop(c); out[c + m.group(2).upper()] = m.group(0)
    for c in list(out):
        if out[c] == c:
            m = re.search(r"(?<![A-Za-z0-9])" + r"[\-.+]?".join(map(re.escape, c)) + r"(?![A-Za-z0-9])", n, re.I)
            if m: out[c] = m.group(0)
    return out
def code_of(names, pw=None, with_q=False):
    """The product's model code: the long code most of its listings share (short codes are too ambiguous abroad)."""
    pw = pw or _pw(); cnt, qs = {}, {}
    for n in names:
        for c, q in codes_q(n, pw).items(): cnt[c] = cnt.get(c, 0) + 1; qs.setdefault(c, q)
    c = max(cnt, key=lambda k: (cnt[k], len(k), k)) if cnt else ""
    return (c, qs.get(c, c)) if with_q else c

def products(allit, groups, pw=None):
    """One entry per product (match group, or a single listing): model code, brand, a short search name, lowest Serbian price."""
    pw = pw or _pw()
    BR = pw._brands([(a["name"], a["store"]) for a in allit])
    by = {}
    for n_, a in enumerate(allit):
        by.setdefault(("g", groups[n_]) if groups[n_] else ("i", n_), []).append(n_)
    out = {}
    for key, idx in by.items():
        names = [allit[i]["name"] for i in idx]
        c, q = code_of(names, pw, with_q=True)
        if not c or len(c) < 6:
            cheapest = min(idx, key=lambda i: allit[i]["p"] or 9e9)
            c = name_key(allit[cheapest]["name"], pw._brand2(allit[cheapest]["name"], BR))
            if not c: continue
            q = allit[cheapest]["name"]
        ps = [allit[i]["p"] for i in idx if allit[i].get("p")]
        if not ps: continue
        lo = min(ps); cheapest = min(idx, key=lambda i: allit[i]["p"] or 9e9)
        e = out.get(c)
        if e and e["p"] <= lo: e["rows"] += idx; continue
        out[c] = dict(k=c, q=q, b=pw._brand2(allit[cheapest]["name"], BR), n=allit[cheapest]["name"], p=lo, nshops=len({allit[i]["store"] for i in idx}),
                      rows=(e["rows"] if e else []) + idx)
    # a name match needs a real manufacturer: one that also makes products we know by model code ("Presa", "Nosač", "CPU" are not)
    makers = {nz(v["b"]) for k, v in out.items() if not k.startswith("N:") and v["b"]} - NOT_MAKERS
    for k in [k for k in out if k.startswith("N:") and k.split(":")[1] not in makers]: out.pop(k)
    return out

def terms_from_live_site():
    """First run: the product list from the published website (data.js + data-N.js), grouped like the site build groups them."""
    import sitedata
    base = (os.environ.get("SITE_URL") or "https://cene.babl.cc").rstrip("/")
    get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "babl-build"}), timeout=60).read().decode("utf-8")
    data = json.loads(re.match(r"window\.DATA=(\{.*\});window\.DATA\.rows=\[\];$", get(base + "/data.js").strip(), re.S).group(1))
    rows, k = [], 0
    while True:
        try: t = get(f"{base}/data-{k}.js")
        except Exception: break
        rows += json.loads(re.match(r"window\.DATA\.rows\.push\(\.\.\.(\[.*\])\);$", t.strip(), re.S).group(1)); k += 1
    rows = sitedata.decode(data, rows); C = {c: i for i, c in enumerate(data["cols"])}
    allit = [dict(store=r[C["store"]], name=r[C["name"]], p=r[C["price"]]) for r in rows]
    groups = [r[C["mg"]] if "mg" in C else 0 for r in rows]
    terms = write_terms(products(allit, groups))
    log(f"abroad: built the product list from the live site ({len(rows)} listings → {len(terms)} products)")
    return terms

def write_terms(prods):
    """Tomorrow's abroad job works on this list: expensive products and products several shops sell first."""
    lst = [p for p in prods.values() if p["p"] >= MIN_RSD]
    lst.sort(key=lambda p: (-(p["nshops"] >= 2), -p["p"]))
    terms = [{"k": p["k"], "q": p["q"], "b": p["b"], "p": p["p"], **({"n": p["n"]} if p["k"].startswith("N:") else {})} for p in lst[:MAX_TERMS]]
    ssave("abroad_terms.json", terms)
    return terms


# ------------------------------------------------------------------ money
def fx_rates():
    r = dict(FX_FALLBACK)
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.frankfurter.app/latest?from=EUR", headers={"User-Agent": "babl-build"}), timeout=20) as f:
            r.update({k: float(v) for k, v in json.loads(f.read())["rates"].items()})
    except Exception as e: log("fx: ECB rates unavailable, using fallbacks –", e)
    r["BAM"] = r["BGN"] = 1.95583
    r.setdefault("ALL", float(CFG.get("fx_all", 98.0)))     # the ECB has no Albanian lek rate
    return r
def to_eur(p, cur, fx):
    cur = (cur or "EUR").upper().replace("€", "EUR").replace("KM", "BAM").replace("FT", "HUF").replace("LEI", "RON")
    rate = fx.get(cur)
    return round(p / rate, 2) if rate else None
def landed_eur(eur, ship):
    """Cautious delivered price for a buyer in Serbia: price + delivery, 10 % customs duty above 50 EUR, 20 % VAT on both, ~3 EUR Pošta fees."""
    base = eur + ship
    duty = 0.10 * base if base > 50 else 0.0
    return round(base + duty + 0.20 * (base + duty) + 3, 2)


# ------------------------------------------------------------------ the parallel job
def _due(c):
    if not c or c.get("e") in ("ERR", "BLOCK"): return True
    return age_days(c.get("d", "2000-01-01")) >= (RECHECK_NONE if c.get("e") == "NONE" else RECHECK_FOUND)

async def _source(ctx, s, terms, cache, new, limit, stats):
    page = await ctx.new_page(); page.set_default_timeout(60000)
    todo = [t for t in terms if not t["k"].startswith("N:") and _due((cache.get(t["k"]) or {}).get(s["id"]))]
    stats[s["id"]] = dict(todo=len(todo), found=0, none=0, err=0, state="ok")
    try:
        try: await page.goto(s["base"] + "/", wait_until="domcontentloaded", timeout=60000)
        except Exception as e: stats[s["id"]]["state"] = f"unreachable ({str(e).splitlines()[0][:80]})"; return
        await asyncio.sleep(3)
        if re.search(r"Just a moment|security verification|Attention Required", await page.title() or "", re.I):
            stats[s["id"]]["state"] = "bot check – skipped"; return
        blocks = errs = 0
        for t in todo:
            if time.time() > limit: stats[s["id"]]["state"] = "time limit"; break
            k, q = t["k"], t.get("q") or t["k"]
            try:
                r = await page.evaluate(JS[s["kind"]], [q, k, s["search"]])
                if (r or {}).get("e") == "NONE" and "/" in q:      # some search boxes miss "HR3781/20" but find "HR3781" (the match still needs /20)
                    await asyncio.sleep(4 + random.random() * 3)
                    r = await page.evaluate(JS[s["kind"]], [q.split("/")[0], k, s["search"]])
            except Exception as e:
                r = {"e": "ERR"}; log(s["id"], q, "failed:", str(e).splitlines()[0][:120])
            r = dict(r or {"e": "ERR"}, d=TODAY)
            if r.get("e") == "BLOCK":
                blocks += 1
                if blocks >= 3: stats[s["id"]]["state"] = "blocked – stopped for today"; break
            else: blocks = 0
            if r.get("e") == "ERR":                       # a shop that answers every search with an error (e.g. 404/401 to servers) is refusing us
                errs += 1
                if errs <= 3: log(s["id"], q, "search answered with HTTP", r.get("s"))
                if errs >= 15: stats[s["id"]]["state"] = f"every search fails (HTTP {r.get('s')}) – stopped for today"; break
            else: errs = 0
            if r.get("e") not in ("BLOCK", "ERR"): new.setdefault(k, {})[s["id"]] = r
            stats[s["id"]]["found" if "p" in r else "none" if r.get("e") == "NONE" else "err"] += 1
            await asyncio.sleep(4 + random.random() * 3)
    finally:
        await page.close()

def _ebay(terms, cache, new, limit, stats):
    cid, sec = os.environ.get("EBAY_CLIENT_ID"), os.environ.get("EBAY_CLIENT_SECRET")
    fail = lambda why: stats.__setitem__("ebay", dict(todo=0, found=0, none=0, err=0, state=why))   # shows in the summary lines at the end of the log
    if not (cid and sec): log("eBay: no API keys (EBAY_CLIENT_ID / EBAY_CLIENT_SECRET) – skipped"); fail("no API keys – skipped"); return
    try:
        req = urllib.request.Request("https://api.ebay.com/identity/v1/oauth2/token", method="POST",
                                     data=urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()})
        tok = json.loads(urllib.request.urlopen(req, timeout=30).read())["access_token"]
    except Exception as e: log("eBay: sign-in failed –", e); fail(f"sign-in failed – {str(e)[:80]}"); return
    for mkt, dom in EBAY_MARKETS:
        sid = mkt.lower(); st = stats[sid] = dict(found=0, none=0, err=0, state="ok")
        todo = [t for t in terms if not t["k"].startswith("N:") and _due((cache.get(t["k"]) or {}).get(sid))]; st["todo"] = len(todo)
        todo.sort(key=lambda t: -t.get("p", 0))                     # dearest first: there the import question matters most
        cap = int(CFG.get("abroad_ebay_calls", 4800)) // len(EBAY_MARKETS)   # eBay's Browse API allows 5,000 calls a day per app
        for n_, t in enumerate(todo):
            if time.time() > limit: st["state"] = "time limit"; break
            if n_ >= cap: st["state"] = f"daily eBay quota share ({cap}) used"; break
            q = urllib.parse.urlencode({"q": t.get("q") or t["k"], "limit": 25, "filter": "conditionIds:{1000},deliveryCountry:RS,buyingOptions:{FIXED_PRICE}"})
            try:
                rq = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
                                            headers={"Authorization": "Bearer " + tok, "X-EBAY-C-MARKETPLACE-ID": mkt, "X-EBAY-C-ENDUSERCTX": "contextualLocation=country=RS"})
                items = json.loads(urllib.request.urlopen(rq, timeout=30).read()).get("itemSummaries") or []
            except Exception as e:
                st["err"] += 1; log("eBay", mkt, t["k"], e); time.sleep(2)
                if st["err"] >= 20 and not st["found"] and not st["none"]: st["state"] = f"every call fails ({e}) – stopped"; break
                continue
            best = None
            for it in items:
                if not title_has(it.get("title", ""), t["k"]): continue
                pr = float((it.get("price") or {}).get("value") or 0)
                so = (it.get("shippingOptions") or [{}])[0].get("shippingCost") or {}
                sh = float(so.get("value") or 0) if so else None
                if not pr: continue
                tot = pr + (sh or 0)
                if not best or tot < best["_tot"]:
                    best = dict(t=it.get("title", ""), u=it.get("itemWebUrl", ""), p=pr, c=(it.get("price") or {}).get("currency", "EUR"),
                                shop=(it.get("seller") or {}).get("username", ""), cc=(it.get("itemLocation") or {}).get("country", ""),
                                sh=sh, shc=so.get("currency"), n=1, _tot=tot)
            if best: best.pop("_tot"); new.setdefault(t["k"], {})[sid] = dict(best, d=TODAY); st["found"] += 1
            else: new.setdefault(t["k"], {})[sid] = {"e": "NONE", "d": TODAY}; st["none"] += 1
            time.sleep(0.4)

def job(out_dir, minutes=None):
    """Look up yesterday's term list on every source, oldest results first, within the time limit; save as we go."""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    terms = sload("abroad_terms.json", []) or []
    cache = sload("abroad_cache.json", {}) or {}
    minutes = minutes or int(CFG.get("abroad_minutes", 120))
    limit = time.time() + minutes * 60
    log(f"abroad job: {len(terms)} products, {len(SOURCES)} sites + eBay, limit {minutes} min")
    if not terms:
        try: terms = terms_from_live_site()
        except Exception as e: log("abroad: could not build the list from the live site –", e)
    if not terms: log("abroad: no term list yet (written by tonight's website build)"); return {}
    new, stats = {}, {}
    fx = fx_rates(); (out_dir / "abroad_fx.json").write_text(json.dumps(fx), encoding="utf-8")
    from playwright.async_api import async_playwright
    async def main():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(headless=True)
            ctx = await b.new_context(locale="en-GB")
            async def saver():
                while True:
                    await asyncio.sleep(120)
                    (out_dir / "abroad_new.json").write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
                    log("abroad progress:", json.dumps({k: (v["found"], v["none"], v["err"], v["todo"]) for k, v in stats.items()}))
            sv = asyncio.create_task(saver())
            loop = asyncio.get_running_loop(); pool = ThreadPoolExecutor(len(SOURCES) + 2)   # every sitemap shop in its own thread (the default pool has ~6)
            try: await asyncio.gather(*[_source(ctx, s, terms, cache, new, limit, stats) for s in SOURCES if s["kind"] != "map"],
                                      *[loop.run_in_executor(pool, _map_source, s, terms, cache, new, limit, stats) for s in SOURCES if s["kind"] == "map"],
                                      loop.run_in_executor(pool, _ebay, terms, cache, new, limit, stats))
            finally: sv.cancel(); await b.close(); pool.shutdown(wait=False)
    asyncio.run(main())
    (out_dir / "abroad_new.json").write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    for k, v in stats.items(): log(f"abroad {k}: {v['found']} found, {v['none']} not sold there, {v['err']} errors, {v['todo']} due – {v['state']}")
    return stats

def merge(new_parts, fx=None):
    """Combine job: fold the job's fresh results into state/abroad_cache.json (kept per code and site)."""
    cache = sload("abroad_cache.json", {}) or {}
    n = 0
    for part in new_parts:
        for k, per in part.items():
            for sid, r in per.items(): cache.setdefault(k, {})[sid] = r; n += 1
    if fx: ssave("abroad_fx.json", fx)
    ssave("abroad_cache.json", cache)
    return n


# ------------------------------------------------------------------ website output
def shard(code): return sum(map(ord, code)) % SHARDS

def site_build(site, allit, groups, log_=print):
    """Writes site/abroad/<0-31>.json (per code: Serbian price + every foreign price with its delivered estimate) and
    site/abroad/ruke.json (the "Ruke u vis" list). Returns, per article row, the code whose abroad prices exist (or 0)."""
    site = Path(site); pw = _pw()
    prods = products(allit, groups, pw)
    try: write_terms(prods)
    except Exception as e: log_("abroad terms failed:", e)
    cache = sload("abroad_cache.json", {}) or {}
    fx = dict(FX_FALLBACK); fx.update(sload("abroad_fx.json", {}) or {})
    out, ruke, rowcode = {}, [], [0] * len(allit)
    for c, p in prods.items():
        rows = []
        for sid, r in (cache.get(c) or {}).items():
            s = SRC.get(sid)
            if not s or "p" not in r or age_days(r.get("d", "2000-01-01")) > 30: continue
            eur = to_eur(r["p"], r.get("c") or s.get("cur"), fx)
            if not eur: continue
            rsd = eur * EUR_RSD
            byname = c.startswith("N:")
            if not ((0.5 if byname else 0.35) * p["p"] <= rsd <= (2.0 if byname else 2.5) * p["p"]): continue     # accessory, bundle or a different product after all
            if not same_product(p["n"], p.get("b", ""), r.get("t", ""), "" if byname else c): continue   # accessory, used, other capacity, other brand …
            if byname and not name_matches(r.get("t", ""), c, p["n"]): continue
            ship = (to_eur(r["sh"], r.get("shc") or r.get("c"), fx) if r.get("sh") is not None else None)
            land = landed_eur(eur, ship if ship is not None else s["ship"])
            rows.append(dict(z=s["zone"], cc=r.get("cc") or s["cc"], s=s["site"], shop=r.get("shop", ""), t=r.get("t", "")[:120], u=r.get("u", ""),
                             p=r["p"], c=(r.get("c") or s.get("cur") or "EUR").upper(), e=round(eur, 2), r=round(rsd), l=round(land * EUR_RSD),
                             n=r.get("n", 1), d=r.get("d", ""), sh=ship is not None, **({"m": 1} if byname else {})))
        if not rows: continue
        rows.sort(key=lambda x: x["l"])
        best = rows[0]
        sure = [x for x in rows if not x.get("m")]                    # "Ruke u vis" only from model-code matches, never a name match
        is_ruke = bool(sure) and sure[0]["l"] <= (1 - RUKE) * p["p"]
        if is_ruke: best = sure[0]
        out[c] = dict(sr=p["p"], n=p["n"], rows=rows, ruke=is_ruke)
        for i in p["rows"]: rowcode[i] = c
        if is_ruke: ruke.append(dict(k=c, n=p["n"], sr=p["p"], l=best["l"], r=best["r"], s=best["s"], cc=best["cc"], z=best["z"], save=round(1 - best["l"] / p["p"], 3)))
    (site / "abroad").mkdir(parents=True, exist_ok=True)
    for f in (site / "abroad").glob("*.json"): f.unlink()
    parts = {}
    for c, v in out.items(): parts.setdefault(shard(c), {})[c] = v
    for k in range(SHARDS):
        (site / "abroad" / f"{k}.json").write_text(json.dumps(parts.get(k, {}), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    try: _link_index(site, out, prods, allit)
    except Exception as e: log_("abroad link index failed:", e)
    ruke.sort(key=lambda x: -x["save"])
    (site / "abroad" / "ruke.json").write_text(json.dumps({"date": TODAY, "eur_rsd": EUR_RSD, "items": ruke}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log_(f"abroad prices: {len(out)} products with a price abroad ({sum(len(v['rows']) for v in out.values())} offers), {len(ruke)} 'Ruke u vis'; "
         f"{len(prods)} products with a model code, cache {len(cache)}")
    return rowcode


def _link_index(site, out, prods, allit):
    """share/lk-ab/<shard>.json for "Proveri link": a pasted link to a foreign shop's product → its price, the delivered
    estimate and the same model in Serbia (sk = that Serbian listing's key in share/lk/). Same key()/shard() as lookup.py."""
    import importlib.util
    sp = importlib.util.spec_from_file_location("lookup", Path(__file__).resolve().parent / "lookup.py"); lk = importlib.util.module_from_spec(sp); sp.loader.exec_module(lk)
    shards, hosts = {}, set()
    for c, v in out.items():
        ser = min(prods[c]["rows"], key=lambda i: allit[i].get("p") or 9e9)
        sk = lk.key(allit[ser].get("u"))
        for r in v["rows"]:
            k = lk.key(r.get("u"))
            if not k: continue
            hosts.add(k.split("/")[0])
            shards.setdefault(lk.shard(k), {})[k] = dict(t=r["t"], s=r["s"], shop=r.get("shop", ""), cc=r["cc"], p=r["p"], c=r["c"], r=r["r"], l=r["l"], sh=r["sh"],
                                                         d=r["d"], sr=v["sr"], n=v["n"], st=allit[ser]["store"], sk=sk, **({"m": 1} if r.get("m") else {}))
    d = Path(site) / "share" / "lk-ab"; d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("*.json"): f.unlink()
    for sh, m in shards.items(): (d / f"{sh}.json").write_text(json.dumps(m, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"date": TODAY, "hosts": sorted(hosts), "n": sum(len(m) for m in shards.values())}), encoding="utf-8")


# ------------------------------------------------------------------ the block on the product pages (seo.py)
TXT = {"sr": dict(h="Cena u regionu i svetu", reg="Region", glob="Ostatak Evrope", web="Online", best="Najjeftinije van Srbije",
                  land="sa dostavom, carinom i PDV-om oko", ruke="Ruke u vis! Ovaj proizvod je napolju bar {p} jeftiniji i sa carinom.",
                  note="Procena uvoza: cena + dostava + 10 % carine (preko 50 €) + 20 % PDV + troškovi pošte. Strani PDV nije odbijen, pa je procena opreznija.",
                  shop="prodavnica"),
       "en": dict(h="Price in the region and abroad", reg="Region", glob="Rest of Europe", web="Online", best="Cheapest outside Serbia",
                  land="delivered with duty and VAT about", ruke="Hands up! Even with customs this product is at least {p} cheaper abroad.",
                  note="Import estimate: price + delivery + 10% customs duty (over €50) + 20% VAT + post office fees. Foreign VAT is not deducted, so the estimate is cautious.",
                  shop="shop")}
_IDX = {}
def _index(site):
    if site not in _IDX:
        d = {}
        for f in (Path(site) / "abroad").glob("[0-9]*.json"):
            try: d.update(json.loads(f.read_text(encoding="utf-8")))
            except Exception: pass
        _IDX[site] = d
    return _IDX[site]
def section_html(site, names, lang="sr", esc=lambda s: s, nf=str):
    c = code_of(names); v = _index(str(site)).get(c) if c else None
    if not v: return ""
    T = TXT.get("en" if lang == "en" else "sr"); C = COUNTRY["en" if lang == "en" else "sr"]
    best = v["rows"][0]; save = 1 - best["l"] / v["sr"]
    h = f"<h2>{esc(T['h'])}</h2>"
    if v.get("ruke"): h += f'<div class="box" style="background:var(--goodbg)"><b>{esc(T["ruke"].format(p=str(round(save * 100)) + " %"))}</b></div>'
    def link(r): return ('<a href="' + esc(r["u"]) + '" rel="nofollow noopener" target="_blank">' + esc(T["shop"]) + "</a>") if r["u"] else ""
    for z in ("reg", "glob", "web"):
        rs = [r for r in v["rows"] if r["z"] == z]
        if not rs: continue
        h += f"<h3>{esc(T[z])}</h3><table class='offers'>" + "".join(
            f"<tr><td>{esc(C.get(r['cc'], r['cc']))}</td><td>{esc(r['shop'] or r['s'])}<br><small>{esc(r['s'])}</small></td>"
            f"<td><b>{nf(r['p'])} {esc(r['c'])}</b><br><small>≈ {nf(r['r'])} din · {esc(T['land'])} {nf(r['l'])} din</small></td>"
            f"<td>{link(r)}</td></tr>" for r in rs) + "</table>"
    return h + f'<p class="bc">{esc(T["note"])}</p>'
