"""
Full-catalogue crawlers (every article, not only Black Friday) + local price history.

Each crawler runs inside the shop's own origin in Chromium (in-page fetch), returns a list of
dicts: {store, cat, name, p (price), o (crossed-out/list price or None), l (store's own 30-day low or None), u (url)}.
The 30-day low is only fetched from product pages for articles that show a discount (o > p),
because only those need the legal check – this keeps the run to a few hours.
"""
import re, sqlite3, time, json, urllib.parse, datetime as dt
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
          o:(lp&&p&&lp>p)?Math.round(lp):null, hist:navHist?Math.round(navHist):null, cat:String(cats).split('/').filter(Boolean).pop()||'',
          im:(()=>{ try{ return o.items[0].images[0].imageUrl||''; }catch(e){ return ''; } })()}); }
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

# ------------------------------------------------------------------ Magento (WinWin)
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
          out.push({n:a.textContent.trim().replace(/\s+/g,' '), u:location.origin+a.getAttribute('href'), p, o, im:imgOf(card)}); });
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

# ------------------------------------------------------------------ OpenCart / Journal theme (Eurotehna)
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
          const u=location.origin+'/products/'+pr.handle; if(p && !items[u]){ items[u]={n:pr.title.trim().replace(/\s+/g,' '), u, p, o, cat, cp:'/'+cat, im:(pr.images&&pr.images[0]&&pr.images[0].src)||''}; cnt['/'+cat]=(cnt['/'+cat]||0)+1; } }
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

# ------------------------------------------------------------------ Shoppster (SAP Commerce / Spartacus, server-rendered; data in <script id="ng-state">)
# robots.txt forbids /rest/* and /search/*, so only the public category pages are read. Categories come from the category sitemap;
# the 2nd-level categories (F0101 = Frižideri …) list every article below them, 36 per page, ?currentPage=N (1-based).
SH_TOPS = ["F01", "F02", "F03", "F04"]     # bela tehnika, TV/audio/video/foto, mali kućni aparati, računari i mobilni

def full_shoppster(br, log, max_pages=200, exclude=(), known=None, conc=4):
    max_pages = PAGES or max_pages
    br.go("https://www.shoppster.rs")
    res = _run(br, r"""async ([tops,maxPages,ex,known,conc])=>{
      const fails=[]; const re=new RegExp('^/c/('+tops.join('|')+')\\d*$');
      const sm=await ft2('/sitemap/Category-sr-RSD.xml'); let codes=sm?locs(sm).map(u=>{ try{ return new URL(u).pathname; }catch(e){ return ''; } }).filter(p=>re.test(p)).map(p=>p.slice(3)):[];
      if(!codes.length) fails.push('no category sitemap (status '+window.__st+')');
      // 2nd-level categories (5 characters, e.g. F0101) list every article below them; where a branch has no 2nd-level page in the
      // sitemap (F0301 …), its highest listed categories are read instead
      const l2=new Set(codes.filter(c=>c.length===5));
      let cats=[...l2, ...codes.filter(c=>c.length>5 && !l2.has(c.slice(0,5)) && !codes.some(d=>d!==c && d.length>5 && c.startsWith(d)))].map(c=>'/c/'+c);
      cats=[...new Set(cats)];
      const allCats=cats.slice(); cats=cats.filter(p=>notExcluded(p,ex));
      const state=t=>{ const i=t.indexOf('id="ng-state"'); if(i<0) return null; const a=t.indexOf('>',i)+1, b=t.indexOf('</script>',a);
        let st; try{ st=JSON.parse(t.slice(a,b)); }catch(e){ return null; } let res=null;
        const walk=(o,d)=>{ if(res||!o||typeof o!=='object'||d>10) return; if(Array.isArray(o.products)&&o.pagination){ res=o; return; } for(const k in o) walk(o[k],d+1); };
        walk(st,0); return res; };
      const items={}; const cnt={};
      await pool(cats,conc,async c=>{ let pages=1;
        for(let p=1;p<=Math.min(pages,maxPages);p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(c+(p>1?'?currentPage='+p:'')); if(!t){ fails.push(c+' p'+p+' status '+window.__st); break; }
          const r=state(t); if(!r){ if(p===1) fails.push(c+' no product data'); break; }
          pages=r.pagination.totalPages||1; cnt[c]=(cnt[c]||0)+r.products.length;
          for(const x of r.products){ const reg=x.price&&x.price.value, sale=x.salePrice&&x.salePrice.value;
            const p_=Math.round(sale&&(!reg||sale<reg)?sale:(reg||sale)||0)||null; let o=(sale&&reg&&reg>sale)?Math.round(reg):null;
            const u=location.origin+'/p/'+x.code; if(!p_||items[u]) continue;
            let im=''; try{ const f=(o,d)=>{ if(!o||typeof o!=='object'||d>4) return ''; if(typeof o.url==='string'&&o.url) return o.url;   // images: a list or {PRIMARY:{product:{url}}}
                for(const k of ['product','zoom','thumbnail',...Object.keys(o)]){ const v=f(o[k],d+1); if(v) return v; } return ''; };
              const iu=f(x.images,0); if(iu) im=new URL(iu,location.origin).href; }catch(e){ im=''; }   // a photo must never cost the price
            items[u]={n:String(x.name||x.realName||'').trim().replace(/\s+/g,' '), u, p:p_, o, cat:(x.lastCategory&&x.lastCategory.name)||'', cp:c, im}; }
          await sleep(250); } },300);
      // 30-day low: product page data ("recordedMinPrice"), only for discounted articles
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /"recordedMinPrice":\{[^}]*?"value":(\d+)/);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats}; }""", [SH_TOPS, max_pages, list(exclude), known or {}, conc])
    log(f"Shoppster full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Shoppster", **x) for x in res["items"]], [f"Shoppster {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ Emmezeta (Magento 2 behind a PWA; public GraphQL at /graphql)
# Each product carries its prices: "simple_regular" (the price), "simple_clearance"/sale entries with old_amount (a real
# promotion for everyone) and "simple_loyalty" (Emmezeta Klub members only – ignored). price_last_30 = the shop's 30-day low.
EZ_TOPS = ["/multimedija.html", "/bela-tehnika.html", "/mali-kucni-aparati.html", "/licna-nega-i-zdravlje.html"]

def full_emmezeta(br, log, max_pages=60, exclude=(), known=None):
    max_pages = PAGES or max_pages
    br.go("https://www.emmezeta.rs")
    res = _run(br, r"""async ([tops,maxPages,ex])=>{
      const fails=[]; const items={}; const cnt={};
      const gq=async (q,v)=>{ for(let k=0;k<2;k++){ try{ const r=await fetch('/graphql',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({query:q,variables:v})});
          window.__st=r.status; if(r.ok) return await r.json(); }catch(e){} await sleep(2000); } return null; };
      let Q=`query($u:String,$p:Int){products(filter:{category_uid:{eq:$u}},pageSize:100,currentPage:$p){total_count items{sku name canonical_url url_key price_last_30 categories{name} prices{amount old_amount price_type} small_image{url}}}}`;
      const Q0=Q.replace(' small_image{url}','');
      const cats=tops.filter(p=>notExcluded(p.replace(/\.html$/,''),ex));
      for(const top of cats){ const r=await gq(`query($u:String!){urlResolver(url:$u){id type}}`,{u:top});
        const id=r&&r.data&&r.data.urlResolver&&r.data.urlResolver.id; if(!id){ fails.push(top+' not found (status '+window.__st+')'); continue; }
        const cp=top.replace(/\.html$/,'');
        for(let pg=1;pg<=maxPages;pg++){ if(window.__deadline && Date.now()>window.__deadline) break;
          let j=await gq(Q,{u:btoa(String(id)),p:pg}); if(j&&j.errors&&!(j.data&&j.data.products)&&Q!==Q0){ Q=Q0; j=await gq(Q,{u:btoa(String(id)),p:pg}); }
          const P=j&&j.data&&j.data.products;
          if(!P){ fails.push(top+' p'+pg+' status '+window.__st); break; }
          const arr=(P.items||[]).filter(Boolean); if(!arr.length) break; cnt[cp]=(cnt[cp]||0)+arr.length;
          for(const x of arr){ const ps=(x.prices||[]).filter(q=>!/loyalty/i.test(q.price_type||''));
            let best=null; for(const q of ps){ const a=+q.amount; if(a>0 && (!best || a<+best.amount)) best=q; }
            if(!best) continue; const p=Math.round(+best.amount); let o=best.old_amount?Math.round(+best.old_amount):null; if(o&&o<=p) o=null;
            const u=location.origin+'/'+String(x.canonical_url||(x.url_key+'.html')).replace(/^\//,''); if(items[u]) continue;
            const cs=x.categories||[]; items[u]={n:String(x.name||'').trim().replace(/\s+/g,' '), u, p, o, l:o&&x.price_last_30?Math.round(x.price_last_30):null,
              cat:(cs.length?cs[cs.length-1].name:'')||cp.slice(1), cp, im:(x.small_image&&x.small_image.url&&!/placeholder/i.test(x.small_image.url))?x.small_image.url:''}; }
          if(pg*100>=(P.total_count||0)) break; await sleep(300); } }
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats:tops.map(p=>p.replace(/\.html$/,''))}; }""", [EZ_TOPS, max_pages, list(exclude)])
    log(f"Emmezeta full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store="Emmezeta", **x) for x in res["items"]], [f"Emmezeta {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ shops on the same Serbian shop platform (Uspon, Laptop Centar, G Store):
# server-rendered cards <… class="shop-product-card">, buy button with data-price/data-title, ?page=N, 20 per page. The default
# order is random per request, so the session is first switched to name order (/sortiranje/name) – otherwise pages overlap.
SC_SHOPS = {
    "Uspon": ("https://www.uspon.rs", "{}", ["racunari", "monitori-i-dodatna-oprema", "bela-tehnika", "klime-i-dodatna-oprema", "tv--audio--video",
              "laptop-i-tablet-racunari", "mobilni-i-fiksni-telefoni", "mali-kucni-aparati", "nega-lica-i-tela", "racunarske-komponente",
              "racunarske-periferije", "gaming", "mrezna-oprema", "stampaci--skeneri-i-fotokopiri", "fotoaparati-i-kamere"]),
    "Laptop Centar": ("https://www.laptopcentar.rs", "{}/0/0/0-0", ["laptopovi-tableti-i-oprema", "televizori-i-oprema", "bela-tehnika", "telefoni-i-ostala-oprema",
              "kucni-aparati", "kuhinjski-aparati", "nega-tela--lepota-i-zdravlje", "racunari", "komponente-i-mrezna-oprema", "stampaci",
              "klime-i-grejna-tela", "it-periferija", "gaming", "audio---video", "foto-oprema"]),
    "G Store": ("https://www.gstore.rs", "{}", ["laptopovi-i-oprema", "racunari--monitori--softver", "komponente-i-mrezna-oprema", "stampaci-i-skeneri",
              "it-periferije", "gaming-i-dronovi", "televizori-i-oprema", "audio-video-foto", "telefoni--tableti-i-oprema",
              "klime--preciscivaci--grejanje", "kucni-aparati", "bela-tehnika"], True),
}
# G Store: its top categories hold up to ~5.000 articles (more than 100 pages), so it is read by subcategory (from the menu), without
# consumables, cases and toys
SC_SHOPS["Mobilni Svet"] = ("https://www.mobilnisvet.net", "{}", ["mobilni-telefoni-i-fiksni", "oprema-za-telefone", "original-apple-dodaci",
    "tableti-i-oprema", "smart-watch--narukvice", "racunari-i-komponente", "tv-video-audio-i-foto", "kucna-elektronika"], True)   # same platform (pametno.rs find, 15 Dec 2026)
SC_SKIP = r"(toner|kertridz|ketridz|papir|ribon|maske-i-stakla|zastitne-maske|futrol|figur|igrack|rezervni-delovi|baterije-za|kablovi|adapter|punjac|nosac|torbe|rancev|podloge|tinte|mastil|filament|oprema-za-3d)"

def full_shopcard(br, store, log, max_pages=100, exclude=(), known=None, conc=3):
    max_pages = PAGES or max_pages
    home, pat, tops, *rest = SC_SHOPS[store]
    br.go(home)
    res = _run(br, r"""async ([pat,tops,maxPages,ex,known,conc,bySub,skip])=>{
      const fails=[]; await ft2('/sortiranje/name');
      let cats=tops.map(t=>'/'+t);
      if(bySub){ const h=await ft2('/'); const sk=new RegExp(skip); const re=new RegExp('^/('+tops.join('|')+')(/[a-z0-9-]+)+$');
        const subs=h?leavesOf(linksOf(h,re)).filter(p=>!sk.test(p)):[];
        if(subs.length>tops.length) cats=subs; else fails.push('no subcategories in the menu – reading the top categories'); }
      cats=cats.filter(p=>notExcluded(p,ex));
      const num=s=>{ const m=String(s||'').replace(/\s/g,'').match(/(\d{1,3}(?:\.\d{3})+|\d+)(,\d{1,2})?/); return m?Math.round(+m[1].replace(/\./g,'')):null; };
      const parse=t=>{ const d=new DOMParser().parseFromString(t,'text/html'); const out=[];
        d.querySelectorAll('.shop-product-card').forEach(c=>{ const a=c.querySelector('a[href*="/artikal/"]'); if(!a) return;
          const b=c.querySelector('[data-price]'); const img=c.querySelector('img[alt]');
          let p=b?Math.round(+b.getAttribute('data-price'))||null:null;
          if(!p){ const ph=c.querySelector('.price-holder .text-bold, .product-price, .price-holder'); p=ph?num(ph.textContent):null; }
          const od=c.querySelector('.product-old-price'); let o=od&&!/d-none/.test(od.className)?num(od.textContent):null; if(o&&p&&o<=p) o=null;
          const n=[b&&b.getAttribute('data-title'), img&&img.getAttribute('alt'), a.textContent].map(x=>String(x||'').trim().replace(/\s+/g,' ')).sort((x,y)=>y.length-x.length)[0];   // the fullest of the three
          out.push({n:String(n).trim().replace(/\s+/g,' '), u:new URL(a.getAttribute('href'),location.origin).href.split('?')[0], p, o, g:(b&&b.getAttribute('data-group'))||'', im:imgOf(c)}); });
        return out; };
      const items={}; const cnt={};
      await pool(cats,conc,async c=>{ const base=pat.replace('{}',c);
        for(let p=1;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await ft2(base+(p>1?'?page='+p:'')); if(!t){ fails.push(c+' p'+p+' status '+window.__st); break; }
          const arr=parse(t); if(!arr.length){ if(p===1) fails.push(c+' no articles (status '+window.__st+')'); break; } cnt[c]=(cnt[c]||0)+arr.length;
          let added=0; arr.forEach(x=>{ if(x.u && x.p && x.n && !items[x.u]){ x.cat=x.g||c.split('/').pop(); delete x.g; x.cp=c; items[x.u]=x; added++; } });
          if(!added || arr.length<20) break; await sleep(300); } },300);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /Najni[žz]a cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats:cats}; }""", [pat, tops, max_pages, list(exclude), known or {}, conc, bool(rest and rest[0]), SC_SKIP])
    log(f"{store} full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ generic shop reader (many smaller tech shops, found via kupiti.rs)
# One reader for any server-rendered shop: tech categories from the home-page menu (by URL words), product cards found by
# "a product link + a price in RSD/din nearby", the crossed-out price from <del>/<s>/"old" classes, paging detected from the
# page's own links (?page=2, ?p=2, /page/2 …). "MP cena" (a reference retail price) is NOT taken as a discount.
GEN_JS = r"""window.gPrice = s => { const m = String(s || '').replace(/\u00a0/g, ' ').match(/(\d{1,3}(?:[.,\s]\d{3})+|\d{4,7})(?:[.,](\d{2}))?\s*(?:rsd|din\.?|дин)/i);
  if (!m) return null; const v = Math.round(+m[1].replace(/[.,\s]/g, '')); return v >= 100 && v < 5e6 ? v : null; };
window.gParse = (html, base) => {
  const d = new DOMParser().parseFromString(html, 'text/html');
  d.querySelectorAll('script,style,noscript,svg,header,footer,nav').forEach(e => e.remove());
  const OLDW = new Set(['old', 'stara', 'regular', 'before', 'prev', 'previous', 'crossed', 'strike', 'striked', 'was', 'compare', 'precrtana', 'nekadasnja', 'mpcena', 'retail']);
  const SKIPW = new Set(['rata', 'rate', 'rates', 'installment', 'installments', 'save', 'saving', 'savings', 'usteda', 'cashback', 'loyalty', 'club', 'klub']);
  const SKIP = /(rata|rate|mese[čc]n|u[šs]ted|save|popust|snizenje|sniženje|install|po komadu|\/kom|cashback|bodov|poen)/i;
  const leafPrices = card => { const out = [];
    card.querySelectorAll('*').forEach(e => { if (e.children.length > 2) return; const t = e.textContent; if (t.length > 60) return; const p = gPrice(t); if (!p) return;
      if ([...e.children].some(c => gPrice(c.textContent))) return;     // a child holds the price – take the child
      let old = false, skip = SKIP.test(t);
      for (let x = e; x && x !== card.parentElement; x = x.parentElement) { const tag = x.tagName; const cl = (x.className && x.className.toString()) || '';
        const parts = cl.toLowerCase().split(/[\s_:\/-]+/);          // whole class-name parts only ("font-bold" is not "old")
        if (tag === 'DEL' || tag === 'S' || tag === 'STRIKE' || /line-?through|price-?old|old-?price/i.test(cl) || parts.some(p => OLDW.has(p))) old = true;
        if (parts.some(p => SKIPW.has(p))) skip = true; }
      const pt = (e.parentElement && e.parentElement.textContent) || ''; const at = pt.indexOf(t);
      const lab = (at > 0 ? pt.slice(Math.max(0, at - 30), at) : '') + ' ' + t.replace(/[\d.,\s]+(rsd|din).*$/i, '');   // only the words right before this price
      if (/MP cena|maloprodajna/i.test(lab) && !/web cena/i.test(t)) old = 'mp';                       // a reference (retail) price, not a discount
      else if (/stara cena|redovna cena|nekada[sš]nja/i.test(lab)) old = true;
      if (!skip) out.push({ p, old }); });
    return out; };
  const byHref = {};
  d.querySelectorAll('a[href]').forEach(a => { let u; try { u = new URL(a.getAttribute('href'), base); } catch (e) { return; }
    if (u.origin !== new URL(base).origin || u.pathname.length < 6 || /#|javascript:/.test(a.getAttribute('href'))) return;
    if (/\/(nalog|korpa|lista-zelja|wishlist|compare|uporedi|cart|login|prijava|dodaj|add-to|checkout|account|kontakt)(\/|$)/i.test(u.pathname)) return;
    const k = u.origin + u.pathname; (byHref[k] = byHref[k] || []).push(a); });
  const out = [];
  for (const [u, as] of Object.entries(byHref)) {
    let card = as[0], ok = null;
    for (let i = 0; i < 8 && card && card.parentElement; i++) { card = card.parentElement;
      const hrefs = new Set([...card.querySelectorAll('a[href]')].map(a => { try { const x = new URL(a.getAttribute('href'), base); return x.origin + x.pathname; } catch (e) { return ''; } }).filter(h => h && h !== u && byHref[h] && new URL(h).pathname.length > 12));
      if (hrefs.size > 3) break;                // climbed into the list container
      const ps = leafPrices(card);
      if (ps.length) {
        ok = { card, ps }; break; } }
    if (!ok) continue;
    const cur = ok.ps.filter(x => !x.old).map(x => x.p), olds = ok.ps.filter(x => x.old === true).map(x => x.p);
    if (!cur.length) continue; const mx = Math.max(...cur); const p = Math.min(...cur.filter(v => v >= mx * 0.3));
    let o = olds.length ? Math.max(...olds) : null; if (o && o <= p) o = null;
    const names = [...as.map(a => a.getAttribute('title') || a.textContent), ...[...ok.card.querySelectorAll('img[alt],h2,h3,h4,[class*="name"],[class*="title"]')].map(e => e.getAttribute && e.getAttribute('alt') || e.textContent)]
      .map(x => String(x || '').trim().replace(/\s+/g, ' ')).filter(x => x.length >= 8 && x.length < 220 && !gPrice(x) && !/^(dodaj|kupi|detaljnije|opširnije|pogledaj|više)/i.test(x));
    let n = names.map(x => x.replace(/^(slika( proizvoda)?|image|foto|po[cč]etna)\s*:?\s*/i, '')).filter(x => x.length >= 8).sort((a, b) => b.length - a.length)[0]; if (!n) continue;
    let im = '', ic = ok.card;          // the photo may sit just above the price block: look one or two levels up, never into the next product
    for (let k = 0; k < 3 && ic && window.imgOf; k++) { im = imgOf(ic, base); if (im) break; ic = ic.parentElement;
      if (ic && new Set([...ic.querySelectorAll('a[href]')].map(x => x.getAttribute('href'))).size > 6) break; }
    out.push({ n, u, p, o, im });
  }
  return out;
};
window.gTECH = /(bela-tehnika|tehnik|kucni-aparat|ku[cć]ni|aparat|televiz|tv-|-tv|audio|video|foto|kamer|laptop|notebook|ra[cč]unar|kompjuter|monitor|komponent|procesor|graficke|telefon|mobil|tablet|gaming|konzol|klima|grejan|usisiv|fri[zž]ider|ves|sporet|rern|mikrotalas|bojler|aspirator|sudom|zvu[cč]n|slu[sš]alic|[sš]tampa[cč]|printer|smart|satov|dron|projektor|pegl|fenovi|blender|mikser|espresso|kafe|frite|preciscivac|ventilator|radijator|zamrziv|it-|periferij|ssd|hdd|memorij|ruter|mrez)/i;
window.gSKIP = /(akcij|outlet|brend|brand|blog|kontakt|nalog|korpa|login|prijava|registr|uslovi|politik|o-nama|servis|usluge|kancelarij|name[sš]taj|igra[cč]k|kozmet|garden|ba[sš]ta|alat|auto-|sport|moda|ode[cć]|obu[cć]|hrana|toner|kertrid|papir|kablovi|maske|futrol|novogod|jelk|parfem|nakit|bebi|pet-|ljubim|wishlist|compare|uporedi|faq|pomoc|placanj|isporuk|reklamac|karijer|zaposlen|lokacij|prodavnic|katalog|sitemap|rss|cdn-cgi|\.(jpg|png|pdf|webp))/i;
window.gPager = (html, path) => { const d = new DOMParser().parseFromString(html, 'text/html'); const pats = [];
  d.querySelectorAll('a[href]').forEach(a => { let u; try { u = new URL(a.getAttribute('href'), location.origin + path); } catch (e) { return; }
    if (u.origin !== location.origin) return;
    for (const [k, v] of u.searchParams) if (v === '2' && /^(page|p|strana|stranica|pg|pagenumber|currentpage)$/i.test(k)) pats.push({ k });
    const m = u.pathname.match(/^(.*?)(\/page\/|\/strana\/|\/strana-|\/p-|\/stranica-)2\/?$/); if (m && m[1].replace(/\/$/, '') === path.replace(/\/$/, '')) pats.push({ seg: m[2] }); });
  const p = pats[0]; if (!p) return null;
  return n => p.k ? path + (path.includes('?') ? '&' : '?') + p.k + '=' + n : path.replace(/\/$/, '') + p.seg + n + (p.seg.endsWith('/') ? '/' : ''); };
window.gCats = async (extra) => { const h = await (await fetch('/')).text(); const d = new DOMParser().parseFromString(h, 'text/html');
  const prods = new Set(gParse(h, location.origin + '/').map(x => new URL(x.u).pathname));
  let cats = [...new Set([...d.querySelectorAll('a[href]')].map(a => { try { const u = new URL(a.getAttribute('href'), location.origin); return u.origin === location.origin ? u.pathname.replace(/\/$/, '') : ''; } catch (e) { return ''; } }))]
    .filter(p => p && p.length > 2 && !prods.has(p) && !prods.has(p + '/') && gTECH.test(p) && !gSKIP.test(p) && p.split('/').length <= 5);
  return cats; };

true;"""

# shops found on kupiti.rs that GitHub's servers can read (Dec 2026); eklik.rs, ekupi.rs (bot protection) and ant.rs (403) are not
# name -> (key, home). Checked from GitHub's servers on 5 Dec 2026 (2 pages per category). Not included, because their category pages
# are built by JavaScript or give no clean name/price: PinShop, Mi Srbija; Overnight and Neodata (robots.txt forbids the category pages).
# Elbraco: see MP_SHOPS; Studio SM: see RENDER.
GEN_LIST = {
    "Shopi": ("shopi", "https://shopi.rs"), "Next Computers": ("nextcomputers", "https://nextcomputers.rs"),
    "VD Soft": ("vdsoft", "https://vdsoft.rs"), "ISCom": ("iscom", "https://www.iscom.rs"), "Soping": ("soping", "https://soping.rs"),
    "Wincado": ("wincado", "https://www.wincado.rs"), "Preko reda": ("prekoreda", "https://www.prekoreda.com"),
    "Sve za kuću": ("svezakucu", "https://www.svezakucu.rs"), "Kvantis": ("kvantis", "https://www.kvantis.rs"),
    "ePlaneta": ("eplaneta", "https://www.eplaneta.rs"), "STD Comp": ("stdcomp", "https://www.stdcomp.rs"),
    "Dudi Co": ("dudico", "https://www.dudico.com"), "BizNet": ("biznet", "https://www.biznet.rs"), "PC Dream": ("pcdream", "https://www.pcdream.rs"),
    "Tehnopolis": ("tehnopolis", "https://www.tehnopolis.rs"), "Magnotron": ("magnotron", "https://www.magnotron.rs"),
    "BG Computers": ("bgcomputers", "https://www.bgcomputers.rs"), "Monitor": ("monitor", "https://www.monitor.rs"),
    "VIP House": ("viphouse", "https://www.viphouse.rs"), "Tempo Tehnika": ("tempotehnika", "https://www.tempo-tehnika.rs"),
    # shops eponuda.com lists that we lacked; checked from GitHub's servers on 8 Dec 2026 (test_crawl candidates, run #6)
    "eKupi": ("ekupi", "https://www.ekupi.rs"), "ShopToGo": ("shoptogo", "https://www.shoptogo.rs"), "Nitom": ("nitom", "https://www.nitom.rs"),
    "IT Shop": ("itshop", "https://www.itshop.rs"), "Cool Shop": ("coolshop", "https://www.coolshop.rs"),
    "Mattiva": ("mattiva", "https://www.mattiva.rs"), "Exceed": ("exceed", "https://www.exceed.rs"), "DS Market": ("dsmarket", "https://www.dsmarket.rs"),
    "Uforce": ("uforce", "https://www.uforce.rs"), "Desk": ("desk", "https://www.desk.rs"),
    # second pass (real addresses from eponuda's shop pages): Infograf reads like the others; Superfon and Shoppingspot build their
    # category pages with JavaScript, so they are read through WooCommerce's public product API (WOO_API)
    "Infograf": ("infograf", "https://www.info-graf.rs"), "Superfon": ("superfon", "https://www.superfon.rs"),
    "Shoppingspot": ("shoppingspot", "https://shoppingspot.rs"),
    "Kliklak": ("kliklak", "https://www.kliklak.rs"), "Stamteh": ("stamteh", "https://www.stamteh.rs"), "eHome": ("ehome", "https://www.ehome.rs"),
    # shop scout find, tested from GitHub's servers on 15 Dec 2026 (test_crawl run #9: 227 products in 31 categories, 2 pages each)
    "Games.rs": ("gamesrs", "https://www.games.rs"),
    # category pages built by JavaScript (jsprobe run #10); Elbraco runs on the cdnmp platform like Kliklak (test run #11: 167 products, 2 pages/cat)
    "Elbraco": ("elbraco", "https://www.elbraco.rs"),
    # read from the drawn pages (RENDER; test run #13: 126 products in 20 categories, 2 pages each)
    "Studio SM": ("studiosm", "https://www.studiosm.rs"),
    # pametno.rs shops with their own readers (test run #15, 15 Dec 2026: Frog 4,403 in 4 min, Nova 415, Atom 1,111, Mobilni Svet 2,338)
    "Frog": ("frog", "https://frog.rs"), "Nova Computers": ("novacomputers", "https://www.nova.co.rs"),
    "Atom Computers": ("atomcomputers", "https://www.atom.rs"), "Mobilni Svet": ("mobilnisvet", "https://www.mobilnisvet.net"),
    # shop scout finds, probed from GitHub's servers under our own name on 24 Dec 2026 (shop_probe.py). Dr Techno, CT Shop and eKlik turned
    # the crawler's browser away before; they answer the plainly named reader (_full_open) – if one refuses again, it is left alone.
    "Dr Techno": ("drtechno", "https://drtechno.rs"), "Mi Srbija": ("misrbija", "https://mi-srbija.rs"), "Voltio": ("voltio", "https://voltio.rs"),
    "Game Centar": ("gamecentar", "https://www.gamecentar.rs"), "Spektar": ("spektar", "https://spektar.rs"),
    "eKlik": ("eklik", "https://eklik.rs"),   # CT Shop refused our reader again (HTTP 403, test run #19, 30 Dec 2026) – left out
    "Tehnopromet": ("tehnopromet", "https://tehnoprometst.rs"), "Ant Shop": ("antshop", "https://ant.rs"), "Fonly": ("fonly", "https://fonly.rs"),
    # shop scout find of 28 Dec 2026 (WooCommerce, public product list); its refurbished laptops are left out by _woo_item
    "Konovo": ("konovo", "https://konovo.rs"),
}
WOO_API = {"Superfon", "Shoppingspot"}
MP_SHOPS = {"Kliklak", "Stamteh", "eHome", "Elbraco"}
# category pages whose products are drawn by JavaScript after the page loads: the browser opens each page like a visitor and
# reads what it drew (_full_render) – slower, one page at a time. robots.txt is asked first for every category page.
RENDER = {"Studio SM"}   # cdnmp.net platform: slow, one request at a time (_full_mp)
MP_MINUTES = 38      # their own time limit: they sit in the last group with three quick WooCommerce/generic shops (< 150 min job)
GEN_KEYS = {k: name for name, (k, _) in GEN_LIST.items()}
# the small shops are crawled 6 per GitHub job (fewer jobs = less queueing behind GitHub's ~20 parallel jobs and fewer browser installs)
GEN_GROUP_SIZE = 6
GEN_GROUPS = {f"small{i // GEN_GROUP_SIZE + 1}": [k for k, _ in list(GEN_LIST.values())[i:i + GEN_GROUP_SIZE]] for i in range(0, len(GEN_LIST), GEN_GROUP_SIZE)}
GEN_MINUTES = 20     # time limit per small shop in a full run (a group of 6 then fits the job's 150 minutes)

def full_generic(br, store, home, log, max_pages=40, exclude=(), known=None, conc=3, cats=None, max_cats=120):
    global FULL_MINUTES
    keep = FULL_MINUTES; FULL_MINUTES = min(FULL_MINUTES, MP_MINUTES if store.split(" @ ")[0] in MP_SHOPS else OPEN_MINUTES if store in OPEN_SHOPS else GEN_MINUTES)
    try: return _full_generic(br, store, home, log, max_pages, exclude, known, conc, cats, max_cats)
    finally: FULL_MINUTES = keep

USED = r"refurbish|obnovljen|polovn|kori[sš][cć]en|outlet|\bb-stock|\bused\b"
WOO_TECH = r"telefon|mobil|smart|sat|slusalic|zvucnik|audio|tv|televiz|laptop|racunar|tablet|monitor|gaming|konzol|kamer|foto|punjac|kabl|bela-tehnika|aparat|usisiv|klima|frizider|ves|sporet|tehnik|oprema"

def _full_mp(br, store, log, max_pages, exclude, known):
    """Shops on the cdnmp.net platform (Kliklak, Stamteh, eHome): server-rendered .product--grid cards, pages /<category>/pN,
    and a strict rate limit (429 "Too many requests"), so ONE request at a time with pauses, and a long wait on 429."""
    br.page.evaluate(GEN_JS)
    res = _run(br, r"""async ([maxPages,ex,known])=>{
      const fails=[]; const items={}; const cnt={}; const sleep=ms=>new Promise(r=>setTimeout(r,ms)); let n429=0, gap=3000;
      // adaptive pace: 3 s between requests; every 429 doubles the gap (max 12 s) and waits a minute; 20 clean pages shorten it again
      let clean=0;
      const get=async u=>{ for(let k=0;k<4;k++){ await sleep(gap); try{ const r=await fetch(u);
          if(r.status===429){ n429++; clean=0; gap=Math.min(12000,gap*2); await sleep(60000); continue; }
          if(!r.ok) return null; if(++clean>=20 && gap>3000){ gap=Math.max(3000,gap*0.75); clean=0; } return await r.text(); }catch(e){ await sleep(5000); } } return null; };
      // categories: the menu links already on the home page (no extra request)
      let cats=[...new Set([...document.querySelectorAll('a[href]')].map(a=>{ try{ const u=new URL(a.getAttribute('href'),location.origin); return u.origin===location.origin?u.pathname.replace(/\/$/,''):''; }catch(e){ return ''; } }))]
        .filter(p=>p && p.length>2 && !/\/(kupi|p)\//.test(p) && !/\/p\d+$/.test(p) && gTECH.test(p) && !gSKIP.test(p) && p.split('/').length<=3).filter(p=>notExcluded(p,ex));
      if(!cats.length) fails.push('no tech categories in the menu');
      const num=s=>{ const m=String(s||'').replace(/\s/g,'').match(/(\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?/); return m?Math.round(+m[1].replace(/\./g,'')):null; };
      const parse=t=>{ const d=new DOMParser().parseFromString(t,'text/html'); const out=[];
        d.querySelectorAll('.product--grid').forEach(c=>{ const a=c.querySelector('a.grid-image__link[href], a[href*="/kupi/"], .product__name a[href], a[href]'); if(!a) return;
          const ne=c.querySelector('.product__name'); const n=((ne&&ne.textContent)||a.getAttribute('title')||'').trim().replace(/\s+/g,' ');
          const pe=c.querySelector('.product__info--price-gross, .product__info--price-gross-row, [class*=price]'); const p=pe?num((pe.textContent.match(/[\d.,\s]+\s*(RSD|din)/i)||[''])[0]):null;
          const oe=c.querySelector('del, s, [class*=old], [class*=regular-price], [class*=price--before]'); let o=oe?num(oe.textContent):null; if(o&&p&&o<=p) o=null;
          const img=c.querySelector('img'); const im=img?(img.getAttribute('data-src')||img.getAttribute('src')||''):'';
          out.push({n, u:new URL(a.getAttribute('href'),location.origin).href.split('?')[0], p, o, im:/^https?:/.test(im)?im:''}); });
        const last=Math.max(1,...[...d.querySelectorAll('.pagination a[href]')].map(x=>+(x.getAttribute('href').match(/\/p(\d+)\/?$/)||[0,1])[1]));
        return {out,last}; };
      for(const c of cats){ if(window.__deadline && Date.now()>window.__deadline) break; let last=1;
        for(let p=1;p<=Math.min(maxPages,last);p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t=await get(c+(p>1?'/p'+p:'')); if(!t){ fails.push(c+' p'+p); break; }
          const r=parse(t); if(p===1) last=r.last; if(!r.out.length) break; cnt[c]=(cnt[c]||0)+r.out.length;
          let added=0; r.out.forEach(x=>{ if(x.u&&x.p&&x.n&&!items[x.u]){ x.cat=c.split('/').pop().replace(/-\d+$/,''); x.cp=c; items[x.u]=x; added++; } });
          if(!added) break; } }
      if(n429) fails.push('rate limited '+n429+'x (gap now '+Math.round(gap/1000)+' s)');
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats:cats}; }""", [max_pages, list(exclude), known or {}])
    log(f"{store} full (cdnmp platform): {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

def _full_woo(br, store, log, max_pages, exclude, known):
    """WooCommerce shops whose category pages are built by JavaScript: the public Store API (/wp-json/wc/store/v1/products)
    gives name, link, price, regular price, photo and categories, 100 articles per call."""
    res = _run(br, r"""async ([maxPages,ex,known,tech])=>{
      const fails=[]; const items={}; const cnt={}; const T=new RegExp(tech,'i'); let pages=0;
      for(let p=1;p<=maxPages*5;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
        let arr; try{ const r=await fetch('/wp-json/wc/store/v1/products?per_page=100&page='+p); if(!r.ok){ if(p===1) fails.push('store api status '+r.status); break; } arr=await r.json(); }catch(e){ fails.push('store api p'+p+' '+e.message); break; }
        if(!Array.isArray(arr)||!arr.length) break; pages++;
        for(const x of arr){ const pr=x.prices||{}; const k=10**(pr.currency_minor_unit||0);
          const p_=Math.round((+pr.price||0)/k), reg=Math.round((+pr.regular_price||0)/k);
          if(!p_ || x.is_in_stock===false || x.is_purchasable===false) continue;
          const cs=(x.categories||[]).map(c=>c.slug); const c0=cs[cs.length-1]||'ostalo';
          if(cs.length && !cs.some(c=>T.test(c))) continue;                       // a tech article, by its categories
          if(cs.some(c=>!notExcluded('/'+c,ex))) continue;
          const n=new DOMParser().parseFromString(x.name||'','text/html').body.textContent.trim().replace(/\s+/g,' ');
          const u=(x.permalink||'').split('?')[0]; if(!u||!n) continue;
          items[u]={n,u,p:p_,o:reg>p_?reg:null,cat:c0,cp:'/'+c0,im:(x.images&&x.images[0]&&x.images[0].src)||''}; cnt['/'+c0]=(cnt['/'+c0]||0)+1; }
        if(arr.length<100) break; await sleep(400); }
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails, cats:Object.keys(cnt).length, cnt, allCats:Object.keys(cnt)}; }""", [max_pages, list(exclude), known or {}, WOO_TECH])
    res["items"] = [x for x in res["items"] if not re.match(r"(?i)\s*(ime proizvoda|test proizvod)", x.get("n") or "")]
    log(f"{store} full (WooCommerce API): {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

def _full_render(br, store, home, log, max_pages, exclude, max_cats):
    """Shops whose product lists appear only after JavaScript runs: open each category page in the browser, wait until it is
    quiet, read the drawn cards (gParse on the live page), then the next page by the shop's own pager. Pages robots.txt
    disallows are skipped."""
    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser(home.rstrip("/") + "/robots.txt")
    try: rp.read()
    except Exception: rp = None
    allowed = lambda path: rp is None or rp.can_fetch("*", home.rstrip("/") + path)
    br.page.evaluate(JS_CAT); br.page.evaluate(JS_SEL); br.page.evaluate(GEN_JS)
    cats = br.js("async()=>{ try{ return await gCats(); }catch(e){ return []; } }") or []
    cats = br.js("([c,ex])=>leavesOf(c.map(p=>p.replace(/\\/$/,''))).filter(p=>notExcluded(p,ex))", [cats, list(exclude)])
    cats = [c for c in cats if allowed(c)][:max_cats]
    items, fails, cnt, t_end = {}, [], {}, time.time() + FULL_MINUTES * 60
    if not cats: fails.append("no tech categories (or robots.txt disallows them)")
    for c in cats:
        if time.time() > t_end: fails.append("time limit"); break
        url = home.rstrip("/") + c
        for p in range(1, max_pages + 1):
            try:
                br.page.goto(url, wait_until="networkidle", timeout=60000); br.page.wait_for_timeout(1200); br.page.evaluate(GEN_JS)
                r = br.js("(c)=>{ const h=document.documentElement.outerHTML; const a=gParse(h, location.href); const pg=gPager(h, c); return {a, next: pg?pg(%d):null}; }" % (p + 1), c)
            except Exception as e:
                fails.append(f"{c} p{p} {str(e).splitlines()[0][:50]}"); break
            new = 0
            for x in r["a"]:
                if x.get("p") and x.get("u") and x["u"] not in items:
                    x["cat"] = c.split("/")[-1]; x["cp"] = c; items[x["u"]] = x; new += 1
            cnt[c] = cnt.get(c, 0) + len(r["a"])
            if not new or not r["next"] or not allowed(r["next"]): break
            url = home.rstrip("/") + r["next"] if r["next"].startswith("/") else r["next"]
            time.sleep(1)
    res = dict(items=list(items.values()), fails=fails[:20], cats=len(cats), cnt=cnt, allCats=cats)
    log(f"{store} full (drawn pages): {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

# ------------------------------------------------------------------ shops with their own page layout (pametno.rs finds, Dec 2026)
CRAWL_UA = "Mozilla/5.0 (compatible; babl-cene/1.0; +https://cene.babl.cc)"

def _robots(base):
    """robots.txt of one host: a parser, None when there is no robots.txt (4xx = everything allowed), or False when it cannot
    be read at all (then the shop is skipped, as the standard asks)."""
    import urllib.request, urllib.error, urllib.robotparser
    try:
        with urllib.request.urlopen(urllib.request.Request(base.rstrip("/") + "/robots.txt", headers={"User-Agent": CRAWL_UA}), timeout=30) as f:
            rp = urllib.robotparser.RobotFileParser(); rp.parse(f.read().decode("utf-8", "replace").splitlines()); return rp
    except urllib.error.HTTPError as e:
        return None if 400 <= e.code < 500 else False
    except Exception:
        return False

def _ok(rp, url):
    return rp is None or (rp is not False and rp.can_fetch("*", url))

def _done(store, log, items, fails, cats, cnt, how):
    res = dict(items=list(items.values()), fails=fails[:20], cats=len(cats), cnt=cnt, allCats=list(cats))
    log(f"{store} full ({how}): {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

def _full_frog(br, store, home, log, max_pages, exclude):
    """Frog: its website loads every category from its own public JSON service (api2.frog.rs) – the same calls a visitor's
    browser makes. Web price = the price; the in-store "MP cena" is a reference price, not a discount."""
    import urllib.request
    API = "https://api2.frog.rs"; rp = _robots(API); items, fails, cnt = {}, [], {}
    if rp is False: return _done(store, log, {}, ["robots.txt of api2.frog.rs unreachable – skipped"], [], {}, "JSON")
    get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": CRAWL_UA, "Accept": "application/json"}), timeout=60).read())
    try: tree = get(API + "/api/v2/categories?main=1&include=all_subcategories")
    except Exception as e: return _done(store, log, {}, [f"category list failed: {str(e)[:80]}"], [], {}, "JSON")
    tree = tree if isinstance(tree, list) else tree.get("data", [])
    leaves = []
    def walk(c, path):
        kids = c.get("subcategories") or c.get("all_subcategories") or []
        if kids:
            for k in kids: walk(k, path + "/" + c["slug"])
        else: leaves.append((c["slug"], path + "/" + c["slug"]))
    for c in tree: walk(c, "")
    leaves = [(sl, cp) for sl, cp in leaves if not any(cp == e or cp.startswith(e + "/") or "/" + sl == e for e in exclude)]
    t_end = time.time() + FULL_MINUTES * 60
    for sl, cp in leaves:
        for pg in range(1, (max_pages or 40) + 1):
            if time.time() > t_end: fails.append("time limit"); break
            u = f"{API}/api/v2/categories/{sl}/products?paginate=32&page={pg}&include=discount,brand,mainImage,mainCategory"
            if not _ok(rp, u): fails.append(f"{sl}: robots.txt says no"); break
            try: j = get(u)
            except Exception as e: fails.append(f"{sl} p{pg} {str(e)[:50]}"); break
            for x in j.get("data") or []:
                p = x.get("web_price") or x.get("price")
                if not p or x.get("active") is False or x.get("visible") is False: continue
                url = "https://frog.rs/p/" + x["slug"]
                im = (x.get("main_image") or {}).get("medium") or (x.get("main_image") or {}).get("main") or ""
                items.setdefault(url, dict(n=" ".join(str(x.get("name", "")).split()), u=url, p=int(round(float(p))), o=None, cat=sl, cp=cp, im=im if str(im).startswith("http") else ""))
                cnt[cp] = cnt.get(cp, 0) + 1
            if pg >= ((j.get("meta") or {}).get("last_page") or 1): break
            time.sleep(0.4)
    return _done(store, log, items, fails, [cp for _, cp in leaves], cnt, "JSON")

def _full_nova(br, store, home, log, max_pages, exclude):
    """Nova Computers (nova.co.rs, OpenCart): categories from the menu, server-rendered .product-thumb cards, price with VAT
    (the "Bez PDV-a" line is dropped). robots.txt forbids ?limit= and sorting, so only ?page=N is used."""
    rp = _robots(home); br.go(home)
    if rp is False: return _done(store, log, {}, ["robots.txt unreachable – skipped"], [], {}, "OpenCart")
    res = _run(br, r"""async ([maxPages,ex])=>{ const fails=[]; const items={}; const cnt={};
      const menu=[...document.querySelectorAll('#menu a[href], nav a[href], .navbar a[href], .dropdown-menu a[href], [class*=nmd] a[href]')];
      let cats=[...new Set(menu.map(a=>{ try{ const u=new URL(a.getAttribute('href'),location.origin); return u.origin===location.origin&&!u.search?u.pathname.replace(/\/$/,''):''; }catch(e){ return ''; } }))]
        .filter(p=>/^\/[a-z0-9-]+\/[A-Za-z0-9-]+$/.test(p) && p.length<70);
      cats=leavesOf(cats).filter(p=>notExcluded(p,ex)); if(!cats.length) fails.push('no categories in the menu ('+menu.length+' menu links)');
      const pN=s=>{ s=String(s||'').replace(/[^\d.,]/g,''); if(!s) return null; if(/\.\d{2}$/.test(s)) s=s.replace(/,/g,''); else if(/,\d{2}$/.test(s)) s=s.replace(/\./g,'').replace(',','.'); else s=s.replace(/[.,]/g,''); const v=Math.round(parseFloat(s)); return v>0?v:null; };
      for(const c of cats){ if(window.__deadline && Date.now()>window.__deadline){ fails.push('time limit'); break; } let last=1;
        for(let p=1;p<=Math.min(maxPages,last);p++){ const t=await ft2(c+(p>1?'?page='+p:'')); if(!t){ fails.push(c+' p'+p); break; }
          const d=new DOMParser().parseFromString(t,'text/html'); const m=(d.body.textContent.match(/\[(\d+) stranic/)||[])[1]; if(p===1&&m) last=+m;
          const cards=[...d.querySelectorAll('.product-thumb')]; if(!cards.length) break;
          cards.forEach(cd=>{ const a=cd.querySelector('p.naslov a[href], .caption a[href], a[href]'); if(!a) return; const img=cd.querySelector('img');
            let n=[img&&img.getAttribute('alt'), img&&img.getAttribute('title'), a.getAttribute('title'), a.textContent].map(x=>String(x||'').trim().replace(/\s+/g,' ')).sort((x,y)=>y.length-x.length)[0];
            const slug=decodeURIComponent(new URL(a.getAttribute('href'),location.origin).pathname.split('/').pop()).replace(/-+/g,' ').trim();   // the listing cuts long names; the address has them whole
            if(slug.length>(n||'').replace(/[\s.-]+$/,'').length+3) n=slug;
            const pe=cd.querySelector('p.price, .price'); if(!pe) return; const pc=pe.cloneNode(true); pc.querySelectorAll('.price-tax, .price-old').forEach(e=>e.remove());
            const nw=pe.querySelector('.price-new'); const od=pe.querySelector('.price-old'); const pr=pN((nw||pc).textContent); let o=od?pN(od.textContent):null; if(o&&pr&&o<=pr) o=null;
            const u=new URL(a.getAttribute('href'),location.origin).href.split('?')[0];
            if(pr&&n&&!items[u]){ items[u]={n,u,p:pr,o,cat:c.split('/').pop(),cp:c,im:img?new URL(img.getAttribute('src')||'',location.origin).href:''}; cnt[c]=(cnt[c]||0)+1; } });
          await sleep(500); } }
      return {items, fails, cats, cnt}; }""", [max_pages or 40, list(exclude)])
    res["items"] = {u: x for u, x in res["items"].items() if _ok(rp, u)}
    return _done(store, log, res["items"], res["fails"], res["cats"], res["cnt"], "OpenCart")

def _full_atom(br, store, home, log, max_pages, exclude):
    """Atom Computers (atom.rs, an older PHP shop): categories ?gid=N from the catalogue menu, 13 articles per page (&str=N);
    each article carries its id, name and price in a small order form. A small server – one page at a time, with pauses."""
    rp = _robots(home); br.go(home)
    if rp is False: return _done(store, log, {}, ["robots.txt unreachable – skipped"], [], {}, "Atom")
    res = _run(br, r"""async ([maxPages])=>{ const fails=[]; const items={}; const cnt={};
      const cats=[...new Map([...document.querySelectorAll('a[href*="gid="]')].map(a=>{ const g=(a.getAttribute('href').match(/gid=(\d+)/)||[])[1]; return [g, a.textContent.trim().replace(/\s+/g,' ')]; })).entries()].filter(([g,t])=>g&&t);
      if(!cats.length) fails.push('no categories on the home page');
      for(const [g,name] of cats){ if(window.__deadline && Date.now()>window.__deadline){ fails.push('time limit'); break; } let last=1, seenHere=0;
        for(let p=1;p<=Math.min(maxPages,last);p++){ const t=await ft2('/?gid='+g+(p>1?'&str='+p:'')); if(!t){ fails.push('gid '+g+' p'+p); break; }
          const d=new DOMParser().parseFromString(t,'text/html');
          if(p===1){ const ss=[...d.querySelectorAll('a[href]')].map(a=>(a.getAttribute('href').match(/gid=(\d+)&str=(\d+)/)||[])).filter(m=>m[1]===g).map(m=>+m[2]); last=Math.max(1,...ss); }
          const forms=[...d.querySelectorAll('form')].filter(f=>f.querySelector('input[name=ProizvodID]')); let added=0; if(forms.length<2) break;   // a menu page (one featured article only)
          forms.forEach(f=>{ const id=f.querySelector('input[name=ProizvodID]').value; const pr=Math.round(+((f.querySelector('input[name=ProizvodCena]')||{}).value||0));
            const n=((f.querySelector('input[name=ProizvodNaziv]')||{}).value||'').trim().replace(/\s+/g,' '); const u=location.origin+'/?sid='+id;
            if(!pr||!n) return; if(!items[u]){ items[u]={n,u,p:pr,o:null,cat:name.toLowerCase(),cp:'/gid-'+g,im:''}; added++; } });
          if(forms.length>1) seenHere+=added; cnt['/gid-'+g]=(cnt['/gid-'+g]||0)+added; if(!added && p>1) break; await sleep(1200); } }
      return {items, fails, cats:cats.map(c=>'/gid-'+c[0]), cnt}; }""", [max_pages or 40])
    res["items"] = {u: x for u, x in res["items"].items() if _ok(rp, u)}
    return _done(store, log, res["items"], res["fails"], res["cats"], res["cnt"], "Atom")

# ------------------------------------------------------------------ shops read openly, without a browser (shop scout finds, Dec 2026)
# The pages are asked for under our own name (CRAWL_UA), one at a time with a pause, after robots.txt. A refusal (401/403/429 or a bot
# check) ends the shop's crawl for the day. Two ways in: _full_open reads category pages (server-rendered product cards),
# _full_map reads the product pages listed in the shop's sitemap (schema.org prices) – a few thousand a day, the oldest first.
OPEN_WALL = re.compile(r"cf-chl|challenge-platform|just a moment|attention required|_incapsula_|datadome|px-captcha", re.I)
OPEN_PAUSE = 1.0
OPEN_MINUTES = 30      # time limit of an openly read shop (test of 24 Dec: about 500 articles a minute); small8 must stay under the job's 150 minutes

class Refused(Exception): pass

def _open_get(url, timeout=40, limit=6_000_000):
    """One GET under our own name → (status, final address, text). Status 403 when the shop answers with a bot check."""
    import urllib.request, urllib.error, gzip
    try:
        req = urllib.request.Request(url, headers={"User-Agent": CRAWL_UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.5", "Accept-Encoding": "gzip", "Accept-Language": "sr,en;q=0.5"})
        with urllib.request.urlopen(req, timeout=timeout) as f:
            b = f.read(limit)
            if b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
            t = b.decode(f.headers.get_content_charset() or "utf-8", "replace")
            return (403 if len(t) < 60000 and OPEN_WALL.search(t[:20000]) else f.status), f.geturl(), t
    except urllib.error.HTTPError as e: return e.code, url, ""
    except Exception as e: return 0, url, str(e)[:120]

def _open_page(br):
    """A blank browser page with the generic reader's functions: only used to parse HTML we already have."""
    pg = getattr(br, "page", br)
    if pg.evaluate("typeof window.gParse") != "function":
        pg.goto("about:blank")
        import bf_watch
        for js in (bf_watch.JS_COMMON, GEN_JS): pg.evaluate(js)
    return pg

def _open_parse(br, html, url):
    return _open_page(br).evaluate("([h,u])=>gParse(h,u)", [html, url])

def _open_cats(br, html, base):
    """Tech category addresses from the home page's menu, only the deepest ones (a parent's articles are in its children)."""
    ps = _open_page(br).evaluate(r"""([h,b])=>{ const d=new DOMParser().parseFromString(h,'text/html'); const o=new URL(b).origin; const prods=new Set(gParse(h,b).map(x=>new URL(x.u).pathname));
      return [...new Set([...d.querySelectorAll('a[href]')].map(a=>{ try{ const u=new URL(a.getAttribute('href'),b); return u.origin===o&&!u.search?u.pathname.replace(/\/$/,''):''; }catch(e){ return ''; } }))]
        .filter(p=>p.length>2&&!prods.has(p)&&!prods.has(p+'/')&&gTECH.test(p)&&!gSKIP.test(p)&&p.split('/').length<=6); }""", [html, base])
    stem = lambda p: re.sub(r"\.html?$", "", p)
    stems = {stem(p) for p in ps}
    return [p for p in ps if not any(q != stem(p) and q.startswith(stem(p) + "/") for q in stems)]

def _open_next(html, url, n):
    """The address of page n, only when the page itself links to it."""
    import html as _h
    path = re.sub(r"[?#].*$", "", url)
    for h in re.findall(r"""href=["']([^"']+)["']""", html):
        h = _h.unescape(h)
        if not re.search(rf"[?&](?:page|p|strana|stranica|pg)={n}(?:&|$)|/(?:page|strana|stranica)[/-]{n}/?$", h): continue
        full = urllib.parse.urljoin(url, h)
        a, b = re.sub(r"\.html?$|/$", "", path), re.sub(r"[?#].*$", "", full)
        if b.startswith(re.sub(r"/(?:page|strana|stranica)[/-]\d+/?$", "", a)): return full
    return None

def _full_open(br, store, home, log, max_pages, exclude):
    rp = _robots(home); items, fails, cnt = {}, [], {}
    if rp is False: return _done(store, log, {}, ["robots.txt unreachable – skipped"], [], {}, "open")
    pause = max(OPEN_PAUSE, float((rp and rp.crawl_delay("*")) or 0))
    def get(u):
        if not _ok(rp, u): return None
        st, final, t = _open_get(u); time.sleep(pause)
        if st in (401, 403, 429): raise Refused(st)
        return (final, t) if st == 200 else None
    cats = []
    try:
        r = get(home + "/")
        if not r: return _done(store, log, {}, ["home page did not open"], [], {}, "open")
        base = re.match(r"https?://[^/]+", r[0]).group(0)
        cats = [c for c in _open_cats(br, r[1], base) if _ok(rp, base + c) and not any(c == e or c.startswith(e + "/") for e in exclude)][:320]
        if not cats: fails.append("no tech categories on the home page")
        t_end = time.time() + FULL_MINUTES * 60
        for c in cats:
            if time.time() > t_end: fails.append("time limit"); break
            url = base + c
            for p in range(1, (max_pages or 40) + 1):
                if time.time() > t_end: break
                r = get(url)
                if not r: fails.append(f"{c} p{p}"); break
                got = [x for x in _open_parse(br, r[1], r[0]) if x.get("p") and x["u"] not in items and not re.match(r"\d+ rata\b", x["n"])]      # "12 rata bez kamate": a banner
                for x in got: x["cat"] = re.sub(r"\.html?$", "", c.split("/")[-1]); x["cp"] = c; items[x["u"]] = x
                cnt[c] = cnt.get(c, 0) + len(got)
                url = _open_next(r[1], r[0], p + 1) if got else None
                if not url: break
    except Refused as e: fails.append(f"{store} blocked by bot protection (HTTP {e}) – our visit was refused, stopped for today")
    return _done(store, log, items, fails, cats, cnt, "open")

def _woo_item(x):
    """One article of WooCommerce's public product list → our form; None when it cannot be bought or has no dinar price."""
    import html as _h
    pr = x.get("prices") or {}; k = 10 ** int(pr.get("currency_minor_unit") or 0)
    num = lambda v: int(round(int(v) / k)) if str(v or "").isdigit() else 0
    p, reg = num(pr.get("price")), num(pr.get("regular_price"))
    if (pr.get("currency_code") or "RSD") != "RSD" or not 100 <= p < 5_000_000 or x.get("is_in_stock") is False or x.get("is_purchasable") is False: return None
    n = " ".join(_h.unescape(re.sub(r"<[^>]+>", " ", x.get("name") or "")).split()); u = (x.get("permalink") or "").split("?")[0]
    if not n or not u.startswith("http") or re.match(r"(?i)(ime proizvoda|test proizvod)", n): return None
    cs = [c.get("slug") or "" for c in x.get("categories") or []]
    if cs and not any(re.search(WOO_TECH, c, re.I) for c in cs): return None
    if re.search(USED, n + " " + " ".join(cs), re.I): return None      # refurbished / used / outlet: not the new article we compare
    c0 = cs[-1] if cs else "ostalo"; im = (x.get("images") or [{}])[0].get("src") or ""
    return dict(n=n[:220], u=u, p=p, o=reg if reg > p else None, cat=c0, cp="/" + c0, im=im if im.startswith("http") else "")

def _full_woo_open(br, store, home, log, max_pages, exclude):
    rp = _robots(home); items, fails, cnt = {}, [], {}; api = home.rstrip("/") + "/wp-json/wc/store/v1/products?per_page=100&page="
    if rp is False: return _done(store, log, {}, ["robots.txt unreachable – skipped"], [], {}, "WooCommerce list")
    if not _ok(rp, api + "1"): return _done(store, log, {}, ["robots.txt does not allow the product list"], [], {}, "WooCommerce list")
    t_end = time.time() + FULL_MINUTES * 60
    for p in range(1, 200):
        if time.time() > t_end: fails.append("time limit"); break
        st, _, t = _open_get(api + str(p), limit=30_000_000); time.sleep(OPEN_PAUSE)
        if st in (401, 403, 429): fails.append(f"{store} blocked by bot protection (HTTP {st}) – our visit was refused, stopped for today"); break
        try: arr = json.loads(t) if st == 200 else None
        except ValueError: arr = None
        if not isinstance(arr, list): fails.append(f"product list page {p}: status {st}"); break
        for x in arr:
            y = _woo_item(x)
            if y and not any(y["cp"] == e for e in exclude): items[y["u"]] = y; cnt[y["cp"]] = cnt.get(y["cp"], 0) + 1
        if len(arr) < 100: break
    return _done(store, log, items, fails, list(cnt), cnt, "WooCommerce list")

def _map_products(urls):
    """Product addresses of a sitemap: at least two words and a digit or three words in the last part; no category, brand, blog or info pages."""
    out = []
    for u in dict.fromkeys(urls):
        path = urllib.parse.unquote(urllib.parse.urlsplit(u).path)
        if re.search(r"/(blogs?|news|vesti|novosti|brend|brand|brands|kategorij\w*|categor\w*|kontakt|o-nama|uslovi\w*|politika\w*|tag|page|pages|collections|author)(/|$|-)", path, re.I): continue
        last = re.sub(r"\.html?$", "", path.rstrip("/").rsplit("/", 1)[-1])
        if re.match(r"(politika|uslovi|o-nama|kontakt|prodaj|servis|akcija|blog)\b", last, re.I): continue
        w = [x for x in re.split(r"[-_]+", last) if x]
        if len(w) >= 3 and (any(re.search(r"\d", x) for x in w) or len(w) >= 4): out.append(u)
    return out

def _rsd(v):
    s = re.sub(r"[^\d.,]", "", str(v or ""))
    if re.search(r"[.,]\d{1,2}$", s): s = re.sub(r"[.,](\d{1,2})$", r"#\1", s)
    try: return int(round(float(re.sub(r"[.,]", "", s).replace("#", ".")))) if s else 0
    except ValueError: return 0

def _ld_product(html, url):
    """Name, price, crossed-out price, 30-day low, category and photo from a product page's own markup; None when it is no product in stock."""
    import html as _h
    objs = []
    def walk(o):
        if isinstance(o, list): [walk(x) for x in o]
        elif isinstance(o, dict): objs.append(o); [walk(o[k]) for k in ("@graph", "mainEntity", "itemListElement", "item") if k in o]
    for m in re.finditer(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
        try: walk(json.loads(m.group(1).strip(), strict=False))
        except ValueError: pass
    typ = lambda o: " ".join(o["@type"]) if isinstance(o.get("@type"), list) else str(o.get("@type") or "")
    pr = next((o for o in objs if re.search(r"\bProduct\b", typ(o))), None)
    meta = lambda n: _h.unescape((re.search(rf'<meta[^>]+(?:property|name|itemprop)="{n}"[^>]+content="([^"]*)"', html) or re.search(rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name|itemprop)="{n}"', html) or ["", ""])[1])
    of = (pr or {}).get("offers") or {}
    if isinstance(of, list): of = next((o for o in of if isinstance(o, dict)), {})
    ps = of.get("priceSpecification") or {}; ps = ps[0] if isinstance(ps, list) and ps else ps if isinstance(ps, dict) else {}
    price = _rsd(of.get("price") or of.get("lowPrice") or ps.get("price") or meta("product:price:amount"))
    cur = of.get("priceCurrency") or ps.get("priceCurrency") or meta("product:price:currency") or "RSD"
    name = " ".join(_h.unescape(str((pr or {}).get("name") or (meta("og:title") if meta("og:type").startswith("product") else ""))).split())
    if not name or not 100 <= price < 5_000_000 or str(cur).upper() not in ("RSD", "DIN", "RSD."): return None
    if re.search(r"OutOfStock|Discontinued|SoldOut", str(of.get("availability") or "") + meta("product:availability"), re.I): return None
    m = re.search(r'data-price-amount="([\d.]+)"[^>]*data-price-type="oldPrice"|data-price-type="oldPrice"[^>]*data-price-amount="([\d.]+)"', html)
    old = _rsd((m.group(1) or m.group(2)) if m else "")
    low = re.search(r"Najni[žz]a\s+(?:\w+\s+)?cena\s+(?:u|za|iz)\s+(?:prethodnih|poslednjih)\s+30\s+dana\D{0,80}?([\d.]{4,})", re.sub(r"<[^>]+>", " ", html), re.I)
    bc = next((o for o in objs if typ(o) == "BreadcrumbList"), {}).get("itemListElement") or []
    names = [str(x.get("name") or (x.get("item") or {}).get("name") if isinstance(x.get("item"), dict) else x.get("name") or "") for x in bc if isinstance(x, dict)]
    names = [n for n in names if n and n.strip().lower() not in ("početna", "pocetna", "home", name.lower())]
    c = (pr or {}).get("category"); cat = _h.unescape(names[-1] if names else (c if isinstance(c, str) else "")).split(">")[-1].strip()
    im = (pr or {}).get("image"); im = im[0] if isinstance(im, list) and im else im; im = im.get("url") if isinstance(im, dict) else im
    return dict(n=name[:220], u=url.split("?")[0], p=price, o=old if old > price else None, l=_rsd(low.group(1)) if low else None, cat=cat, cp="/" + cat, im=im if str(im or "").startswith("http") else "")

MAP_BUDGET = 1100      # product pages per shop and run (~20 minutes at one a second)
MAP_KEEP = 7           # a page read this many days ago at most still counts as known (shown with its date, never as today's price)

def _map_plan(prods, seen, today, budget):
    """Which product pages to read today: never read first, then the longest ago; pages without a product wait 30 days."""
    age = lambda d: (dt.date.fromisoformat(today) - dt.date.fromisoformat(d)).days
    due = [(u not in seen, age(seen[u]["d"]) if u in seen else 0, u) for u in prods if u not in seen or age(seen[u]["d"]) >= (1 if seen[u].get("p") else 30)]
    due.sort(key=lambda z: (not z[0], -z[1]))
    return [u for _, _, u in due[:budget]]

def _full_map(br, store, home, log, max_pages, exclude):
    """A shop read through its sitemap. What was read is kept in state/map_<shop>.json, so every article is seen again within days."""
    import abroad
    key = GEN_LIST[store][0]; rp = _robots(home); fails = []
    if rp is False: return _done(store, log, {}, ["robots.txt unreachable – skipped"], [], {}, "sitemap")
    today = dt.date.today().isoformat(); f = Path(__file__).resolve().parent / "state" / f"map_{key}.json"
    try: seen = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError): seen = {}
    if not LIGHT:
        _, _, maps = abroad.robots(home.rstrip("/"))
        urls, _ = abroad.sitemap_urls(maps, max_urls=80000, max_files=30, minutes=3)
        prods = [u for u in _map_products(urls) if _ok(rp, u)]
        if not prods: fails.append("no product pages in the sitemap")
        elif len(prods) > 50: seen = {u: v for u, v in seen.items() if u in set(prods)}      # left the shop's sitemap
        t_end, bad = time.time() + FULL_MINUTES * 60, 0
        pause = max(OPEN_PAUSE, float((rp and rp.crawl_delay("*")) or 0))
        for u in _map_plan(prods, seen, today, MAP_BUDGET):
            if time.time() > t_end: break
            st, _, t = _open_get(u); time.sleep(pause)
            if st in (401, 403, 429): fails.append(f"{store} refused some pages (HTTP {st}) – stopped for today"); break
            if st in (0, 500, 502, 503): bad += 1
            if bad >= 8: fails.append("the shop does not answer – stopped for today"); break
            if st in (200, 404, 410): seen[u] = dict(_ld_product(t, u) or {} if st == 200 else {}, d=today)
    items = {}
    for u, v in seen.items():
        if not v.get("p") or (dt.date.fromisoformat(today) - dt.date.fromisoformat(v["d"])).days > MAP_KEEP: continue
        x = {k: v[k] for k in ("n", "u", "p", "o", "l", "cat", "cp", "im") if k in v}
        if v["d"] != today: x["asof"] = v["d"]; x["o"] = x["l"] = None      # an older price: shown with its date, its discount is not judged
        items[u] = x
    if not LIGHT:
        import bf_watch
        (bf_watch.OUT / f"map_{key}.json").write_text(json.dumps(seen, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cnt = {}
    for x in items.values(): cnt[x["cp"]] = cnt.get(x["cp"], 0) + 1
    return _done(store, log, items, fails, list(cnt), cnt, "sitemap")


OPEN_SHOPS = {"Dr Techno", "eKlik", "Game Centar", "Spektar"}     # read through category pages (_full_open)
WOO_OPEN = {"Voltio", "Tehnopromet", "Ant Shop", "Fonly", "Konovo"}      # WooCommerce shops read through their public product list, without a browser (_full_woo_open)
MAP_SHOPS = {"Mi Srbija"}      # read through the sitemap's product pages (_full_map)
OWN_READERS = {"Frog": _full_frog, "Nova Computers": _full_nova, "Atom Computers": _full_atom}

def _full_generic(br, store, home, log, max_pages, exclude, known, conc, cats, max_cats):
    max_pages = PAGES or max_pages
    if store in OPEN_SHOPS: return _full_open(br, store, home, log, max_pages, exclude)      # no browser visit to the shop at all
    if store in WOO_OPEN: return _full_woo_open(br, store, home, log, max_pages, exclude)
    if store in MAP_SHOPS: return _full_map(br, store, home, log, max_pages, exclude)
    br.go(home)
    if store.split(" @ ")[0] in WOO_API: return _full_woo(br, store, log, max_pages, exclude, known)
    if store.split(" @ ")[0] in MP_SHOPS: br.page.wait_for_timeout(1500); return _full_mp(br, store, log, max_pages, exclude, known)
    if store.split(" @ ")[0] in RENDER: return _full_render(br, store, home, log, max_pages, exclude, max_cats)
    nm = store.split(" @ ")[0]
    if nm in SC_SHOPS: return full_shopcard(br, nm, log, max_pages=max_pages, exclude=exclude, known=known)
    if nm in OWN_READERS: return OWN_READERS[nm](br, store, home, log, max_pages, exclude)
    br.page.evaluate(GEN_JS)
    res = _run(br, r"""async ([maxPages,ex,known,conc,given,maxCats])=>{
      const fails=[]; let cats=given&&given.length?given:await gCats();
      if(!cats.length && !(given&&given.length)){ await sleep(10000); try{ cats=await gCats(); }catch(e){} }   // the home page sometimes comes back without its menu (Mattiva, 8 Dec 2026): one more try
      cats=leavesOf(cats.map(p=>p.replace(/\/$/,''))).filter(p=>notExcluded(p,ex)).slice(0,maxCats);
      if(!cats.length) fails.push('no tech categories found on the home page');
      const items={}; const cnt={};
      await pool(cats,conc,async c=>{ const t=await ft2(c); if(!t){ fails.push(c+' status '+window.__st); return; }
        let arr=gParse(t,location.origin+c); if(!arr.length) return; const pg=gPager(t,c); cnt[c]=arr.length;
        const add=a=>{ let n=0; a.forEach(x=>{ if(x.p && !items[x.u]){ x.cat=c.split('/').pop(); x.cp=c; items[x.u]=x; n++; } }); return n; };
        add(arr);
        if(pg) for(let p=2;p<=maxPages;p++){ if(window.__deadline && Date.now()>window.__deadline) break;
          const t2=await ft2(pg(p)); if(!t2) break; const a2=gParse(t2,location.origin+c); if(!a2.length) break; cnt[c]+=a2.length; if(!add(a2)) break; await sleep(300); }
      },400);
      const disc=Object.values(items).filter(x=>x.o && x.o>x.p);
      await lowsWithCache(disc, known, /Najni[žz]a (?:web )?cena u (?:prethodnih|poslednjih) 30 dana\s*:?\s*([\d.]+)/i);
      return {items:Object.values(items), fails:fails.slice(0,20), cats:cats.length, cnt, allCats:cats}; }""", [max_pages, list(exclude), known or {}, conc, cats or [], max_cats])
    res["items"] = [x for x in res["items"] if not re.match(r"(?i)\s*(ime proizvoda|test proizvod)", x.get("n") or "")]   # shop template placeholders
    log(f"{store} full: {len(res['items'])} articles from {res['cats']} categories" + (f" | problems: {res['fails'][:3]}" if res["fails"] else ""))
    return [dict(store=store, **x) for x in res["items"]], [f"{store} {f}" for f in res["fails"]], _catinfo(res)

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
