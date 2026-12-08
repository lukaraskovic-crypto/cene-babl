"""Test one new shop's full-catalogue crawler from GitHub's servers (no database, no website, no e-mail).
    python test_crawl.py shoppster|emmezeta|uspon|laptopcentar|gstore [--light]"""
import json, os, sys, time
from collections import Counter
from playwright.sync_api import sync_playwright
import bf_watch, catalog
from bf_watch import Browser, log

key = sys.argv[1]; light = "--light" in sys.argv
# shops eponuda.com lists for tech that we don't crawl yet (Dec 2026); a few possible addresses each, the first that works wins
CAND = {"Kliklak": ["https://www.kliklak.rs"], "Lirs": ["https://www.lirs.rs"], "Stamteh": ["https://www.stamteh.rs"], "eKupi": ["https://www.ekupi.rs"],
        "ShopToGo": ["https://www.shoptogo.rs", "https://shoptogo.rs"], "eHome": ["https://www.ehome.rs", "https://ehome.rs"],
        "Metalac Market": ["https://www.metalacmarket.rs", "https://metalac-market.rs", "https://www.metalac.com"], "Nitom": ["https://www.nitom.rs"],
        "Imikom": ["https://www.imikom.rs", "https://imikom.com"], "Elektroterm": ["https://www.elektroterm.rs", "https://elektroterm.co.rs"],
        "Shopnet": ["https://www.shopnet.rs"], "IT Shop": ["https://www.itshop.rs", "https://itshop.co.rs"], "Cool Shop": ["https://www.coolshop.rs"],
        "Mattiva": ["https://www.mattiva.rs"], "Superfon": ["https://www.superfon.rs"], "Exceed": ["https://www.exceed.rs"], "Laptop.rs": ["https://www.laptop.rs"],
        "DS Market": ["https://www.dsmarket.rs", "https://dsmarket.co.rs"], "Infograf": ["https://www.infograf.rs"], "VIP Virtikom": ["https://www.vipvirtikom.rs", "https://www.virtikom.rs"],
        "Uforce": ["https://www.uforce.rs"], "Skycomit": ["https://www.skycomit.rs"], "Desk": ["https://www.desk.rs"], "Dijaspora Shop": ["https://www.dijaspora.shop", "https://dijasporashop.rs"],
        "Shoppingspot": ["https://www.shoppingspot.rs"], "Voltio": ["https://www.voltio.rs"], "Euroline": ["https://www.euroline.rs"], "Interelektronik": ["https://www.interelektronik.rs"],
        "Practic Shop": ["https://www.practicshop.rs", "https://practic.rs"]}
if key == "candidates":
    catalog.GEN_LIST = {}
    for name, homes in CAND.items():
        for h in homes: catalog.GEN_LIST[f"{name} @ {h.split('//')[1]}"] = (name.lower().replace(" ", "").replace(".", ""), h)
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
