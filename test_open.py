"""The openly named shop readers in catalog.py (no network): product markup, product addresses, reading plan, WooCommerce list."""
import catalog as c

LD = '''<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"BreadcrumbList","itemListElement":[{"name":"Početna"},{"name":"Televizori"},{"name":"TCL 65C8L"}]},
{"@type":"Product","name":"TCL 65C8L","image":["https://x.rs/a.jpg"],"offers":{"@type":"Offer","price":"129999.00","priceCurrency":"RSD","availability":"https://schema.org/%s"}}]}</script>
<span data-price-amount="149999" data-price-type="oldPrice"></span><p>Najniža cena u prethodnih 30 dana: <b>128.999,00</b> RSD</p>'''

def test_product_markup():
    r = c._ld_product(LD % "InStock", "https://x.rs/tcl?ref=1")
    assert (r["p"], r["o"], r["l"], r["cat"], r["u"]) == (129999, 149999, 128999, "Televizori", "https://x.rs/tcl")
    assert c._ld_product(LD % "OutOfStock", "https://x.rs/tcl") is None
    assert c._ld_product((LD % "InStock").replace('"RSD"', '"EUR"'), "https://x.rs/tcl") is None

def test_prices():
    assert [c._rsd(x) for x in ("12.999,00", "12999.00", "12.999", 4500, "1.299.990", "")] == [12999, 12999, 12999, 4500, 1299990, 0]

def test_product_addresses():
    good = ["https://x.rs/tcl-65c8l-televizor", "https://x.rs/tv/samsung-galaxy-a18-128gb.html"]
    assert c._map_products(good + ["https://x.rs/blog/novi-samsung-galaxy-a18", "https://x.rs/politika-privatnosti", "https://x.rs/brend/lg-oled-2026", "https://x.rs/televizori"]) == good

def test_reading_plan_new_first_then_oldest():
    seen = {"b": {"p": 1, "d": "2026-12-20"}, "c": {"p": 1, "d": "2026-12-23"}, "d": {"p": 1, "d": "2026-12-24"}, "e": {"d": "2026-12-20"}}
    assert c._map_plan(["d", "c", "b", "e", "a"], seen, "2026-12-24", 3) == ["a", "b", "c"]

def test_next_page_only_when_linked():
    h = '<a href="/tv.html?p=2">2</a>'
    assert c._open_next(h, "https://x.rs/tv.html", 2) == "https://x.rs/tv.html?p=2" and c._open_next(h, "https://x.rs/tv.html", 3) is None
    assert c._open_next('<a href="https://x.rs/k/tv/page/3/">3</a>', "https://x.rs/k/tv/page/2/", 3) == "https://x.rs/k/tv/page/3/"

def test_woocommerce_item():
    x = {"name": "Gorenje usisiva&#269; &#8211; crni", "permalink": "https://x.rs/p/?a=1", "prices": {"price": "899900", "regular_price": "1099900", "currency_minor_unit": 2, "currency_code": "RSD"},
         "categories": [{"slug": "usisivaci"}], "images": [{"src": "https://x.rs/i.jpg"}], "is_in_stock": True}
    r = c._woo_item(x); assert (r["n"], r["p"], r["o"], r["cat"]) == ("Gorenje usisivač – crni", 8999, 10999, "usisivaci")
    assert c._woo_item(dict(x, is_in_stock=False)) is None and c._woo_item(dict(x, categories=[{"slug": "haljine"}])) is None

def test_woo_item_skips_refurbished():
    """Konovo, 28 Dec 2026: refurbished laptops sit in a laptop category; they are not the new article we compare."""
    import catalog
    base = {"prices": {"price": "95490", "regular_price": "95490", "currency_code": "RSD", "currency_minor_unit": 0},
            "permalink": "https://konovo.rs/p/hp-elitebook", "is_in_stock": True, "is_purchasable": True}
    used = dict(base, name="HP EliteBook x360 1030 G8 i7-1165G7 16GB", categories=[{"slug": "refurbished-laptopovi"}])
    new = dict(base, name="HP 250 G10 i5-1335U 16GB 512GB", categories=[{"slug": "laptopovi"}])
    assert catalog._woo_item(used) is None
    assert catalog._woo_item(new)["p"] == 95490
