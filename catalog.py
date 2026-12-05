"""
Full-catalogue crawlers (every article, not only Black Friday) + local price history.

Each crawler runs inside the shop's own origin in Chromium (in-page fetch), returns a list of
dicts: {store, cat, name, p (price), o (crossed-out/list price or None), l (store's own 30-day low or None), u (url)}.
The 30-day low is only fetched from product pages for articles that show a discount (o > p),
because only those need the legal check – this keeps the run to a few hours.
"""
import re, sqlite3, time, json, datetime as dt
from pathlib import Path

# ------------------------------------------------------------------ JS helpers (on top of JS_COMMON)
JS_CAT = r"""
window.sameOrigin = h => { try{ const u=new URL(h, location.origin); return u.origin===location.origin ? u : null; }catch(e){ return null; } };
window.linksOf = (html, re) => { const d=new DOMParser().parseFromString(html,'text/html'); const out=new Set();
  d.querySelectorAll('a[href]').forEach(a=>{ const u=sameOrigin(a.getAttribute('href')); if(u && re.test(u.pathname)) out.add(u.pathname.replace(/\/$/,'')); });
  return [...out]; };
window.locs = xml => [...xml.matchAll(/<loc>\s*([^<\s]+)\s*<\/loc>/g)].map(m=>m[1]);
// generic: find VTEX-like product objects anywhere in a JSON tree
window.vtexProducts = (root) => { const out=[]; const seen=new Set();
  const walk = (o, depth) => { if(!o || depth>12) return;
    if(Array.isArray(o)){ o.forEach(x=>walk(x,depth+1)); return; }
    if(typeof o!=='object') return;
    const name = o.productName || (o.items && o.name);
    if(name && (o.items || o.priceRange || o.linkText || o.link)){
      let p=null, lp=null;
      try{ const co=o.items[0].sellers.find(s=>s.sellerDefault||true).commertialOffer;
           if(co.Price!=null){ p=co.Price; lp=co.ListPrice; } else { p=co.ListPrice; lp=null; } }catch(e){}
      let navOld=null, navHist=null;
      (o.properties||[]).forEach(pr=>{ const v=parseFloat((pr.values||[])[0]); if(pr.name==='NAV Retail Price') navOld=v; if(pr.name==='NAV Price History') navHist=v; });
      // Gigatron's "NAV Retail Price" is a blanket reference price (~+16% on every article), not a real promotion,
      // so it is NOT used as a crossed-out price here; real promos come from the ?akcije=1 crawl.
      if(p==null && o.priceRange){ p=o.priceRange.sellingPrice && (o.priceRange.sellingPrice.lowPrice ?? o.priceRange.sellingPrice.highPrice);
                                   lp=o.priceRange.listPrice && (o.priceRange.listPrice.highPrice ?? o.priceRange.listPrice.lowPrice); }
      let link = o.link || (o.linkText ? '/proizvod/'+o.linkText : '');
      try{ link=new URL(link, location.origin).pathname; }catch(e){}
      const key=link||name; if(!seen.has(key)){ seen.add(key);
        const cats=(o.categories&&o.categories[0])||''; out.push({n:String(name).trim(), u:location.origin+link, p:p?Math.round(p):null,
          o:(lp&&p&&lp>p)?Math.round(lp):null, hist:navHist?Math.round(navHist):null, cat:String(cats).split('/').filter(Boolean).pop()||''}); }
      return; }
    for(const k in o) walk(o[k], depth+1); };
  walk(root,0); return out; };
"""

FULL_MINUTES = 60   # time limit for one store's full-catalogue crawl (config: full_store_minutes)
LIGHT = False       # light intraday refresh: first PAGES pages of every category, no product pages
PAGES = None        # overrides max_pages (light refresh)
LOW_MIN = 3000      # 30-day lows are read from product pages only for articles at least this expensive
SPECS_JS = (Path(__file__).resolve().parent / "specs_js.js").read_text(encoding="utf-8") if (Path(__file__).resolve().parent / "specs_js.js").exists() else "true;"
JS_SEL = r'''
// category selection (categories.json "exclude": path prefixes) + leaves-only + cached 30-day lows
window.notExcluded = (p, ex) => !ex.some(e => p === e || p.startsWith(e + '/'));
window.leavesOf = cats => cats.filter(c => !cats.some(d => d !== c && d.startsWith(c + '/')));
// product pages are read only for articles >= window.__lowMin whose price changed (cache hit = same price); none in light refreshes
window.lowsWithCache = async (disc, known, re) => {
  const todo = []; let cached = 0, skipped = 0;
  for (const x of disc) { const k = known[x.u]; if (k && k[0] === x.p) { x.l = k[1]; x.lc = 1; cached++; }
    else if (window.__light || x.p < (window.__lowMin || 0)) skipped++; else todo.push(x); }
  console.log('PROG ' + location.host + ' 30-day lows: ' + cached + ' from cache, ' + todo.length + ' to fetch, ' + skipped + ' skipped (cheap or light run)');
  await pool(todo, 4, async x => { const t = await ft2(x.u); x.l = t ? lowFrom(t, re) : null; x.lf = 1; }, 150);
};
true;   // (Playwright would call a function left as the last value)
'''

def _run(br, code, arg=None):
    br.page.evaluate(JS_CAT); br.page.evaluate(JS_SEL)
    br.page.evaluate("([m, light, lowMin]) => { window.__deadline = Date.now() + m*60000; window.__dlHit = 0; window.__light = light; window.__lowMin = lowMin; }",
                     [FULL_MINUTES, 1 if LIGHT else 0, LOW_MIN])
    return br.js(code, arg)

def _catinfo(res):
    """{path: articles listed} for every discovered category (0 = excluded / not crawled)."""
    cnt = res.get("cnt") or {}
    return {p: cnt.get(p, 0) for p in (res.get("allCats") or [])} | cnt

# ------------------------------------------------------------------ Gigatron (VTEX headless, Next.js)
def full_gigatron(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://gigatron.rs")
    res = _run(br, r"""async ([maxPages, ex, known])=>{
      const fails=[]; let cats=[];
      const idx=await ft2('/sitemap_index.xml');
      const sm=(idx?locs(idx):[]).find(u=>/kategorije/.test(u));
      if(sm){ const x=await ft2(new URL(sm).pathname); if(x) cats=locs(x).map(u=>new URL(u).pathname.replace(/\/$/,'')); }
      if(!cats.length) fails.push('no category sitemap');
      // keep leaf-ish categories (2-3 levels) to stay under the 50-page search cap
      cats=[...new Set(cats.filter(p=>p.split('/').filter(Boolean).length>=2))];
      const allCats=cats.slice(); cats=leavesOf(cats).filter(p=>notExcluded(p,ex));
      const items={}; let apiOK=0, apiFail=0; const cnt={};
      await pool(cats,4,async path=>{
        const segs=path.split('/').filter(Boolean); const facets=segs.map((s,i)=>'category-'+(i+1)+'/'+s).join('/');
        for(let pg=1; pg<=maxPages; pg++){
          if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2('/api/vtex/plp-search?facetsPath='+encodeURIComponent(facets)+'&page='+pg);
          let arr=null; if(t){ try{ arr=vtexProducts(JSON.parse(t)); apiOK++; }catch(e){ apiFail++; } }
          if(arr===null){ // fallback: server-rendered first page
            if(pg===1){ const h=await ft2(path); if(h) parseGiga(h).forEach(x=>{ if(!items[x.u]) items[x.u]={...x,cat:segs[segs.length-1]}; }); }
            break; }
          cnt[path]=(cnt[path]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(x.p && !items[x.u]){ items[x.u]={...x,cat:x.cat||segs[segs.length-1],cp:path}; added++; } });
          if(!added) break; await sleep(200); }
      },300);
      // 30-day low only for discounted articles
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p).sort((a,b)=>((b.p>=15000)-(a.p>=15000)) || ((1-b.p/b.o)-(1-a.p/a.o)));  // most relevant first, in case the time limit cuts in
      await lowsWithCache(disc, known, /Najni[žz]a cena u proteklih 30 dana\s*([\d.]+)/i);
      return {items:Object.values(items), fails, cats:cats.length, apiOK, apiFail, cnt, allCats}; }""", [max_pages, list(exclude), known or {}])
    log(f"Gigatron full: {len(res['items'])} articles from {res['cats']} categories (api ok {res['apiOK']}, api fail {res['apiFail']})")
    return [dict(store="Gigatron", **x) for x in res["items"]], [f"Gigatron {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Magento (WinWin, Tehnomanija)
MAG_TOP = r"^/(bela-tehnika|it-gaming|klime-grejanje-i-kvalitet-vazduha|mali-kucni-aparati|telefoni-smart-satovi-i-tableti|tv-foto-audio-i-video|sudomasine)(/[a-z0-9-]+){0,3}$"

PCP_TOP = r"^/(laptop-i-tablet-racunari|racunari-monitori-komponente|bela-tehnika|gaming|tv-audio-video|mobilni-telefoni-i-oprema|mali-kucni-aparati|grejanje-i-klimatizacija|fotoaparati-kamere-dronovi)(/[a-z0-9-]+){0,3}\.html$"

def full_magento(br, store, home, log, max_pages=80, exclude=(), known=None, top=None, conc=4):
    max_pages = PAGES or max_pages
    br.go(home)
    res = _run(br, r"""async ([top,maxPages,ex,known,conc])=>{
      const re=new RegExp(top); const fails=[];
      const h=await ft2('/'); let cats=h?linksOf(h,re):[];
      // second level discovery from each top category page
      const tops=[...new Set(cats.map(p=>'/'+p.split('/')[1]))];
      for(const t of tops){ const x=await ft2(t); if(x) linksOf(x,re).forEach(p=>cats.push(p)); await sleep(200); }
      cats=[...new Set(cats)];
      // every category, deepest first (so articles get their most specific category); a parent page is skipped when one of its
      // subcategories is excluded (otherwise it would list the excluded articles again)
      const allCats=cats.slice();
      cats=cats.filter(p=>notExcluded(p,ex) && !ex.some(e=>e.startsWith(p+'/'))).sort((a,b)=>b.split('/').length-a.split('/').length);
      const items={}; const visited=[]; const cnt={};
      await pool(cats,conc,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break; const t=await ft2(c+'?product_list_limit=60&p='+p);
          if(!t){ fails.push(c+' p'+p); break; } const arr=parseMag(t); if(!arr.length) break;
          cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(x.u && x.p && !items[x.u]){ x.cat=c.split('/').pop(); x.cp=c; items[x.u]=x; added++; } });
          if(!added) break; await sleep(200);} visited.push(c); },300);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p).sort((a,b)=>((b.p>=15000)-(a.p>=15000)) || ((1-b.p/b.o)-(1-a.p/a.o)));  // most relevant first, in case the time limit cuts in
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [top or MAG_TOP, max_pages, list(exclude), known or {}, conc])
    log(f"{store} full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if not res['items'] and res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ PC Practic (new site since Dec 2026: server-rendered, /p/<slug>-<id>, ?page=N, 24 per page)
PCP_TOPS = ["bela-tehnika", "mali-kucni-aparati", "grejanje-i-klimatizacija", "tv-audio-video", "mobilni-telefoni-i-oprema",
            "laptop-i-tablet-racunari", "racunari-monitori-komponente", "gaming", "fotoaparati-kamere-dronovi"]

def full_pcpractic(br, log, max_pages=60, exclude=(), known=None, conc=6):
    max_pages = PAGES or max_pages
    br.go("https://pcpractic.rs")
    res = _run(br, r"""async ([tops,maxPages,ex,known,conc])=>{
      const fails=[]; const re=new RegExp('^/('+tops.join('|')+')(/[a-z0-9-]+){0,2}$');
      const h=await ft2('/'); let cats=h?linksOf(h,re):[];
      for(const t of tops){ const x=await ft2('/'+t); if(x) linksOf(x,re).forEach(p=>cats.push(p)); else fails.push('/'+t+' status '+window.__st); await sleep(200); }
      cats=[...new Set(cats)]; const allCats=cats.slice();
      cats=cats.filter(p=>notExcluded(p,ex) && !ex.some(e=>e.startsWith(p+'/'))).sort((a,b)=>b.split('/').length-a.split('/').length);
      const num=s=>{ const m=String(s||'').replace(/\s/g,'').match(/([\d.]+)(,\d+)?RSD/); return m?Math.round(+m[1].replace(/\./g,'')):null; };
      const parse=t=>{ const d=new DOMParser().parseFromString(t,'text/html'); const out=[];
        d.querySelectorAll('[data-price]').forEach(pb=>{ let card=pb; for(let i=0;i<6&&card&&!card.querySelector('a[href^="/p/"]');i++) card=card.parentElement;
          const a=card&&card.querySelector('a[href^="/p/"]'); if(!a) return;
          const prs=[...pb.querySelectorAll('.price')]; const p=num(prs[0]&&prs[0].textContent);
          let o=null; for(const x of prs.slice(1)){ const lab=(x.parentElement&&x.parentElement.textContent)||''; if(/cena novog|rata/i.test(lab)) continue; o=num(x.textContent); }
          const s2=pb.querySelector('s,del,[class*="line-through"]'); if(!o&&s2) o=num(s2.textContent);
          if(o&&p&&o<=p) o=null;
          out.push({n:a.textContent.trim().replace(/\s+/g,' '), u:location.origin+a.getAttribute('href'), p, o}); });
        return out; };
      const items={}; const visited=[]; const cnt={};
      await pool(cats,conc,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(c+(p>1?'?page='+p:'')); if(!t){ fails.push(c+' p'+p+' status '+window.__st); break; }
          const arr=parse(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(x.u && x.p && !items[x.u]){ x.cat=c.split('/').pop(); x.cp=c; items[x.u]=x; added++; } });
          if(!added) break; await sleep(200);} visited.push(c); },300);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [PCP_TOPS, max_pages, list(exclude), known or {}, conc])
    log(f"PC Practic full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="PC Practic", **x) for x in res["items"]], [f"PC Practic {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ OpenCart / Journal theme (DOTmarket, Eurotehna)
OC_SKIP = r"(^/(contact|nacini|kontakt|o-nama|blog|akcij|outlet|izdvojeni|dotmarket-outlet|index\.php|account|login|cart|checkout|wishlist|compare|information)|alat|basta|bastensk|trimer|sve-za-kucu|kancelarij|fitnes|sport|baby|bebi|bazen|igrack|namestaj|nameštaj|auto-moto|Auto-moto|sudoper|slavin|peci-na-cvrsta|kozmetik|odec|obuc|hrana|garden)"

OC_KEEP = r"(televiz|tv|audio|video|laptop|tablet|telefon|mobiln|bela tehnika|bela-tehnika|tesla bela|monitor|ra[čc]unar|periferij|[šs]tampa[čc]|ku[ćc]ni aparat|kucni-aparati|usisiva|klima|projektor|dron|foto|kamer|grejanj|gaming|konzol|server|rashladn|frizider|fri[žz]ider|aparati za kuvanje|aparati-za-kuvanje|ma[šs]ine za pranje|masine-za-pranje|bojler|hla[dđ]enje|ugradn|mali ku[ćc]ni|sporet|[šs]poret)"

def full_opencart(br, store, home, log, max_pages=40, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go(home)
    res = _run(br, r"""async ([skip,keep,maxPages,ex,known])=>{
      const sk=new RegExp(skip,'i'); const fails=[];
      const h=await ft2('/'); const d=h?new DOMParser().parseFromString(h,'text/html'):null;
      // categories = links in the main menu, kept per menu branch (a branch = top-level category with all its sub-links)
      const kp=new RegExp(keep,'i');
      const menu=d?[...d.querySelectorAll('.main-menu a[href], .desktop-main-menu-wrapper a[href], .j-menu a[href]')]:[];
      const path=a=>{ const u=sameOrigin(a.getAttribute('href')); return u?decodeURIComponent(u.pathname).replace(/\/$/,''):null; };
      const branchOf=a=>{ let li=a.closest('li'), top=li; while(li){ const up=li.parentElement&&li.parentElement.closest('li'); if(!up) break;
          if(up.querySelectorAll('a').length>120) break;   // the big "Kategorije" wrapper is not a branch
          top=up; li=up; } const ta=top&&top.querySelector('a'); return ta?(ta.textContent+' '+(path(ta)||'')):a.textContent; };
      let cats=[...new Set(menu.filter(a=>kp.test(branchOf(a))).map(path).filter(p=>p&&p.length>1&&!sk.test(p)&&!/-\d{5,}$/.test(p)&&!/\.html$/.test(p)))];
      if(!cats.length) fails.push('no categories in menu – homepage: status '+window.__st+', '+(h?h.length:0)+' bytes, title: '+((h||'').match(/<title>([^<]{0,80})/i)||['',''])[1]+', url '+window.__lastUrl+', menu links '+menu.length);
      const allCats=cats.slice();
      cats=cats.filter(p=>notExcluded(p,ex) && !ex.some(e=>e.startsWith(p+'/'))).sort((a,b)=>b.split('/').length-a.split('/').length);
      const items={}; const cnt={};
      await pool(cats,4,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(encodeURI(c)+'?limit=100&page='+p); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseOC(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cat=c.split('/').pop(); x.cp=c; items[x.u]=x; added++; } });
          if(!added) break; await sleep(200);} },300);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p && x.p>=(window.__lowMin||15000));
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.,]+)/i);
      disc.forEach(x=>{ if(x.l&&x.l<1000) x.l=null; });
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [OC_SKIP, OC_KEEP, max_pages, list(exclude), known or {}])
    log(f"{store} full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Bazzar (marketplace)
BZ_KEEP = r"(televiz|tv-|audio|zvucn|slusalic|soundbar|projektor|laptop|tablet|racunar|monitor|stampac|skener|pc-komponent|graficke|procesor|maticne|ssd|hard-disk|ruter|mrezn|telefon|mobiln|pametni-sat|satovi|gaming|konzol|igrice|fotoaparat|kamer|dron|bela-tehnika|frizider|zamrziv|ves-mas|masine-za|susil|sudomas|sporet|rern|ploce|aspirator|mikrotalas|bojler|klima|grejal|radijator|kucni-aparat|mali-kucni|usisiv|robot|aparati-za-kafu|espresso|blender|mikser|frite|pegl|parocist|preciscivac|ovlazivac|odvlazivac|ventilator|kuhinjski-aparat|toster|sokovnik|multipraktik|brijac|fen|epilator)"
BZ_SKIP = r"(novogod|jelk|ukras|girland|venci|kugle|patuljc|maske|futrol|torb|zastitn|kabl|adapter|punjac|nosac|stalak|oprema-za-|dodatna-oprema|delovi|filter|kese|cetke|program|softver|garancij|toner|kertridz|papir)"

def full_bazzar(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://bazzar.rs")
    res = _run(br, r"""async ([keep,skip,maxPages,ex,known])=>{
      const kp=new RegExp(keep,'i'), sk=new RegExp(skip,'i'); const fails=[];
      const h=await ft2('/'); let cats=h?linksOf(h,/^\/c\/[a-z0-9-]+$/):[];
      cats=[...new Set(cats.filter(p=>kp.test(p)&&!sk.test(p)))];
      if(!cats.length) fails.push('no categories – homepage: status '+window.__st+', '+(h?h.length:0)+' bytes, title: '+((h||'').match(/<title>([^<]{0,80})/i)||['',''])[1]+', url '+window.__lastUrl);
      const allCats=cats.slice(); cats=cats.filter(p=>notExcluded(p,ex));
      const items={}; const cnt={};
      await pool(cats,3,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(c+'?page='+p); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseBZ(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cp=c; x.cat=c.split('/').pop()+(x.s?' · seller '+x.s:''); items[x.u]=x; added++; } });
          if(!added) break; await sleep(250);} },300);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p && x.p>=(window.__lowMin||15000)).sort((a,b)=>(1-b.p/b.o)-(1-a.p/a.o));
      await lowsWithCache(disc, known, /Najni[žz]a cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [BZ_KEEP, BZ_SKIP, max_pages, list(exclude), known or {}])
    log(f"Bazzar full: {len(res['items'])} listings from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Bazzar", cat=x["cat"], cp=x.get("cp", ""), n=x["n"], u=x["u"], p=x["p"], o=x.get("o"), l=x.get("l")) for x in res["items"]], \
           [f"Bazzar {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Tehnomedia (own platform; one price per article, no crossed-out price)
TM_TOP = r"^/(bela-tehnika|tv-audio-video-i-foto|it-i-gaming|mobilni-telefoni-i-tableti|mali-kucni-aparati|mali-kuhinjski-aparati|grejanje-i-hladjenje|nega-tela-lepota-i-zdravlje)(/[a-z0-9-]+){1,3}$"

def full_tehnomedia(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://www.tehnomedia.rs")
    res = _run(br, r"""async ([top,maxPages,ex])=>{
      const re=new RegExp(top); const fails=[];
      const parseTM=html=>{ const d=new DOMParser().parseFromString(html,'text/html');
        return [...d.querySelectorAll('article.tm-product-single')].map(a=>{ const l=a.querySelector('a.product-link'), pr=a.querySelector('.tm-product-price'), od=a.querySelector('.tm-product-price-old, .product-price del, .product-price s');
          let p=pr?pN(pr.textContent):null, o=od?pN(od.textContent):null;
          // the card shows the discount as a tag: "Ušteda 7,000 RSD" (saving vs the MP price) – old price = price + saving
          if(!o&&p){ const tg=[...a.querySelectorAll('.tag-discount,.tm-product-tag')].map(e=>e.textContent).join(' ').match(/U[šs]teda\s*([\d.,]+)\s*RSD/i);
            if(tg){ const sv=+tg[1].replace(/[.,]\d{2}$/,'').replace(/[^\d]/g,''); if(sv>0) o=p+sv; } }
          if(o&&p&&o<=p) o=null;
          return {n:l?l.textContent.trim().replace(/\s+/g,' '):'', u:l?new URL(l.getAttribute('href'),location.origin).href.split('?')[0]:'', p, o}; }).filter(x=>x.u&&x.p&&x.n); };
      const h=await ft2('/'); let cats=h?linksOf(h,re):[];
      if(!cats.length) fails.push('no categories – homepage: status '+window.__st+', '+(h?h.length:0)+' bytes, title: '+((h||'').match(/<title>([^<]{0,80})/i)||['',''])[1]);
      const allCats=cats.slice();
      // deepest first; a parent page stops at once when all its articles are already known from the subcategories
      cats=cats.filter(p=>notExcluded(p,ex) && !ex.some(e=>e.startsWith(p+'/'))).sort((a,b)=>b.split('/').length-a.split('/').length);
      const items={}; const cnt={};
      await pool(cats,4,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(c+'?strana='+p); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseTM(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cat=c.split('/').pop(); x.cp=c; items[x.u]=x; added++; } });
          if(!added||arr.length<24) break; await sleep(200);} },300);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [TM_TOP, max_pages, list(exclude)])
    log(f"Tehnomedia full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Tehnomedia", **x) for x in res["items"]], [f"Tehnomedia {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Inelektronik (own platform; white goods and small appliances)
# Categories from /xmls/categorySitemap.xml, pages /category/<slug>/<id>/<n>/ (30 per page). Each card has a wishlist button with
# data-price (price shown), data-oldprice ("Stara cena" on the product page while an "Akcija" runs; 0 = none) and data-category.
# robots.txt allows /category/ and /product/ (only search, sort and brand filters are disallowed – not used here).
def full_inelektronik(br, log, max_pages=40, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://www.inelektronik.rs")
    res = _run(br, r"""async ([maxPages,ex])=>{
      const fails=[]; const slug=s=>String(s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'dj').replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
      const parseIE=html=>{ const d=new DOMParser().parseFromString(html,'text/html');
        return [...d.querySelectorAll('.category-product-card')].map(c=>{ const w=c.querySelector('[data-price]'), a=c.querySelector('.product-title a')||c.querySelector('a[href*="/product/"]');
          if(!w||!a) return null; let p=+w.dataset.price||null, o=+w.dataset.oldprice||null; if(o&&p&&o<=p) o=null;
          if(!p){ const pr=c.querySelector('.product-price'); p=pr?pN(pr.textContent):null; }
          return {id:w.dataset.id, n:(w.dataset.naziv||a.textContent).trim().replace(/\s+/g,' '), u:new URL(a.getAttribute('href'),location.origin).href.split('?')[0], p, o, cat:slug(w.dataset.category)}; }).filter(x=>x&&x.u&&x.p&&x.n); };
      const x=await ft2('/xmls/categorySitemap.xml'); let cats=x?locs(x).map(u=>{ try{ return new URL(u).pathname.replace(/\/$/,''); }catch(e){ return null; } }).filter(p=>p&&/^\/category\/[^/]+\/\d+$/.test(p)):[];
      if(!cats.length) fails.push('no categories – sitemap: status '+window.__st+', '+(x?x.length:0)+' bytes');
      const allCats=cats.slice(); cats=cats.filter(p=>notExcluded(p,ex));
      const items={}; const cnt={};
      await pool(cats,3,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(p===1?c+'/':c+'/'+p+'/'); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseIE(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cp=c; items[x.u]=x; added++; } });
          if(!added||arr.length<30) break; await sleep(250);} },400);
      return {items:Object.values(items).map(({id,...r})=>r), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [max_pages, list(exclude)])
    log(f"Inelektronik full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Inelektronik", **x) for x in res["items"]], [f"Inelektronik {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Dr Techno (Magento 2 with the Hyvä theme)
# Cards are form.product-item: final price in [data-price-type=finalPrice] data-price-amount; the crossed-out "MP cena" is the
# number in the span's x-html="'MP cena: ' + hyva.formatPrice(…)" (what the visitor sees), used only on "Posebna cena" cards. Pages ?p=N (32 per page).
# robots.txt: ordinary crawlers allowed; only /*/limit-, /*/sort- and filter paths are disallowed (not used here).
DT_TOP = r"^/(bela-tehnika|mali-kucni-aparati|klimatizacija-i-grejanje|tv-audio-video|tv-audio-video-foto|racunari-i-komponente|it-uredaji-i-gaming|mobilni-telefoni-i-oprema|telefoni-tableti-i-pametni-satovi|konzole-i-igrice|fotoaparati-i-kamere)(/[a-z0-9-]+){0,3}\.html$"

def full_drtechno(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://drtechno.rs")
    res = _run(br, r"""async ([top,maxPages,ex])=>{
      const re=new RegExp(top); const fails=[]; const num=s=>{ const v=parseFloat(s); return isFinite(v)&&v>0?Math.round(v):null; };
      const parseDT=html=>{ const d=new DOMParser().parseFromString(html,'text/html');
        return [...d.querySelectorAll('form.product-item')].map(f=>{ const a=f.querySelector('a.product-item-link'); if(!a) return null;
          const fp=f.querySelector('[data-price-type="finalPrice"]'); const p=fp?num(fp.getAttribute('data-price-amount')):null;
          const mp=[...f.querySelectorAll('span.price')].find(e=>/MP cena/.test((e.getAttribute('x-html')||'')+e.textContent));
          let o=null; if(mp){ const m=(mp.getAttribute('x-html')||'').match(/formatPrice\(([\d.]+)\)/); o=m?num(m[1]):num((mp.textContent.match(/([\d.]+)/)||[])[1]); }
          if(!/Posebna cena/.test(f.textContent)) o=null;   // "MP cena" is shown on every card (plain grey, not struck through); only a "Posebna cena" card claims a reduction
          if(o&&p&&o<=p) o=null;
          return {n:a.textContent.trim().replace(/\s+/g,' '), u:new URL(a.getAttribute('href'),location.origin).href.split('?')[0], p, o}; }).filter(x=>x&&x.u&&x.p&&x.n); };
      const h=await ft2('/'); let cats=h?linksOf(h,re):[];
      if(!cats.length) fails.push('no categories – homepage: status '+window.__st+', '+(h?h.length:0)+' bytes');
      const allCats=cats.slice();
      cats=cats.filter(p=>notExcluded(p,ex) && !/manufacturer-/.test(p)).sort((a,b)=>b.split('/').length-a.split('/').length);   // brand filter pages are not categories
      const items={}; const cnt={};
      await pool(cats,3,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(p===1?c:c+'?p='+p); if(!t){ fails.push(c+' p'+p); break; }
          if(p===1 && !/toolbar-amount|toolbar-products/.test(t)) break;     // not a product list (e.g. a product page linked from the menu)
          const arr=parseDT(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cat=c.split('/').pop().replace(/\.html$/,''); x.cp=c; items[x.u]=x; added++; } });
          if(!added) break; await sleep(300);} },400);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [DT_TOP, max_pages, list(exclude)])
    log(f"Dr Techno full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Dr Techno", **x) for x in res["items"]], [f"Dr Techno {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ CT Shop (Comtrade; own platform)
# Categories are one-segment paths linked from the homepage menu, product URLs /<category>/<slug>.html, pages ?page=N (24 per page).
# A card (article.pc-card) shows the "Redovna cena" (regular, in shops) and the "Cena za online" (what an online buyer pays). That is a
# second price list, not a reduction, so the online price is the price and no crossed-out price is taken unless the card has one (del/s).
# robots.txt: only cart, checkout, search and the sort/filter/view parameters are disallowed (not used here).
CT_SKIP = r"^/(auth|checkout|kontakt|o-nama|blog|akcij|brend|brands|pomoc|uslovi|politika|reklamacij|isporuk|nacin|placanj|prodavnic|karijer|newsletter|kolacic|faq|servis|garancij|poklon|vauceri)"

def full_ctshop(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://www.ctshop.rs")
    res = _run(br, r"""async ([skip,maxPages,ex])=>{
      const sk=new RegExp(skip); const fails=[];
      const parseCT=html=>{ const d=new DOMParser().parseFromString(html,'text/html');
        return [...d.querySelectorAll('article.pc-card')].map(c=>{ const a=c.querySelector('.pc-title a')||c.querySelector('a[href$=".html"]'); if(!a) return null;
          const on=c.querySelector('.pc-online-price'), mp=c.querySelector('.pc-price-mp .num'), od=c.querySelector('del, s, .pc-old-price');
          const p=on?pN(on.textContent):(mp?pN(mp.textContent):null); let o=od?pN(od.textContent):null; if(o&&p&&o<=p) o=null;
          const u=new URL(a.getAttribute('href'),location.origin).href.split('?')[0];
          return {n:a.textContent.trim().replace(/\s+/g,' '), u, p, o, cat:new URL(u).pathname.split('/')[1]||''}; }).filter(x=>x&&x.u&&x.p&&x.n); };
      const h=await ft2('/'); let cats=h?linksOf(h,/^\/[a-z0-9-]+$/):[];
      if(!cats.length) fails.push('no categories – homepage: status '+window.__st+', '+(h?h.length:0)+' bytes'+(/Just a moment|cf-chl/i.test(h||'')?' (bot protection page)':''));
      const allCats=cats.slice(); cats=cats.filter(p=>!sk.test(p) && notExcluded(p,ex));
      const items={}; const cnt={};
      await pool(cats,3,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(p===1?c:c+'?page='+p); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseCT(t); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(!items[x.u]){ x.cp=c; items[x.u]=x; added++; } });
          if(!added||arr.length<24) break; await sleep(300);} },400);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [CT_SKIP, max_pages, list(exclude)])
    log(f"CT Shop full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="CT Shop", **x) for x in res["items"]], [f"CT Shop {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Jakov (jakov.rs; Next.js)
# Categories from /sitemap_categories.xml (flat /kategorije/<slug>; landing pages without products are skipped after one fetch),
# pages ?page=N (36 per page). A card is the link to /kategorije/<cat>/proizvodi/<slug>: name in the image alt, crossed-out price in
# span.line-through, price in the large span. robots.txt allows all of this (only cart, account, search, sort and "paginate" are disallowed).
JK_KEEP = r"/kategorije/(laptop|desktop-racunari|brand-racunari|all-in-one|mini-pc|intel-konfiguracije|amd-konfiguracije|konfiguracije-sa-os|ugd-racunari|monitori$|gaming-monitori|tablet|televizori|tv-$|projektor|mobilni-telefoni|smart-satovi|slusalice|bluetooth-zvucnici|zvucnici|soundbar|bubice|konzole|playstation|xbox|nintendo|procesori|intel-procesori|amd-procesori|graficke-karte|pci-express|maticne-ploce|ssd|hard-diskovi|memorije|napajanja|kucista|stampaci|skeneri|ruteri|fotoaparati|kamere|dronovi|klima-uredaji|inverter-klime|frizideri|zamrzivaci|ves-masine|masine-za-pranje|masine-za-susenje|sporeti|ugradne-rerne|ugradne-ploce|mikrotalasne|bojleri|aspiratori|usisivaci$|robot-usisivaci|stapni-usisivaci|aparati-za-kafu|espresso|friteze|blenderi|mikseri|pegle|preciscivaci-vazduha|grejalice|radijatori|uljni-radijatori|el-sporeti|kuhinjski-roboti|multicookeri|tosteri|ketleri|fenovi|aparati-za-brijanje|trimeri|e-trotineti|elektricni-trotineti)"
JK_SKIP = r"(kacig|merdevin|igrack|igracke|pet-shop|ljubimc|obuc|odec|sport|auto-i-moto|moto-|alat|basta|bastensk|kancelarij|skolsk|namestaj|stolic|bicikl|kamp|ribolov|kozmetik|parfem|nakit|torb|rancev|posud|dekor|lego|lutk|drustvene-igre|nameštaj)"

def full_jakov(br, log, max_pages=40, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://jakov.rs")
    res = _run(br, r"""async ([keep,skip,maxPages,ex])=>{
      const kp=new RegExp(keep), sk=new RegExp(skip); const fails=[];
      const parseJK=html=>{ const d=new DOMParser().parseFromString(html,'text/html'); const out={};
        d.querySelectorAll('a[href*="/proizvodi/"]').forEach(a=>{ const img=a.querySelector('img'); if(!img) return;
          const u=new URL(a.getAttribute('href'),location.origin).href.split('?')[0]; if(out[u]) return;
          const od=a.querySelector('span.line-through'), pe=[...a.querySelectorAll('span')].find(s=>/text-xl/.test(s.className)&&/RSD/.test(s.textContent));
          const p=pe?pN(pe.textContent):null; let o=od?pN(od.textContent):null; if(o&&p&&o<=p) o=null;
          out[u]={n:(img.getAttribute('alt')||img.getAttribute('title')||'').trim().replace(/\s+/g,' '), u, p, o, cat:(u.split('/kategorije/')[1]||'').split('/')[0]}; });
        return Object.values(out).filter(x=>x.p&&x.n); };
      const x=await ft2('/sitemap_categories.xml'); let cats=x?locs(x).map(u=>{ try{ return new URL(u).pathname.replace(/\/$/,''); }catch(e){ return null; } }).filter(p=>p&&/^\/kategorije\/[^/]+$/.test(p)):[];
      if(!cats.length) fails.push('no categories – sitemap: status '+window.__st+', '+(x?x.length:0)+' bytes');
      const allCats=cats.slice(); cats=cats.filter(p=>kp.test(p) && !sk.test(p) && notExcluded(p,ex));   // jakov.rs is a general marketplace – electronics only
      const items={}; const cnt={};
      await pool(cats,4,async c=>{ for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(p===1?c:c+'?page='+p); if(!t){ fails.push(c+' p'+p); break; }
          const arr=parseJK(t).filter(y=>y.cat===c.split('/').pop()); if(!arr.length) break; cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(y=>{ if(!items[y.u]){ y.cp=c; items[y.u]=y; added++; } });
          if(!added) break; await sleep(250);} },300);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [JK_KEEP, JK_SKIP, max_pages, list(exclude)])
    log(f"Jakov full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Jakov", **x) for x in res["items"]], [f"Jakov {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ iSTYLE (istyle.rs; Shopify, Apple reseller)
# Shopify's public /products.json (250 per page): price and compare_at_price per variant. Each product here is one configuration,
# so the first variant in stock is taken; sold-out products and built-to-order (CTO) Macs are skipped. robots.txt does not disallow /products.json.
def full_istyle(br, log, max_pages=40, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://istyle.rs")
    res = _run(br, r"""async ([maxPages,ex])=>{
      const fails=[]; const items={}; const cnt={}; const slug=s=>String(s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/g,'dj').replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');
      for(let pg=1; pg<=maxPages; pg++){ if(window.__deadline && Date.now()>window.__deadline) break;
        const t=await ft2('/products.json?limit=250&page='+pg); if(!t){ fails.push('products.json p'+pg+' status '+window.__st); break; }
        let arr; try{ arr=JSON.parse(t).products||[]; }catch(e){ fails.push('products.json p'+pg+' not JSON'+(/Just a moment|cf-chl/i.test(t)?' (bot protection page)':'')); break; }
        if(!arr.length) break;
        for(const pr of arr){ if(/\bCTO\b/.test(pr.title||'')) continue;   // built-to-order Mac configurations (thousands of them) – standard models only
          const v=(pr.variants||[]).find(v=>v.available); if(!v) continue;
          const p=Math.round(+v.price)||null; let o=v.compare_at_price?Math.round(+v.compare_at_price):null; if(o&&p&&o<=p) o=null;
          const cat=slug(pr.product_type)||'apple'; if(ex.includes('/'+cat)) continue;
          const u=location.origin+'/products/'+pr.handle; if(p && !items[u]){ items[u]={n:pr.title.trim().replace(/\s+/g,' '), u, p, o, cat, cp:'/'+cat}; cnt['/'+cat]=(cnt['/'+cat]||0)+1; } }
        await sleep(500); }
      return {items:Object.values(items), fails, cats:Object.keys(cnt).length, cnt, allCats:Object.keys(cnt)}; }""", [max_pages, list(exclude)])
    log(f"iSTYLE full: {len(res['items'])} articles in stock" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="iSTYLE", **x) for x in res["items"]], [f"iSTYLE {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Big Bang
BB_SKIP = r"^/(prijava|signup|kontakt|poslovnice|textovi|outlet|promocije|proizvodi-|korpa|cart|lista-zelja|search|pretraga|nalog|blog|brend|brands)"
BB_ELECTRO = r"(televiz|projekt|audio|zvucn|video|tv-|laptop|tablet|racunar|monitor|bela-tehnika|frizider|ves-mas|sporet|sudov|susenje|zamrziv|aspirat|bojler|ugradn|mikrotalas|vitrin|klima|grejan|radijator|usisiv|aparati-za-kafu|kafe|mobilni|telefon|satov|gaming|konzol|kamer|foto|dron|stampac|mali-kucni|kuhinjsk|friteze|preciscivac|ovlazivac|odvlazivac|pegl|blender|mikser|soundbar|slusalic)"

def full_bigbang(br, log, max_pages=40, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://www.bigbang.rs")
    res = _run(br, r"""async ([skip,electro,maxPages,ex])=>{
      const sk=new RegExp(skip), el=new RegExp(electro); const fails=[];
      const h=await ft2('/'); let cats=h?linksOf(h,/^\/[a-z0-9.-]+$/):[];
      cats=[...new Set(cats.filter(p=>!sk.test(p) && el.test(p)))];
      const allCats=cats.slice(); cats=cats.filter(p=>notExcluded(p,ex));
      const items={}; const cnt={};
      await pool(cats,4,async c=>{
        // try ?page=N; if page 2 adds nothing on a full first page, try ?p=N instead
        for(const param of ['page','p']){ let added2=0;
          for(let p=1;p<=maxPages;p++){ const t=await ft2(c+'?'+param+'='+p);
            if(!t){ fails.push(c); break; } const arr=parseBB(t); let added=0; cnt[c]=(cnt[c]||0)+arr.length;
            // product links: each card is <a class="product" href=".../<slug>-<id>">; the id matches the data layer's item_id
            const L={}; new DOMParser().parseFromString(t,'text/html').querySelectorAll('a.product[href]').forEach(a=>{ const m=a.getAttribute('href').match(/-(\d+)\/?$/); if(m) L[m[1]]=new URL(a.getAttribute('href'),location.origin).href; });
            // Big Bang shows no crossed-out price (only the price and a VIP-club price); the data layer's "discount" is an internal
            // marketing figure that visitors never see, so it is NOT taken as a claimed old price
            arr.forEach(x=>{ if(x.id && x.p && !items[x.id]){ items[x.id]={n:x.n, u:L[x.id]||location.origin+c, p:Math.round(x.p), o:null, l:null, cat:x.c||c.slice(1), cp:c}; added++; } });
            if(p===2) added2=added; if(!added) break; await sleep(200); }
          if(added2>0) break; }
      },300);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [BB_SKIP, BB_ELECTRO, max_pages, list(exclude)])
    log(f"Big Bang full: {len(res['items'])} articles from {res['cats']} category pages")
    return [dict(store="Big Bang", **x) for x in res["items"]], [f"Big Bang {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Ananas (marketplace)
AN_TOP = ["tv-audio-i-video", "it-shop", "telefoni-i-foto", "bela-tehnika", "mali-kucni-aparati", "gaming"]

def full_ananas(br, log, max_pages=30, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://ananas.rs")
    res = _run(br, r"""async ([tops,maxPages,ex])=>{
      const fails=[]; let cats=[];
      for(const t of tops){ const base='/kategorije/'+t; const h=await ft2(base); cats.push(base);
        if(h) linksOf(h,new RegExp('^'+base+'/[a-z0-9-]+(/[a-z0-9-]+)?$')).forEach(p=>cats.push(p)); await sleep(300); }
      cats=[...new Set(cats)];
      // prefer leaves: drop a category if a deeper one under it exists
      const allCats=leavesOf(cats); const leaves=allCats.filter(p=>notExcluded(p,ex));
      const items={}; const cnt={};
      await pool(leaves,4,async c=>{ const cat=c.split('/').pop(); for(let n=1;n<=maxPages;n++){ const t=await ft2(c+'?page='+n);
          if(!t){ fails.push(c+' p'+n); break; } let added=0; const arr=parseAn(t); cnt[c]=(cnt[c]||0)+arr.length;
          arr.forEach(x=>{ if(!items[x.id]){ x.cat=cat+' · seller '+x.s; x.cp=c; items[x.id]=x; added++; } });
          if(!added) break; await sleep(300);} },300);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:leaves.length, cnt, allCats}; }""", [AN_TOP, max_pages, list(exclude)])
    log(f"Ananas full: {len(res['items'])} listings from {res['cats']} leaf categories")
    return [dict(store="Ananas", cat=x["cat"], cp=x.get("cp", ""), n=x["n"], u=x["u"], p=x["p"], o=x.get("o"), l=x.get("l")) for x in res["items"] if x.get("p")], \
           [f"Ananas {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ specifications from product pages (new articles only)
SPEC_CATS = re.compile(r"laptop|notebook|tablet|telefon|mobiln|smartphone|televiz|\btv\b|monitor|fri[žz]ider|frizider|zamrziv|ve[šs]|vesa|su[šs]il|susil|sudoma|sudov|klima|"
                       r"usisiv|ra[čc]unar|racunar|desktop|konzol|projektor|bojler|sporet|[šs]poret|rern|mikrotalas|sat|kamer|foto|dron|slu[šs]al|zvu[čc]n|soundbar", re.I)

SPEC_V = 2          # version of the spec reader; pages that gave nothing with an older version are read again

def fetch_specs(br, store, items, known, log, budget=1500, minutes=12, min_price=10000):
    """Read specifications for articles not seen before (known = {url: specs}); returns {url: specs} for the new ones ({} = page had none)."""
    done = lambda v: bool(v) and (any(not k.startswith("_") for k in v) or v.get("_e", 0) >= SPEC_V)   # empty results are retried once the reader improves
    todo = [x for x in items if x.get("u") and not done(known.get(x["u"])) and (x.get("p") or 0) >= min_price
            and SPEC_CATS.search(" ".join([x.get("cat", ""), x.get("cp", ""), x.get("n", "")]))]
    todo.sort(key=lambda x: -(x.get("p") or 0))
    todo = todo[:budget]
    if not todo: log(f"{store} specs: nothing new"); return {}
    br.page.evaluate(SPECS_JS)
    br.page.evaluate("m => { window.__deadline = Date.now() + m*60000; window.__dlHit = 0; }", minutes)
    res = br.js(r"""async (urls)=>{ const out={};
      await pool(urls,4,async u=>{ const t=await ft2(u); if(t==null||window.__st>=400) return; try{ out[u]=specFromKV(specKV(t)); }catch(e){ out[u]={}; } },150);
      return out; }""", [x["u"] for x in todo])
    res = {u: (v or {"_e": SPEC_V}) for u, v in res.items()}
    log(f"{store} specs: read {len(res)} of {len(todo)} new product pages, {sum(1 for v in res.values() if any(not k.startswith("_") for k in v))} with specifications")
    return res

# ------------------------------------------------------------------ local price history (SQLite)
class History:
    """Price history that stores a row only when an article's price/crossed-out/30-day-low changes
    (keeps the file small enough to carry between cloud runs). Migrates the older one-row-per-day table."""
    def __init__(self, path):
        self.db = sqlite3.connect(str(path))
        self.db.execute("""CREATE TABLE IF NOT EXISTS points(store TEXT, url TEXT, name TEXT, date TEXT, price INTEGER,
                           old INTEGER, low30 INTEGER, PRIMARY KEY(store, url, name, date))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS seen(store TEXT, url TEXT, name TEXT, first TEXT, last TEXT,
                           PRIMARY KEY(store, url, name))""")
        if self.db.execute("SELECT name FROM sqlite_master WHERE name='prices'").fetchone():
            rows = self.db.execute("SELECT date, store, url, name, price, old, low30 FROM prices ORDER BY store, url, name, date").fetchall()
            self._ingest(rows); self.db.execute("DROP TABLE prices"); self.db.commit(); self.db.execute("VACUUM")
        self._last = {}
        for s_, u, n, d, p, o, l in self.db.execute("""SELECT p.store,p.url,p.name,p.date,p.price,p.old,p.low30 FROM points p
                 JOIN (SELECT store,url,name,MAX(date) md FROM points GROUP BY store,url,name) m
                 ON p.store=m.store AND p.url=m.url AND p.name=m.name AND p.date=m.md"""):
            self._last[(s_, u, n)] = (d, p, o, l)
    def _ingest(self, rows):
        last = {}
        for d, s_, u, n, p, o, l in rows:
            k = (s_, u, n)
            if last.get(k) != (p, o, l):
                self.db.execute("INSERT OR REPLACE INTO points VALUES(?,?,?,?,?,?,?)", (s_, u, n, d, p, o, l)); last[k] = (p, o, l)
            self.db.execute("""INSERT INTO seen VALUES(?,?,?,?,?) ON CONFLICT(store,url,name) DO UPDATE SET
                               first=MIN(first,excluded.first), last=MAX(last,excluded.last)""", (s_, u, n, d, d))
    def save(self, date, items):
        # several offers can share one key (two Big Bang listings with the same name, several Ananas sellers on one product page):
        # keep the cheapest, so the history does not flip between offers from run to run
        best = {}
        for i in items:
            k = (i["store"], i.get("u", ""), i["name"])
            if i.get("p") and (k not in best or i["p"] < best[k]["p"]): best[k] = i
        for k, i in best.items():
            v = (i["p"], i.get("o"), i.get("l"))
            prev = self._last.get(k)
            if prev is None or prev[1:] != v or prev[0] == date:
                self.db.execute("INSERT OR REPLACE INTO points VALUES(?,?,?,?,?,?,?)", (*k, date, *v)); self._last[k] = (date, *v)
            self.db.execute("""INSERT INTO seen VALUES(?,?,?,?,?) ON CONFLICT(store,url,name) DO UPDATE SET
                               last=MAX(last,excluded.last), first=MIN(first,excluded.first)""", (*k, date, date))
        self.db.commit()
    def remap_pcpractic(self, items, log=print):
        """PC Practic moved to a new site (Dec 2026): old listings were https://pcpractic.rs/<slug>[-<code>].html, new ones are
        https://pcpractic.rs/p/<slug>-<code> with often a longer name. Carry the old history over to the new listing so nothing
        is lost. Matching, strictest first: 1) the same 6-digit product code at the end of both URLs (and a plausible price),
        2) the old slug equals the new slug without its code, 3) the same name, 4) a model code from the name (e.g. "WFL-141214DPSI")
        that belongs to exactly one remaining old listing, with a plausible price. Old points/seen rows are renamed to the new
        (url, name). Safe to run every time: a merged old listing no longer exists. Returns [(store, url, name)] that got history."""
        import re
        S = "PC Practic"
        olds = [k for k in self._last if k[0] == S and k[1].endswith(".html")]
        if not olds: return []
        slug_of = lambda u: re.sub(r"\.html$", "", u.rstrip("/").rsplit("/", 1)[-1]).lower()
        norm = lambda n: re.sub(r"\s+", " ", n.strip().lower())
        plaus = lambda it, k, lo, hi: bool(it.get("p") and self._last[k][1] and lo <= it["p"] / self._last[k][1] <= hi)
        by_code, by_slug, by_name = {}, {}, {}
        for k in sorted(olds, key=lambda k: self._last[k][0]):      # later wins = most recently seen listing
            m = re.search(r"-(\d{6})\.html$", k[1])
            if m: by_code[m.group(1)] = k
            by_slug[slug_of(k[1])] = k
            by_name[norm(k[2])] = k
        done, used, later = [], set(), []
        def merge(old, new):
            self.db.execute("INSERT OR IGNORE INTO points SELECT ?,?,?,date,price,old,low30 FROM points WHERE store=? AND url=? AND name=?", (*new, *old))
            self.db.execute("DELETE FROM points WHERE store=? AND url=? AND name=?", old)
            r = self.db.execute("SELECT first,last FROM seen WHERE store=? AND url=? AND name=?", old).fetchone()
            if r:
                self.db.execute("""INSERT INTO seen VALUES(?,?,?,?,?) ON CONFLICT(store,url,name) DO UPDATE SET
                                   first=MIN(first,excluded.first), last=MAX(last,excluded.last)""", (*new, r[0], r[1]))
                self.db.execute("DELETE FROM seen WHERE store=? AND url=? AND name=?", old)
            lo = self._last.pop(old); cur = self._last.get(new)
            if not cur or cur[0] < lo[0]: self._last[new] = lo
            used.add(old); done.append(new)
        for it in items:
            if it.get("store") != S or "/p/" not in (it.get("u") or ""): continue
            m = re.search(r"/p/(.+)-(\d+)$", it["u"])
            if not m: continue
            new = (S, it["u"], it["name"]); slug, code = m.group(1).lower(), m.group(2)
            old = None; o = by_code.get(code)
            if o and o not in used and plaus(it, o, 0.4, 2.5): old = o
            if not old:
                o = by_slug.get(slug)
                if o and o not in used: old = o
            if not old:
                o = by_name.get(norm(it["name"]))
                if o and o not in used: old = o
            if old: merge(old, new)
            else: later.append((it, new))
        tok = lambda n: {re.sub(r"[-/.]", "", t) for t in re.findall(r"[a-z0-9][a-z0-9./-]*", n.lower())
                         if re.search(r"\d", t) and re.search(r"[a-z]", t) and len(re.sub(r"[-/.]", "", t)) >= 5}
        idx = {}
        for k in olds:
            if k in used: continue
            for t in tok(k[2]) | tok(slug_of(k[1]).replace("-", " ")): idx.setdefault(t, set()).add(k)
        n4 = 0
        for it, new in later:
            cand = {}
            for t in tok(it["name"]):
                ks = idx.get(t, set())
                if len(ks) == 1: k = next(iter(ks)); cand[k] = cand.get(k, 0) + 1
            cand = [k for k in cand if k not in used and plaus(it, k, 0.6, 1.6)]
            if len(cand) == 1: merge(cand[0], new); n4 += 1
        # 5) every word of the old name appears in the new name (new names often add the brand or a type word, e.g.
        #    "Aspirator JUNO URBAN CAST IRON F 50" -> "Aspirator Elica JUNO URBAN CAST IRON F 50"), the old name has at least
        #    3 words, the price is within 3 %, and the pairing is unique both ways (one old for the new, one new for the old).
        words = lambda n: frozenset(re.findall(r"[a-z0-9]+", n.lower().replace("č", "c").replace("ć", "c").replace("š", "s")
                                               .replace("ž", "z").replace("đ", "dj")))
        rest = [k for k in olds if k not in used]
        df = {}
        for k in rest:
            for w in words(k[2]): df[w] = df.get(w, 0) + 1
        anchor = {}
        for k in rest:
            ws = words(k[2])
            if len(ws) >= 3: anchor.setdefault(min(ws, key=lambda w: (df[w], w)), []).append((k, ws))
        pairs = {}
        for it, new in later:
            if new in done: continue
            nw = words(it["name"])
            cand = [k for w in nw for k, ws in anchor.get(w, []) if ws <= nw and k not in used and plaus(it, k, 0.97, 1.03)]
            if len(cand) == 1: pairs.setdefault(cand[0], []).append(new)
        n5 = 0
        for old, news in pairs.items():
            if len(news) == 1: merge(old, news[0]); n5 += 1
        self.db.commit()
        log(f"PC Practic: price history carried over to the new site for {len(done)} of {sum(1 for i in items if i.get('store') == S)} articles "
            f"({n4} by model code, {n5} by name words; {len(olds)} old listings)")
        return done
    def pre_run(self, date, store, url, name, price, days=30):
        """What our own record says about the period BEFORE the current price began (the legal reference for a discount is the
        lowest price in the 30 days before the reduction, not the discounted days themselves).
        Returns (lowest price in the 30 days before the current price began, or None if the current price was already there when
        our record started; days the current price has been in force in our record)."""
        k = (store, url, name)
        pts = self.db.execute("SELECT date, price FROM points WHERE store=? AND url=? AND name=? AND date<? ORDER BY date", (*k, date)).fetchall()
        if not pts: return None, 0
        i = len(pts)
        while i > 0 and pts[i - 1][1] == price: i -= 1
        d0 = dt.date.fromisoformat(date)
        if i == len(pts): run_start = d0                                   # the price changed today
        else: run_start = dt.date.fromisoformat(pts[i][0])
        before = pts[:i]
        if not before: return None, (d0 - run_start).days                 # no record from before the current price
        start = (run_start - dt.timedelta(days=days)).isoformat()
        win = [p for d, p in before if d >= start]
        carry = [p for d, p in before if d < start][-1:]                   # the price in force when the window opened
        cands = [p for p in win + carry if p]
        return (min(cands) if cands else None), (d0 - run_start).days
    def observed(self, date, store, url, name, days=30):
        """(lowest price in the previous `days` days excluding today, last price before today, days of history)."""
        start = (dt.date.fromisoformat(date) - dt.timedelta(days=days)).isoformat()
        k = (store, url, name)
        r = self.db.execute("SELECT first FROM seen WHERE store=? AND url=? AND name=?", k).fetchone()
        if not r or r[0] >= date: return None, None, 0
        inwin = self.db.execute("SELECT MIN(price) FROM points WHERE store=? AND url=? AND name=? AND date>=? AND date<?", (*k, start, date)).fetchone()[0]
        before = self.db.execute("SELECT price FROM points WHERE store=? AND url=? AND name=? AND date<? ORDER BY date DESC LIMIT 1", (*k, start)).fetchone()
        last = self.db.execute("SELECT price FROM points WHERE store=? AND url=? AND name=? AND date<? ORDER BY date DESC LIMIT 1", (*k, date)).fetchone()
        cands = [x for x in [inwin, before[0] if before else None] if x is not None]
        ndays = (dt.date.fromisoformat(date) - dt.date.fromisoformat(max(r[0], start))).days
        return (min(cands) if cands else None), (last[0] if last else None), ndays
    def meta(self):
        """{store|url|name: [price-since date, last-seen date]} – 'price since' = date of the last price change."""
        seen = {f"{s_}|{u}|{n}": l for s_, u, n, l in self.db.execute("SELECT store,url,name,last FROM seen")}
        return {f"{s_}|{u}|{n}": [d, seen.get(f"{s_}|{u}|{n}", d)] for (s_, u, n), (d, p, o, l) in self._last.items()}
    def series(self, days=120):
        """{store|url|name: [[MM-DD, price], ...]} – change points plus today's value."""
        start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        out = {}
        for s_, u, n, d, p in self.db.execute("SELECT store,url,name,date,price FROM points WHERE date>=? ORDER BY date", (start,)):
            out.setdefault(f"{s_}|{u}|{n}", []).append([d[5:], p])
        for (s_, u, n), (d, p, o, l) in self._last.items():
            k = f"{s_}|{u}|{n}"
            if k in out: out[k].append([dt.date.today().isoformat()[5:], p])
        return out
