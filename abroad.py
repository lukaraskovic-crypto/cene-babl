"""
Prices of the same product outside Serbia (Dec 2026).

For every product we sell that has a real model code, look the code up
  • regionally – comparison sites and big shops of the neighbouring countries:
      Croatia jeftinije.hr, Slovenia ceneje.si, Bosnia idealno.ba (one Ceneje platform: every shop's offer per product),
      Montenegro tehnomax.me, North Macedonia anhoch.com (single big shops),
      Hungary arukereso.hu, Romania compari.ro, Bulgaria pazaruvaj.com (one Heureka platform);
  • online – eBay through its official Browse API (only when EBAY_CLIENT_ID / EBAY_CLIENT_SECRET are set);
    Amazon needs Product Advertising API keys (an Associates account) – not wired yet.
and estimate what it would cost delivered to Serbia: shop price + delivery + 10 % customs duty (over 50 EUR) + 20 % VAT + Pošta fees.
That estimate is deliberately cautious (foreign VAT is not deducted, although an export invoice or a tax-free refund can remove it).
"Ruke u vis" = the cheapest delivered estimate is at least 20 % below the lowest Serbian price.

Rules: only pages each site's robots.txt allows (search and product pages), 4–7 s between requests per site, one site at a time per
browser tab. A site that answers with a bot check (Cloudflare "Just a moment…") is skipped for that run – never worked around.

    python bf_watch.py --only abroad      # the parallel job (reads state/abroad_terms.json, writes runs/<date>/abroad_new.json)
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
MAX_TERMS = int(CFG.get("abroad_max_terms", 4000))
SHARDS = 32

# zone: reg = region (ex-Yugoslav neighbours), glob = other countries, web = online shops that ship to Serbia
SOURCES = [
    dict(id="hr", zone="reg", cc="HR", site="jeftinije.hr", kind="cnj", base="https://www.jeftinije.hr", search="/Trazenje/Proizvodi?q=", cur="EUR", ship=15),
    dict(id="si", zone="reg", cc="SI", site="ceneje.si", kind="cnj", base="https://www.ceneje.si", search="/Iskanje/Izdelki?q=", cur="EUR", ship=15),
    dict(id="ba", zone="reg", cc="BA", site="idealno.ba", kind="cnj", base="https://www.idealno.ba", search="/Trazenje/Proizvodi?q=", cur="BAM", ship=15),
    # tehnomax.me (Montenegro) was tested and works, but its robots.txt disallows exactly its search address – left out.
    dict(id="mk", zone="reg", cc="MK", site="anhoch.com", kind="render", base="https://www.anhoch.com", search="/products?query=", cur="MKD", ship=15),
    dict(id="bgt", zone="reg", cc="BG", site="technomarket.bg", kind="shop", base="https://www.technomarket.bg", search="/search?query={q}", cur="EUR", ship=15),
    dict(id="gr", zone="reg", cc="GR", site="skroutz.gr", kind="shop", base="https://www.skroutz.gr", search="/search?keyphrase={q}", cur="EUR", ship=20),
    # Heureka platform: these answer automated requests with a bot check today, so the job notices and skips them (kept in case that changes)
    dict(id="hu", zone="reg", cc="HU", site="arukereso.hu", kind="hrk", base="https://www.arukereso.hu", search="/CategorySearch.php?st=", cur="HUF", ship=20),
    dict(id="ro", zone="reg", cc="RO", site="compari.ro", kind="hrk", base="https://www.compari.ro", search="/CategorySearch.php?st=", cur="RON", ship=20),
    dict(id="bg", zone="reg", cc="BG", site="pazaruvaj.com", kind="hrk", base="https://www.pazaruvaj.com", search="/CategorySearch.php?st=", cur="EUR", ship=20),
    dict(id="bgj", zone="reg", cc="BG", site="jarcomputers.com", kind="shop", base="https://www.jarcomputers.com", search="/search?q={q}", cur="EUR", ship=15),
    dict(id="sim", zone="reg", cc="SI", site="mimovrste.com", kind="shop", base="https://www.mimovrste.com", search="/iskanje?s={q}", cur="EUR", ship=15),
    dict(id="me", zone="reg", cc="ME", site="tehnoplus.me", kind="shop", base="https://tehnoplus.me", search="/pretraga?q={q}", cur="EUR", ship=15),
    # Albania: shpresa.al lists prices in lek but rarely the manufacturer code, so it matches only products whose names carry it
    dict(id="al", zone="reg", cc="AL", site="shpresa.al", kind="shop", base="https://shpresa.al", search="/?s={q}&post_type=product", cur="ALL", ship=15),
    # elsewhere in Europe
    dict(id="de", zone="glob", cc="DE", site="alternate.de", kind="shop", base="https://www.alternate.de", search="/listing.xhtml?q={q}", cur="EUR", ship=25),
    dict(id="dmm", zone="glob", cc="DE", site="mediamarkt.de", kind="shop", base="https://www.mediamarkt.de", search="/de/search.html?query={q}", cur="EUR", ship=25),
    dict(id="at", zone="glob", cc="AT", site="e-tec.at", kind="shop", base="https://www.e-tec.at", search="/q/?q={q}", cur="EUR", ship=25),
    dict(id="ath", zone="glob", cc="AT", site="hartlauer.at", kind="shop", base="https://www.hartlauer.at", search="/search/?q={q}", cur="EUR", ship=25),
    dict(id="dot", zone="glob", cc="DE", site="otto.de", kind="shop", base="https://www.otto.de", search="/suche/{q}/", cur="EUR", ship=25),
    dict(id="nl", zone="glob", cc="NL", site="alternate.nl", kind="shop", base="https://www.alternate.nl", search="/listing.xhtml?q={q}", cur="EUR", ship=25),
    dict(id="be", zone="glob", cc="BE", site="alternate.be", kind="shop", base="https://www.alternate.be", search="/listing.xhtml?q={q}", cur="EUR", ship=25),
    dict(id="ch", zone="glob", cc="CH", site="brack.ch", kind="shop", base="https://www.brack.ch", search="/search?query={q}", cur="CHF", ship=30),
]
# Third round (Dec 2026), left out: zora.bg (403), ardes.bg, informatique.nl (Cloudflare checks), gotech.al, tehnomarket.com.mk (pages drawn
# by scripts), technoshop.ba, argos.co.uk, scan.co.uk, universal.at (no readable matches), plus many whose robots.txt disallows search.
# Also left out (Dec 2026): toppreise.ch (bot check page), pccomponentes.com (Cloudflare check), coolmod.com (refuses in-page requests),
# fnac.com (403 / maintenance), pcstore.al (empty search); robots.txt disallows search on mediamarkt.es/.at/.ch, saturn.de, digitec,
# interdiscount, fust, darty, boulanger, ldlc, cdiscount, materiel.net, rueducommerce, electrodepot, but, conforama, grosbill, cybertek,
# son-video, ledenicheur, el corte ingles, fnac.es, pcbox, globe.al, foleja.
# Tested Dec 2026 and left out: geizhals.de/.at (403 to automated requests), heureka.cz/.sk, euronics.it, mindfactory.de (bot checks),
# neptun.mk/.al/ks, public.gr, flanco.ro, megekko.nl, notebooksbilliger.de (results drawn by their own scripts), proshop.de (no
# machine-readable price); robots.txt disallows search on alza, pricespy, ceneo, galaxus, caseking, conrad, coolblue, currys, links.hr,
# ekupi.hr, gjirafa50, altex, plaisio, e-shop.gr, czc, morele, mediaexpert, euro.com.pl, kotsovolos, technopolis.bg, mediamarkt.hu.
EBAY_MARKETS = [("EBAY_DE", "ebay.de"), ("EBAY_IT", "ebay.it"), ("EBAY_US", "ebay.com")]
SRC = {s["id"]: s for s in SOURCES}
SRC.update({m.lower(): dict(id=m.lower(), zone="web", cc="", site=d, kind="ebay", ship=25) for m, d in EBAY_MARKETS})
COUNTRY = {"sr": {"HR": "Hrvatska", "SI": "Slovenija", "BA": "Bosna i Hercegovina", "ME": "Crna Gora", "MK": "Severna Makedonija", "GR": "Grčka", "AT": "Austrija", "AL": "Albanija", "CH": "Švajcarska", "NL": "Holandija", "BE": "Belgija",
                  "HU": "Mađarska", "RO": "Rumunija", "BG": "Bugarska", "DE": "Nemačka", "IT": "Italija", "US": "SAD", "GB": "V. Britanija", "CN": "Kina"},
           "en": {"HR": "Croatia", "SI": "Slovenia", "BA": "Bosnia and Herzegovina", "ME": "Montenegro", "MK": "North Macedonia", "GR": "Greece", "AT": "Austria", "AL": "Albania", "CH": "Switzerland", "NL": "Netherlands", "BE": "Belgium",
                  "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria", "DE": "Germany", "IT": "Italy", "US": "USA", "GB": "UK", "CN": "China"}}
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

# Ceneje platform (jeftinije.hr, ceneje.si, idealno.ba): search → product page; the product's JSON-LD lists every shop's offer
JS_CNJ = JS_MATCH + r"""
async ([q, code, search]) => {
 const s=await get(search.includes('{q}')?search.replace('{q}',encodeURIComponent(q)):search+encodeURIComponent(q)); if(s.blocked) return {e:'BLOCK'}; if(!s.t) return {e:'ERR',s:s.err};
 const d=parse(s.t); const cands=[...d.querySelectorAll('a[href*="/Proizvod/"],a[href*="/Izdelek/"]')].map(a=>{ return {u:a.href.split('#')[0],t:(a.textContent||'')+' '+(a.getAttribute('title')||'')}; });
 const hits=pick(cands,code);
 if(!hits.length) return {e:'NONE'};
 for(const h of hits){ await sleep(4000+Math.random()*3000); const p=await get(h.u); if(p.blocked) return {e:'BLOCK'}; if(!p.t) continue;
   const pr=lds(parse(p.t)).find(o=>o['@type']==='Product'); if(!pr||!has(pr.name,code)) continue;
   const of=pr.offers||{}; const list=(Array.isArray(of.offers)?of.offers:[]).map(o=>({p:num(o.price),s:((o.seller||{}).name||'').trim(),c:o.priceCurrency||of.priceCurrency})).filter(o=>o.p);
   list.sort((a,b)=>a.p-b.p); const best=list[0]||(num(of.lowPrice)?{p:num(of.lowPrice),s:'',c:of.priceCurrency}:null); if(!best) continue;
   return {t:pr.name, u:h.u, p:best.p, c:best.c||'', shop:best.s, n:list.length||+of.offerCount||1}; }
 return {e:'NONE'}; }
"""

# A shop with a JSON-LD ItemList search page and a JSON-LD Product page (tehnomax.me)
JS_LD = JS_MATCH + r"""
async ([q, code, search]) => {
 const s=await get(search.includes('{q}')?search.replace('{q}',encodeURIComponent(q)):search+encodeURIComponent(q)); if(s.blocked) return {e:'BLOCK'}; if(!s.t) return {e:'ERR',s:s.err};
 const d=parse(s.t); const il=lds(d).find(o=>o['@type']==='ItemList'); const urls=il?(il.itemListElement||[]).map(x=>x.url||(x.item||{}).url).filter(Boolean):[];
 const hits=urls.filter(u=>has(decodeURIComponent(u.split('/').pop()).replace(/[-_.]/g,' '),code)).slice(0,2);
 if(!hits.length) return {e:'NONE'};
 for(const u of hits){ await sleep(4000+Math.random()*3000); const p=await get(u); if(p.blocked) return {e:'BLOCK'}; if(!p.t) continue;
   const pr=lds(parse(p.t)).find(o=>o['@type']==='Product'); if(!pr||!has(pr.name,code)) continue;
   const of=Array.isArray(pr.offers)?pr.offers[0]:(pr.offers||{}); const pp=num(of.price||of.lowPrice); if(!pp) continue;
   if(/OutOfStock|Discontinued/i.test(of.availability||'')) continue;
   return {t:pr.name, u, p:pp, c:of.priceCurrency||'', shop:'', n:1}; }
 return {e:'NONE'}; }
"""

# A shop whose search page is drawn by its own script (anhoch.com): the tab opens the search, this reads the result links,
# then the product page (served complete) gives JSON-LD + product:price meta
JS_RENDER = JS_MATCH + r"""
async ([code]) => {
 const cands=[...document.querySelectorAll('a[href*="/products/"]')].map(a=>({u:a.href.split('#')[0],t:(a.textContent||'')+' '+(a.getAttribute('title')||'')}));
 const hits=pick(cands,code);
 if(!hits.length) return {e:'NONE'};
 for(const h of hits){ await sleep(4000+Math.random()*3000); const p=await get(h.u); if(p.blocked) return {e:'BLOCK'}; if(!p.t) continue;
   const d=parse(p.t); const pr=lds(d).find(o=>o['@type']==='Product')||{};
   if(!has(pr.name||h.t,code)&&!has(pr.sku||'',code)) continue;
   const m=n=>(d.querySelector(`meta[property="${n}"]`)||{}).content; let pp=num(m('product:price:amount')), cur=m('product:price:currency');
   if(!pp){ const of=Array.isArray(pr.offers)?pr.offers[0]:(pr.offers||{}); pp=num(of.price); cur=of.priceCurrency; }
   if(!pp) continue; return {t:pr.name||h.t, u:h.u, p:pp, c:cur||'', shop:'', n:1}; }
 return {e:'NONE'}; }
"""

# Heureka platform (arukereso.hu, compari.ro, pazaruvaj.com): search (often straight to the product) → schema.org Offer microdata
JS_HRK = JS_MATCH + r"""
async ([q, code, search]) => {
 const s=await get(search.includes('{q}')?search.replace('{q}',encodeURIComponent(q)):search+encodeURIComponent(q)); if(s.blocked) return {e:'BLOCK'}; if(!s.t) return {e:'ERR',s:s.err};
 const read=(d,u)=>{ const offs=[...d.querySelectorAll('[itemprop="offers"]')].map(o=>{ const pe=o.querySelector('[itemprop="price"]'); const ce=o.querySelector('[itemprop="priceCurrency"]');
     const shop=((o.querySelector('[itemprop="seller"] [itemprop="name"]')||{}).content||(o.querySelector('img[alt]')||{}).alt||'').trim();
     return {p:num(pe&&(pe.getAttribute('content')||pe.textContent)), c:ce&&(ce.getAttribute('content')||ce.textContent), s:shop}; }).filter(o=>o.p);
   if(!offs.length) return null; offs.sort((a,b)=>a.p-b.p); const h1=((d.querySelector('h1')||{}).textContent||'').replace(/\s+/g,' ').trim();
   if(!has(h1,code)) return null; return {t:h1, u, p:offs[0].p, c:offs[0].c||'', shop:offs[0].s, n:offs.length}; };
 let d=parse(s.t); let r=read(d,s.url); if(r) return r;
 const cands=[...d.querySelectorAll('a[href]')].filter(a=>/-p\d+\/?$/.test(a.pathname)).map(a=>({u:a.href.split('#')[0],t:(a.textContent||'')+' '+(a.getAttribute('title')||'')}));
 const hits=pick(cands,code);
 if(!hits.length) return {e:'NONE'};
 for(const h of hits){ await sleep(4000+Math.random()*3000); const p=await get(h.u); if(p.blocked) return {e:'BLOCK'}; if(!p.t) continue; r=read(parse(p.t),h.u); if(r) return r; }
 return {e:'NONE'}; }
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

JS = {"cnj": JS_CNJ, "ld": JS_LD, "hrk": JS_HRK, "shop": JS_SHOP}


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
        if not c or len(c) < 6: continue
        ps = [allit[i]["p"] for i in idx if allit[i].get("p")]
        if not ps: continue
        lo = min(ps); cheapest = min(idx, key=lambda i: allit[i]["p"] or 9e9)
        e = out.get(c)
        if e and e["p"] <= lo: e["rows"] += idx; continue
        out[c] = dict(k=c, q=q, b=pw._brand2(allit[cheapest]["name"], BR), n=allit[cheapest]["name"], p=lo, nshops=len({allit[i]["store"] for i in idx}),
                      rows=(e["rows"] if e else []) + idx)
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
    terms = [{"k": p["k"], "q": p["q"], "b": p["b"], "p": p["p"]} for p in lst[:MAX_TERMS]]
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
    todo = [t for t in terms if _due((cache.get(t["k"]) or {}).get(s["id"]))]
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
                if s["kind"] == "render":
                    await page.goto(s["base"] + s["search"] + urllib.parse.quote(q), wait_until="domcontentloaded")
                    try: await page.wait_for_selector('a[href*="/products/"]', timeout=9000)
                    except Exception: pass
                    r = await page.evaluate(JS_RENDER, [k])
                else:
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
    if not (cid and sec): log("eBay: no API keys (EBAY_CLIENT_ID / EBAY_CLIENT_SECRET) – skipped"); return
    try:
        req = urllib.request.Request("https://api.ebay.com/identity/v1/oauth2/token", method="POST",
                                     data=urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()})
        tok = json.loads(urllib.request.urlopen(req, timeout=30).read())["access_token"]
    except Exception as e: log("eBay: sign-in failed –", e); return
    for mkt, dom in EBAY_MARKETS:
        sid = mkt.lower(); st = stats[sid] = dict(found=0, none=0, err=0, state="ok")
        todo = [t for t in terms if _due((cache.get(t["k"]) or {}).get(sid))]; st["todo"] = len(todo)
        for t in todo:
            if time.time() > limit: st["state"] = "time limit"; break
            q = urllib.parse.urlencode({"q": t.get("q") or t["k"], "limit": 25, "filter": "conditionIds:{1000},deliveryCountry:RS,buyingOptions:{FIXED_PRICE}"})
            try:
                rq = urllib.request.Request("https://api.ebay.com/buy/browse/v1/item_summary/search?" + q,
                                            headers={"Authorization": "Bearer " + tok, "X-EBAY-C-MARKETPLACE-ID": mkt, "X-EBAY-C-ENDUSERCTX": "contextualLocation=country=RS"})
                items = json.loads(urllib.request.urlopen(rq, timeout=30).read()).get("itemSummaries") or []
            except Exception as e:
                st["err"] += 1; log("eBay", mkt, t["k"], e); time.sleep(2); continue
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
    minutes = minutes or int(CFG.get("abroad_minutes", 90))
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
            try: await asyncio.gather(*[_source(ctx, s, terms, cache, new, limit, stats) for s in SOURCES],
                                      asyncio.to_thread(_ebay, terms, cache, new, limit, stats))
            finally: sv.cancel(); await b.close()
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
            if not (0.35 * p["p"] <= rsd <= 2.5 * p["p"]): continue     # accessory, bundle or a different product after all
            if is_accessory(r.get("t", ""), c): continue                   # "blade for HR3781/20", "case for Galaxy S25" …
            ship = (to_eur(r["sh"], r.get("shc") or r.get("c"), fx) if r.get("sh") is not None else None)
            land = landed_eur(eur, ship if ship is not None else s["ship"])
            rows.append(dict(z=s["zone"], cc=r.get("cc") or s["cc"], s=s["site"], shop=r.get("shop", ""), t=r.get("t", "")[:120], u=r.get("u", ""),
                             p=r["p"], c=(r.get("c") or s.get("cur") or "EUR").upper(), e=round(eur, 2), r=round(rsd), l=round(land * EUR_RSD),
                             n=r.get("n", 1), d=r.get("d", ""), sh=ship is not None))
        if not rows: continue
        rows.sort(key=lambda x: x["l"])
        best = rows[0]; is_ruke = best["l"] <= (1 - RUKE) * p["p"]
        out[c] = dict(sr=p["p"], n=p["n"], rows=rows, ruke=is_ruke)
        for i in p["rows"]: rowcode[i] = c
        if is_ruke: ruke.append(dict(k=c, n=p["n"], sr=p["p"], l=best["l"], r=best["r"], s=best["s"], cc=best["cc"], z=best["z"], save=round(1 - best["l"] / p["p"], 3)))
    (site / "abroad").mkdir(parents=True, exist_ok=True)
    for f in (site / "abroad").glob("*.json"): f.unlink()
    parts = {}
    for c, v in out.items(): parts.setdefault(shard(c), {})[c] = v
    for k in range(SHARDS):
        (site / "abroad" / f"{k}.json").write_text(json.dumps(parts.get(k, {}), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ruke.sort(key=lambda x: -x["save"])
    (site / "abroad" / "ruke.json").write_text(json.dumps({"date": TODAY, "eur_rsd": EUR_RSD, "items": ruke}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log_(f"abroad prices: {len(out)} products with a price abroad ({sum(len(v['rows']) for v in out.values())} offers), {len(ruke)} 'Ruke u vis'; "
         f"{len(prods)} products with a model code, cache {len(cache)}")
    return rowcode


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
