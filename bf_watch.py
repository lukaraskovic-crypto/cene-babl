#!/usr/bin/env python3
"""
Black Friday store-promotions checker (Belgrade) – standalone, no Claude needed.

What it does (same rules as the Claude routine):
  1. Crawls promoted items at Gigatron, WinWin, Big Bang, Ananas (+ Emmezeta status)
     in a real Chromium (Playwright), using in-page fetch() on each shop's own origin.
  2. Verdict vs the store's own legally required "lowest price in last 30 days".
  3. Compares every promo item with all competitors on pametno.rs (rate-limited, ~2 h).
  4. Watch groups: Xiaomi G20 Max, tablets with SIM, design/architecture laptops.
  5. Rewrites the DAILY REPORT sheet, appends to the PRICE HISTORY sheet,
     writes a text report and sends a notification (macOS + optional ntfy.sh push to phone).

Run:  python3 bf_watch.py            (full run, everything in one process – used on a Mac)
      python3 bf_watch.py --no-pametno   (skip the market check)
      python3 bf_watch.py --dry-run      (no Google Sheets writes)
Cloud (GitHub Actions) runs the stores in parallel:
      python3 bf_watch.py --only gigatron|winwin|bigbang|ananas|pametno   (one crawl job each)
      python3 bf_watch.py --combine parts/*   [--refresh]                   (merge, analyse, Sheets, website)
  --refresh = intraday update: website + history only (no Sheets, no notification, cached pametno results).
Categories for the detailed crawl: categories.json  {"exclude": {"WinWin": ["/bela-tehnika/frizideri", ...]}}
"""
import argparse, json, os, re, statistics, subprocess, sys, time, datetime as dt
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
# cloud (GitHub Actions) overrides – secrets arrive as environment variables
if os.environ.get("NTFY_TOPIC"): CFG["ntfy_topic"] = os.environ["NTFY_TOPIC"]
if os.environ.get("SITE_URL"): CFG["site_url"] = os.environ["SITE_URL"]
TZ = ZoneInfo("Europe/Belgrade")
TODAY = dt.datetime.now(TZ).date().isoformat()
OUT = HERE / "runs" / TODAY
OUT.mkdir(parents=True, exist_ok=True)
MIN_PRICE = CFG.get("min_price", 15000)

def log(*a):
    msg = " ".join(str(x) for x in a)
    print(time.strftime("%H:%M:%S"), msg, flush=True)
    with open(OUT / "run.log", "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + msg + "\n")

def save(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

def load(name):
    p = OUT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

# --------------------------------------------------------------------------------------
# State carried between cloud runs (state/ is cached by GitHub Actions together with history.sqlite)
# --------------------------------------------------------------------------------------
STATE = HERE / "state"; STATE.mkdir(exist_ok=True)
REMAPPED = []   # listings that received old price history this run (see catalog.History.remap_pcpractic)
# Tehnomanija, DOTmarket, Bazzar, Dr Techno and CT Shop were removed (Dec 2026): their sites block GitHub's servers (Cloudflare), so
# they never delivered a price. Shoppster, Emmezeta, Uspon, Laptop Centar and G Store were added.
STORE_KEYS = {"gigatron": ["gigatron", "full_gigatron", "emmezeta"], "winwin": ["winwin", "full_winwin"],
              "bigbang": ["bigbang", "full_bigbang"], "ananas": ["ananas", "full_ananas"],
              "pcpractic": ["full_pcpractic"], "eurotehna": ["full_eurotehna"],
              "tehnomedia": ["full_tehnomedia"], "inelektronik": ["full_inelektronik"], "jakov": ["full_jakov"], "istyle": ["full_istyle"],
              "shoppster": ["full_shoppster"], "emmezeta": ["full_emmezeta"], "uspon": ["full_uspon"], "laptopcentar": ["full_laptopcentar"], "gstore": ["full_gstore"]}
STORE_NAME = {"gigatron": "Gigatron", "winwin": "WinWin", "bigbang": "Big Bang", "ananas": "Ananas",
              "pcpractic": "PC Practic", "eurotehna": "Eurotehna", "tehnomedia": "Tehnomedia", "inelektronik": "Inelektronik",
              "jakov": "Jakov", "istyle": "iSTYLE", "shoppster": "Shoppster", "emmezeta": "Emmezeta", "uspon": "Uspon", "laptopcentar": "Laptop Centar", "gstore": "G Store"}
FULL_ONLY = ["full_pcpractic", "full_eurotehna", "full_tehnomedia", "full_inelektronik", "full_jakov", "full_istyle",
             "full_shoppster", "full_emmezeta", "full_uspon", "full_laptopcentar", "full_gstore"]   # shops crawled only as full catalogues
# smaller tech shops read by the generic reader (catalog.GEN_LIST, found via kupiti.rs, Dec 2026)
import catalog as _cat
for _k, _n in _cat.GEN_KEYS.items():
    STORE_KEYS[_k] = ["full_" + _k]; STORE_NAME[_k] = _n; FULL_ONLY.append("full_" + _k)
# shops we do not crawl, shown only with the prices they list on pametno.rs (offers on the pametno pages looked up for OUR products;
# today's lookups only, linked to the pametno page). Tehnomanija, Bazzar and DOTmarket block GitHub's servers; the others
# could not be crawled (see below). A shop that later gets its own crawler leaves this list.
# Frog, Nova Computers, Atom Computers and Mobilni Svet got their own readers (catalog.GEN_LIST) on 15 Dec 2026. Left here:
# List Computers (list.rs does not answer GitHub's servers), Microsystems (racunari.net did not load), Tehnomax (robots.txt forbids
# /api/, which its pages need), and the three that block GitHub's servers.
PAMETNO_SHOPS = {"listcomputers": "List Computers", "microsystems": "Microsystems", "tehnomax": "Tehnomax", "tehnomanija": "Tehnomanija",
                 "bazzar": "Bazzar", "dotmarket": "DOTmarket",
                 "antshop": "Ant Shop"}      # Ant Shop is also read directly (catalog.WOO_OPEN); pametno.rs is the fallback for days its site does not answer
# shops that give us their product feed (feeds.py, feeds.json): read once per run by the combine job, no crawl
import feeds as _feeds
FEED_SHOPS = {f["key"]: f for f in _feeds.listed()}
for _k, _f in FEED_SHOPS.items():
    PAMETNO_SHOPS.pop(_k, None)
    STORE_KEYS[_k] = ["full_" + _k]; STORE_NAME[_k] = _f["store"]
    if "full_" + _k not in FULL_ONLY: FULL_ONLY.append("full_" + _k)
for _k, _n in PAMETNO_SHOPS.items():
    STORE_KEYS[_k] = ["full_" + _k]; STORE_NAME[_k] = _n
    if "full_" + _k not in FULL_ONLY: FULL_ONLY.append("full_" + _k)
LOW_DAYS = CFG.get("low30_cache_days", 5)       # re-read a product page's 30-day low at least this often
PM_DAYS = CFG.get("pametno_cache_days", 8)      # pametno.rs results are reused for this many days
PM_RECHECK = CFG.get("pametno_recheck_days", 7)  # …and looked up again after this many days, or sooner when our price moved >3%

def sload(name, default=None):
    p = STATE / name
    try: return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except Exception: return default

def ssave(name, data):
    (STATE / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

def age_days(d):
    try: return (dt.date.fromisoformat(TODAY) - dt.date.fromisoformat(d)).days
    except Exception: return 999

def known_lows(store_key):
    """{url: [price, low30]} for 30-day lows read recently enough to reuse while the price is unchanged."""
    return {u: v[:2] for u, v in (sload(f"lows_{store_key}.json", {}) or {}).items() if age_days(v[2]) <= LOW_DAYS}

def updated_lows(store_key, its):
    old = sload(f"lows_{store_key}.json", {}) or {}
    out = {u: v for u, v in old.items() if age_days(v[2]) <= 30}
    for x in its:
        u, l = x.get("u"), x.get("l")
        if not u or not l: continue
        if x.get("lf") or u not in out or out[u][0] != x.get("p"): out[u] = [x.get("p"), l, TODAY]
    return out

def categories_cfg():
    try: return json.loads((HERE / "categories.json").read_text(encoding="utf-8")).get("exclude", {})
    except Exception: return {}

# --------------------------------------------------------------------------------------
# In-page JavaScript helpers (injected into each shop's origin)
# --------------------------------------------------------------------------------------
JS_COMMON = r"""
window.toN = s => +String(s).replace(/\s/g,'').replace(/,\d{1,2}$/,'').replace(/\./g,'');
window.sleep = ms => new Promise(r=>setTimeout(r,ms));
window.ft = async (u,ms=30000) => { const c=new AbortController(); const tm=setTimeout(()=>c.abort(),ms);
  try { const r=await fetch(u,{signal:c.signal}); window.__lastUrl=r.url; window.__st=r.status; return await r.text(); }
  finally { clearTimeout(tm); } };
window.ft2 = async (u) => { for (let k=0;k<2;k++){ try { return await ft(u); } catch(e){ await sleep(2000); } } return null; };
window.lowFrom = (t,re) => { const m=t.replace(/<[^>]+>/g,' ').replace(/&nbsp;/g,' ').replace(/\s+/g,' ').match(re); return m?toN(m[1]):null; };
window.pool = async (arr, n, fn, pause=250) => { let i=0, done=0, last=Date.now(); const out=new Array(arr.length);
  await Promise.all([...Array(n)].map(async()=>{ while(i<arr.length){ if(window.__deadline && Date.now()>window.__deadline){ if(!window.__dlHit){ window.__dlHit=1; console.log('PROG '+location.host+' time limit reached at '+done+'/'+arr.length+', keeping what we have'); } break; } const k=i++; try{ out[k]=await fn(arr[k],k);}catch(e){ out[k]=null; } done++;
    if(Date.now()-last>120000){ last=Date.now(); console.log('PROG '+location.host+' '+done+'/'+arr.length); } await sleep(pause);} })); return out; };

window.parseGiga = function(html){
 const doc = new DOMParser().parseFromString(html,'text/html');
 const norm = h => { try{ return new URL(h, location.origin).pathname.replace(/\/$/,''); }catch(e){return h} };
 const byHref = {};
 for(const a of doc.querySelectorAll('a[href*="/proizvod/"]')){ const h=norm(a.getAttribute('href')); (byHref[h]=byHref[h]||[]).push(a); }
 const out=[];
 for(const h in byHref){
   const cands=[];
   for(const a of byHref[h]){ let el=a, best=null;
     while(el.parentElement && el.parentElement!==doc.body){ const p=el.parentElement;
       const hs=new Set([...p.querySelectorAll('a[href*="/proizvod/"]')].map(x=>norm(x.getAttribute('href'))));
       if(hs.size!==1) break; el=p; if(/RSD/.test(el.textContent)) best=el; }
     if(best) cands.push(best); }
   if(!cands.length) continue;
   const card = cands.find(c=>/Najni/.test(c.textContent)) || cands[0];
   const name = byHref[h].map(a=>a.textContent.trim()).sort((a,b)=>b.length-a.length)[0].replace(/\s+/g,' ');
   const ps=[...card.querySelectorAll('p')].filter(p=>/RSD/.test(p.textContent) && !/Ušteda|Najni|cena\s/i.test(p.textContent));
   const pe = card.querySelector('[itemprop="price"]');
   const price = pe? toN(pe.textContent.replace('RSD','')) : (ps.length? toN(ps[ps.length-1].textContent.replace('RSD','')):null);
   const others = ps.filter(p=>p!==pe).map(p=>toN(p.textContent.replace('RSD','')));
   const old = others.length? Math.max(...others) : null;
   const lowM = card.textContent.match(/Najni[žz]a cena u proteklih 30 dana\s*([\d.]+)/i);
   out.push({u:location.origin+h, n:name, p:price, o:old&&old>price?old:null, l:lowM?toN(lowM[1]):null});
 }
 return out;
};
// the product photo inside a card: lazy-load attributes first; no data: URIs, icons, logos, energy labels or loaders
window.imgOf = (card, base) => { if (!card) return ''; base = base || location.origin;
  for (const im of card.querySelectorAll('img')) {
    const cand = [im.getAttribute('data-src'), im.getAttribute('data-lazy-src'), im.getAttribute('data-original'), im.getAttribute('data-srcset') && im.getAttribute('data-srcset').split(/[\s,]+/)[0],
                  im.getAttribute('srcset') && im.getAttribute('srcset').split(/[\s,]+/)[0], im.getAttribute('src')];
    for (const s of cand) { if (!s || /^data:|\.svg(\?|$)|loader|placeholder|blank|spinner|logo|icon|energ|klasa|label|sticker|badge|flag|rating|star/i.test(s)) continue;
      try { const u = new URL(s, base).href; if (/^https?:/.test(u)) return u; } catch (e) {} } }
  return ''; };
window.parseMag = function(html){ const d=new DOMParser().parseFromString(html,'text/html');
 return [...d.querySelectorAll('li.product-item')].map(li=>{ const a=li.querySelector('a.product-item-link');
  const fp=li.querySelector('[data-price-type="finalPrice"]'), op=li.querySelector('[data-price-type="oldPrice"]');
  let p=fp?+fp.getAttribute('data-price-amount'):null, o=op?+op.getAttribute('data-price-amount'):null;
  if(p&&o&&p>o){const t=p;p=o;o=t;} if(o&&o<=p) o=null;
  return {n:a?a.textContent.trim().replace(/\s+/g,' '):'', u:a?new URL(a.getAttribute('href'),location.origin).href:'', p, o, im:imgOf(li)}; }); };
window.pN = s => { s=String(s||'').replace(/[^\d.,]/g,''); if(!s) return null;
  if(/,\d{2}$/.test(s)) s=s.replace(/\./g,'').replace(',','.'); else if(/\.\d{2}$/.test(s)) s=s.replace(/,/g,''); else s=s.replace(/[.,]/g,'');
  const v=Math.round(parseFloat(s)); return isFinite(v)&&v>0?v:null; };
// OpenCart (Journal theme): Eurotehna
window.parseOC = html => { const d=new DOMParser().parseFromString(html,'text/html');
  return [...d.querySelectorAll('.product-thumb')].map(c=>{ const a=c.querySelector('.name a'); const nw=c.querySelector('.price-new'), od=c.querySelector('.price-old'), nm=c.querySelector('.price-normal')||c.querySelector('.price');
    let p=pN((nw||nm||{}).textContent), o=od?pN(od.textContent):null; if(o&&p&&o<=p) o=null;
    return {n:a?a.textContent.trim().replace(/\s+/g,' '):'', u:a?new URL(a.getAttribute('href'),location.origin).href.split('?')[0]:'', p, o, im:imgOf(c)}; }).filter(x=>x.u&&x.p); };
window.parseBB = t => { const out=[]; const parts=t.split(/\{\s*\\?"?item_id\\?"?\s*:/);
 // item_name is read as a whole JSON string (names contain commas: "DELL Pro 16 (FHD+ IPS 300nits, Intel …)");
 // the page has it either as plain JSON ("item_name":"…") or escaped inside a script (\"item_name\":\"…\")
 const un=v=>v.replace(/\\\\/g,'\\').replace(/\\u([0-9a-fA-F]{4})/g,(m,h)=>String.fromCharCode(parseInt(h,16))).replace(/\\"/g,'"').replace(/\\\//g,'/').replace(/\s+/g,' ').trim();
 const str=(b,k)=>{ let m=b.match(new RegExp('\\\\"'+k+'\\\\"\\s*:\\s*\\\\"(.*?)\\\\"(?=\\s*[,}])')); if(m) return un(m[1]);
   m=b.match(new RegExp('(?:^|[{,\\s])"?'+k+'"?\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"')); return m?un(m[1]):null; };
 for(let i=1;i<parts.length;i++){ const b=parts[i].slice(0,2500);
  const g=k=>{ const m=b.match(new RegExp('\\\\?"?'+k+'\\\\?"?\\s*:\\s*\\\\?["\']?([^"\',}\\\\]*)')); return m?m[1].trim():null; };
  out.push({id:(b.match(/^\s*\\?["']?([^"',\\]+)/)||[])[1], n:str(b,'item_name')||(g('item_name')||'').replace(/\\u0026/g,'&'), c:str(b,'item_category2')||g('item_category2'), p:+g('price'), d:+(g('discount')||0)}); }
 return out; };
window.parseAn = html => { const d=new DOMParser().parseFromString(html,'text/html'); const out=[];
 for(const h2 of d.querySelectorAll('h2')){ let el=h2, card=null;
  while(el.parentElement&&el.parentElement!==d.body){ const p=el.parentElement; if(p.querySelectorAll('h2').length!==1) break; el=p; card=el; }
  if(!card) continue; const a=card.querySelector('a[href*="/proizvod/"]'); if(!a) continue;
  const sel=card.querySelector('p'); const old=card.querySelector('span.line-through,[class*="line-through"]');
  const pr=[...card.querySelectorAll('span')].find(s=>/text-lg/.test(s.className));
  const lm=card.textContent.match(/Najni[žz]a cena u prethodnih\s*30 dana\s*([\d.]+)/i); const href=a.getAttribute('href');
  out.push({n:h2.textContent.trim(), s:sel?sel.textContent.trim():'', u:location.origin+href, id:href.split('?')[0].split('/').filter(Boolean).pop(),
   o:old?toN((old.textContent.match(/[\d.]+(,\d+)?/)||[''])[0]):null, p:pr?toN((pr.textContent.match(/[\d.]+(,\d+)?/)||[''])[0]):null, l:lm?toN(lm[1]):null}); }
 return out; };
"""

GIGA_PATHS = ["/tv-audio-video/televizori", "/mobilni-telefoni-tableti-i-oprema/mobilni-telefoni",
 "/mobilni-telefoni-tableti-i-oprema/tablet-racunari", "/laptop-racunari-i-it-oprema/laptop-racunari",
 "/laptop-racunari-i-it-oprema/monitori", "/bela-tehnika/ves-masine/masine-za-pranje-vesa",
 "/bela-tehnika/ves-masine/masine-za-pranje-i-susenje-vesa", "/bela-tehnika/ves-masine/masine-za-susenje-vesa",
 "/bela-tehnika/frizideri/kombinovani-frizideri", "/bela-tehnika/masine-za-pranje-sudova/ugradne-sudomasine",
 "/bela-tehnika/klima-ure%C4%91aji-i-oprema/inverter-klime", "/mali-kucni-aparati/usisivaci", "/tv-audio-video/slusalice",
 "/mali-kuhinjski-aparati/espresso-i-kafe-aparati/espresso-aparati"]
MAG_KEEP = r"^/(bela-tehnika|it-gaming|klime-grejanje|mali-kucni-aparati|sudomasine|telefoni-smart|tv-foto-audio)"
BB_PAGES = ["/textovi/crni-petak-2026", "/textovi/audio-i-video-crni-petak-2026", "/textovi/bela-tehnika-crni-petak-2026",
 "/textovi/crni-petak-top-ponuda", "/textovi/grejanje-i-cist-vazduh-crni-petak-2026", "/textovi/mali-kucni-aparati-crni-petak-2026",
 "/textovi/tehnologija-na-dlanu-crni-petak-2026", "/textovi/televizori-crni-petak-2026"]
BB_SKIP_CATS = r"Brijaci|Depilatori|Epilatori|Fenovi|Prese za kosu|Styleri|Trimeri|Vage|Makaze|Vertikuleri|Agregati|Elektro materijal|Led trake|Gasni"
AN_PATHS = ["/kategorije/tv-audio-i-video/tv/televizori", "/kategorije/it-shop/racunari-i-racunarska-oprema/laptop-racunari",
 "/kategorije/telefoni-i-foto/mobilni-telefoni", "/kategorije/telefoni-i-foto/tableti", "/kategorije/bela-tehnika/ves-masine",
 "/kategorije/bela-tehnika/frizideri", "/kategorije/bela-tehnika/masine-za-pranje-sudova", "/kategorije/bela-tehnika/klima-uredjaji",
 "/kategorije/bela-tehnika/sporeti-rerne-i-ploce", "/kategorije/mali-kucni-aparati/usisivaci",
 "/kategorije/mali-kucni-aparati/aparati-za-kafu", "/kategorije/gaming/konzole"]
WATCH_TERMS = ["SM-X930 Galaxy Tab S11 Ultra 256GB", "LS27FG810", "PlayStation 5 Slim Digital", "PlayStation 5 Slim", "WGB24410BY",
 "65U8Q", "Galaxy S26+ 256GB", "OLED65C61LA", "OLED55G61LW", "OLED55C61LA", "XG27AQDMGR", "AW2725D", "OLED77C61LA", "QE65S99H",
 "OLED42C61LA", "QE65S90H", "iPhone 18 Pro Max 256GB", "iPhone 17 Pro 256GB", "Galaxy S26 256GB", "KGN49LBCF", "EP5547/90",
 "Nintendo Switch 2", "QE55LS03F", "SMS6ECC12E"]
G2_TERMS = ["tablet LTE", "tablet 5G", "Galaxy Tab 5G", "iPad Cellular"]
G3_TERMS = ["laptop 5060", "laptop 5070", "laptop 5080", "laptop 4060", "laptop 4070", "32/1TB/5060", "32/1TB/5070", "32/2TB", "MacBook Pro"]
SIM_RE = r"\b(LTE|4G|5G|Cellular|SIM)\b"

class Browser:
    def __init__(self, pw, headless):
        self.b = pw.chromium.launch(headless=headless)
        self.ctx = self.b.new_context(locale="sr-RS", user_agent=None)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(120000)
        self.page.on("console", lambda m: log("  progress", m.text[5:]) if m.text.startswith("PROG ") else None)
    def go(self, url):
        for k in range(3):
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=90000); break
            except Exception as e:
                log(f"open {url} failed (try {k+1}/3): {str(e).splitlines()[0]}")
                if k == 2: raise
                time.sleep(20)
        time.sleep(2)
        self.decline_cookies()
        self.page.evaluate(JS_COMMON)
    def decline_cookies(self):
        for txt in ["Odbij", "Odbij sve", "Samo neophodni", "Samo neophodne", "Decline", "Reject"]:
            try:
                b = self.page.get_by_role("button", name=re.compile(txt, re.I))
                if b.count():
                    b.first.click(timeout=2000); return
            except Exception:
                pass
    def js(self, code, arg=None):
        return self.page.evaluate(code, arg)
    def close(self):
        self.b.close()

# --------------------------------------------------------------------------------------
# PART 1 – store crawls
# --------------------------------------------------------------------------------------
def crawl_gigatron(br):
    br.go("https://gigatron.rs")
    items = br.js("""async (paths)=>{ const res=await pool(paths,4,async p=>{ const t=await ft2(p+'?akcije=1'); if(!t) return null;
        return parseGiga(t).map(x=>({...x,cat:p.split('/').pop()})); }); return res; }""", GIGA_PATHS)
    out, fails = [], []
    for p, r in zip(GIGA_PATHS, items):
        if r is None: fails.append(p)
        else: out += r
    return out, fails

def search_gigatron(br, terms):
    return br.js("""async (terms)=>{ const r=await pool(terms,4,async q=>{ const t=await ft2('/pretraga?q='+encodeURIComponent(q)); return t?parseGiga(t):null; }); return r; }""", terms)

def crawl_magento(br, home, bases, known=None, light=False):
    br.go(home)
    return br.js(r"""async ([bases,keep,known,light])=>{ const items={}; const fails=[];
      for(const base of bases){ for(let p=1;p<=80;p++){ const t=await ft2(base+(base.includes('?')?'&':'?')+'product_list_limit=60&p='+p);
         if(!t){fails.push(base+' p'+p); break;} let added=0; for(const x of parseMag(t)){ if(x.u&&!items[x.u]){items[x.u]=x; added++;} }
         if(!added) break; await sleep(250);} }
      const kre=new RegExp(keep); const kept=Object.values(items).filter(x=>{ let path=''; try{path=new URL(x.u).pathname}catch(e){} x.cat=path.split('/').slice(-2,-1)[0]; return kre.test(path)&&x.p>=15000&&x.o; });
      const todo=kept.filter(x=>{ const k=known[x.u]; if(k&&k[0]===x.p){ x.l=k[1]; return false; } return !light; });
      await pool(todo,4,async x=>{ const t=await ft2(x.u); x.l=t?lowFrom(t,/Najni[žz]a web cena u prethodnih 30 dana\s*:?\s*([\d.]+)/i):null; x.lf=1; },200);
      return {items:kept, fails, total:Object.keys(items).length, cached:kept.length-todo.length}; }""", [bases, MAG_KEEP, known or {}, light])

def search_magento(br, terms):
    return br.js(r"""async (terms)=>{ const out={}; for(const q of terms){ try{ const t=await ft('/catalogsearch/result/?q='+encodeURIComponent(q)+'&product_list_limit=60');
        if(!/catalogsearch/.test(__lastUrl)){ const d=new DOMParser().parseFromString(t,'text/html'); const h=d.querySelector('h1');
          const fp=d.querySelector('.product-info-main [data-price-type="finalPrice"]'), op=d.querySelector('.product-info-main [data-price-type="oldPrice"]');
          let p=fp?+fp.getAttribute('data-price-amount'):null,o=op?+op.getAttribute('data-price-amount'):null; if(p&&o&&p>o){const z=p;p=o;o=z;}
          out[q]=[{n:h?h.textContent.trim():'',u:__lastUrl,p,o:o>p?o:null,l:lowFrom(t,/Najni[žz]a web cena u prethodnih 30 dana\s*:?\s*([\d.]+)/i)}]; }
        else out[q]=parseMag(t); }catch(e){ out[q]=null; } await sleep(400);} return out; }""", terms)


def crawl_bigbang(br):
    br.go("https://www.bigbang.rs")
    return br.js("""async ([pages,skip])=>{ const items={}; const seen=new Set(pages); const fails=[]; let queue=[...pages];
      while(queue.length){ const batch=queue.splice(0,4); await Promise.all(batch.map(async p=>{ const t=await ft2(p); if(!t){fails.push(p);return;}
        parseBB(t).forEach(x=>{ if(x.id&&!items[x.id]) items[x.id]=x; });
        (t.match(/\\/textovi\\/[a-z0-9-]*(crni-petak|black-friday)[a-z0-9-]*/g)||[]).forEach(u=>{ if(!seen.has(u)&&!/lepota/.test(u)){seen.add(u); queue.push(u);} }); }));
        await sleep(300); }
      const sk=new RegExp(skip); return {items:Object.values(items).filter(x=>x.d>0&&x.p>=15000&&!sk.test(x.c||'')), fails, pages:seen.size}; }""", [BB_PAGES, BB_SKIP_CATS])

def search_bigbang(br, terms):
    return br.js("""async (terms)=>{ const out={}; for(const q of terms){ const t=await ft2('/search?q='+encodeURIComponent(q)); out[q]=t?parseBB(t):null; await sleep(400);} return out; }""", terms)

def crawl_ananas(br):
    br.go("https://ananas.rs")
    return br.js("""async (paths)=>{ let promos=[]; const t0=await ft2('/promo/crni-petak'); if(t0) promos=[...new Set(t0.match(/\\/promo\\/[a-z0-9-]*crni-petak[a-z0-9-]*/g)||[])];
      const all=[...paths,...promos]; const items={}; const fails=[];
      await pool(all,4,async p=>{ const cat=p.split('/').pop(); for(let n=1;n<=8;n++){ const t=await ft2(p+'?page='+n); if(!t){fails.push(p+' p'+n);break;}
         let added=0; parseAn(t).forEach(x=>{ if(!items[x.id]){x.cat=cat; items[x.id]=x; added++;} }); if(!added) break; await sleep(300);} },300);
      return {all:Object.values(items), fails}; }""", AN_PATHS)

def search_ananas(br, terms):
    return br.js("""async (terms)=>{ const out={}; for(const q of terms){ const t=await ft2('/pretraga?query='+encodeURIComponent(q)); out[q]=t?parseAn(t):null; await sleep(400);} return out; }""", terms)

def emmezeta_status(br):
    br.go("https://www.emmezeta.rs/akcijska-ponuda")
    txt = br.js("document.body.innerText")
    if re.search(r"\d[\d.]*,\d{2}\s*RSD|\d[\d.]+\s*RSD", txt or ""):
        return "Emmezeta /akcijska-ponuda shows priced items – check manually"
    return "Emmezeta /akcijska-ponuda shows only club-card category tiles (no itemised priced deals)"

# --------------------------------------------------------------------------------------
# PART 3 – pametno.rs
# --------------------------------------------------------------------------------------
JS_PAMETNO = r"""
async (terms) => {
 const sleep=ms=>new Promise(r=>setTimeout(r,ms)); const nz=s=>s.toLowerCase().replace(/[^a-z0-9]/g,'');
 window.__done=0; window.__err500=0;
 async function get(u){ for(let k=0;k<5;k++){ const c=new AbortController(); const tm=setTimeout(()=>c.abort(),30000);
   try{ const r=await fetch(u,{signal:c.signal}); clearTimeout(tm); if(r.status===500||r.status===429){ __err500++; await sleep(20000+Math.random()*20000); continue;} return await r.text(); }
   catch(e){ clearTimeout(tm); await sleep(8000);} } return null; }
 async function search(q){ const t=await get('/search.php?q='+encodeURIComponent(q)); await sleep(5500); if(t===null) return null;
   const d=new DOMParser().parseFromString(t,'text/html'); return [...new Set([...d.querySelectorAll('a[href]')].map(a=>a.getAttribute('href').split('?')[0]).filter(h=>/-\d{6,}$/.test(h)))]; }
 async function job(q){ let links=await search(q); if(links===null) return {e:'ERR'};
   if(!links.length){ const c=q.replace(/[^A-Za-z0-9]/g,''); if(!/\s/.test(q)&&c.length>9){ links=await search(q.slice(0,-3)); if(links===null) return {e:'ERR'}; } }
   if(!links.length) return {e:'NONE'};
   const qn=nz(q.split(' ').filter(w=>/\d/.test(w)).join('')||q); const pick=links.find(h=>nz(h).includes(qn))||links[0];
   const t=await get(pick); await sleep(5500); if(t===null) return {e:'ERR',u:pick};
   const d=new DOMParser().parseFromString(t,'text/html'); const best={};
   d.querySelectorAll('div.offer').forEach(o=>{ const lg=o.querySelector('.offer__store-logo');
     const st=((lg&&lg.getAttribute('alt'))||((o.querySelector('.offer__store')||{}).textContent)||'').trim().replace(/\s+\d(\.\d)?$/,'');
     const p=+(((o.querySelector('.offer__price')||{}).textContent||'').replace(/,\d+/,'').replace(/[^\d]/g,''));
     if(st&&p>0&&(!best[st]||p<best[st])) best[st]=p; });
   const arr=Object.entries(best).sort((a,b)=>a[1]-b[1]); const ps=arr.map(x=>x[1]);
   const med=ps.length?(ps.length%2?ps[(ps.length-1)/2]:(ps[ps.length/2-1]+ps[ps.length/2])/2):null;
   const m=pick.match(/^\/([^\/]+)\/(.*)-(\d+)$/)||['','','',''];
   return {u:'https://www.pametno.rs/'+m[1]+'/p-'+m[3], cat:m[1], slug:m[2], t:((d.querySelector('h1')||{}).textContent||'').trim().replace(/\s+/g,' '),
           n:arr.length, b:ps[0]||null, bs:arr[0]?arr[0][0]:'', s2:ps[1]||null, md:med, hi:ps[ps.length-1]||null,
           nx:arr.slice(1,3).map(x=>x[0]+' '+x[1]).join(', '), of:Object.fromEntries(arr)}; }
 const res=new Array(terms.length).fill(null); let next=0;
 await Promise.all([0,1].map(async w=>{ await sleep(w*2700); while(next<terms.length){ const i=next++; try{ res[i]=await job(terms[i]); }catch(e){ res[i]={e:'ERR'}; } __done++; } }));
 return res; }
"""

def run_pametno(br, terms, cache_name="pametno.json"):
    cache = load(cache_name) or {}
    todo = [t for t in terms if t not in cache or (cache[t] or {}).get("e") == "ERR"]
    log(f"pametno: {len(terms)} terms, {len(todo)} to fetch")
    br.go("https://www.pametno.rs")
    CH = 40   # chunks so progress is saved
    for k in range(0, len(todo), CH):
        part = todo[k:k + CH]
        try:
            res = br.js(JS_PAMETNO, part)
        except Exception as e:
            log("pametno chunk failed:", e); br.go("https://www.pametno.rs"); continue
        for t, r in zip(part, res): cache[t] = r
        save(cache_name, cache)
        log(f"pametno {min(k + CH, len(todo))}/{len(todo)}")
    return cache

# --------------------------------------------------------------------------------------
# Terms / matching / verdicts
# --------------------------------------------------------------------------------------
BRANDS = set("""SAMSUNG LG SONY PHILIPS HISENSE TCL GORENJE BOSCH BEKO CANDY HAIER VOX TESLA WHIRLPOOL INDESIT ELECTROLUX MIELE XIAOMI
APPLE ASUS LENOVO HP ACER MSI DELL GIGABYTE MOTOROLA HONOR HUAWEI DREAME ROBOROCK DYSON ROWENTA TEFAL DELONGHI KRUPS NESPRESSO MIDEA
GREE FOX UNION DIGITECH VIVAX JBL SONOS DJI INSTA360 GARMIN NINJA KARCHER AOC BENQ DOOGEE AMAZON LIEBHERR SAGE HEINNER GAGGIA ARZUM
OUKITEL STADLER ZEPTER DAIKIN EPSON EDIFIER LOGITECH BEATS IROBOT DIMPLEX NOBO BEHA TESY PROSTO VENTING ARIETE BERLINGER""".split())
JUNK = re.compile(r"^(\d+(GB|TB|MAH|W|L|BTU|KG|HZ|MM|CM|V|PA|K)|\d+GB/\d+(GB|TB)?|\d+/\d+(GB|TB)?|\d+X\d+|(I[3579]|U[579]|R[3579]|C[357])\d+[A-Z]*)$", re.I)
CATWORDS = re.compile(r"^(mašina|masina|za|pranje|sušenje|susenje|veša|vesa|kombinovani|frižider|frizider|ugradna|ugradni|sudove|sudova|inverter|klima|uređaj|uredjaj|espresso|espreso|aparat|kafu|usisivač|usisivac|štapni|stapni|robot|smart|televizor|tv|uhd|ultra|hd|4k|full|led|monitor|električni|elektricni|šporet|sporet|rerna|ploča|ploca|set|sivi|crni|beli|bela|crna|siva|grey|gray|black|white|silver|inox|i|sa|u|od|laptop|tablet|mobilni|telefon|enterprise|edition|wi-fi|wifi|zvučnik|zvucnik|bežični|dron|kamera|akciona|prečišćivač|odvlaživač|radijator|norveški|pegla|parna|stanica|friteza|blender|vazduha|qled|oled|uled|miniled|vision|ai)$", re.I)
nz = lambda s: re.sub(r"[^A-Za-z0-9]", "", s)

def term_for(name):
    codes = []
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/\.+]*", name):
        t = t.strip(".-/,"); t2 = nz(t)
        if len(t2) < 5 or not re.search(r"[A-Za-z]", t2) or not re.search(r"\d", t2): continue
        if JUNK.match(t2) or JUNK.match(t) or ("/" in t and re.search(r"GB|TB", t, re.I)): continue
        codes.append(t)
    if codes:
        b = max(codes, key=lambda t: len(nz(t)))
        if len(nz(b)) < 7:
            br = next((w.upper().strip(",") for w in name.split()[:3] if w.upper().strip(",") in BRANDS), name.split()[0].upper())
            return b if br in b.upper() else f"{br} {b}"
        return b
    words = [w for w in re.findall(r"[\w+]+", name) if not CATWORDS.match(w) and not re.fullmatch(r"\d+(/\d+)?(GB|TB)?", w, re.I) and len(w) > 1]
    return " ".join(words[:4])

VARS = ["PRO", "ULTRA", "PLUS", "+", "LITE", "MAX", "FE", "SLIM", "MINI", "EDGE", "STATION", "COMBO"]
def variants(s):
    s = s.upper()
    for x in ["ULTRA HD", "MINI LED", "MINILED", "MINI-LED", "QD-MINI"]: s = s.replace(x, "")
    v = set()
    for w in VARS:
        if w == "+":
            if re.search(r"\w\+(\s|$)", s): v.add("+")
        elif re.search(r"(?<![A-Z])" + w + r"(?![A-Z])", s): v.add(w)
    return v
def storage(s):
    return {a + b for a, b in re.findall(r"(\d+)\s*(GB|TB)", s.upper()) if not (b == "GB" and int(a) <= 24)}

def match_check(it, r):
    if r is None: return "NOT CHECKED"
    if r.get("e") == "NONE": return "NOT ON PAMETNO"
    if r.get("e"): return "LOOKUP FAILED"
    if not r["n"]: return "LISTED, NO CURRENT OFFERS"
    if variants(it["name"]) != variants(r["t"]): return "MODEL VARIANT DIFFERS"
    if re.search(r"telefon|tablet|laptop|racunar|iphone|galaxy|pad|macbook", it["cat"] + " " + it["name"], re.I):
        a, b = storage(it["name"]), storage(r["t"])
        if a and b and not (a & b): return "STORAGE DIFFERS"
    if re.search(r"oprema|baterij|dodatn|punjac|futrol|filter|zastitn|folij", r["cat"]) or re.match(r"(LCD|Baterija|Futrola|Maska|Staklo|Zaštitno|Punja|Zamenski)", r["t"], re.I):
        return "UNCERTAIN MATCH"
    if len(nz(it["term"])) < 8 and it["name"].split()[0].lower() not in (r["slug"] + r["t"]).lower(): return "UNCERTAIN MATCH"
    return "OK"

def market_verdict(P, r):
    B, M, n = r["b"], r["md"], r["n"]
    if n == 1: return "SINGLE SELLER"
    if P <= B * 1.01 and M and P <= M * 0.92 and n >= 3: return "BUY-WORTHY"
    if P < B * 0.99: return "BEST IN MARKET"
    if P <= B * 1.01: return "GOOD"
    if P <= B * 1.05: return "OK"
    return "SKIP"

def own_verdict(P, claimed, own30, mkt):
    if own30:
        real = 1 - P / own30
        if real >= 0.05:
            v = "REAL CUT"
            if mkt and P <= mkt * 1.01: v += " – best price in market"
            elif mkt and P > mkt * 1.03: v += " – but cheaper elsewhere"
            return v
        if P > own30 * 1.02: return "PRICE RAISED – above its own 30-day low"
        return "FAKE – no real cut" if claimed >= 0.10 else "No real change"
    if mkt is None: return "Unverified"
    if P <= mkt * 0.97: return "BELOW MARKET LOW"
    if P <= mkt * 1.01: return "At market low"
    return "Above market low"

def analyse(items, pm):
    for it in items:
        if not it.get("term"): it["term"] = term_for(it["name"])
        P = it["p"]
        it["claimed"] = round(1 - P / it["o"], 4) if it.get("o") else 0
        own = it.get("l")
        it["own_src"] = "store"
        # Our own record only counts for the time BEFORE the current price began (that is the legal reference for a reduction):
        #  - store states a 30-day low, but we saw a clearly lower price in the 30 days before this price began -> use ours
        #  - store states none: use the lowest price we saw before this price began; or, if the price has not moved for 30 days
        #    in our record, the price itself (a permanent "discount" is no reduction); otherwise we cannot tell -> unverified
        pre, run = it.get("pre_low"), it.get("run_days", 0)
        if own and pre and pre < own * 0.98:
            own = pre; it["own_src"] = "our record"
        elif not own and pre:
            own = pre; it["own_src"] = "our record"
        elif not own and run >= 30:
            own = P; it["own_src"] = "our record"
        it["l_used"] = own
        it["real"] = round(1 - P / own, 4) if own else None
        r = pm.get(it["term"])
        c = match_check(it, r)
        it["mcheck"] = c
        it["r"] = r if (r and not r.get("e")) else None
        if c == "OK" and r.get("b") and r["b"] < P * 0.3 and P < r["b"] * 20: c = "UNCERTAIN MATCH"   # e.g. a small Wacom for a 58k one
        if c == "OK":
            it["mkt"] = r["b"]; it["mv"] = market_verdict(P, r)
        elif it.get("xs"):          # no pametno result -> cheapest same model at the other crawled stores
            it["mkt"] = it["xs"]; it["mv"] = ("CROSS-STORE: cheapest of crawled stores" if P <= it["xs"] * 1.01
                                             else f"CROSS-STORE: cheaper at {it['xs_store']}")
        else:
            it["mkt"] = None; it["mv"] = c
        # A single wild price in our own record (e.g. a listing parsed from the wrong product card) must not create a
        # "real cut": distrust our record when it is far above today's price or above the market (store-stated lows are kept).
        if it["own_src"] == "our record" and own and (own > P * 2.5 or (it["mkt"] and own > it["mkt"] * 1.6)):
            own = None; it["l_used"] = None; it["real"] = None; it["own_src"] = "store"; it["glitch"] = True
        v = own_verdict(P, it["claimed"], own, it["mkt"])
        if own and it["own_src"] == "our record": v += " (vs our own 30-day record)"
        it["v"] = v
    return items

def code_keys(name):
    """Model-code tokens used to match the same article across stores."""
    out = set()
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-\.+]*", name):      # '/' separates: "i7/16/512GB/5060" is specs, not a code
        t2 = nz(t).upper()
        if len(t2) >= 6 and re.search(r"[A-Z]", t2) and re.search(r"\d", t2) and not JUNK.match(t2):
            out.add(t2)
    return out

def cross_store(all_items, items):
    """For each promo item: cheapest price of the same model code at a different crawled store."""
    idx = {}
    for a in all_items:
        for k in code_keys(a["name"]):
            idx.setdefault(k, []).append(a)
    for it in items:
        best = None
        for k in code_keys(it["name"]):
            for a in idx.get(k, []):
                if a["store"] == it["store"] or not a.get("p"): continue
                if variants(a["name"]) != variants(it["name"]): continue
                if a["p"] < it["p"] * 0.4: continue      # accessories / parts guard
                if best is None or a["p"] < best["p"]: best = a
        if best: it["xs"], it["xs_store"] = best["p"], best["store"]
    return items

# --------------------------------------------------------------------------------------
# Watch groups helpers
# --------------------------------------------------------------------------------------

TAB_LINE = re.compile(r"\b(tab|tablet|ipad|pad|matepad|mediapad)\b", re.I)
TAB_JUNK = re.compile(r"futrol|maska|case\b|cover|torb|staklo|folij|zaštit|zastit|olovk|pencil|\bpen\b|tastatur|keyboard|punja|kabl|adapter|holder|držač|drzac|stalak|nosač|refurb|refab|outlet|polovn|dečij|decij|kids", re.I)
def tablet_info(name):
    """Tablet with SIM and RAM ≥ 8 GB? → dict(ram, sto, screen, net, score, label) or None."""
    if not TAB_LINE.search(name) or TAB_JUNK.search(name): return None
    if re.search(r"\b(laptop|notebook|telefon|phone|smartphone|sat|watch|monitor|televizor)\b", name, re.I) and not re.search(r"ipad|galaxy tab", name, re.I): return None
    net = re.search(r"\b(5G|LTE|4G|Cellular|SIM)\b", name, re.I)
    if not net: return None
    ram = None
    m = re.search(r"\b(\d{1,2})\s*(?:GB)?\s*[/+]\s*(64|128|256|512|1024|1|2)\s*(?:GB|TB)?\b", name, re.I) or re.search(r"\b(\d{1,2})\s*GB\s*RAM", name, re.I) or re.search(r"RAM\s*(\d{1,2})\s*GB", name, re.I)
    if m and 2 <= int(m.group(1)) <= 24: ram = int(m.group(1))
    sto = 0
    for v, u in re.findall(r"(\d{1,4})\s*(GB|TB)\b", name, re.I):
        g = int(v) * (1024 if u.upper() == "TB" else 1)
        if g >= 32 and g != ram: sto = max(sto, g)
    line = 0
    if re.search(r"ipad", name, re.I):
        if re.search(r"ipad\s*pro", name, re.I): ram = ram or (16 if sto >= 1024 else 8); line = 9
        elif re.search(r"ipad\s*air", name, re.I) and re.search(r"\bM[1-9]\b|2024|2025|2026", name, re.I): ram = ram or 8; line = 6
        elif re.search(r"ipad\s*mini", name, re.I) and re.search(r"A17|2024|2026|7\.?\s*gen|\(7|nano-texture|standard glass", name, re.I): ram = ram or 8; line = 5
    if not ram and re.search(r"Tab(let)?\s*S\d+\s*(Ultra|\+|Plus)|Tab(let)?\s*S\d+(?!\s*(FE|Lite))\b", name, re.I): ram = 12   # Galaxy Tab S Ultra/+/base: 12 GB
    elif not ram and re.search(r"Tab(let)?\s*S\d+\s*FE", name, re.I): ram = 8
    if not ram or ram < 8: return None
    if re.search(r"Tab(let)?\s*S\d+\s*Ultra", name, re.I): line = 9
    elif re.search(r"Tab(let)?\s*S\d+\s*(\+|Plus)(?!.*FE)", name, re.I) and not re.search(r"FE", name): line = 8
    elif re.search(r"Tab(let)?\s*S\d+\s*FE", name, re.I): line = 5
    elif re.search(r"Tab(let)?\s*S\d+(?!\s*(FE|Lite))\b", name, re.I) and not re.search(r"Lite", name, re.I): line = 7
    elif re.search(r"Xiaomi\s*Pad\s*\d+\s*(Pro|Ultra)|OnePlus\s*Pad|MatePad\s*Pro|Tab\s*P1\d|Yoga\s*Tab|Legion\s*Tab|Honor\s*Pad\s*\d+\s*Pro", name, re.I): line = max(line, 6)
    elif re.search(r"Redmi\s*Pad\s*\d*\s*Pro|Xiaomi\s*Pad\s*\d+|Poco\s*Pad|Idea\s*Tab\s*Pro|MatePad\s*\d+", name, re.I): line = max(line, 4)
    if line < 4: return None      # "good specs": upper mid-range and flagships only (no budget A-series / Lite / no-name)
    scr = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:\"|''|”|-?\s?inch|in\b|incha|\s?col)", name, re.I)
    screen = float(scr.group(1).replace(",", ".")) if scr and 7 <= float(scr.group(1).replace(",", ".")) <= 15 else None
    score = ram * 3 + (min(sto, 1024) / 128) * 2 + line * 3 + (screen or 11)
    n5 = net.group(1).upper(); n5 = "5G" if n5 == "5G" else "LTE"
    label = f"{n5} · {ram} GB RAM · {sto if sto < 1024 else sto // 1024}{'GB' if sto < 1024 else 'TB'}" + (f" · {screen:g}\"" if screen else "") if sto else f"{n5} · {ram} GB RAM" + (f" · {screen:g}\"" if screen else "")
    return dict(ram=ram, sto=sto, screen=screen, net=n5, score=round(score, 1), label=label)

# laptop GPU → dedicated video memory (laptop versions); used when the name doesn't state it
VRAM = [(r"RTX\s*PRO\s*5000", 24), (r"RTX\s*PRO\s*4000", 16), (r"RTX\s*PRO\s*3000", 12), (r"RTX\s*PRO\s*2000", 8), (r"RTX\s*PRO\s*1000", 8),
        (r"RTX\s*5000\s*Ada", 16), (r"RTX\s*4000\s*Ada", 12), (r"RTX\s*3500\s*Ada", 12), (r"RTX\s*A5500", 16), (r"RTX\s*A5000", 16),
        (r"RTX\s*-?5090", 24), (r"RTX\s*-?5080", 16), (r"RTX\s*-?5070\s*Ti", 12), (r"RTX\s*-?4090", 16), (r"RTX\s*-?4080", 12),
        (r"RTX\s*-?3080\s*Ti", 16), (r"RTX\s*-?3080", 8), (r"RTX\s*-?50[5-7]0", 8), (r"RTX\s*-?40[5-7]0", 8)]
GPU_RANK = {24: 10, 16: 8, 12: 6}
LAP_JUNK = re.compile(r"torb|ranac|futrol|punja|adapter|stalak|hladnja|dock|miš|mis\b|tastatur|monitor|desktop|\bPC\b|all.in.one|mini pc|refurb|outlet|polovn|tower|BC\s*(?:GROUP|COMP)|ra[čc]unar\b|ku[ćc]i[šs]te|X3D|grafi[čc]ka|WINDFORCE|VENTUS|EAGLE|GamingPro", re.I)
def laptop_g4(name, cat=""):
    """Laptop with ≥32 GB RAM and ≥12 GB dedicated graphics memory → dict(ram, vram, gpu, score, label) or None."""
    if LAP_JUNK.search(name): return None
    if not (re.search(r"laptop|notebook|macbook|zenbook|vivobook|thinkpad|legion|rog|tuf|predator|nitro|alienware|zephyrus|omen|victus|aorus|aero|pro max|precision|proart|stealth|raider|titan|xps|spectre|zbook", name, re.I) or re.search(r"laptop", cat, re.I)): return None
    g = re.search(r"\bRTX\s*-?\s*(PRO\s*\d{3,4}|A\d{4}|\d{4}\s*(?:Ti|Ada)?)", name, re.I)
    if not g: return None
    gpu = "RTX " + re.sub(r"\s+", " ", g.group(1).upper()).strip().replace("TI", "Ti").replace("ADA", "Ada")
    vram = None
    m = re.search(r"RTX[^,/]{0,22}?(\d{1,2})\s*GB", name, re.I) or re.search(r"(\d{1,2})\s*GB\s*(?:GDDR\d|VRAM)", name, re.I)
    if m and 4 <= int(m.group(1)) <= 32: vram = int(m.group(1))
    if vram is None:
        for pat, v in VRAM:
            if re.search(pat, name, re.I): vram = v; break
    if not vram or vram < 12: return None
    ram = None
    for z in re.finditer(r"\b(16|24|32|36|48|64|96|128)\s*(?:GB|G)\b(?!\s*(?:SSD|HDD|GDDR|VRAM))", name, re.I):
        if vram and int(z.group(1)) == vram and re.search(r"RTX[^,]{0,22}" + z.group(0), name, re.I): continue
        ram = max(ram or 0, int(z.group(1)))
    m = re.search(r"\b(16|24|32|48|64|96|128)\s*/\s*(?:\d{3,4}\s*GB|[124]\s*TB)", name, re.I)
    if m: ram = max(ram or 0, int(m.group(1)))
    if not ram or ram < 32: return None
    sto = re.search(r"\b([124])\s*TB\b", name, re.I)
    scr = re.search(r"\b(1[3-8](?:[.,]\d)?)\s*(?:\"|''|”|″|inch|in[čc]a)", name, re.I)
    score = vram * 2 + ram / 4 + (int(sto.group(1)) * 2 if sto else 0)
    label = f"{gpu} {vram} GB · {ram} GB RAM" + (f" · {sto.group(1)} TB" if sto else "") + (f" · {scr.group(1).replace(',', '.')}\"" if scr else "")
    return dict(ram=ram, vram=vram, gpu=gpu, score=score, label=label)

def tablet_spec(name):
    ram = re.search(r"(\d{1,2})\s*(?:GB)?\s*/\s*(\d{2,4})\s*GB", name)
    sto = storage(name)
    sim = re.search(SIM_RE, name, re.I)
    return f"{sim.group(1) if sim else '?'} / {ram.group(1) + 'GB RAM' if ram else '?'} / {', '.join(sorted(sto)) or '?'}"

# --------------------------------------------------------------------------------------
# Notification
# --------------------------------------------------------------------------------------
def notify(title, body):
    if sys.platform == "darwin":
        try:
            subprocess.run(["osascript", "-e", f'display notification {json.dumps(body[:240])} with title {json.dumps(title)}'], timeout=10)
        except Exception: pass
    topic = CFG.get("ntfy_topic")
    if topic:
        try:
            import urllib.request
            req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), headers={"Title": title.encode("utf-8").decode("latin-1", "ignore")})
            urllib.request.urlopen(req, timeout=20)
        except Exception as e:
            log("ntfy failed:", e)

# --------------------------------------------------------------------------------------
# MAIN
# --------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pametno", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="don't write the online database")
    ap.add_argument("--show", action="store_true", help="show the browser window")
    ap.add_argument("--only", help="crawl one store, a comma list of stores, or a group of small shops (small1…small6 – see catalog.GEN_GROUPS) (gigatron|winwin|bigbang|ananas|pcpractic|eurotehna|tehnomedia|inelektronik|jakov|istyle|shoppster|emmezeta|uspon|laptopcentar|gstore) or 'pametno' or 'abroad', then stop")
    ap.add_argument("--light", action="store_true", help="light intraday crawl: first pages of every category, no product pages")
    ap.add_argument("--combine", nargs="+", help="folders with the parallel jobs' results to merge and analyse")
    ap.add_argument("--refresh", action="store_true", help="intraday update: merge light crawls into the morning catalogue; website + history")
    a = ap.parse_args()
    if a.refresh: a.no_pametno = True
    if CFG.get("stop_after") and TODAY > CFG["stop_after"]:
        notify("Store promotions", "Black Friday checker: season is over – you can remove the scheduled job."); return
    fails, problems = [], []
    t_start = time.time()
    if a.only == "pametno":
        return pametno_job(a)
    if a.only == "abroad":     # prices of the same products in the region and online (abroad.py)
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("abroad", HERE / "abroad.py"); _ab = _iu.module_from_spec(_sp); _sp.loader.exec_module(_ab)
        if (HERE / "abroad_probe.json").exists():      # candidate shops to test from GitHub's servers (one line each in probe.log)
            try: _ab.probe(OUT)
            except Exception as e: log(f"abroad probe failed: {e}")
        if not a.light: _ab.job(OUT)                    # the lookups themselves: full runs only
        return
    light_counts = None
    if a.combine:
        raw, pm_fresh, light_counts = combine_parts(a.combine, fails, refresh=a.refresh)
    else:
        raw = load("raw.json") or {}
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = Browser(pw, headless=not a.show)
            try: crawl(br, raw, fails, only=a.only, light=a.light)
            finally: br.close()
        if a.only:
            st = ", ".join(STORE_NAME.get(o, o) for o in only_list(a.only))
            for o in only_list(a.only):
                if o in ("gigatron", "winwin", "pcpractic", "eurotehna", "shoppster", "emmezeta", "uspon", "laptopcentar", "gstore") or o in _cat.GEN_KEYS:
                    lows_its = list(raw.get("full_" + o, [])) + [x for x in raw.get(o, []) if isinstance(x, dict)]
                    (OUT / f"lows_{o}.json").write_text(json.dumps(updated_lows(o, lows_its), separators=(",", ":")), encoding="utf-8")
            save("fails.json", fails)
            log(f"{st}: done in {(time.time() - t_start) / 60:.0f} min"); return
    # the price history lives in the database too – rebuild the local copy if the GitHub cache was lost
    import db
    if db.enabled() and not (HERE / "history.sqlite").exists():
        try: db.restore_history(HERE / "history.sqlite", log=log)
        except Exception as e: problems.append(f"history restore from the database failed: {e}")
    for k_, st_ in STORE_NAME.items():   # a shop that blocks automated visits: its prices as listed on pametno.rs today
        if raw.get("full_" + k_) or not any(f.startswith(f"{st_} blocked by bot protection") for f in fails): continue
        pmc = dict(sload("pametno_cache.json", {}) or {}); pmc.update(pm_fresh if a.combine else {})
        ext = external_items(st_); have = {x["u"] for x in ext}
        cur = [x for x in pametno_store_items(st_, pmc) if x["u"] not in have]
        old = [x for x in last_known_items(st_) if x["u"] not in have]
        raw["full_" + k_] = ext + cur + old
        log(f"{st_}: shop blocks automated visits – {len(ext)} prices from the external source + {len(cur)} from pametno.rs today + {len(old)} last-known prices (shown with their date)")
    pmc_ = dict(sload("pametno_cache.json", {}) or {}); pmc_.update(pm_fresh if a.combine else {})
    for k_, st_ in PAMETNO_SHOPS.items():   # shops we don't crawl: the prices they list on pametno.rs today
        if raw.get("full_" + k_): continue
        raw["full_" + k_] = pametno_store_items(st_, pmc_)
    n_pm = {st_: len(raw["full_" + k_]) for k_, st_ in PAMETNO_SHOPS.items()}
    log("pametno.rs-only shops: " + ", ".join(f"{st_} {n}" for st_, n in n_pm.items()))
    items, all_items, drops, counts, all_full = assemble(raw)
    try:    # product photos (shown on the website only when a visitor turns photos on): url -> image url, kept for today's articles
        old_im = sload("images.json", {}) or {}; cur = {x.get("u") for x in all_items if x.get("u")}; im = {u: v for u, v in old_im.items() if u in cur}
        for k_ in [k for k in raw if k.startswith("full_")]:
            for x in raw.get(k_) or []:
                if isinstance(x, dict) and x.get("im") and x.get("u"): im[x["u"]] = x["im"]
        ssave("images.json", im); log(f"product photos: {len(im)} articles have one")
    except Exception as e: log(f"product photos skipped: {e!r}")
    problems += health_check(counts, light_counts, fails, refresh=a.refresh)
    watch = build_watch_candidates(raw, all_items)
    # ---- pametno (market comparison)
    terms = pametno_terms(items, all_items, watch)
    ssave("pametno_terms.json", terms)            # tomorrow's parallel pametno job works on this list
    tp = {}
    for x in list(items) + list(watch):
        t_ = x.get("term") or term_for(x["name"]); tp[t_] = min(tp.get(t_, x["p"]), x["p"])
    ssave("pametno_tp.json", tp)                  # our price per term – a lookup is repeated when it moves >3%
    cache = sload("pametno_cache.json", {}) or {}
    if a.combine:
        cache.update(pm_fresh)
    elif not a.no_pametno and CFG.get("pametno_scope", "promos") != "none":
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = Browser(pw, headless=not a.show)
            try:
                for t_, r_ in run_pametno(br, terms).items():
                    if r_ is not None: cache[t_] = dict(r_, d=TODAY, pp=tp.get(t_))
            finally: br.close()
    cache = {t_: r_ for t_, r_ in cache.items() if r_ and age_days(r_.get("d", TODAY)) <= 30}
    ssave("pametno_cache.json", cache)
    pm = {t_: r_ for t_, r_ in cache.items() if age_days(r_.get("d", TODAY)) <= PM_DAYS}
    analyse(items, pm)
    for w in watch:
        r = pm.get(w["term"]); w["r"] = r if (r and not r.get("e")) else None
    save("items.json", items)
    prev = set()
    if db.enabled():
        try: prev = db.previous_real_cuts(TODAY)
        except Exception as e: log("database read failed:", e)
    report, ctx = write_outputs(items, watch, raw, pm, fails, all_items=all_items, drops=drops, prev=prev)
    # ---- online database (replaces Google Sheets)
    if a.dry_run:
        log("database: dry run – nothing written")
    elif not db.enabled():
        log("database: SUPABASE_SERVICE_KEY not set – skipped"); report += "\n\nDatabase: not connected yet (secret SUPABASE_SERVICE_KEY missing)."
    else:
        try:
            db.push_history(HERE / "history.sqlite", log=log)
            if REMAPPED: db.push_points_for(HERE / "history.sqlite", REMAPPED, log=log)
            db.push_articles(all_full, TODAY, full=not a.refresh, hist_sqlite=HERE / "history.sqlite", specs=sload("specs.json", {}), log=log)
            db.push_run(TODAY, "refresh" if a.refresh else "full", items, ctx["wrows"], ctx["drop_rows"], ctx["summ"], ctx["cat_counts"], report, problems, log=log)
        except Exception as e:
            import traceback; log("database write failed:\n" + traceback.format_exc()); problems.append(f"database write failed: {str(e)[:300]}")
        if not a.refresh:
            try: db.import_sheets(log=log)      # one-time copy of the old Google Sheets; does nothing once done
            except Exception as e: log("Google Sheets import failed:", e)
    if WARNINGS:
        report = "ℹ NOTE:\n" + "\n".join("• " + x for x in WARNINGS) + "\n\n" + report
    if problems:
        report = "⚠ PROBLEMS – check the run log:\n" + "\n".join("• " + x for x in problems) + "\n\n" + report
    (OUT / "report.txt").write_text(report, encoding="utf-8")
    extra = load("site_extra.json") or {}; extra["problems"] = problems; save("site_extra.json", extra)
    try:
        if raw.get("_partial"): raise RuntimeError("partial catalogue – website not rebuilt")
        import importlib.util
        spec = importlib.util.spec_from_file_location("pw_site", HERE / "pw_site.py"); pw_site = importlib.util.module_from_spec(spec); spec.loader.exec_module(pw_site)
        page = pw_site.build(OUT, TODAY); log("website:", page)
        if CFG.get("open_site"): subprocess.run(["open", str(page)])
    except Exception as e:
        import traceback; log("website build failed:", traceback.format_exc()); problems.append("website build failed")
    usage = ""
    if not a.refresh and db.enabled():
        try: usage = db.usage_summary(); log(usage)
        except Exception as e: log("website usage summary failed:", e)
    if not a.refresh: notify(f"Store promotions – {TODAY}", (usage + "\n\n" if usage else "") + report)   # usage stays private (not on the site)
    elif problems: notify(f"Price watch problem – {TODAY}", report[:1500])
    if not a.dry_run and db.enabled():
        try: db.send_daily_report(TODAY, dt.datetime.now(TZ).hour, log=log)
        except Exception as e: log("daily report e-mail failed:", e); problems.append(f"daily report e-mail failed: {str(e)[:200]}")
        if not raw.get("_partial"):
            try: db.send_price_alerts([x for x in all_full if not x.get("asof")], log=log)
            except Exception as e: log("price alerts failed:", e); problems.append(f"price alerts failed: {str(e)[:200]}")
            if dt.datetime.now(TZ).hour >= 6:
                try: db.send_weekly(TODAY, log=log)
                except Exception as e: log("weekly e-mail failed:", e); problems.append(f"weekly e-mail failed: {str(e)[:200]}")
    log("done" + (f" with {len(problems)} problem(s): " + "; ".join(problems) if problems else ""))
    if problems: sys.exit(1)      # a failed GitHub run → GitHub e-mails the owner

WARNINGS = []      # reported in the e-mail/report, but do not fail the run

def health_check(counts, light_counts, fails, refresh=False):
    """Problems worth an alert: a store with no articles, a big drop in a store's article count, a crashed job."""
    skip = [x.lower().replace(" ", "") for x in CFG.get("skip_stores", [])]
    active = {k: st for k, st in STORE_NAME.items() if k not in skip and k in STORE_KEYS}
    blocked = {st for st in active.values() if any(f.startswith(f"{st} blocked by bot protection") for f in fails)}
    for st in sorted(blocked):   # the shop itself blocks automated visits – nothing to repair on our side, so no failed run
        WARNINGS.append(f"{st}: the shop's website blocks automated visits (bot protection) – no {st} prices this run; retried every run")
        log("WARNING:", WARNINGS[-1])
    active = {k: st for k, st in active.items() if st not in blocked}
    out = []
    if refresh and light_counts is not None:
        for k, st in active.items():
            if k in PAMETNO_SHOPS: continue
            if not light_counts.get("full_" + k):   # the morning catalogue is shown instead – a note, not a failed run
                WARNINGS.append(f"{st}: the refresh crawl returned no articles (showing the morning prices)"); log("WARNING:", WARNINGS[-1])
    elif not refresh:
        prev = sload("counts.json", {}) or {}
        drop = CFG.get("health_max_drop", 0.4)
        for k, st in active.items():
            n = counts.get(st, 0)
            if n == 0:
                if k in PAMETNO_SHOPS: continue   # pametno.rs-only shop: none of today's lookups listed it – normal
                if k in _cat.GEN_KEYS:   # one small shop empty for a run (menu not served, site down) – a note, not a failed run; big shops still fail
                    WARNINGS.append(f"{st}: 0 articles crawled this run (small shop – retried next run)"); log("WARNING:", WARNINGS[-1])
                else: out.append(f"{st}: 0 articles crawled")
            elif prev.get(st) and n < prev[st] * (1 - drop):
                msg = f"{st}: {n:,} articles, {prev[st]:,} last time (−{(1 - n / prev[st]) * 100:.0f}%)"
                if k in _cat.GEN_KEYS or k in PAMETNO_SHOPS:   # small shops' catalogues swing a lot between runs – a note in the report, not a failed run
                    WARNINGS.append(msg); log("WARNING:", msg)
                else: out.append(msg)
        ssave("counts.json", {st: (counts.get(st) or prev.get(st) or 0) for st in active.values()})
    small = set(FEED_SHOPS) | {f["store"] for f in FEED_SHOPS.values()} | {k for k in _cat.GEN_KEYS} | {n for n in _cat.GEN_KEYS.values()}
    for f in fails:
        if not re.search(r"crashed|no data from its job|failed", f): continue
        who = (re.match(r"(?:full_)?([\w .-]+?)(?: feed)?(?::| crashed| failed)", f) or [None, ""])[1].strip()
        if who in small:   # a small shop down for one run (site offline, connection refused) – a note in the report, not a failed run
            WARNINGS.append(f"{f} (small shop – retried next run)"); log("WARNING:", WARNINGS[-1])
        else: out.append(f)
    for x in out: log("PROBLEM:", x)
    return out

def only_list(only):
    """--only: one store key, a comma list, or a group name from catalog.GEN_GROUPS (several small shops in one job)."""
    if not only: return []
    out = []
    for o in (x.strip() for x in only.split(",")):
        if o: out += _cat.GEN_GROUPS.get(o, [o])
    return out

def want(raw, key, only):
    """Should this run crawl `key`? (not done yet today, and belongs to a store this job crawls)"""
    if key in raw: return False
    if only and not any(key in STORE_KEYS.get(o, []) for o in only_list(only)): return False
    return True

def crawl(br, raw, fails, only=None, light=False):
    skip = [x.lower().replace(" ", "") for x in CFG.get("skip_stores", [])]
    excl = categories_cfg()
    # ---- Gigatron
    if want(raw, "gigatron", only):
        try:
            g, f = crawl_gigatron(br); fails += [f"Gigatron {x}" for x in f]
            q = WATCH_TERMS + ["G20 Max", "Xiaomi G20"] + G2_TERMS + G3_TERMS
            raw["gigatron"] = g; raw["gigatron_search"] = dict(zip(q, search_gigatron(br, q))); save("raw.json", raw)
            log("Gigatron", len(g))
        except Exception as e:
            log("Gigatron failed:", str(e).splitlines()[0]); fails.append(f"Gigatron failed: {str(e).splitlines()[0][:100]}"); raw["gigatron"] = []; raw["gigatron_search"] = {}
    # ---- WinWin
    for key, home, bases in [("winwin", "https://www.winwin.rs", ["/black-friday?product_list_order=saving"])]:
        if not want(raw, key, only): continue
        if key in skip:
            raw[key] = []; raw[key + "_search"] = {}; log(f"{key}: skipped (config skip_stores)"); continue
        log(f"{key}: crawling promo pages…")
        try:
            r = crawl_magento(br, home, bases, known=known_lows(key), light=light)
            log(f"{key}: {len(r['items'])} promo items ({r.get('cached', 0)} 30-day lows from cache), running site searches…")
            fails += [f"{key} {x}" for x in r["fails"]]
            s = search_magento(br, (WATCH_TERMS if key == "winwin" else []) + ["G20 Max", "Xiaomi G20", "tablet LTE", "tablet 5G", "iPad Cellular", "Galaxy Tab 5G"])
            raw[key] = r["items"]; raw[key + "_search"] = s; save("raw.json", raw); log(key, len(r["items"]), "of", r["total"])
        except Exception as e:
            log(f"{key} failed:", str(e).splitlines()[0]); fails.append(f"{key} failed: {str(e).splitlines()[0][:100]}"); raw[key] = []; raw[key + "_search"] = {}
    # ---- Big Bang
    if want(raw, "bigbang", only):
        try:
            log("Big Bang: crawling…")
            r = crawl_bigbang(br); fails += [f"Big Bang {x}" for x in r["fails"]]
            raw["bigbang"] = r["items"]; raw["bigbang_search"] = search_bigbang(br, ["G20 Max", "Xiaomi G20", "tablet 5G", "Galaxy Tab 5G", "iPad Cellular"])
            save("raw.json", raw); log("Big Bang", len(r["items"]))
        except Exception as e:
            log("Big Bang failed:", str(e).splitlines()[0]); fails.append(f"Big Bang failed: {str(e).splitlines()[0][:100]}"); raw["bigbang"] = []; raw["bigbang_search"] = {}
    # ---- Ananas
    if want(raw, "ananas", only):
        try:
            log("Ananas: crawling…")
            r = crawl_ananas(br); fails += [f"Ananas {x}" for x in r["fails"]]
            raw["ananas_all"] = r["all"]; raw["ananas_search"] = search_ananas(br, ["G20 Max", "Xiaomi G20", "tablet LTE", "tablet 5G", "iPad Cellular"])
            raw["ananas"] = True; save("raw.json", raw); log("Ananas", len(r["all"]))
        except Exception as e:
            log("Ananas failed:", str(e).splitlines()[0]); fails.append(f"Ananas failed: {str(e).splitlines()[0][:100]}"); raw["ananas_all"] = []; raw["ananas_search"] = {}; raw["ananas"] = True
    if want(raw, "emmezeta", only):
        try: raw["emmezeta"] = emmezeta_status(br)
        except Exception as e: raw["emmezeta"] = f"Emmezeta check failed: {e}"
        save("raw.json", raw)
    # ---- FULL CATALOGUE (every article in the chosen categories)
    if CFG.get("mode", "full") == "full":
        import catalog; catalog.FULL_MINUTES = CFG.get("full_store_minutes", 60)
        catalog.LIGHT = light; catalog.PAGES = CFG.get("light_pages", 2) if light else None; catalog.LOW_MIN = CFG.get("low30_min_price", MIN_PRICE)
        if light: catalog.FULL_MINUTES = CFG.get("light_store_minutes", 15)
        for key, st, fn in [("full_gigatron", "Gigatron", lambda ex, kn: catalog.full_gigatron(br, log, exclude=ex, known=kn)),
                            ("full_winwin", "WinWin", lambda ex, kn: catalog.full_magento(br, "WinWin", "https://www.winwin.rs", log, exclude=ex, known=kn)),
                            ("full_bigbang", "Big Bang", lambda ex, kn: catalog.full_bigbang(br, log, exclude=ex)),
                            ("full_ananas", "Ananas", lambda ex, kn: catalog.full_ananas(br, log, exclude=ex)),
                            ("full_eurotehna", "Eurotehna", lambda ex, kn: catalog.full_opencart(br, "Eurotehna", "https://eurotehna.rs", log, exclude=ex, known=kn)),
                            ("full_tehnomedia", "Tehnomedia", lambda ex, kn: catalog.full_tehnomedia(br, log, exclude=ex)),
                            ("full_inelektronik", "Inelektronik", lambda ex, kn: catalog.full_inelektronik(br, log, exclude=ex)),
                            ("full_jakov", "Jakov", lambda ex, kn: catalog.full_jakov(br, log, exclude=ex)),
                            ("full_istyle", "iSTYLE", lambda ex, kn: catalog.full_istyle(br, log, exclude=ex)),
                            ("full_pcpractic", "PC Practic", lambda ex, kn: catalog.full_pcpractic(br, log, exclude=ex, known=kn)),
                            ("full_shoppster", "Shoppster", lambda ex, kn: catalog.full_shoppster(br, log, exclude=ex, known=kn)),
                            ("full_emmezeta", "Emmezeta", lambda ex, kn: catalog.full_emmezeta(br, log, exclude=ex, known=kn)),
                            ("full_uspon", "Uspon", lambda ex, kn: catalog.full_shopcard(br, "Uspon", log, exclude=ex, known=kn)),
                            ("full_laptopcentar", "Laptop Centar", lambda ex, kn: catalog.full_shopcard(br, "Laptop Centar", log, exclude=ex, known=kn)),
                            ("full_gstore", "G Store", lambda ex, kn: catalog.full_shopcard(br, "G Store", log, exclude=ex, known=kn))] + [
                            ("full_" + k_, n_, (lambda n_, h_: lambda ex, kn: catalog.full_generic(br, n_, h_, log, exclude=ex, known=kn))(n_, h_))
                            for n_, (k_, h_) in catalog.GEN_LIST.items()]:
            if not want(raw, key, only): continue
            sk = key.replace("full_", "")
            if sk in skip:
                raw[key] = []; log(f"{key}: skipped (config skip_stores)"); continue
            ex = excl.get(st, [])
            log(f"{key}: crawling full catalogue… ({len(ex)} categories excluded)")
            try:
                its, f, ci = fn(ex, known_lows(sk)); fails += f; raw["cats_" + sk] = ci
            except Exception as e:
                its = []; fails.append(f"{key} crashed: {e}"); log(key, "crashed:", e)
            if not its:      # nothing at all: is the shop showing a bot-protection page (e.g. Cloudflare "Just a moment...")?
                try:
                    stt, wall = br.js("""async()=>{ try{ const r=await fetch('/',{cache:'no-store'}); const t=await r.text();
                        return [r.status, /Just a moment|cf-chl|challenge-platform|cf_chl_|Attention Required/i.test(t)]; }catch(e){ return [0,false]; } }""")
                    if wall: fails.append(f"{st} blocked by bot protection (HTTP {stt})"); log(f"{st}: the shop shows a bot-protection page (HTTP {stt}) – no prices this run, retrying next run")
                except Exception as e:
                    log(f"{st}: bot-protection check failed:", str(e).splitlines()[0])
            raw[key] = its; save("raw.json", raw)
            # specifications from product pages – only for articles not read before (kept permanently in state/specs.json)
            if not light and sk in CFG.get("spec_stores", ["gigatron", "winwin", "ananas", "eurotehna", "tehnomedia"]) and its:
                try:
                    new = catalog.fetch_specs(br, st, its, sload("specs.json", {}) or {}, log, budget=CFG.get("spec_budget", 1500), minutes=CFG.get("spec_minutes", 12))
                    (OUT / f"specs_new_{sk}.json").write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                except Exception as e:
                    log(f"{st} specs failed:", str(e).splitlines()[0])

FULL_KEYS = ["full_gigatron", "full_winwin", "full_bigbang", "full_ananas"] + FULL_ONLY

def combine_parts(dirs, fails, refresh=False):
    """Merge the parallel crawl jobs (each folder holds raw.json, lows_*.json, pametno_new.json, fails.json, run.log)."""
    raw, pm_fresh = {}, {}
    specs = sload("specs.json", {}) or {}; n_specs = len(specs)
    for d in dirs:
        d = Path(d)
        for f_ in d.rglob("raw.json"):
            part = json.loads(f_.read_text(encoding="utf-8")); raw.update(part); log(f"merged {f_.parent.name}: {', '.join(sorted(part))}")
        for f_ in d.rglob("lows_*.json"):
            (STATE / f_.name).write_text(f_.read_text(encoding="utf-8"), encoding="utf-8")
        for f_ in d.rglob("map_*.json"):            # shops read through their sitemap (catalog._full_map): what was read, and when
            (STATE / f_.name).write_text(f_.read_text(encoding="utf-8"), encoding="utf-8")
        for f_ in d.rglob("specs_new_*.json"):
            specs.update(json.loads(f_.read_text(encoding="utf-8")))
        for f_ in d.rglob("pametno_new.json"):
            pm_fresh.update(json.loads(f_.read_text(encoding="utf-8")))
        for f_ in d.rglob("abroad_new.json"):       # the abroad job's lookups → state/abroad_cache.json (used by the site build)
            try:
                import importlib.util as _iu
                _sp = _iu.spec_from_file_location("abroad", HERE / "abroad.py"); _ab = _iu.module_from_spec(_sp); _sp.loader.exec_module(_ab)
                _fx = f_.parent / "abroad_fx.json"
                n_ = _ab.merge([json.loads(f_.read_text(encoding="utf-8"))], json.loads(_fx.read_text(encoding="utf-8")) if _fx.exists() else None)
                log(f"abroad: {n_} fresh lookups merged")
            except Exception as e: WARNINGS.append(f"abroad results not merged: {e}")
        for f_ in d.rglob("fails.json"):
            fails += json.loads(f_.read_text(encoding="utf-8"))
        for f_ in d.rglob("run.log"):
            with open(OUT / "run.log", "a", encoding="utf-8") as out: out.write(f"\n---- {f_.parent} ----\n" + f_.read_text(encoding="utf-8"))
    if len(specs) != n_specs: ssave("specs.json", specs); log(f"specifications: {len(specs) - n_specs} new product pages read ({len(specs)} kept)")
    for k, fd in FEED_SHOPS.items():
        its, f = _feeds.read(fd, log=log); fails += f
        if its: raw["full_" + k] = its
    light_counts = {k: len(raw.get(k) or []) for k in FULL_KEYS}
    # a store whose job failed completely: empty placeholders so the rest still works
    for k in ["gigatron", "winwin", "bigbang", "ananas_all", "full_gigatron", "full_winwin", "full_bigbang", "full_ananas"] + FULL_ONLY:
        if k not in raw:
            raw[k] = []
            if k.replace("full_", "") in FEED_SHOPS: continue         # its feed failed: already noted
            if k.replace("full_", "") in PAMETNO_SHOPS: continue      # no crawl job of their own (pametno.rs prices, added after the merge)
            skipped = [x.lower().replace(" ", "") for x in CFG.get("skip_stores", [])]
            if k.replace("full_", "").replace("_all", "") not in skipped: fails.append(f"{k}: no data from its job")
    for k in ["gigatron_search", "winwin_search", "bigbang_search", "ananas_search"]: raw.setdefault(k, {})
    raw.setdefault("emmezeta", "")
    if not catalog_state(raw, refresh, fails):
        fails.append("refresh without a morning catalogue – no full run since the update; website left as it was (no data from its job)")
        raw["_partial"] = True
    save("raw.json", raw)
    return raw, pm_fresh, light_counts

def catalog_state(raw, refresh, fails=()):
    """Full run: keep the whole catalogue in state/catalog.json.gz. Refresh: the light crawls (first pages of every category)
    are laid over that morning catalogue, so the website still lists every article, with today's newest prices."""
    import gzip
    p = STATE / "catalog.json.gz"
    try: base = json.loads(gzip.decompress(p.read_bytes()).decode("utf-8")) if p.exists() else {}
    except Exception: base = {}
    # a shop that blocks automated visits: drop its old catalogue, so yesterday's prices are never shown as today's
    blocked = {k for k in FULL_KEYS if any(f.startswith(f"{STORE_NAME.get(k.replace('full_', ''), '?')} blocked by bot protection") for f in fails)}
    for k in blocked:
        if base.pop(k, None): log(f"{k}: shop blocks automated visits – its older catalogue is no longer shown")
    if not refresh:
        for k in FULL_KEYS:
            if raw.get(k): base[k] = raw[k]
        base["date"] = TODAY
        p.write_bytes(gzip.compress(json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)); return True
    if not any(base.get(k) for k in FULL_KEYS): return False     # no morning catalogue to lay the refresh over
    for k in FULL_KEYS:
        old = base.get(k) or []
        if not old: continue
        new = {(x.get("u", ""), x.get("n")): x for x in raw.get(k) or []}
        merged = []
        for x in old:
            y = new.pop((x.get("u", ""), x.get("n")), None)
            if y is None: merged.append(x); continue
            if not y.get("l") and x.get("l") and y.get("p") == x.get("p"): y["l"] = x["l"]
            if not y.get("cat"): y["cat"] = x.get("cat", "")
            merged.append(y)
        raw[k] = merged + list(new.values())
        log(f"refresh {k}: {len(raw[k]) - len(old)} new + updates over {len(old)} articles from the morning ({base.get('date', '?')})")
    return True

def assemble(raw):
    items = []
    for x in raw["gigatron"]:
        items.append(dict(store="Gigatron", cat=x.get("cat", ""), name=x["n"], p=x["p"], o=x.get("o"), l=x.get("l"), u=x["u"]))
    for key, st in [("winwin", "WinWin")]:
        for x in raw.get(key) or []: items.append(dict(store=st, cat=x.get("cat", ""), name=x["n"], p=x["p"], o=x.get("o"), l=x.get("l"), u=x["u"]))
    # Big Bang: not part of the claimed-discount check – its pages show no crossed-out price (only the price and a VIP-club price);
    # the data layer's "discount" is an internal marketing figure visitors never see. Its prices still count in the full catalogue,
    # price history, drops and the Top 10 (real cuts measured against our own record).
    for x in raw.get("ananas_all") or []:
        if x.get("o") and x.get("p") and x["o"] > x["p"]:
            items.append(dict(store="Ananas", cat=f"{x['cat']} · seller {x['s']}", name=x["n"], p=x["p"], o=x["o"], l=x.get("l"), u=x["u"]))
    seen, uniq = set(), []
    for it in items:
        if not it["p"] or it["p"] < MIN_PRICE or not it.get("o") or it["o"] <= it["p"]: continue
        k = (it["store"], it["name"], it["p"])
        if k in seen: continue
        seen.add(k); it["term"] = term_for(it["name"]); uniq.append(it)
    items = uniq
    # ---- merge full catalogue
    all_items = []
    for key in ["full_gigatron", "full_winwin", "full_bigbang", "full_ananas"] + FULL_ONLY:
        for x in raw.get(key, []):
            if not x.get("p") or x["p"] >= 3_000_000: continue
            all_items.append(dict(store=x["store"], cat=x.get("cat", ""), cp=x.get("cp", ""), name=x["n"], p=int(x["p"]), o=x.get("o"), l=x.get("l"), u=x.get("u", ""),
                                  **({"asof": x["asof"]} if x.get("asof") else {})))
    known = {ikey(i) for i in items}
    for a_ in all_items:
        if ikey(a_) in known: continue
        if a_["p"] >= MIN_PRICE and a_.get("o") and a_["o"] > a_["p"]:
            a_ = dict(a_); a_["term"] = term_for(a_["name"]); items.append(a_); known.add(ikey(a_))
    in_all = {ikey(x): x for x in all_items}
    for i in items:     # a promo page shows the crossed-out price / 30-day low that the catalogue listing may lack
        a_ = in_all.get(ikey(i))
        if a_ is None: all_items.append(dict(i)); continue
        if a_["p"] == i["p"]:
            if not a_.get("o") and i.get("o"): a_["o"] = i["o"]
            if not a_.get("l") and i.get("l"): a_["l"] = i["l"]
    # ---- a shop's stated 30-day low must be plausible: never above its own regular (crossed-out) price, never 3x today's price
    #      (WinWin once published "Najniža web cena u prethodnih 30 dana 319.999,00" for a 3.999 din charger with MP price 4.705)
    for x in all_items + items:
        l, p, o = x.get("l"), x.get("p"), x.get("o")
        if l and p and ((o and l > o * 1.05) or l > p * 3 or l < p * 0.3): x["l"] = None
    # ---- own price history (SQLite) + price drops vs last run
    import catalog
    hist_db = catalog.History(HERE / "history.sqlite")
    try: REMAPPED.extend(hist_db.remap_pcpractic(all_items, log=log))   # PC Practic's new site: keep the old price history
    except Exception as e: log(f"PC Practic history carry-over failed: {e!r}")
    drops = []
    for a_ in all_items:
        lo, last, n = hist_db.observed(TODAY, a_["store"], a_.get("u", ""), a_["name"])
        a_["l_obs"], a_["obs_days"] = lo, n
        if not a_.get("asof") and last and last * CFG.get("drops_max_fall", 0.5) <= a_["p"] < last * 0.97 and a_["p"] >= CFG.get("drops_min_price", MIN_PRICE):
            drops.append(dict(a_, last=last))
    obs = {ikey(a_): (a_["l_obs"], a_["obs_days"]) for a_ in all_items}
    for it in items:
        it["l_obs"], it["obs_days"] = obs.get(ikey(it), (None, 0))
        it["pre_low"], it["run_days"] = hist_db.pre_run(TODAY, it["store"], it.get("u", ""), it["name"], it["p"])
        if not it.get("term"): it["term"] = term_for(it["name"])
    hist_db.save(TODAY, [a_ for a_ in all_items if not a_.get("asof")])   # history per listing (URL); last-known prices are not today's
    for a_ in all_items:
        lst = hist_db._last.get((a_["store"], a_.get("u", ""), a_["name"])); a_["since"] = lst[0] if lst else TODAY
    counts = Counter(a_["store"] for a_ in all_items)
    all_full = all_items
    # ---- duplicates: the same article listed several times by one store (other URL / EAN / colour code) → one row, cheapest listing
    all_items = dedupe(all_items); items = dedupe(items); drops = dedupe(drops)
    cross_store(all_items, items)
    save("all_items.json", all_items)
    log("all articles:", len(all_items), f"({len(all_full) - len(all_items)} duplicate listings merged)", "| promo items >=15k:", len(items), "| price drops vs last run:", len(drops))
    return items, all_items, drops, counts, all_full

COLOURS = re.compile(r"\b(crn[aoie]?|bel[aoie]?|siv[aoie]?|tamnosiv[aoi]?|svetlosiv[aoi]?|crven[aoi]?|zelen[aoi]?|svetlozelen[aoi]?|tamnozelen[aoi]?|plav[aoi]?|tamnoplav[aoi]?|"
                     r"svetloplav[aoi]?|krem|bež|bez|roz[aei]?|ljubičast[aoi]?|ljubicast[aoi]?|žut[aoi]?|zut[aoi]?|narandžast[aoi]?|srebrn[aoi]?|srebrne boje|zlatn[aoi]?|bakarn[aoi]?|"
                     r"barkarn[aoi]?|hrom|inox|teget|grafit|black|white|gr[ae]y|blue|green|red|pink|purple|silver|gold|graphite|midnight|starlight|navy|mint|cream|beige|"
                     r"matte?|empire red|pistachio|almond cream|ink blue|space gr[ae]y|titanium|natural|violet|lavender|lavanda|lilac|orange|yellow|coral|teal|sage|olive|sand|ivory|"
                     r"onyx|obsidian|porcelain|frost|ocean|sky|aqua|peach|lime|turquoise|tirkizn[aoi]?|maslinast[aoi]?|smeđ[aoi]?|smedj[aoi]?|brown|platinum)\b", re.I)
CODE_JUNK = re.compile(r"^(\d+([.,]\d+)?(GB|TB|W|L|MAH|HZ|PA|V|K|BTU|KG|MM|CM|BARA?|RPM|IN)|\d+/\d+(GB|TB)?|[0-9]K|[45]G|USB\d.*|WIFI\d*|DDR\d|LPDDR\d.*)$", re.I)

def family(name):
    """Model family of an article: its main model code without colour/edition suffix (KA5KEK1222EOB → KA5KEK1222, BAR300/60 → BAR300,
    OK0040-2600 → OK0040). Without a code: the name without colour words, cut after the memory spec (phones: '… 12/256GB Shamrock')."""
    toks = [t.strip(".,()") for t in re.split(r"\s+", name)]
    codes = [t for t in toks if len(t) >= 5 and re.search(r"[A-Za-z]", t) and len(re.findall(r"\d", t)) >= 2 and not CODE_JUNK.match(t)
             and t.count("/") < 2 and not re.match(r"^\d+x\d+", t, re.I) and t.lower() != toks[0].lower()]   # not the brand (INSTA360)
    if codes:
        c = max(codes, key=len).upper()
        c0 = re.sub(r"[/-]\d{1,4}$", "", c)                # BAR300/60, OK0040-2600 (not MWO-2077: the rest must still hold a number)
        if len(re.findall(r"\d", c0)) >= 2: c = c0
        c2 = re.sub(r"(?<=\d)[A-Z]{2,4}$", "", c)          # …1222EOB → …1222 (one letter, LC241c/LC241i, can be another model)
        cfg = sorted({re.sub(r"\W", "", t).upper() for t in toks if re.search(r"\d\s*/\s*\d|^\d+(GB|TB)$", t, re.I)})   # R5/16/512GB vs R3/8/512GB
        return "c:" + (c2 if len(c2) >= 5 else c) + ("|" + ",".join(cfg) if cfg else "")
    n = re.sub(r"\(.*?\)", " ", name)
    m = re.search(r"\b\d{1,2}\s*/\s*\d{2,4}\s*(GB|TB)?\b", n, re.I)
    if m: n = n[:m.end()]
    n = re.sub(r"\s[-–]\s[^\d,()/]{2,30}$", " ", n)        # "Xiaomi 17T 256 GB - Violet": a trailing " - <word(s)>" is the colour
    n = COLOURS.sub(" ", n)
    return "n:" + re.sub(r"[^0-9a-zčćžšđ]+", "", n.lower())

def ikey(x):
    """Identity of one listing: its product URL (Big Bang has none – category page – so store + name there)."""
    u = x.get("u") or ""
    return (x["store"], u) if u and x["store"] != "Big Bang" else (x["store"], x["name"])

def dup_key(x):
    cat = x.get("cat", "")
    seller = cat.split("seller ")[-1].strip().lower() if "seller " in cat else ""
    return (x["store"], re.sub(r"[^0-9a-zа-яčćžšđ]+", "", x["name"].lower()), "")   # sellers of one product → one row, cheapest offer

def var_key(x):
    k = dup_key(x)
    return (k[0], k[2], (x["name"].split() or [""])[0].lower(), family(x["name"]), x["p"])   # same price: colours of one model

def _merge(rows, keyf):
    best, n = {}, Counter()
    for x in rows:
        k = keyf(x); w = x.get("nl", 1); n[k] += w
        b = best.get(k)
        if b is None or x["p"] < b["p"] or (x["p"] == b["p"] and x.get("l") and not b.get("l")): best[k] = x
    return [dict(x, nl=n[k]) if n[k] > 1 else x for k, x in best.items()]

def dedupe(rows):
    """One row per article and store (and seller on marketplaces): first identical listings, then colour variants of the same
    model at the same price (same model code apart from a colour suffix, or the same name apart from colour words). nl = listings merged."""
    return _merge(_merge(rows, dup_key), var_key)

def pametno_terms(items, all_items, watch):
    def prio(i):
        rl = (1 - i["p"] / i["l"]) if i.get("l") else None
        return (0 if (rl is not None and rl >= .05) else 1 if not i.get("l") else 2, -i["p"])
    terms = []
    for it in sorted(items, key=prio):
        if it["term"] not in terms: terms.append(it["term"])
    wterms = [w["term"] for w in watch if w["term"] not in terms]
    if CFG.get("pametno_scope") == "all":
        for x in sorted(all_items, key=lambda x: -x["p"]):
            if x["p"] >= MIN_PRICE:
                t_ = term_for(x["name"])
                if t_ not in terms: terms.append(t_)
    return list(dict.fromkeys(wterms + terms[: CFG.get("pametno_max_terms", 1500)]))

def last_known_items(store, days=14):
    """A blocked shop's articles as last crawled (from the database), each with 'asof' = the day it was last seen. They are
    shown with that date on the website, but never counted as today's price (history, drops, Top 10, alerts)."""
    import db, urllib.parse
    if not db.enabled(): return []
    since = (dt.date.fromisoformat(TODAY) - dt.timedelta(days=days)).isoformat()
    try:
        rows = db.select("articles", "select=url,name,cat,price,old,low30,last_seen&store=eq." + urllib.parse.quote(store) +
                         f"&last_seen=gte.{since}&last_seen=lt.{TODAY}")
    except Exception as e:
        log(f"{store}: last-known prices could not be read:", str(e)[:200]); return []
    return [dict(store=store, n=r["name"], p=int(r["price"]), o=r.get("old"), l=r.get("low30"), u=r.get("url") or "", cat=r.get("cat") or "",
                 asof=r["last_seen"]) for r in rows if r.get("price")]

def external_items(store):
    """Today's prices for one shop from the `external_prices` table – filled by anything outside this crawler (a shop's own
    feed, hand checks, a separate import job). Columns: store, url, name, cat, price, old, date, source. Only rows dated
    today count as current; each item keeps its 'source' so the website can say where the price came from."""
    import db, urllib.parse
    if not db.enabled(): return []
    try:
        rows = db.select("external_prices", "select=url,name,cat,price,old,source&store=eq." + urllib.parse.quote(store) + f"&date=eq.{TODAY}")
    except Exception as e:
        log(f"{store}: external prices could not be read:", str(e)[:200]); return []
    out = []
    for r in rows:
        try: p = int(r["price"])
        except (TypeError, ValueError, KeyError): continue
        if p <= 0 or not r.get("url") or not r.get("name"): continue
        o = r.get("old"); o = int(o) if o and int(o) > p else None
        out.append(dict(store=store, n=r["name"], p=p, o=o, u=r["url"], cat=r.get("cat") or "", src=r.get("source") or "external"))
    return out

def pametno_store_items(store, cache):
    """One shop's prices as listed on pametno.rs product pages looked up today (offer 'of' per store). Only today's lookups,
    so an old price is never shown as current; the link goes to the pametno.rs page, where the shop's offer is listed."""
    key = re.sub(r"[^a-z0-9]", "", store.lower()); out, seen = [], set()
    for r in cache.values():
        if not r or r.get("e") or r.get("d") != TODAY or not isinstance(r.get("of"), dict): continue
        p = next((v for s_, v in r["of"].items() if re.sub(r"[^a-z0-9]", "", s_.lower()) == key), None)
        if not p or not r.get("t") or r.get("u") in seen: continue
        seen.add(r.get("u")); out.append(dict(store=store, n=r["t"], p=int(p), u=r.get("u", ""), cat=r.get("cat", ""), src="pametno"))
    return out

def pametno_job(a):
    """Parallel job: refresh pametno.rs results for yesterday's term list (stale or missing ones first), within a time limit."""
    terms = sload("pametno_terms.json") or (["G20 Max"] + WATCH_TERMS)
    cache = sload("pametno_cache.json", {}) or {}
    tp = sload("pametno_tp.json", {}) or {}
    def due(t):   # new term, failed lookup, older than PM_RECHECK days, or our price moved more than 3% since the lookup
        c = cache.get(t)
        if not c or c.get("e") == "ERR" or age_days(c.get("d", "2000-01-01")) >= PM_RECHECK: return True
        pp, p = c.get("pp"), tp.get(t)
        return bool(pp and p and abs(p / pp - 1) > 0.03)
    todo = [t for t in terms if due(t)]
    todo.sort(key=lambda t: 0 if t not in cache else 1)
    limit = time.time() + CFG.get("pametno_minutes", 75) * 60
    log(f"pametno job: {len(terms)} terms, {len(todo)} need a fresh lookup (limit {CFG.get('pametno_minutes', 75)} min)")
    new = {}
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = Browser(pw, headless=True)
        try:
            br.go("https://www.pametno.rs")
            for k in range(0, len(todo), 20):
                if time.time() > limit: log("pametno: time limit reached"); break
                part = todo[k:k + 20]
                try: res = br.js(JS_PAMETNO, part)
                except Exception as e:
                    log("pametno chunk failed:", e); br.go("https://www.pametno.rs"); continue
                for t_, r_ in zip(part, res):
                    if r_ is not None: new[t_] = dict(r_, d=TODAY, pp=tp.get(t_))
                save("pametno_new.json", new); log(f"pametno {min(k + 20, len(todo))}/{len(todo)}")
        finally: br.close()
    save("pametno_new.json", new)

def build_watch_candidates(raw, all_items=()):
    W = []
    def add(group, store, name, p, o=None, l=None, u=""):
        if not p: return
        if group == "G1" and (not re.search(r"G20\s*Max", name, re.I) or re.search(r"Lite|robot", name, re.I)): return
        if group == "G2" and not (re.search(SIM_RE, name, re.I) and re.search(r"tab|pad|tablet", name, re.I)): return
        if group == "G2" and re.search(r"refab|refurb|futrol|maska", name, re.I): return
        if group == "G3" and not tablet_info(name): return
        if group == "G4" and not laptop_g4(name): return
        key = (group, store, name)
        if any((x["group"], x["store"], x["name"]) == key for x in W): return
        W.append(dict(group=group, store=store, name=name, p=int(p), o=o, l=l, u=u,
                      term="G20 Max" if group == "G1" else term_for(name)))
    gs = raw.get("gigatron_search", {})
    for q in ["G20 Max", "Xiaomi G20"]:
        for x in gs.get(q) or []: add("G1", "Gigatron", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for q in G2_TERMS:
        for x in gs.get(q) or []: add("G2", "Gigatron", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for x in raw.get("gigatron", []):
        if x.get("cat") == "tablet-racunari": add("G2", "Gigatron", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for q in G2_TERMS:
        for x in gs.get(q) or []: add("G3", "Gigatron", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for key, st in [("winwin_search", "WinWin")]:
        for q, res in (raw.get(key) or {}).items():
            for x in res or []:
                grp = "G1" if "G20" in q else "G2" if re.search(r"tablet|Tab|iPad", q) else None
                if grp: add(grp, st, x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
                if grp == "G2": add("G3", st, x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for q, res in (raw.get("bigbang_search") or {}).items():
        for x in res or []:
            grp = "G1" if "G20" in q else "G2"
            add(grp, "Big Bang", x["n"], x["p"], None, None, "")          # no crossed-out price shown at Big Bang
            if grp == "G2": add("G3", "Big Bang", x["n"], x["p"], None, None, "")
    for x in raw.get("ananas_all", []):
        if x["cat"] == "tableti":
            add("G2", f"Ananas ({x['s']})", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
            add("G3", f"Ananas ({x['s']})", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    for q, res in (raw.get("ananas_search") or {}).items():
        for x in res or []:
            grp = "G1" if "G20" in q else "G2"
            add(grp, f"Ananas ({x['s']})", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
            if grp == "G2": add("G3", f"Ananas ({x['s']})", x["n"], x["p"], x.get("o"), x.get("l"), x["u"])
    # G4: laptops for an architecture student (≥32 GB RAM, ≥12 GB graphics memory), from the full catalogues
    for x in all_items:
        if x["p"] >= 80000 and laptop_g4(x["name"], x.get("cat", "")):
            st = f"{x['store']} ({x.get('cat', '').split('seller ')[-1]})" if 'seller ' in x.get('cat', '') else x["store"]
            add("G4", st, x["name"], x["p"], x.get("o"), x.get("l"), x.get("u", ""))
    # G3: every tablet in the full catalogues (all stores) with SIM and ≥ 8 GB RAM
    for x in all_items:
        if x["p"] >= 15000 and tablet_info(x["name"]):
            st = f"{x['store']} ({x.get('cat', '').split('seller ')[-1]})" if 'seller ' in x.get('cat', '') else x["store"]
            add("G3", st, x["name"], x["p"], x.get("o"), x.get("l"), x.get("u", ""))
    return W

def write_outputs(items, watch, raw, pm, fails, all_items=(), drops=(), prev=frozenset()):
    STORES = ["Gigatron", "WinWin", "Big Bang", "Ananas", "PC Practic", "Eurotehna", "Tehnomedia", "Inelektronik", "Jakov", "iSTYLE", "Shoppster", "Emmezeta", "Uspon", "Laptop Centar", "G Store"] + list(_cat.GEN_LIST)
    def r12(i):
        r = i.get("r")
        return [i["v"], i["store"], i["cat"], i["name"], i["p"], i["o"], i["claimed"], (i.get("l_used") or "") if i.get("own_src") != "our record" else f'{i["l_used"]} (our record)', "" if i["real"] is None else i["real"],
                i["mkt"] or "", round(i["p"] / i["mkt"] - 1, 4) if i["mkt"] else "", r["t"] if (r and i["mcheck"] == "OK") else (i["mcheck"] if i["mcheck"] not in ("OK", "NOT CHECKED") else "")]
    real = sorted([i for i in items if i["v"].startswith("REAL CUT")], key=lambda i: -i["real"])
    raised = sorted([i for i in items if i["v"].startswith("PRICE RAISED")], key=lambda i: i["real"])
    allp = sorted(items, key=lambda i: ((STORES.index(i["store"]) if i["store"] in STORES else 99), i["v"], -i["p"]))
    summ = []
    for s in STORES:
        it = [i for i in items if i["store"] == s]
        w = [i for i in it if i.get("l") and i.get("real") is not None]   # an article whose low was set aside (glitch guard) has no verdict
        summ.append([s, len(it), round(sum(i["claimed"] for i in it) / len(it), 4) if it else "", len(w),
                     sum(1 for i in w if i["real"] >= .05), sum(1 for i in w if i["real"] < .05 and i["p"] <= i["l"] * 1.02),
                     sum(1 for i in w if i["p"] > i["l"] * 1.02), round(sum(i["real"] for i in w) / len(w), 4) if w else ""])
    ORDER = ["BUY-WORTHY", "BEST IN MARKET", "GOOD", "OK", "SKIP", "SINGLE SELLER", "MODEL VARIANT DIFFERS", "STORAGE DIFFERS",
             "UNCERTAIN MATCH", "LISTED, NO CURRENT OFFERS", "NOT ON PAMETNO", "LOOKUP FAILED", "NOT CHECKED"]
    dd = []
    for i in items:
        r = i.get("r") or {}
        ok = i["mcheck"] == "OK"
        sav = (r.get("md") - i["p"]) if ok and r.get("md") else ""
        dd.append([i["mv"], i["store"], i["name"], i["p"], i["v"], r.get("b") if ok else "", r.get("bs", "") if ok else "", r.get("s2") or "" if ok else "",
                   r.get("n", "") if ok else "", r.get("md") or "" if ok else "", r.get("hi") or "" if ok else "",
                   round(i["p"] / r["b"] - 1, 4) if ok and r.get("b") else "", round(sav) if sav != "" else "",
                   round(sav / r["md"], 4) if sav != "" and r.get("md") else "", r.get("nx", "") if ok else "", r.get("u", ""), TODAY])
    dd.sort(key=lambda x: (ORDER.index(x[0]) if x[0] in ORDER else 99, -(x[13] if isinstance(x[13], float) else -9)))
    mvc = Counter(i["mv"] for i in items)
    # watch rows
    wrows = []
    for g, label in [("G1", "G1 Xiaomi G20 Max"), ("G2", "G2 Tablet with SIM"), ("G3", "G3 Tablet ≥8 GB RAM + SIM"), ("G4", "G4 Laptop ≥32 GB RAM + ≥12 GB GPU")]:
        ws = [w for w in watch if w["group"] == g]
        def score(w):
            real = (1 - w["p"] / w["l"]) if w.get("l") else 0
            r = w.get("r"); below = (r and r.get("b") and w["p"] < r["b"] * 0.99)
            if g == "G3":   # best specs for the money; real cuts first
                ti = tablet_info(w["name"]); return (0 if real >= .05 else 1, -(ti["score"] / (w["p"] / 10000)) if ti else 0)
            if g == "G4":
                li = laptop_g4(w["name"]); return (0 if real >= .05 else 1, -(li["score"] / (w["p"] / 10000)) if li else 0)
            return (0 if real >= .05 else 1 if below else 2, w["p"])
        ws.sort(key=score)
        shown = set()
        for w in ws:
            if len([x for x in wrows if x[0] == label]) >= (50 if g == "G1" else 15 if g == "G2" else 30): break
            if g in ("G3", "G4"):   # one row per model+storage per store (colours collapsed)
                base = re.sub(r"\(.*?\)|\s[-–]\s[^-–]*$|\b(Gray|Grey|Graphite|Sivi|Siva|Starlight|Midnight|Blue|Purple|Space\s*Gr[ae]y|Moonstone|Silver|Black|White|Pink|Green|Mint|Navy)\b", "", w["name"], flags=re.I)
                k_ = (w["store"].split(" (")[0], re.sub(r"\W+", "", base.upper()))
                if k_ in shown: continue
                shown.add(k_)
            r = w.get("r") or {}
            spec = "Stick vacuum" if g == "G1" else tablet_spec(w["name"]) if g == "G2" else (tablet_info(w["name"]) or {}).get("label", "") if g == "G3" else (laptop_g4(w["name"]) or {}).get("label", "")
            wreal = round(1 - w["p"] / w["l"], 4) if w.get("l") else ""
            mv = market_verdict(w["p"], r) if r.get("n") else "NOT ON PAMETNO / unchecked"
            wrows.append([label, w["store"], w["name"], spec, w["p"], w.get("o") or "", w.get("l") or "", wreal, r.get("b") or "", r.get("bs", ""), r.get("n", ""), mv, w.get("u") or r.get("u", ""), TODAY])
    pm_done = sum(1 for v in pm.values() if v is not None)
    cat_counts = Counter(a["store"] for a in all_items)
    notes_cat = [["Full catalogue crawled (all articles)", "; ".join(f"{k} {v}" for k, v in cat_counts.most_common()) or "promo pages only"],
                 ["Price drops ≥3% vs last run (all articles)", len(drops)]]
    # local CSV of the whole catalogue (opens in Excel)
    import csv
    with open(OUT / "catalogue.csv", "w", newline="", encoding="utf-8-sig") as f:
        wcsv = csv.writer(f); wcsv.writerow(["Store", "Category", "Product", "Price", "Crossed-out", "Store 30-day low", "Our 30-day low", "Days of history", "URL"])
        for a_ in sorted(all_items, key=lambda x: (x["store"], x.get("cat", ""), x["name"])):
            wcsv.writerow([a_["store"], a_.get("cat", ""), a_["name"], a_["p"], a_.get("o") or "", a_.get("l") or "", a_.get("l_obs") or "", a_.get("obs_days", 0), a_.get("u", "")])
    drop_rows = [[d["store"], d.get("cat", ""), d["name"], d["p"], d["last"], round(1 - d["p"] / d["last"], 4), d.get("o") or "", d.get("l") or "",
                  d.get("l_obs") or "", d.get("u", ""), TODAY] for d in sorted(drops, key=lambda d: -(d["last"] - d["p"]))]
    notes = notes_cat + [[]] + [["Notes"], ["Big Bang shows no 30-day low and marks everything −20%; judged only against the market."], [raw.get("emmezeta", "")],
             [f"pametno.rs lookups: {pm_done}/{len(set(i['term'] for i in items))}"], ["Failures: " + ("; ".join(fails) if fails else "none")]]
    # ---- text report
    def fmt(n): return f"{int(n):,}".replace(",", ".")
    lines = [f"Store promotions – {TODAY}", "", "Biggest confirmed reductions (vs the store's own 30-day low):"]
    for i in sorted(real, key=lambda i: -(i["l_used"] - i["p"]))[:8]:
        new = "" if (i["store"], i["name"]) in prev else " · NEW"
        lines.append(f"• {i['name'][:60]} · {i['store']} · {fmt(i['p'])} · −{i['real']*100:.0f}% (−{fmt(i['l_used']-i['p'])}) · {i['mv']}{new}")
    lines += ["", "Cheaper than the rest of the market:"]
    for i in sorted([i for i in items if i["mv"] in ("BUY-WORTHY", "BEST IN MARKET")], key=lambda i: i["p"] / i["mkt"])[:8]:
        flag = " (not below its own 30-day low)" if i["v"].startswith(("FAKE", "No real")) else ""
        lines.append(f"• {i['name'][:55]} · {i['store']} · {fmt(i['p'])} · {i['mv']}{flag}")
    lines += ["", "Confirmed reduction + cheapest in market:"]
    rd = [i for i in real if i["mv"] in ("BUY-WORTHY", "BEST IN MARKET")]
    lines += [f"• {i['name'][:55]} · {i['store']} · {fmt(i['p'])}" for i in rd[:8]] or ["• none today"]
    lines += ["", "Watch items:"]
    g1 = sorted([w for w in wrows if w[0].startswith("G1")], key=lambda w: w[4])
    if g1: lines.append(f"• G20 Max cheapest: {g1[0][1]} {fmt(g1[0][4])}")
    for g in ("G2", "G3", "G4"):
        for w in [w for w in wrows if w[0].startswith(g)][:3]:
            lines.append(f"• {g}: {w[2][:50]} · {w[1]} · {fmt(w[4])} · {w[3]}")
    lines += ["", "Advertised discounts above the store's own 30-day low:"]
    for i in raised[:3]: lines.append(f"• {i['name'][:50]} · {i['store']} · advertised −{i['claimed']*100:.0f}%, price {abs(i['real'])*100:.0f}% above its stated 30-day low")
    ov = sorted([i for i in items if i["mkt"]], key=lambda i: -(i["p"] / i["mkt"]))[:3]
    for i in ov: lines.append(f"• {i['name'][:50]} · {i['store']} · +{(i['p']/i['mkt']-1)*100:.0f}% vs market best")
    lines += ["", f"Price drops vs last run (all articles ≥{MIN_PRICE:,}): {len(drops)}"]
    for d in sorted(drops, key=lambda d: -(d["last"] - d["p"]))[:5]:
        lines.append(f"• {d['name'][:50]} · {d['store']} · {fmt(d['last'])} → {fmt(d['p'])}")
    lines += ["", "Per store:"]
    for s in STORES:   # same counting as the website's Stores tab (final verdicts, incl. our own 30-day record)
        it = [i for i in items if i["store"] == s]
        vc = Counter("real" if i["v"].startswith("REAL CUT") else "fake" if i["v"].startswith(("FAKE", "No real")) else "raised" if i["v"].startswith("PRICE RAISED") else "" for i in it)
        lines.append(f"• {s}: {cat_counts.get(s, 0)} articles crawled / {len(it)} promos ≥{fmt(MIN_PRICE)} / {vc['real']} confirmed reductions / {vc['fake']} not lower / {vc['raised']} above 30-day low")
    lines.append(f"• {raw.get('emmezeta','')}")
    lines += ["", f"Status: pametno {pm_done}/{len(set(i['term'] for i in items))}; failures: {'; '.join(fails[:15]) if fails else 'none'}"] + \
             ([f"Website: {CFG['site_url']}"] if CFG.get("site_url") else [])
    report = "\n".join(lines)
    save("site_extra.json", {"summary": summ, "watch": wrows, "drops": drop_rows})
    return report, dict(wrows=wrows, drop_rows=drop_rows, summ=summ, cat_counts=dict(cat_counts))


if __name__ == "__main__":
    main()
