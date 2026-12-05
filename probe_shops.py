"""One-off check: which shop platform each candidate runs on, read from GitHub's servers (the crawler's environment).
One home page + a few public endpoints per shop (WooCommerce store API, Shopify products.json, sitemap). Table in the job summary."""
import os, re, json, time
from collections import Counter
from playwright.sync_api import sync_playwright

SHOPS = ["shopi.rs", "kliklak.rs", "nextcomputers.rs", "overnight.rs", "vdsoft.rs", "iscom.rs", "soping.rs", "elbraco.rs",
         "wincado.rs", "prekoreda.com", "pinshop.rs", "svezakucu.rs", "kvantis.rs", "eplaneta.rs", "stdcomp.rs", "dudico.com", "biznet.rs",
         "pcdream.rs", "tehnopolis.rs", "magnotron.rs", "bgcomputers.rs", "studiosm.rs", "neodata.rs", "monitor.rs",
         "viphouse.rs", "mi-srbija.rs", "tempo-tehnika.rs", "stamteh.rs"]
SIG = {"magento": r"x-magento-init|Magento_|mage/cookies", "shopcard": r"shop-product-card|/sortiranje/", "woo": r"woocommerce",
       "opencart": r"route=product/|catalog/view/theme", "shopify": r"cdn\.shopify", "presta": r"prestashop", "next": r"__NEXT_DATA__|/_next/static",
       "nuxt": r"__NUXT__|/_nuxt/", "vue/spa": r"id=\"app\"></div>|id=\"root\"></div>", "laravel": r"laravel_session|csrf-token", "wp": r"wp-content"}

rows = []
with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True); ctx = b.new_context(locale="sr-RS"); p = ctx.new_page()
    for s in SHOPS:
        r = {"shop": s}
        try:
            resp = p.goto(f"https://www.{s}/", timeout=30000, wait_until="domcontentloaded"); p.wait_for_timeout(2000)
            h = p.content(); r["st"] = resp.status if resp else "-"
            r["plat"] = ",".join(k for k, rx in SIG.items() if re.search(rx, h, re.I))
            links = p.eval_on_selector_all("a[href]", "as=>as.map(a=>a.href).filter(h=>h.startsWith(location.origin))")
            paths = [re.sub(r"^https?://[^/]+", "", l).split("?")[0] for l in links]
            r["paths"] = len(set(paths))
            r["shape"] = " ".join(f"{k}:{v}" for k, v in Counter(re.sub(r"[a-z0-9-]{3,}", "x", q) for q in paths if q.count("/") >= 1).most_common(4))
            cls = Counter(c for c in re.findall(r'class="([^"]*product[^"]*)"', h, re.I))
            r["cls"] = " | ".join(f"{k[:40]}:{v}" for k, v in cls.most_common(3))
            api = p.evaluate("""async()=>{ const out={};
              try{ const x=await fetch('/wp-json/wc/store/v1/products?per_page=1'); const t=await x.text(); out.woo=x.status+(t.trim().startsWith('[')?' json':''); }catch(e){ out.woo='err'; }
              try{ const x=await fetch('/products.json?limit=1'); const t=await x.text(); out.shopify=x.status+(t.includes('"products"')?' json':''); }catch(e){ out.shopify='err'; }
              try{ const x=await fetch('/sitemap.xml'); const t=await x.text(); out.sitemap=x.status+' locs '+(t.match(/<loc>/g)||[]).length; }catch(e){ out.sitemap='err'; }
              try{ const x=await fetch('/graphql',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({query:'{storeConfig{store_name}}'})}); out.gql=x.status; }catch(e){ out.gql='err'; }
              return out; }""")
            r.update(api)
        except Exception as e:
            r["err"] = type(e).__name__ + ": " + str(e).splitlines()[0][:60]
        rows.append(r); time.sleep(1)
    b.close()
cols = ["shop", "st", "plat", "woo", "shopify", "gql", "sitemap", "paths", "shape", "cls", "err"]
md = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(str(r.get(c, "")).replace("|", "/") for c in cols) + " |" for r in rows]
print("\n".join(md))
with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a") as f: f.write("\n".join(md) + "\n")
