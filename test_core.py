"""Fast checks that run on every push (.github/workflows/tests.yml) – no crawling, no network.
    python test_core.py"""
import json, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import yaml
import sitedata, catalog, bf_watch

COLS = ["store", "cat", "name", "price", "old", "low30", "verdict", "market_verdict", "market_low", "url", "xs_price", "xs_store",
        "hist", "since", "seen", "listings", "specs", "mg"]
ROWS = [
    ["Gigatron", "televizori", "LG OLED65C61LA", 199999, 249999, 189999, "FAKE", "", 0, "https://gigatron.rs/televizori/lg-oled65", 0, "", [["11-10", 199999]], "11-10", "12-05", 3, {"RAM": "8"}, 7],
    ["WinWin", "laptopovi", "Lenovo IdeaPad", 76999, 0, 0, "", "BEST", 70000, "https://www.winwin.rs/laptop/lenovo?x=1", 70000, "Gigatron", [], "", "", 0, 0, 0],
    ["Ananas", "", "Bez linka", 5000, 0, 0, "", "", 0, "", 0, "", [], "12-01", "12-05", 0, 0, 0],
    ["Shopi", "x", "URL bez putanje", 4500, 0, 0, "", "", 0, "https://shopi.rs", 0, "", [], "12-01", "12-05", 0, 0, 0],
    ["Shopi", 0, "Broj u kolonama", 4500, 0, 0, 0, 0, 0, "https://shopi.rs/a/b/c:d", 0, 0, [], "12-01", "12-05", 0, 0, 0],
]


def test_sitedata_roundtrip():
    enc, rows = sitedata.encode(COLS, ROWS)
    assert rows != ROWS, "rows were not encoded"
    back = sitedata.decode({"cols": COLS, "enc": enc}, json.loads(json.dumps(rows)))
    assert back == ROWS, (back, ROWS)
    assert sitedata.decode({"cols": COLS}, [list(r) for r in ROWS]) == ROWS   # old (unencoded) data still reads


def test_page_decoder_matches_python():
    """the decoder inside site_template.html must give the same rows as sitedata.decode"""
    node = shutil.which("node")
    if not node: print("  (node not installed – skipped)"); return
    tpl = (ROOT / "site_template.html").read_text(encoding="utf-8")
    m = re.search(r"^function decodeRows\(D,rows\)\{.*?^\}", tpl, re.S | re.M)
    assert m, "decodeRows not found in site_template.html"
    enc, rows = sitedata.encode(COLS, ROWS)
    js = "const D=" + json.dumps({"cols": COLS, "enc": enc, "rows": rows}) + ";" + m.group(0) + \
         ";decodeRows(D,D.rows.slice(0,2));decodeRows(D,D.rows.slice(2));process.stdout.write(JSON.stringify(D.rows));"      # in two parts, like the page
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ROWS, out


def test_groups_cover_every_small_shop_once():
    keys = [k for g in catalog.GEN_GROUPS.values() for k in g]
    assert sorted(keys) == sorted(catalog.GEN_KEYS), (keys, catalog.GEN_KEYS)
    assert bf_watch.only_list("small1") == catalog.GEN_GROUPS["small1"]
    assert bf_watch.only_list("gigatron, small2") == ["gigatron"] + catalog.GEN_GROUPS["small2"]


def test_matrix_names_are_known():
    wf = yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8"))
    stores = wf["jobs"]["crawl"]["strategy"]["matrix"]["store"]
    for s in stores:
        if s in ("pametno", "abroad"): continue    # jobs that crawl no shop of their own
        for k in bf_watch.only_list(s):
            assert k in bf_watch.STORE_KEYS, f"matrix entry {s!r}: {k!r} is not in STORE_KEYS"
    crawled = {k for s in stores for k in bf_watch.only_list(s)}
    missing = [k for k in bf_watch.STORE_KEYS if k not in crawled and k in (set(catalog.GEN_KEYS) | {"gigatron", "winwin", "bigbang", "ananas"})]
    assert not missing, f"shops without a crawl job: {missing}"


def test_python_files_compile():
    for f in ROOT.glob("*.py"):
        compile(f.read_text(encoding="utf-8"), str(f), "exec")


if __name__ == "__main__":
    fails = 0
    for n, f in list(globals().items()):
        if n.startswith("test_") and callable(f):
            try: f(); print("ok  ", n)
            except Exception as e: fails += 1; print("FAIL", n, "–", repr(e)[:500])
    sys.exit(1 if fails else 0)

def test_titles_fit_and_keep_the_model_code():
    import importlib.util
    spec = importlib.util.spec_from_file_location("seo_t", Path(__file__).with_name("seo.py")); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    f = lambda nm: f"{nm} – cena od 12.999 din u 3 prodavnice | babl cene"
    for n, code in [("Dell laptop XPS 13 Plus 9320 13.4 Intel Core i7-1360P 16 GB 1TB SSD", "i7-1360P"), ("Samsung usisivač sa kesom VC07M25G0WC/GE", "VC07M25G0WC/GE")]:
        t = m.fit_title(f, n)
        assert len(t) <= 70 and code in t and t.startswith(n.split()[0])
    assert m.fit_title(f, "LG OLED65C4") == "LG OLED65C4 – cena od 12.999 din u 3 prodavnice | babl cene"
    assert len(m.fit_desc("reč " * 80)) <= 158


def test_taxonomy_examples():
    import taxonomy as t
    cases = [("Samsung maska za Galaxy S24", "mobilni-telefoni", "dod/maske"), ("SAMSUNG A125F Galaxy A12 crna", "", "tel/mob"),
             ('Monitor 22" Dell P2226H IPS HDMI', "monitori", "pc/monitor"), ("ANKER Nebula P1 Full HD TV projektor", "", "tv/proj"),
             ("Gorenje kese za usisivač", "", "dod/bt"), ("LG Kombinovani frižider GBBSJ10DEP", "bela-tehnika", "bt/frizider"),
             ("TEFAL BL420131", "mikseri", "mka/kuhinja"), ("X", "racunarske-periferije", "pc/periferija"), ("Neki artikal", "bela-tehnika", "bt/ost"),
             ("Tepih Gilmore 160x230", "tepisi", "ost/ost"), ("Sat zidni kafa", "zidni-satovi", "ost/ost")]
    for n, c, want in cases:
        assert t.classify(n, c) == want, (n, c, t.classify(n, c))
    assert all(r[0] in t.LABELS["sr"] and r[0] in t.LABELS["en"] for r in t.RULES)


def test_category_display_names():
    import seo
    assert seo.nice_cat("Laptop racunari") == "Laptop računari"
    assert seo.nice_cat("Klima uredjaji") == "Klima uređaji"
    assert seo.nice_cat("Kucista") == "Kućišta"
    assert seo.nice_cat("Miševi") == "Miševi"                      # already has diacritics: untouched
    assert seo.nice_cat("USB punjaci") == "USB punjači"
    assert not seo.real_cat("0 0") and not seo.real_cat("-") and seo.real_cat("TV")
    names = {"laptopovi": "Laptopovi", "laptop-racunari": "Laptop računari", "monitori": "Monitori"}
    assert seo.distinct_cats(list(names), names) == ["laptopovi", "monitori"]   # one link per product type
    assert seo.upd_label("2026-12-18 19:32") == "2026-12-18 19:32 CET"


def test_texts_address_the_reader_with_vi():
    """Luka's rule: "vi" everywhere. Second person singular verbs and pronouns that slipped into Serbian texts before."""
    bad = re.compile(r"\b(kupuješ|gledaš|vidiš|možeš|proveriš|prepoznaš|otvoriš|nalepi link|probaj|potraži model|javićemo ti|kažemo ti|ti kažemo|tvoj\w*|tvom|nasedaj)\b", re.I)
    for f in ["guides.py", "seo.py", "share_top10.py", "press.py", "db.py", "site_template.html", "static/proveri.js", "static/dodatak-privatnost.html", "extension/popup.html",
              "extension/content.js", "extension/manifest.json", "social/daily/make_daily.py", "social/stories.html", "i18n/sr.json"]:
        m = bad.search((ROOT / f).read_text(encoding="utf-8")); assert not m, f"{f}: {m.group(0)!r}"


def test_every_shop_is_listed_once():
    assert len(bf_watch.FULL_ONLY) == len(set(bf_watch.FULL_ONLY)), "a shop listed twice would show every article twice"
    known = set(catalog.GEN_LIST)
    assert catalog.OPEN_SHOPS | catalog.WOO_OPEN | catalog.MAP_SHOPS | catalog.WOO_API | catalog.RENDER <= known


def test_first_file_holds_the_front_page():
    import pw_site
    ik = lambda a: (a["store"], a["u"])
    a = [dict(store="A", u=str(i), name=f"x{i}", p=1000 + i) for i in range(6)]
    promo = {ik(a[4]): dict(p=1004, v="REAL CUT -10%"), ik(a[2]): dict(p=1002, v="FAKE"), ik(a[1]): dict(p=999, v="REAL CUT")}      # the last one: the price has changed since
    assert [x["u"] for x in pw_site.first_rows(a, promo, ik, {ik(a[5])})] == ["4", "5", "2", "0", "1", "3"]
    assert pw_site.bounds(30000) == [0, 6000, 21000, 30000] and pw_site.bounds(100) == [0, 100]
