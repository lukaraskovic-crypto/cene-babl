"""Which honest way in works for a candidate shop? Run on GitHub's servers (workflow "Test new shop crawlers", store = probe).
Everything is asked with our own name (catalog.CRAWL_UA); robots.txt is read first and a refusal (403/429/bot check) ends the visit.
One line per shop: robots, home, category pages read by catalog._full_open's parser, product pages with JSON-LD prices, public APIs."""
import json, re, sys, time, urllib.parse
import abroad, catalog

SHOPS = {"Dr Techno": "https://drtechno.rs", "Mi Srbija": "https://mi-srbija.rs", "Voltio": "https://voltio.rs", "eKlik": "https://eklik.rs",
         "3G Store": "https://3gstore.rs", "SkyComIT": "https://skycomit.rs", "Game Centar": "https://www.gamecentar.rs", "Spektar": "https://spektar.rs",
         "Tehnokrug": "https://www.tehnokrug.rs", "CT Shop": "https://www.ctshop.rs", "Tehnopromet": "https://tehnoprometst.rs",
         "Elektrostar": "https://elektrostar.rs", "Maaarket": "https://maaarket.rs", "Computerland": "https://computerland.rs",
         "Euroline": "https://www.euroline.co.rs", "ANT": "https://ant.rs", "Fonly": "https://fonly.rs"}

def probe(br, name, home):
    out = [f"{name} {home}"]; rp = catalog._robots(home)
    if rp is False: return out + ["robots.txt unreachable"]
    if not catalog._ok(rp, home + "/"): return out + ["robots.txt says no"]
    get = lambda u: catalog._open_get(u)
    st, final, html = get(home + "/"); out.append(f"home {st} {len(html)}B {final}")
    if st != 200: return out
    base = re.match(r"https?://[^/]+", final).group(0)
    for label, path in (("woo", "/wp-json/wc/store/v1/products?per_page=5"), ("shopify", "/products.json?limit=5")):
        if not catalog._ok(rp, base + path): out.append(f"{label}: robots no"); continue
        s, _, t = get(base + path); time.sleep(1)
        if s in (403, 429): out.append(f"{label} {s}"); continue
        try: j = json.loads(t); a = j if isinstance(j, list) else j.get("products") or []; out.append(f"{label} {len(a)} items {str((a[0].get('name') or a[0].get('title')) if a else '')[:40]}")
        except Exception: pass
    cats = catalog._open_cats(br, html, base); out.append(f"cats {len(cats)}"); n = 0
    for c in cats[::max(1, len(cats) // 4)][:4]:
        if not catalog._ok(rp, base + c): out.append(f"{c}: robots no"); continue
        s, u, t = get(base + c); time.sleep(1.5)
        its = catalog._open_parse(br, t, u) if s == 200 else []; n += len(its)
        out.append(f"{c[-45:]} {s} cards {len(its)} next {catalog._open_next(t, u, 2) if s == 200 else ''} {(its[0]['n'][:40] + ' ' + str(its[0]['p']) + '/' + str(its[0].get('o') or '')) if its else ''}")
        if s in (403, 429): return out
    rst, rp2, maps = abroad.robots(base)
    urls, nf = abroad.sitemap_urls(maps, max_urls=60000, max_files=12, minutes=2)
    pr = catalog._map_products(urls); out.append(f"sitemap {len(urls)} urls, {len(pr)} look like products")
    for u in pr[len(pr) // 7::max(1, len(pr) // 4)][:4]:
        if not catalog._ok(rp, u): out.append("product: robots no"); continue
        s, _, t = get(u); time.sleep(1.5); r = catalog._ld_product(t, u) if s == 200 else None
        out.append(f"{u[-55:]} {s} → {(r['n'][:40] + ' ' + str(r['p']) + '/' + str(r.get('o') or '') + ' cat ' + r['cat'][:25]) if r else 'no price'}")
        if s in (403, 429): break
    return out

def main():
    from playwright.sync_api import sync_playwright
    lines = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(); pg = b.new_page()
        for name, home in SHOPS.items():
            try: r = probe(pg, name, home)
            except Exception as e: r = [f"{name} {home}", f"crash {e!r}"[:200]]
            lines.append(" | ".join(r)); print("PROBE", lines[-1], flush=True)
        b.close()
    # the run's annotations can be read without downloading the log
    for l in lines: print("::notice title=probe::" + l[:3500].replace("%", "%25"), flush=True)

if __name__ == "__main__": main()
