"""One-off check: which Serbian tech shops can be read from GitHub's servers (the crawler's environment).
For every candidate: HTTP status of the home page with the same headless Chromium the crawler uses, whether a bot wall is
shown, whether robots.txt disallows everything, and whether a product-like page structure (prices in RSD/din, JSON-LD) is visible.
Writes a table to the job summary. Reads only the home page and robots.txt of each shop, one visit each."""
import os, re, time, urllib.request
from playwright.sync_api import sync_playwright

SHOPS = ["shopi.rs", "kliklak.rs", "nextcomputers.rs", "overnight.rs", "vdsoft.rs", "eklik.rs", "iscom.rs", "soping.rs", "elbraco.rs",
         "wincado.rs", "prekoreda.com", "pinshop.rs", "svezakucu.rs", "kvantis.rs", "eplaneta.rs", "stdcomp.rs", "dudico.com", "biznet.rs",
         "pcdream.rs", "tehnopolis.rs", "ekupi.rs", "magnotron.rs", "bgcomputers.rs", "studiosm.rs", "neodata.rs", "ant.rs", "monitor.rs",
         "viphouse.rs", "mi-srbija.rs", "tempo-tehnika.rs", "stamteh.rs"]
PLAT = {"shopcard": r"shop-product-card|/sortiranje/", "woocommerce": r"woocommerce|wp-content", "magento": r"Magento|mage/|data-price-type=\"finalPrice\"",
        "opencart": r"route=product|catalog/view/theme|product-thumb", "shopify": r"cdn\.shopify|Shopify\.", "prestashop": r"prestashop|PrestaShop",
        "nextjs": r"__NEXT_DATA__|/_next/", "nuxt": r"__NUXT__", "vtex": r"vtex"}
WALL = re.compile(r"just a moment|cf-chl|challenge-platform|captcha|access denied|attention required|incapsula|perimeterx|datadome|are you a robot|bot protection", re.I)

def robots(host):
    try:
        t = urllib.request.urlopen(urllib.request.Request(f"https://www.{host.split('/')[0]}/robots.txt", headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read(200000).decode("utf-8", "ignore")
        block, ua = False, None
        for line in t.splitlines():
            l = line.split("#")[0].strip()
            if l.lower().startswith("user-agent:"): ua = l.split(":", 1)[1].strip()
            elif ua == "*" and re.match(r"disallow:\s*/\s*$", l, re.I): block = True
        return "disallows all" if block else "ok"
    except Exception as e:
        return "none/err"

rows = []
with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True); ctx = b.new_context(locale="sr-RS")
    for s in SHOPS:
        p = ctx.new_page(); st, size, wall, prices, ld, title, err, plat = "-", 0, "", 0, "", "", "", ""
        try:
            r = p.goto(f"https://www.{s}/", timeout=30000, wait_until="domcontentloaded"); p.wait_for_timeout(2500)
            st = r.status if r else "-"; h = p.content(); size = len(h); title = (p.title() or "")[:40]
            wall = "WALL" if WALL.search(h[:200000]) and size < 400000 else ""
            prices = len(re.findall(r"\d[\d.]*,\d\d\s*(?:RSD|din)|\d[\d.]{3,}\s*(?:RSD|din)", h, re.I))
            ld = "yes" if '"Product"' in h or "application/ld+json" in h else ""
            plat = ",".join(k for k, rx in PLAT.items() if re.search(rx, h[:600000], re.I))
        except Exception as e:
            err = type(e).__name__ + ": " + str(e).splitlines()[0][:60]
        p.close(); rows.append((s, st, size, wall, prices, ld, robots(s), plat, title, err)); time.sleep(1)
    b.close()

md = ["| shop | status | bytes | wall | price-like | ld+json | robots | platform | title | error |", "|---|---|---|---|---|---|---|---|---|---|"]
md += ["| " + " | ".join(str(x).replace("|", "/") for x in r) + " |" for r in rows]
print("\n".join(md))
with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a") as f: f.write("\n".join(md) + "\n")
