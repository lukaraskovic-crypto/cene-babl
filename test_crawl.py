"""Test one new shop's full-catalogue crawler from GitHub's servers (no database, no website, no e-mail).
    python test_crawl.py shoppster|emmezeta|uspon|laptopcentar|gstore [--light]"""
import json, os, sys, time
from collections import Counter
from playwright.sync_api import sync_playwright
import bf_watch, catalog
from bf_watch import Browser, log

if sys.argv[1] == "probe":
    import shop_probe; shop_probe.main(); sys.exit(0)
if sys.argv[1] == "abroad-probe":      # candidates in abroad_probe_new.json ([{"cc": "HU", "base": "https://…"}]) against our model codes
    import abroad
    for l in abroad.probe(path="abroad_probe_new.json", workers=6): print("::notice title=abroad::" + l[:800].replace("%", "%25"), flush=True)
    sys.exit(0)
if sys.argv[1].startswith("new-"):         # the shops added on 24 Dec 2026 in this crawl group, read like the nightly run, but at most 5 minutes each
    catalog.OPEN_MINUTES = catalog.GEN_MINUTES = 5; catalog.MAP_BUDGET = 200
    catalog.LIGHT = False; catalog.LOW_MIN = 3000; new = catalog.OPEN_SHOPS | catalog.MAP_SHOPS | catalog.WOO_OPEN
    with sync_playwright() as pw:
        for k in catalog.GEN_GROUPS[sys.argv[1][4:]]:
            name = catalog.GEN_KEYS[k]; home = catalog.GEN_LIST[name][1]; t0 = time.time()
            if name not in new: continue
            br = Browser(pw, headless=True); catalog.FULL_MINUTES = 60; bf_watch.OUT.mkdir(parents=True, exist_ok=True)
            try: its, fails, ci = catalog.full_generic(br, name, home, log, known={})
            except Exception as e: its, fails, ci = [], [repr(e)[:200]], {}
            br.close(); ex = [x for x in its if x.get("o")][:2] + its[::max(1, len(its) // 4)][:4]
            line = (f"{name}: {len(its)} articles, {sum(1 for x in its if x.get('o'))} crossed-out, {len(ci)} categories, {time.time() - t0:.0f}s, problems {fails[:4]} | "
                    + " ; ".join(f"{x['n'][:50]} {x['p']}/{x.get('o') or ''} [{x.get('cat', '')[:22]}]" for x in ex))
            print("::notice title=new::" + line[:3000].replace("%", "%25"), flush=True)
    sys.exit(0)
key = sys.argv[1]; light = "--light" in sys.argv
# shops eponuda.com lists for tech that we don't crawl yet (Dec 2026); a few possible addresses each, the first that works wins
CAND = {   # shops pametno.rs lists, each with its own reader now (15 Dec 2026); real addresses from pametno's shop links
    "Frog": ["https://frog.rs"], "Nova Computers": ["https://www.nova.co.rs"], "Atom Computers": ["https://www.atom.rs"],
    "Mobilni Svet": ["https://www.mobilnisvet.net"]}
# shops whose category pages are built by JavaScript: which honest way in works? (public platform API, the JSON the page itself
# loads, or the page as the browser draws it). robots.txt is asked first for every path; a "no" is reported, never worked around.
JS_CAND = {"Overnight": ["https://www.overnight.rs", "https://overnight.rs"], "Elbraco": ["https://www.elbraco.rs", "https://elbraco.rs"],
           "PinShop": ["https://www.pinshop.rs", "https://pinshop.rs"], "Studio SM": ["https://www.studiosm.rs", "https://studiosm.rs"],
           "Neodata": ["https://www.neodata.rs", "https://neodata.rs"], "Mi Srbija": ["https://www.mi-srbija.rs", "https://mi-srbija.rs"],
           "SkyComIT": ["https://www.skycomit.rs"], "Game Centar": ["https://www.gamecentar.rs"], "Euroline": ["https://www.euroline.co.rs"]}
if key == "jsprobe":
    import urllib.robotparser, urllib.request
    def robots(home):
        rp = urllib.robotparser.RobotFileParser(home.rstrip("/") + "/robots.txt")
        try: rp.read(); return rp
        except Exception: return None
    rows = []
    with sync_playwright() as pw:
        for name, homes in JS_CAND.items():
            for home in homes:
                br = Browser(pw, headless=True); r = dict(shop=name, home=home)
                try:
                    try: br.go(home)
                    except Exception as e: r["open"] = f"fails: {str(e).splitlines()[0][:60]}"; rows.append(r); continue
                    rp = robots(home); ok = (lambda p: rp is None or rp.can_fetch("*", home.rstrip("/") + p))
                    r["open"] = f"{br.js('document.title')[:40]!r}, links {br.js('document.querySelectorAll(\"a[href]\").length')}"
                    gen = br.js(r"""async()=>{ const g=document.querySelector('meta[name=generator]'); const h=document.documentElement.outerHTML;
                      return (g?g.content:'')+(/wp-content|woocommerce/i.test(h)?' woo':'')+(/cdn\.shopify|Shopify\./.test(h)?' shopify':'')+(/Magento|mage\/|requirejs-config/.test(h)?' magento':'')+(/prestashop/i.test(h)?' presta':'')+(/__NEXT_DATA__/.test(h)?' next':'')+(/__NUXT__/.test(h)?' nuxt':'')+(/cdnmp\.net/.test(h)?' cdnmp':''); }""")
                    r["platform"] = gen.strip() or "?"
                    for label, path in (("woo api", "/wp-json/wc/store/v1/products?per_page=5"), ("shopify", "/products.json?limit=5")):
                        if not ok(path.split("?")[0]): r[label] = "robots no"; continue
                        r[label] = br.js("""async p=>{ try{ const x=await fetch(p); if(!x.ok) return 'status '+x.status; const j=await x.json(); const a=Array.isArray(j)?j:(j.products||[]);
                          return a.length+' items, e.g. '+((a[0]||{}).name||(a[0]||{}).title||'')+' '+JSON.stringify(((a[0]||{}).prices||{}).price||(((a[0]||{}).variants||[])[0]||{}).price||''); }catch(e){ return 'no ('+e.message.slice(0,30)+')'; } }""", path)[:120]
                    cats = br.js("async()=>{ try{ return await gCats(); }catch(e){ return []; } }") if br.js("typeof gCats") == "function" else []
                    if not cats:
                        br.page.evaluate(catalog.GEN_JS); cats = br.js("async()=>{ try{ return await gCats(); }catch(e){ return []; } }")
                    cats = sorted(cats, key=lambda p: -p.count("/"))
                    r["cats"] = len(cats)
                    cat = next((c for c in cats if ok(c)), None)
                    if cats and not cat: r["render"] = "robots no for category pages"
                    if cat:
                        jsons = []
                        def on_resp(resp):
                            try:
                                if "json" in (resp.headers.get("content-type") or "") and resp.request.resource_type in ("xhr", "fetch"):
                                    jsons.append(f"{resp.url.split('?')[0][-70:]} ({len(resp.body())} B)")
                            except Exception: pass
                        br.page.on("response", on_resp)
                        br.page.goto(home.rstrip("/") + cat, wait_until="networkidle", timeout=60000); br.page.wait_for_timeout(3000)
                        br.page.evaluate(catalog.GEN_JS)
                        r["render"] = cat[-50:] + ": " + br.js(r"""()=>{ const t=document.body.innerText; const a=gParse(document.documentElement.outerHTML, location.href);
                          return 'rsd prices on screen '+(t.match(/\d{1,3}(\.\d{3})+(,\d{2})?\s*(rsd|din)/gi)||[]).length+', cards '+a.length+(a[0]?', e.g. '+a[0].n.slice(0,40)+' '+a[0].p:''); }""")
                        r["json calls"] = "; ".join(jsons[:4]) or "none"
                except Exception as e:
                    r["error"] = str(e).splitlines()[0][:100]
                finally:
                    br.close()
                rows.append(r); print("ROW", json.dumps(r, ensure_ascii=False), flush=True)
                if "fails" not in r.get("open", ""): break
    md = ["| shop | home | open | platform | woo api | shopify | categories | rendered category page | JSON the page loads |", "|---|---|---|---|---|---|---|---|---|"]
    md += ["| " + " | ".join(str(r.get(k, "")).replace("|", "/") for k in ("shop", "home", "open", "platform", "woo api", "shopify", "cats", "render", "json calls")) + " |" for r in rows]
    print("\n".join(md))
    with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a", encoding="utf-8") as f: f.write("\n".join(md) + "\n")
    sys.exit(0)
if key == "candidates":
    catalog.GEN_LIST = {}
    for name, homes in CAND.items():
        for h in homes: catalog.GEN_LIST[name if name in catalog.RENDER | catalog.MP_SHOPS | set(catalog.OWN_READERS) | set(catalog.SC_SHOPS) else f"{name} @ {h.split('//')[1]}"] = (name.lower().replace(" ", "").replace(".", ""), h)
    key = "generic"
if key == "generic":      # every shop of catalog.GEN_LIST, 2 pages per category, one table
    catalog.LIGHT = True; catalog.PAGES = 2; catalog.FULL_MINUTES = 4; catalog.LOW_MIN = 3000
    rows = []
    with sync_playwright() as pw:
        for name, (_k, home) in catalog.GEN_LIST.items():
            t0 = time.time(); br = Browser(pw, headless=True)
            try:
                its, fails, ci = catalog.full_generic(br, name, home, log, known={}, max_cats=20)
                cats = Counter(x.get("cat", "") for x in its)
                if not its:      # why nothing? first tech category page: size, raw RSD prices, anchors, pager
                    dbg = br.js("""async()=>{ const cs=await gCats(); const c=cs.slice().sort((a,b)=>b.split('/').length-a.split('/').length)[0]; if(!c) return 'no cats; home links '+document.querySelectorAll('a[href]').length;
                      const t=await (await fetch(c)).text(); return c+' len '+t.length+' rsd '+(t.match(/\\d{1,3}(\\.\\d{3})+(,\\d{2})?\\s*(rsd|din)/gi)||[]).length+' anchors '+(t.match(/<a /g)||[]).length+' cards '+gParse(t,location.origin+c).length; }""")
                    fails = [dbg] + list(fails)
                ex = " ; ".join(f"{x['p']}/{x.get('o') or ''} {x['n'][:45]}" for x in its[:3])
                rows.append((name, len(its), sum(1 for x in its if x.get("o")), len(ci), f"{time.time() - t0:.0f}s", str(fails[:1])[:160], ", ".join(c for c, _ in cats.most_common(6))[:120], ex[:200]))
            except Exception as e:
                rows.append((name, 0, 0, 0, f"{time.time() - t0:.0f}s", f"crash {str(e).splitlines()[0][:80]}", "", ""))
            finally:
                br.close()
            print("ROW", " | ".join(str(c) for c in rows[-1]), flush=True)
            with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a", encoding="utf-8") as f: f.write("| " + " | ".join(str(c).replace("|", "/") for c in rows[-1]) + " |\n")
    md = ["| shop | articles (2 pages/cat) | crossed-out | categories | time | problem | top categories | sample |", "|---|---|---|---|---|---|---|---|"]
    md += ["| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows]
    print("\n".join(md))
    sys.exit(0)
catalog.FULL_MINUTES = 60; catalog.LIGHT = light; catalog.PAGES = 2 if light else None; catalog.LOW_MIN = 3000
if light: catalog.FULL_MINUTES = 15
FN = {"shoppster": lambda br: catalog.full_shoppster(br, log, known={}),
      "emmezeta": lambda br: catalog.full_emmezeta(br, log, known={}),
      "uspon": lambda br: catalog.full_shopcard(br, "Uspon", log, known={}),
      "laptopcentar": lambda br: catalog.full_shopcard(br, "Laptop Centar", log, known={}),
      "gstore": lambda br: catalog.full_shopcard(br, "G Store", log, known={})}
t0 = time.time()
with sync_playwright() as pw:
    br = Browser(pw, headless=True)
    try: its, fails, ci = FN[key](br)
    finally: br.close()
disc = [x for x in its if x.get("o")]; lows = [x for x in its if x.get("l")]
cats = Counter(x.get("cat", "") for x in its)
out = [f"## {key}{' (light)' if light else ''}: {len(its)} articles in {(time.time() - t0) / 60:.1f} min",
       f"- with crossed-out price: {len(disc)}; with 30-day low: {len(lows)}; no price: {sum(1 for x in its if not x.get('p'))}",
       f"- duplicate urls: {len(its) - len({x['u'] for x in its})}; empty names: {sum(1 for x in its if not x.get('n'))}",
       f"- problems: {fails[:5]}", f"- categories crawled: {json.dumps(ci, ensure_ascii=False)[:600]}",
       f"- top item categories: {cats.most_common(12)}", "", "| name | price | old | low30 | cat | url |", "|---|---|---|---|---|---|"]
sample = (disc[:6] + [x for x in its if not x.get("o")][:6])
out += [f"| {x['n'][:70]} | {x['p']} | {x.get('o') or ''} | {x.get('l') or ''} | {x.get('cat', '')[:30]} | {x['u'][:90]} |" for x in sample]
print("\n".join(out))
with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a", encoding="utf-8") as f: f.write("\n".join(out) + "\n")
