"""Search-focused content for babl cene (called from seo.py; every function fails soft).

summary(): a short, article-specific paragraph for each product page, written from that article's own price history
            (so product pages are not just templates).
pages():    three Serbian landing pages that answer real searches, rebuilt every day from the data:
            istorija-cena-tehnike.html, lazni-popusti.html, uporedi-cene.html
"""
import datetime as dt
try:      # the Chrome Web Store page of the babl extension (config.json "extension_url"); no button while it is empty
    import json as _json, pathlib as _pl
    _EXT = (_json.loads((_pl.Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8")).get("extension_url") or "").strip()
except Exception: _EXT = ""
import html

GUIDES = [("proveri.html", "Proveri link"), ("istorija-cena-tehnike.html", "Istorija cena tehnike"), ("lazni-popusti.html", "Kako prepoznati lažni popust"),
          ("uporedi-cene.html", "Uporedi cene tehnike"), ("za-prodavnice.html", "Za prodavnice")]


def _nf(n): return f"{int(round(n)):,}".replace(",", ".")


def _d(d, en=False):
    if en: return d.strftime("%-d %b %Y")
    return f"{d.day}. {d.month}. {d.year}."


def summary(a, hist, today, en=False):
    """a = article dict from seo.py; hist = [(date, price), ...] (oldest first). Returns plain text or ""."""
    N = (lambda n: f"{int(round(n)):,}") if en else _nf
    try:
        pts = [(d, p) for d, p in hist if p] + [(today, a["price"])]
        if len(pts) < 2 and not a.get("xs"): return ""
        out = []
        price, store = a["price"], a["store"]
        if len(pts) >= 2:
            first = pts[0][0]
            changes = sum(1 for i in range(1, len(pts)) if pts[i][1] != pts[i - 1][1])
            lo_d, lo = min(pts, key=lambda z: (z[1], -z[0].toordinal()))
            hi_d, hi = max(pts, key=lambda z: (z[1], z[0].toordinal()))
            if en:
                out.append(f"We have tracked this price at {store} since {_d(first, 1)} ({changes} price change{'s' if changes != 1 else ''}).")
                if hi > lo: out.append(f"Lowest recorded price: {N(lo)} RSD ({_d(lo_d, 1)}); highest: {N(hi)} RSD ({_d(hi_d, 1)}).")
            else:
                out.append(f"Cenu ovog artikla u prodavnici {store} pratimo od {_d(first)} (promena cene: {changes}).")
                if hi > lo: out.append(f"Najniža zabeležena cena: {N(lo)} din ({_d(lo_d)}), najviša: {N(hi)} din ({_d(hi_d)}).")
            if hi > lo:
                if price <= lo:
                    out.append("Today's price is the lowest we have recorded." if en else "Današnja cena je najniža koju smo zabeležili.")
                else:
                    x = round((price / lo - 1) * 100)
                    if x >= 1: out.append(f"Today's price is {x}% above the lowest one." if en else f"Današnja cena je {x}% iznad najniže zabeležene.")
        if a.get("claimed") and a.get("low30"):
            c = round(a["claimed"] * 100); r = round((1 - price / a["low30"]) * 100)
            if en: out.append(f"The shop advertises −{c}%; against the lowest price of the last 30 days ({N(a['low30'])} RSD) the real cut is "
                              + (f"{r}%." if r > 0 else "zero."))
            else: out.append(f"Prodavnica navodi popust od −{c}%; u odnosu na najnižu cenu iz poslednjih 30 dana ({N(a['low30'])} din) stvarno sniženje je "
                             + (f"{r}%." if r > 0 else "nula."))
        xs, xss = a.get("xs") or 0, a.get("xss") or ""
        if xs and xss and xss != store and abs(price - xs) >= 100:
            if xs < price:
                out.append(f"The same model is cheaper today at {xss}: {N(xs)} RSD ({N(price - xs)} RSD less)." if en
                           else f"Isti model je danas jeftiniji u prodavnici {xss}: {N(xs)} din ({N(price - xs)} din manje).")
            else:
                out.append(f"{store} is cheaper today than {xss} ({N(xs)} RSD) by {N(xs - price)} RSD." if en
                           else f"{store} je danas jeftiniji nego {xss} ({N(xs)} din), za {N(xs - price)} din.")
        return " ".join(out)
    except Exception:
        return ""


def pages(W, page, S, arts, cats, catname, bystore, li, upd, log=print):
    """Serbian landing pages. W/page/li are seo.py's own helpers; li(a) renders one list row."""
    e = lambda s: html.escape(str(s), quote=True)
    try:
        n, ns = len(arts), len(bystore)
        tech = sorted(cats, key=lambda k: -len(cats[k]))

        # 0. "Proveri link" (the check itself runs in the browser: static/proveri.js + share/lk/ from lookup.py)
        body = ("<h1>Proveri link: da li je popust stvaran?</h1>"
                "<p>Nalepite link do proizvoda iz prodavnice tehnike. Za sekund vam kažemo da li je cena stvarno niža od najniže cene iz poslednjih 30 dana, "
                "kolika je bila istorija cene i da li je isti model jeftiniji u drugoj prodavnici.</p>"
                '<form id="pl-form" style="display:flex;gap:8px;flex-wrap:wrap;margin:18px 0"><input id="pl-in" type="url" inputmode="url" required '
                'placeholder="https://gigatron.rs/proizvod/…" aria-label="Link do proizvoda" style="flex:1 1 260px;padding:12px 14px;font-size:16px;border:1.5px solid #ccc;border-radius:10px;background:none;color:inherit">'
                '<button class="btn pri" type="submit" style="border:0;cursor:pointer;font-size:16px">Proveri</button></form><div id="pl-out" aria-live="polite"></div>'
                f"<h2>Koje prodavnice pokrivamo</h2><p>{e(', '.join(sorted(bystore)))}. Ukupno oko {_nf(len(arts))} artikala tehnike, cene proveravamo svakog dana.</p>"
                "<h2>Još brže: babl dodatak za Chrome</h2><p>Sa dodatkom vam ne treba ni link: dok gledate proizvod na sajtu prodavnice, babl u uglu ekrana pokaže da li je popust stvaran.</p>"
                + (f'<p><a class="btn pri" href="{e(_EXT)}" target="_blank" rel="noopener">Dodaj babl u Chrome – besplatno</a> <a href="/dodatak-privatnost.html">Privatnost dodatka</a></p>' if _EXT else "")
                + '<script src="/proveri.js" defer></script>')
        W("sr", "proveri.html", page("sr", S, "Proveri link – da li je popust na tehnici stvaran? | babl cene",
          "Nalepite link do proizvoda iz Gigatrona, WinWina, Big Banga, Ananasa i drugih prodavnica i odmah vidite da li je popust stvaran, istoriju cene i gde je isti model jeftiniji.",
          "proveri.html", body, [("Proveri link", "")], alts=["sr"]))

        # 0b. for shops: how to be listed, by feed or by reading the site
        body = ("<h1>Imate prodavnicu tehnike?</h1>"
                f"<p>babl cene poredi cene tehnike u {ns} prodavnica u Srbiji i proverava da li su sniženja stvarna. Uvrštavanje je besplatno, a kupac se klikom na cenu šalje pravo na vaš sajt.</p>"
                "<h2>Najlakše: pošaljite nam fid</h2><p>Ako se oglašavate preko Google Shoppinga ili Facebooka, ili ste na portalu za poređenje cena, već imate XML ili CSV fajl sa svim artiklima. Dovoljan je link do njega. "
                "Preuzimamo ga najviše četiri puta dnevno, pa vaš sajt nema dodatnih poseta.</p>"
                "<table><tr><th>Polje</th><th>Google naziv</th><th></th></tr><tr><td>Naziv artikla</td><td>title</td><td>obavezno</td></tr><tr><td>Link do artikla</td><td>link</td><td>obavezno</td></tr>"
                "<tr><td>Cena u dinarima</td><td>price</td><td>obavezno</td></tr><tr><td>Akcijska cena</td><td>sale_price</td><td>ako je artikal na akciji</td></tr><tr><td>Dostupnost</td><td>availability</td><td>poželjno</td></tr>"
                "<tr><td>Kategorija, slika</td><td>product_type, image_link</td><td>poželjno</td></tr></table>"
                "<h2>Bez fida</h2><p>Možemo da čitamo javne stranice sa cenama, ako to dozvoljavate. Naš čitač se predstavlja kao <b>babl-cene</b>, poštuje robots.txt i otvara jednu po jednu stranicu, uglavnom noću. "
                "Ako vaša zaštita odbija automatske posete, dovoljno je da propustite taj naziv.</p>"
                "<h2>Ne želite da budete na sajtu?</h2><p>Zabranite nam pristup u robots.txt ili nam pišite kroz formu ispod. Poštujemo i jedno i drugo.</p>"
                '<form id="zp" style="display:grid;gap:10px;max-width:520px;margin:18px 0"><label>Sajt prodavnice<br><input name="s" required placeholder="vasaprodavnica.rs" style="width:100%;padding:11px 12px;font:inherit;border:1.5px solid #ccc;border-radius:10px;background:none;color:inherit"></label>'
                '<label>Poruka i kontakt (link do fida, e-mail ili telefon)<br><textarea name="m" required minlength="5" maxlength="900" rows="4" style="width:100%;padding:11px 12px;font:inherit;border:1.5px solid #ccc;border-radius:10px;background:none;color:inherit"></textarea></label>'
                '<div><button class="btn pri" style="border:0;cursor:pointer;font:inherit;font-weight:700">Pošalji</button> <span id="zpo" role="status"></span></div></form>'
                """<script>document.getElementById('zp').onsubmit=async e=>{e.preventDefault();const f=e.target,o=document.getElementById('zpo');let ok=false;try{ok=(await fetch('https://hxtdrtsqigvuvhaszxna.supabase.co/rest/v1/rpc/log_feedback',{method:'POST',headers:{apikey:'sb_publishable_DPAXHrrEuhxB1ABfXQ7UrQ_azF6yuZ5','Content-Type':'application/json'},body:JSON.stringify({f:{kind:'partner',store:f.s.value.slice(0,40),url:location.href,msg:f.m.value,lang:'sr',sid:sessionStorage.getItem('sid')||''}})})).ok}catch(_){}o.textContent=ok?'Poslato. Javićemo se.':'Slanje nije uspelo. Pokušajte ponovo.';if(ok)f.reset()}</script>""")
        W("sr", "za-prodavnice.html", page("sr", S, "Za prodavnice: kako do besplatnog uvrštavanja | babl cene",
          f"Besplatno uvrstite svoju prodavnicu tehnike među {ns} prodavnica čije cene poredimo: pošaljite link do XML ili CSV fida ili dozvolite čitanje cena.",
          "za-prodavnice.html", body, [("Za prodavnice", "")], alts=["sr"]))

        # 1. istorija cena tehnike
        drops = sorted([a for a in arts if a.get("path") and a.get("drop", 0) >= 0.05], key=lambda a: -a["drop"])[:25]
        body = ("<h1>Istorija cena tehnike u Srbiji</h1>"
                f"<p>babl cene svakog dana beleži cene oko {_nf(n)} artikala tehnike u {ns} prodavnica u Srbiji: televizora, laptopova, telefona, "
                "frižidera, veš-mašina, usisivača, pegli i ostalih aparata. Za svaki artikal čuvamo istoriju cene, pa možete da vidite kolika je cena bila "
                "pre nedelju, mesec ili pre akcije, i da li je današnji popust stvaran.</p>"
                "<h2>Zašto je istorija cene važna</h2><p>Tehniku ne kupujete svaki dan. Kad je kupujete, razlika između prodavnica i između dve nedelje "
                "često je nekoliko hiljada dinara za isti model. Precrtana „stara” cena na etiketi ne govori koliko je artikal stvarno koštao; "
                "istorija cene govori.</p>"
                "<h2>Kako se koristi</h2><ol><li>Potražite model na <a href=\"/\">početnoj strani</a> ili izaberite kategoriju ispod.</li>"
                "<li>Na stranici artikla vidite grafikon cene, najnižu i najvišu zabeleženu cenu i cenu istog modela u drugim prodavnicama.</li>"
                "<li>Uključite obaveštenje i javićemo vam kad cena padne.</li></ol>"
                + ("<h2>Najveći padovi cena ovih dana</h2><ul class=\"l\">" + "".join(li(a) for a in drops) + "</ul>" if drops else "")
                + "<h2>Istorija cena po kategorijama</h2><div class=\"cl\">"
                + "".join(f'<a href="/k/{k}.html">{e(catname[k])} ({_nf(len(cats[k]))})</a>' for k in tech[:80]) + "</div>"
                + "<h2>Prodavnice koje pratimo</h2><div class=\"cl\">"
                + "".join(f'<a href="/prodavnica/{_slug(s)}.html">{e(s)}</a>' for s in sorted(bystore)) + "</div>"
                + f"<p class=\"bc\">Ažurirano: {e(upd)}</p>")
        W("sr", "istorija-cena-tehnike.html", page("sr", S, "Istorija cena tehnike u Srbiji – grafikon cene za svaki model | babl cene",
          f"Istorija cena oko {_nf(n)} artikala tehnike u {ns} prodavnica: televizori, laptopovi, telefoni, bela tehnika. Najniža cena, grafikon i obaveštenje kad cena padne.",
          "istorija-cena-tehnike.html", body, [("Istorija cena tehnike", "")], alts=["sr"]))

        # 2. lazni popusti
        bad = [a for a in arts if a.get("g") in ("raised", "fake", "nochange")]
        ex = sorted([a for a in bad if a.get("claimed", 0) >= 0.2 and a["price"] >= 10000], key=lambda a: (-a["claimed"], -a["price"]))[:20]
        body = ("<h1>Lažni popusti: kako da prepoznate popust koji to nije</h1>"
                f"<p>Danas smo proverili {_nf(n)} artikala tehnike. Kod {_nf(len(bad))} istaknuti popust nije stvaran: cena nije niža od najniže cene "
                "iz poslednjih 30 dana, a ponekad je pred akciju čak podignuta.</p>"
                "<h2>Pet stvari koje treba proveriti pre kupovine</h2><ol>"
                "<li><b>Najniža cena iz poslednjih 30 dana, a ne precrtana cena.</b> Precrtana cena može biti cena od pre više meseci ili cena koja je kratko podignuta.</li>"
                "<li><b>Da li je cena podignuta pred akciju.</b> Ako je artikal pre dve nedelje bio jeftiniji nego danas „na popustu”, popust je lažan.</li>"
                "<li><b>Isti model u drugim prodavnicama.</b> Ista tehnika često je jeftinija u drugoj prodavnici, i bez popusta.</li>"
                "<li><b>Dinari, a ne procenti.</b> −40% od naduvane cene može biti manje od −10% od poštene.</li>"
                "<li><b>Strpljenje kod skuplje tehnike.</b> Cene televizora, laptopova i bele tehnike menjaju se često; istorija cene pokazuje da li vredi sačekati.</li></ol>"
                + ("<h2>Današnji primeri: veliki procenat, mali (ili nikakav) popust</h2><ul class=\"l\">" + "".join(li(a) for a in ex) + "</ul>" if ex else "")
                + '<p><a class="btn pri" href="/popusti.html">Pogledaj prava sniženja danas</a><a class="btn" href="/top10.html">Top 10 pravih sniženja</a></p>'
                + f"<p class=\"bc\">Ažurirano: {e(upd)}</p>")
        W("sr", "lazni-popusti.html", page("sr", S, "Lažni popusti – kako prepoznati da li je popust stvaran | babl cene",
          f"Danas je kod {_nf(len(bad))} artikala tehnike popust samo na etiketi. Kako da proverite najnižu cenu iz 30 dana, podignute cene pred akciju i cenu u drugim prodavnicama.",
          "lazni-popusti.html", body, [("Lažni popusti", "")], alts=["sr"]))

        # 3. uporedi cene (same model, different shops)
        cmp_ = sorted([a for a in arts if (a.get("xs") or 0) and a.get("xss") and a["xss"] != a["store"] and a["xs"] < a["price"] and a["price"] >= 5000],
                      key=lambda a: -(a["price"] - a["xs"]))
        seen, rows = set(), []
        for a in cmp_:
            k = a["name"].lower()[:60]
            if k in seen: continue
            seen.add(k); rows.append(a)
            if len(rows) >= 40: break
        tr = "".join(f"<tr><td>{li(a).replace('<li>', '<div>').replace('</li>', '</div>')}</td><td>{e(a['store'])}: {_nf(a['price'])} din<br>"
                     f"<b>{e(a['xss'])}: {_nf(a['xs'])} din</b><br>razlika {_nf(a['price'] - a['xs'])} din</td></tr>" for a in rows)
        body = ("<h1>Ista tehnika, različite cene: uporedite prodavnice</h1>"
                f"<p>Isti model televizora, laptopa ili frižidera ne košta isto u svim prodavnicama. Svakog dana poredimo cene u {ns} prodavnica tehnike "
                "u Srbiji i tražimo gde je ista stvar jeftinija. Ispod su današnje najveće razlike za isti model.</p>"
                + (f"<h2>Najveće razlike u ceni danas</h2><table>{tr}</table>" if rows else "")
                + "<h2>Kako porediti cene</h2><p>Na stranici svakog artikla vidite i cenu istog modela u drugoj prodavnici. Proverite i istoriju cene: "
                  "prodavnica koja je danas jeftinija nije uvek i stalno jeftinija.</p>"
                + '<p><a class="btn pri" href="/">Pretraži model</a><a class="btn" href="/istorija-cena-tehnike.html">Istorija cena tehnike</a></p>'
                + f"<p class=\"bc\">Ažurirano: {e(upd)}</p>")
        W("sr", "uporedi-cene.html", page("sr", S, "Uporedite cene tehnike u Srbiji – isti model, različite prodavnice | babl cene",
          f"Gde je isti model jeftiniji? Svakog dana poredimo cene tehnike u {ns} prodavnica: Gigatron, WinWin, Big Bang, Ananas, Tehnomedia i druge.",
          "uporedi-cene.html", body, [("Uporedi cene", "")], alts=["sr"]))
        log(f"guides: 3 landing pages ({len(drops)} drops, {len(ex)} fake examples, {len(rows)} comparisons)")
    except Exception as ex_:
        log(f"guides skipped: {ex_!r}")


def _slug(s, n=70):
    import re, unicodedata
    f = unicodedata.normalize("NFD", str(s or "").lower().replace("đ", "d")).encode("ascii", "ignore").decode()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", f)).strip("-")[:n].strip("-") or "x"


def footer_links():
    return "".join(f' · <a href="/{p}">{html.escape(t)}</a>' for p, t in GUIDES)


def home_block(site, arts, top, real_all, cats, catname, bystore, li, upd, log=print):
    """Plain-HTML summary inserted into the home page (index.html) after the app's <main>.
    The app itself is built in the browser from ~35 MB of data files; this block is what search engines (and anyone
    without JavaScript) can read right away. It is visible to everybody, not hidden."""
    e = lambda s: html.escape(str(s), quote=True)
    try:
        f = site / "index.html"; t = f.read_text(encoding="utf-8")
        if 'id="o-home"' in t or "</main>" not in t: return
        try: from seo import distinct_cats
        except Exception: distinct_cats = lambda ks, _n: list(ks)
        big = distinct_cats(sorted(cats, key=lambda k: -len(cats[k])), catname)[:30]
        blk = ('<section class="wrap" id="o-home" style="margin:40px auto 10px;line-height:1.55">'
               "<h2>Da li je popust na tehnici stvaran?</h2>"
               + '<p><a href="/proveri.html" style="font-weight:700">🔎 Proveri link</a> – nalepite link iz prodavnice i odmah vidite da li je popust stvaran.</p>'
               f"<p>babl cene svakog dana proverava cene oko {_nf(len(arts))} artikala tehnike u {len(bystore)} prodavnica u Srbiji "
               f"({e(', '.join(sorted(bystore)[:8]))} i drugih) i poredi ih sa najnižom cenom iz poslednjih 30 dana. "
               f"Danas pravo sniženje ima {_nf(len(real_all))} artikala. Tehniku ne kupujete svaki dan – zato vredi znati gde je ista stvar stvarno jeftinija.</p>"
               + ("<h3><a href=\"/top10.html\">Top 10 pravih sniženja danas</a></h3><ol style=\"padding-left:20px\">" + "".join(
                   f'<li><a href="/{a["path"]}">{e(a["name"])}</a> – {_nf(a["price"])} din, {e(a["store"])}'
                   + (f' (−{round((1 - a["price"] / a["low30"]) * 100)}% od najniže cene u 30 dana)' if a.get("low30") and a["price"] < a["low30"] else "") + "</li>"
                   for a in top[:10] if a.get("path")) + "</ol>" if top else "")
               + "<h3>Vodiči</h3><p>" + " · ".join(f'<a href="/{p}">{e(x)}</a>' for p, x in GUIDES if p != "proveri.html")   # "Proveri link" is already the first line
               + ' · <a href="/popusti.html">Sva prava sniženja danas</a></p>'
               + "<h3>Kategorije</h3><p>" + " · ".join(f'<a href="/k/{k}.html">{e(catname[k])}</a>' for k in big) + "</p>"
               + "<h3>Prodavnice</h3><p>" + " · ".join(f'<a href="/prodavnica/{_slug(s)}.html">{e(s)}</a>' for s in sorted(bystore)) + "</p>"
               + f'<p style="opacity:.7">Ažurirano: {e(upd)}</p></section>\n')
        n = len(bystore)
        word = "prodavnici" if n % 10 == 1 and n % 100 != 11 else "prodavnice" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "prodavnica"
        t = t.replace("više od 60 prodavnica", f"{n} {word}")                    # the head's description says the real store count
        if 'property="og:image"' not in t:                                      # link preview (Facebook, Viber, WhatsApp): the day's Top 10
            day = str(upd)[:10]
            t = t.replace('<meta property="og:description"', f'<meta property="og:image" content="https://cene.babl.cc/share/top10-square.jpg?d={e(day)}">'
                          '<meta property="og:image:width" content="1080"><meta property="og:image:height" content="1350">'
                          f'<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="https://cene.babl.cc/share/top10-square.jpg?d={e(day)}">'
                          '<meta property="og:description"', 1)
        f.write_text(t.replace("</main>", "</main>\n" + blk, 1), encoding="utf-8")
        log("guides: home text block added")
    except Exception as ex_:
        log(f"home block skipped: {ex_!r}")
