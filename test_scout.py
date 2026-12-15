"""shop_scout.check() on simulated shops (no network): ready, robots says no, 403, bot check, not a tech shop, no sitemap."""
import shop_scout as s

PRODUCT = '<script type="application/ld+json">{"@type":"Product","name":"LG OLED65C4","gtin13":"8806091234567","offers":{"@type":"Offer","price":"189999"}}</script>'
HOME_TECH = '<a class="add-to-cart">Dodaj u korpu</a> Laptop Televizori Mobilni telefoni Frižideri Monitor Slušalice Konzole woocommerce'
SITEMAP_IDX = '<sitemapindex><sitemap><loc>https://ok.rs/product-sitemap.xml</loc></sitemap><sitemap><loc>https://ok.rs/post-sitemap.xml</loc></sitemap></sitemapindex>'
SITEMAP_P = "<urlset>" + "".join(f"<url><loc>https://ok.rs/proizvod/lg-oled65c4-{i}</loc></url>" for i in range(150)) + "</urlset>"

def fake(pages):
    def get(url, limit=0):
        return pages.get(url, (404, url, "not found"))
    return get

def run(pages, domain):
    s.get = fake(pages); s.time.sleep = lambda *_: None
    return s.check(domain, "RS", "seed")

def test_ready_shop():
    r = run({"https://ok.rs/robots.txt": (200, "", "User-agent: *\nDisallow: /korpa\nSitemap: https://ok.rs/sitemap_index.xml"),
             "https://ok.rs/": (200, "https://ok.rs/", HOME_TECH), "https://ok.rs/sitemap_index.xml": (200, "", SITEMAP_IDX),
             "https://ok.rs/product-sitemap.xml": (200, "", SITEMAP_P), "https://ok.rs/proizvod/lg-oled65c4-0": (200, "", PRODUCT)}, "ok.rs")
    assert r["status"] == "ready" and r["products"] == 150 and r["price_found"] and r["codes_found"] and "woocommerce" in r["platform"]

def test_robots_no():
    r = run({"https://no.rs/robots.txt": (200, "", "User-agent: *\nDisallow: /")}, "no.rs")
    assert r["status"] == "robots_disallow"

def test_forbidden_and_bot_check():
    r = run({"https://f.rs/robots.txt": (404, "", ""), "https://f.rs/": (403, "", "Forbidden")}, "f.rs")
    assert r["status"] == "blocked"
    r = run({"https://c.rs/robots.txt": (404, "", ""), "https://c.rs/": (200, "https://c.rs/", "<title>Just a moment...</title> cf-chl")}, "c.rs")
    assert r["status"] == "blocked"

def test_not_tech_and_not_shop():
    r = run({"https://b.rs/robots.txt": (404, "", ""), "https://b.rs/": (200, "https://b.rs/", "Dodaj u korpu – haljine, cipele, torbe")}, "b.rs")
    assert r["status"] == "not_tech"
    r = run({"https://n.rs/robots.txt": (404, "", ""), "https://n.rs/": (200, "https://n.rs/", "Vesti dana: laptop, televizor, telefon, monitor, konzola")}, "n.rs")
    assert r["status"] == "not_shop"

def test_tech_shop_without_sitemap():
    r = run({"https://w.rs/robots.txt": (404, "", ""), "https://w.rs/": (200, "https://w.rs/", HOME_TECH)}, "w.rs")
    assert r["status"] == "needs_work" and r["note"] == "no product sitemap"

def test_product_sitemap_respects_robots():
    r = run({"https://ok.rs/robots.txt": (200, "", "User-agent: *\nDisallow: /proizvod/\nSitemap: https://ok.rs/sitemap_index.xml"),
             "https://ok.rs/": (200, "https://ok.rs/", HOME_TECH), "https://ok.rs/sitemap_index.xml": (200, "", SITEMAP_IDX),
             "https://ok.rs/product-sitemap.xml": (200, "", SITEMAP_P)}, "ok.rs")
    assert r["status"] == "robots_disallow" and not r["sample_url"]     # product pages are off-limits, so none is opened
