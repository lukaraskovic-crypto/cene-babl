"""abroad.py: model-code matching, delivered estimate, website output."""
import json, importlib.util, subprocess, shutil
from pathlib import Path
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("abroad", HERE / "abroad.py"); ab = importlib.util.module_from_spec(spec); spec.loader.exec_module(ab)

def test_variants_do_not_match():
    assert ab.title_has("PHILIPS ručni mikser HR3781/20", "HR3781/20")
    assert not ab.title_has("Philips Mikser, 2u1, 500W, Serija 5000 - HR3781/10", "HR378120")   # idealno.ba returned this for /20
    assert ab.title_has("Samsung QE55Q60DAUXXH 55\" QLED", "QE55Q60DATXXH")                    # region suffix of the same TV
    assert not ab.title_has("Samsung QE65Q60DAUXXH", "QE55Q60DATXXH")                           # other size
    assert ab.title_has("LG OLED 65 C4 OLED65C44LA", "OLED65C44LA")
    assert not ab.title_has("Futrola za Galaxy S25", "SMS931BZKDEUC")
    assert ab.title_has("Samsung Galaxy S25 SM-S931BZKDEUB", "SMS931BZKDEUC")

def test_js_and_python_rules_agree():
    if not shutil.which("node"): return
    cases = [("PHILIPS ručni mikser HR3781/20", "HR3781/20"), ("Philips HR3781/10", "HR378120"), ("Samsung QE55Q60DAUXXH", "QE55Q60DATXXH"),
             ("Samsung QE65Q60DAUXXH", "QE55Q60DATXXH"), ("Galaxy S25 SM-S931BZKDEUB", "SMS931BZKDEUC"), ("BOSCH WGB24410BY perilica", "WGB24410BY"),
             ("Bosch WGB244A0BY", "WGB24410BY")]
    js = ab.JS_MATCH + "\nconsole.log(JSON.stringify(" + json.dumps(cases) + ".map(([t,c])=>has(t,c))));"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [ab.title_has(t, c) for t, c in cases]

def test_landed_cost():
    assert ab.landed_eur(30, 15) == round((45) * 1.2 + 3, 2)            # 45 EUR: no duty, only VAT
    assert ab.landed_eur(500, 20) == round(520 * 1.1 * 1.2 + 3, 2)     # duty then VAT on the duty-inclusive base
    fx = dict(ab.FX_FALLBACK)
    assert ab.to_eur(195.583, "KM", fx) == 100.0 and ab.to_eur(100, "€", fx) == 100.0

def test_site_build(tmp_path, monkeypatch):
    monkeypatch.setattr(ab, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()
    allit = [dict(store="Gigatron", name="Televizor Samsung QE55Q60DATXXH", p=120000), dict(store="WinWin", name="SAMSUNG QE55Q60DATXXH QLED", p=115000),
             dict(store="Ananas", name="Mikser Philips HR3781/20", p=6377), dict(store="Ananas", name="Kabl HDMI", p=900)]
    groups = [1, 1, 0, 0]
    cache = {"QE55Q60DATXXH": {"bgj": dict(t="Samsung QE55Q60DAUXXH", u="https://x/1", p=520, c="EUR", shop="", n=1, d=ab.TODAY),
                                "hr": dict(t="Samsung QE55Q60DAUXXH", u="https://x/9", p=300, c="EUR", d=ab.TODAY),   # a removed site: ignored
                                "bgt": dict(t="Samsung QE55Q60DATXXH", u="https://x/2", p=99, c="EUR", d=ab.TODAY)},       # 99 EUR = a stand, not the TV
             "HR378120": {"me": dict(t="Philips HR3781/20", u="https://x/3", p=99.9, c="EUR", d=ab.TODAY)}}
    (tmp_path / "state" / "abroad_cache.json").write_text(json.dumps(cache))
    rc = ab.site_build(tmp_path / "site", allit, groups, log_=lambda *a: None)
    assert rc[:2] == ["QE55Q60DATXXH"] * 2 and rc[2] == "HR378120" and rc[3] == 0
    d = json.loads((tmp_path / "site" / "abroad" / f"{ab.shard('QE55Q60DATXXH')}.json").read_text())["QE55Q60DATXXH"]
    assert [r["s"] for r in d["rows"]] == ["jarcomputers.com"]                     # the implausibly cheap one is dropped
    assert d["sr"] == 115000 and d["rows"][0]["l"] > d["rows"][0]["r"]
    land = d["rows"][0]["l"]; assert d["ruke"] == (land <= 0.8 * 115000)
    terms = json.loads((tmp_path / "state" / "abroad_terms.json").read_text())
    assert terms[0]["k"] == "QE55Q60DATXXH" and all(t["k"] != "" for t in terms)
    html = ab.section_html(tmp_path / "site", ["SAMSUNG QE55Q60DATXXH QLED"], "sr")
    assert "Bugarska" in html and "jarcomputers.com" in html

def test_browser_readers_compile():
    """Every in-page reader is valid JavaScript (a syntax error would silently return nothing from that site)."""
    if not shutil.which("node"): return
    for k, js in ab.JS.items():
        head, tail = js.strip().rsplit("async (", 1)
        r = subprocess.run(["node", "-e", "(()=>{" + head + "return async (" + tail + "})();"], capture_output=True, text=True)
        assert r.returncode == 0, f"{k}: {r.stderr[:300]}"

def test_sources_are_complete():
    for s in ab.SOURCES:
        assert s["zone"] in ("reg", "glob", "web") and (s["kind"] in ab.JS or s["kind"] == "map"), s["id"]
        assert s["cc"] in ab.COUNTRY["sr"] and s["cc"] in ab.COUNTRY["en"], s["id"]
        assert "tehnomax" not in s["site"]          # its robots.txt disallows the search we would use
    gone = {"jeftinije.hr", "ceneje.si", "idealno.ba", "anhoch.com", "skroutz.gr", "arukereso.hu", "compari.ro", "pazaruvaj.com", "otto.de", "brack.ch"}
    assert not gone & {s["site"] for s in ab.SOURCES}          # they refuse GitHub's servers

def test_accessories_are_not_the_product():
    assert ab.is_accessory("Philips Rührbesen 642001001056 Messer für HR3781/20 Handmixer", "HR378120")    # otto.de, Dec 2026
    assert ab.is_accessory("Wall mount for Samsung QE55Q60DATXXH", "QE55Q60DATXXH")
    assert not ab.is_accessory("PHILIPS HR3781/20 Handmixer Schwarz (500 Watt, 1 l)", "HR378120")
    assert not ab.is_accessory("LG 27GX790A-B Monitor for gaming 27 inch", "27GX790AB")

def test_sitemap_addresses_match_our_codes():
    idx = ab.code_index(["QE55Q60DATXXH", "HR378120", "SMS931BZKDEUC", "WGB24410BY"])
    urls = ["https://s.hu/televizio-samsung-qe55q60datxxh-55-qled/pd/D1/", "https://s.hu/p/philips-hr3781-20-kezi-mixer",
            "https://s.hu/p/philips-hr3781-10-kezi-mixer", "https://s.hu/samsung-galaxy-s25-sm-s931bzkdeuc", "https://s.hu/bosch-wgb24410by-mosogep",
            "https://s.hu/kategoria/tv"]
    m = ab.match_urls(urls, idx)
    assert set(m) == {"QE55Q60DATXXH", "HR378120", "SMS931BZKDEUC", "WGB24410BY"}
    assert m["HR378120"] == ["https://s.hu/p/philips-hr3781-20-kezi-mixer"]        # /10 is another model

def test_product_page_reader():
    page = ('<html><h1>x</h1><script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Bosch WGB24410BY mosógép",'
            '"offers":{"@type":"Offer","price":"189990","priceCurrency":"HUF","availability":"https://schema.org/InStock"}}</script></html>')
    assert ab.read_product(page, "WGB24410BY") == dict(t="Bosch WGB24410BY mosógép", p=189990.0, c="HUF", shop="", n=1)
    assert ab.read_product(page.replace("InStock", "OutOfStock"), "WGB24410BY") is None
    assert ab.read_product(page, "WGB244A0BY") is None
    meta = '<h1>Samsung QE55Q60DATXXH</h1><meta property="product:price:amount" content="1.299,00"><meta property="product:price:currency" content="EUR">'
    assert ab.read_product(meta, "QE55Q60DATXXH")["p"] == 1299.0

def test_same_product_rejects_lookalikes():      # all seen in the "Ruke u vis" list of 12 Dec 2026
    assert not ab.same_product("Synology HAT3300 6TB HDD", "Synology", "Hard disk Synology HAT3300 2TB", "HAT3300")
    assert not ab.same_product("ASUS LCD 24'' MG248Q", "ASUS", "[OUTLET] Monitor LED ASUS MG248Q", "MG248Q")
    assert not ab.same_product("AMD Ryzen 7 9700X", "AMD", "Kingston XS2000 Portable SSD 500GB", "SSD500")
    assert not ab.same_product("Jabra Evolve3 65 Flex, Link390c", "Jabra", "Adapter Bluetooth Jabra Link 390c", "LINK390C")
    assert ab.same_product("Krups EA870810 Aparat za kafu", "Krups", "KRUPS EA870810", "EA870810")

def test_variants_and_generic_codes():
    assert not ab.same_product("DREAME MatriX10 Ultra Black", "DREAME", "Aspirateur robot DREAME Matrix10 Pro", "MATRIX10")
    assert not ab.same_product("UPS Legrand KEOR DK TowerRack 2000VA", "UPS", "UPS Digitus Online Tower 2000VA/2000W", "2000VA2000W")
    assert ab.same_product("Monitor iiyama G-Master GB2745QSU-B2", "iiyama", "Monitor iiyama G-Master GB2745QSU-B2 Black Hawk", "GB2745QSUB2")
    assert ab.same_product("Samsung 55 QLED 4K Smart TV QE55Q7F", "Samsung", "SAMSUNG QE-55Q7F QLED SMART TV", "QE55Q7F")

def test_products_without_a_code_match_by_name_and_translated_type():
    k = ab.name_key("Gorenje Usisivač VCE 08 G6AEGO", "Gorenje")
    assert k == "N:gorenje:g6aego-vce08"
    urls = ["https://x.de/gorenje-staubsauger-vce-08-g6aego/p1", "https://x.de/gorenje-staubsauger-vce-09-g6aego/p2"]
    assert ab.match_names(urls, [k]) == {k: urls[:1]}
    assert ab.name_matches("Gorenje VCE08G6AEGO Bodenstaubsauger", k, "Gorenje Usisivač VCE 08 G6AEGO")        # German: Staubsauger
    assert not ab.name_matches("Gorenje VCE 08 G6AEGO Filterset", k, "Gorenje Usisivač VCE 08 G6AEGO")       # no vacuum: an accessory
    s = ab.name_key("SAMSUNG Galaxy S26 FE 8/256GB Blueberry", "SAMSUNG")
    assert not ab.name_matches("Samsung Galaxy S26 256GB Blue", s, "SAMSUNG Galaxy S26 FE 8/256GB Blueberry")  # FE is another model
    assert ab.name_key("Elit Talas 8 Malolitražni Bojler", "Elit") is None                                      # too vague to match
    assert ab.name_key("Aparat za kafu Beko TKM 8961 B, 1.5 l, 6 šoljica, 1100 W, crni", "Beko") == "N:beko:tkm8961"
