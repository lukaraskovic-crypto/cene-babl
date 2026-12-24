"""feeds.py: the feed formats shops already have (no network)."""
import pytest, feeds

G = b'''<?xml version="1.0"?><rss xmlns:g="http://base.google.com/ns/1.0"><channel><title>Shop</title>
<item><g:id>1</g:id><title>TCL 65C8L televizor</title><link>https://s.rs/tcl-65c8l?utm_source=google&amp;utm_medium=x</link><g:price>149.999,00 RSD</g:price><g:sale_price>129999.00 RSD</g:sale_price><g:availability>in_stock</g:availability><g:product_type>TV &gt; Televizori</g:product_type><g:image_link>https://s.rs/a.jpg</g:image_link></item>
<item><title>Rasprodato</title><link>https://s.rs/x</link><g:price>9999 RSD</g:price><g:availability>out of stock</g:availability></item>
<item><title>U evrima</title><link>https://s.rs/y</link><g:price>99 EUR</g:price></item></channel></rss>'''

def test_google_feed():
    its, n = feeds.parse(G)
    assert n == 3 and len(its) == 1
    x = its[0]; assert (x["p"], x["o"], x["cat"], x["u"]) == (129999, 149999, "Televizori", "https://s.rs/tcl-65c8l")

def test_serbian_xml_and_csv():
    its, _ = feeds.parse("<proizvodi><proizvod><naziv>Beko veš mašina</naziv><url>https://s.rs/b</url><cena>45.990</cena><stara_cena>52.990</stara_cena><kategorija>Veš mašine</kategorija></proizvod></proizvodi>".encode())
    assert its[0]["p"] == 45990 and its[0]["o"] == 52990 and its[0]["cat"] == "Veš mašine"
    its, _ = feeds.parse("title;link;price;availability\nJBL Go 4;https://s.rs/j;5.499,00 RSD;in stock\n".encode())
    assert its[0]["p"] == 5499 and its[0]["o"] is None

def test_entities_are_refused():
    with pytest.raises(ValueError): feeds.parse(b'<!DOCTYPE x [<!ENTITY a "aaa">]><rss><item><title>&a;</title></item></rss>')

def test_failure_never_shows_the_address(monkeypatch):
    monkeypatch.setattr(feeds, "fetch", lambda u: (_ for _ in ()).throw(OSError("no route")))
    its, f = feeds.read(dict(store="X", key="x", url="https://s.rs/feed?token=abc"), log=lambda *_: None)
    assert its == [] and "token" not in f[0]
