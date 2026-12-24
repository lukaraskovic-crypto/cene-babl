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


# what a shop sells, judged from its product addresses (the false "tech shops" of the first run were sports, book, furniture shops)
TECH_RS = ["https://t.rs/televizori/lg-oled65c41la-televizor-4k", "https://t.rs/proizvod/samsung-galaxy-s24-256gb-crni", "https://t.rs/ves-masine/gorenje-wnei84aps",
           "https://t.rs/laptop-racunari/lenovo-ideapad-slim-3-15irh8", "https://t.rs/proizvod/sony-wh-1000xm5-bezicne-slusalice", "https://t.rs/frizideri/beko-rcna406i40wn",
           "https://t.rs/proizvod/philips-ep2231-aparat-za-espresso", "https://t.rs/monitori/asus-tuf-vg27aq", "https://t.rs/proizvod/maska-za-iphone-15-crna"]
TECH_DE = ["https://t.de/de/Samsung-QE55Q60D-Fernseher/html/product/100", "https://t.de/Waschmaschine-Bosch-WGG24400/p/2", "https://t.de/Notebook-Acer-Aspire-5/p/3",
           "https://t.de/Kuehlschrank-Liebherr-CNd-5203/p/4", "https://t.de/Grafikkarte-MSI-GeForce-RTX-4070/p/5", "https://t.de/Kopfhoerer-JBL-Tune-520BT/p/6"]
SPORT = ["https://s.rs/patike/nike-air-max-90-bele", "https://s.rs/duksevi/adidas-essentials-hoodie", "https://s.rs/lopte/fudbalska-lopta-select",
         "https://s.rs/jakne/the-north-face-nuptse", "https://s.rs/carape/puma-sport-3-para", "https://s.rs/rancevi/jansport-superbreak", "https://s.rs/trenerke/nike-club-fleece"]
BOOKS = ["https://k.rs/knjiga/na-drini-cuprija-ivo-andric", "https://k.rs/knjiga/hari-poter-i-kamen-mudrosti", "https://k.rs/knjiga/zlocin-i-kazna",
         "https://k.rs/knjiga/mali-princ", "https://k.rs/knjiga/derviš-i-smrt-mesa-selimovic", "https://k.rs/knjiga/sto-godina-samoce"]
FURNITURE = ["https://f.rs/sofe/ugaona-garnitura-milano-siva", "https://f.rs/kreveti/bracni-krevet-160x200-hrast", "https://f.rs/stolice/trpezarijska-stolica-oslo",
             "https://f.rs/ormari/plakar-3-vrata-beli", "https://f.rs/tepisi/tepih-gilmore-160x230", "https://f.rs/lampe/stona-lampa-nordic"]

def test_tech_share():
    for urls, tech in ((TECH_RS * 3, True), (TECH_DE * 4, True), (SPORT * 3, False), (BOOKS * 4, False), (FURNITURE * 4, False)):
        n, share = s.tech_share(urls)
        assert n >= 20 and (share >= s.MIN_SHARE) == tech, (urls[0], share)

def test_sports_shop_is_not_tech():
    sm = "<urlset>" + "".join(f"<url><loc>{u}-{i}</loc></url>" for i, u in enumerate(SPORT * 30)) + "</urlset>"
    r = run({"https://s.rs/robots.txt": (200, "", "Sitemap: https://s.rs/product-sitemap.xml"),
             "https://s.rs/": (200, "https://s.rs/", HOME_TECH), "https://s.rs/product-sitemap.xml": (200, "", sm)}, "s.rs")
    assert r["status"] == "not_tech" and "sampled products are tech" in r["note"]

def test_product_ids_only_never_ready():
    sm = "<urlset>" + "".join(f"<url><loc>https://i.rs/p/{1000 + i}</loc></url>" for i in range(300)) + "</urlset>"
    r = run({"https://i.rs/robots.txt": (200, "", "Sitemap: https://i.rs/product-sitemap.xml"), "https://i.rs/": (200, "https://i.rs/", HOME_TECH),
             "https://i.rs/product-sitemap.xml": (200, "", sm), "https://i.rs/p/1000": (200, "", PRODUCT)}, "i.rs")
    assert r["status"] == "needs_work" and r["tech_share"] is None


def test_home_or_category_page_is_not_a_product_page():
    assert not s.productish("https://x.rs/", "https://x.rs") and not s.productish("https://x.rs/blog/novi-telefoni", "https://x.rs")
    assert s.productish("https://x.rs/proizvod/lg-oled65c4-televizor", "https://x.rs") and not s.productish("https://x.rs/p/12345", "https://x.rs")
    # a page with a price but no Product data (e.g. a category carousel) does not count as "price in HTML"
    page = '<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"price":"999"}]}</script>'
    sm = "<urlset>" + "".join(f"<url><loc>{u}-{i}</loc></url>" for i, u in enumerate(TECH_RS * 30)) + "</urlset>"
    pages = {"https://q.rs/robots.txt": (200, "", "Sitemap: https://q.rs/product-sitemap.xml"), "https://q.rs/": (200, "https://q.rs/", HOME_TECH),
             "https://q.rs/product-sitemap.xml": (200, "", sm)}
    pages.update({f"{u}-{i}": (200, "", page) for i, u in enumerate(TECH_RS * 30)})
    r = run(pages, "q.rs")
    assert r["status"] == "needs_work" and not r["price_found"]

def test_excluded_sites_are_skipped():
    assert "a1.rs" in s.excluded() and "kurir.rs" in s.excluded()


def test_blog_page_does_not_decide_for_the_shop():
    """eklik.rs, 24 Dec 2026: the first sitemap address was a brand page; the product pages did show their prices."""
    sm = "<urlset><url><loc>https://e.rs/dark-project-brend</loc></url>" + "".join(f"<url><loc>{u.replace('t.rs', 'e.rs')}-{i}</loc></url>" for i, u in enumerate(TECH_RS * 30)) + "</urlset>"
    pages = {"https://e.rs/robots.txt": (200, "", "Sitemap: https://e.rs/product-sitemap.xml"), "https://e.rs/": (200, "https://e.rs/", HOME_TECH),
             "https://e.rs/product-sitemap.xml": (200, "", sm), "https://e.rs/dark-project-brend": (200, "", "<h1>Brend</h1>")}
    pages.update({f"{u.replace('t.rs', 'e.rs')}-{i}": (200, "", PRODUCT) for i, u in enumerate(TECH_RS * 30)})
    r = run(pages, "e.rs")
    assert r["status"] == "ready" and r["price_found"]

def test_suggested_shops_are_plain_domains():
    class DB:
        enabled = staticmethod(lambda: True)
        select = staticmethod(lambda t, q: [{"store": "www.Novi-Shop.rs"}, {"store": "localhost"}, {"store": "a.rs/../x"}, {"store": None}, {"store": "127.0.0.1"}])
    assert s.suggested(DB) == [("novi-shop.rs", "RS")]
