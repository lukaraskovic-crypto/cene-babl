"""
Daily share images of the Top 10 real reductions (no AI involved), rendered after every website build.

    python share_top10.py site

Reads site/top10.json (written by seo.py) and the date in site/data.js, and writes into site/share/:
  top10-story.png            1080x1920 (Instagram / Viber story; text kept out of the top 250 px and bottom 300 px)
  top10-story.jpg            same story as JPEG (the Instagram API only takes JPEG)
  stories/<id>.jpg           fixed highlight stories from social/stories.html (Top 10, Zakon, Jezici, Pristupačnost)
  top10-story-YYYY-MM-DD.png dated copy of the story
  top10-square.png           1080x1350 (feed / LinkedIn)
  quiz-story.jpg             one question of the day's quiz (1080x1920), for the daily story
  caption.txt                ready-to-paste Serbian caption with the top 3 and the link
  posted.txt                 date of the last Telegram post (see below)
Published at https://cene.babl.cc/share/... with the rest of the site. Empty or missing top10.json: exits 0, no images.

Telegram (optional): with env TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID the story is sent once per data date (sendPhoto).
De-duplication: the live site's https://cene.babl.cc/share/posted.txt holds the last posted date. If it equals today's
data date, nothing is sent; otherwise the photo is sent and the new date is written to site/share/posted.txt, which the
deploy publishes. Every run copies the live value forward, so refresh runs keep the marker. If the live file cannot be
read (network error, not a 404), nothing is posted and today's date is written, so a hiccup never causes a double post
(at worst one day is skipped). The dated story copy is only kept for the current day (the site is rebuilt every run).
"""
import datetime as dt, html, json, os, re, shutil, sys, urllib.error, urllib.request, uuid
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import brand
from pathlib import Path

SITE_URL = (os.environ.get("SITE_URL") or "https://cene.babl.cc").rstrip("/")
LINK = "https://cene.babl.cc/top10.html?utm_source=social&utm_campaign=top10"
MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "avg", "sep", "okt", "nov", "dec"]
FOOT = "Poređenje objavljenih cena. Proverite cenu kod prodavca."


def nf(n):  # 12345 -> 12.345
    return f"{round(n):,}".replace(",", ".")


def short(name, n=45):
    name = re.sub(r"\s+", " ", str(name)).strip()
    if len(name) <= n: return name
    cut = name[:n + 1].rsplit(" ", 1)[0] if " " in name[:n + 1] else name[:n]
    return cut.rstrip(" ,;-–/(") + "…"


def pct(a):
    return round((1 - a["price"] / a["low30"]) * 100) if a.get("low30") and a["low30"] > a["price"] else 0


def data_date(site):
    try:
        m = re.search(r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})', (site / "data.js").read_text(encoding="utf-8")[:4000])
        if m: return dt.date.fromisoformat(m.group(1))
    except Exception:
        pass
    return dt.date.today()


CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:%(W)dpx;height:%(H)dpx;background:#F6F7F3;color:#13201A;font-family:Manrope,system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums}
.safe{position:absolute;left:72px;right:72px;top:%(T)dpx;bottom:%(B)dpx;display:flex;flex-direction:column}
h1{font-weight:800;font-size:%(h1)dpx;line-height:1.1;letter-spacing:-.025em;margin:%(h1m)dpx 0 %(gap)dpx}
.list{display:flex;flex-direction:column;gap:%(gap)dpx;flex:1;min-height:0}
.it{background:#fff;border-radius:24px;padding:%(pad)dpx 26px;display:flex;align-items:center;gap:24px;flex:1;min-height:0}
.ph{flex:none;width:%(phw)dpx;height:%(phw)dpx;border-radius:16px;background:#fff center/contain no-repeat}
.n{flex:none;width:%(nw)dpx;height:%(nw)dpx;border-radius:50%%;background:#E3F3EA;color:#1F6B45;font-weight:800;font-size:%(nf)dpx;display:flex;align-items:center;justify-content:center}
.mid{flex:1;min-width:0}
.nm{font-weight:700;font-size:%(nm)dpx;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.st{color:#5B6B62;font-weight:600;font-size:%(st)dpx;line-height:1.1;margin-bottom:6px}
.pr{margin-top:8px;font-size:%(st)dpx;line-height:1.2;color:#5B6B62;font-weight:600;white-space:nowrap}
.pr b{color:#13201A;font-weight:800;font-size:%(pr)dpx;margin-right:14px;letter-spacing:-.02em}
.pr s{text-decoration-thickness:3px}
.stamp{flex:none;background:#CDEBD9;color:#1F6B45;border-radius:18px;padding:12px 18px;text-align:center;white-space:nowrap}
.stamp b{display:block;font-weight:800;font-size:%(pc)dpx;line-height:1.05;letter-spacing:-.02em}.stamp span{display:block;font-weight:700;font-size:%(sp)dpx;margin-top:4px}
.ft{margin-top:%(gap)dpx;font-size:%(ft)dpx;color:#5B6B62;font-weight:600;line-height:1.4}.ft span{display:block}.ft span+span{font-size:.85em;font-weight:500}
.ft b{color:#1F6B45;font-weight:800}
""" + brand.lockup_css(46)


def page(items, day, W, H, top, bottom, sz):
    def row(i, a):
        im = a.get("img") or ""
        lead = f'<div class="ph" style="background-image:url(\'{html.escape(im)}\')"></div>' if im else f'<div class="n">{i}</div>'
        return (f'<div class="it">{lead}<div class="mid"><div class="st">{html.escape(a["store"])}</div>'
                f'<div class="nm">{html.escape(short(brand.clean_name(a["name"])))}</div>'
                f'<div class="pr"><b>{nf(a["price"])} din</b>umesto <s>{nf(a["low30"])}</s></div></div>'
                f'<div class="stamp"><b>−{nf(a["low30"] - a["price"])}</b><span>din · −{pct(a)}%</span></div></div>')
    rows = "".join(row(i, a) for i, a in enumerate(items, 1))
    css = CSS % dict(W=W, H=H, T=top, B=bottom, **sz)
    return (f'<!doctype html><html lang="sr"><head><meta charset="utf-8">'
            f'<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&display=block" rel="stylesheet">'
            f'<style>{css}</style></head><body><div class="safe">{brand.LOCKUP}'
            f'<h1>{len(items)} pravih sniženja danas – {day.day}. {MON[day.month - 1]}</h1>'
            f'<div class="list">{rows}</div>'
            f'<div class="ft"><span><b>cene.babl.cc</b> · {brand.SLOGAN}</span><span>{FOOT}</span></div></div></body></html>')


def render(out_png, doc, W, H):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            try: pg.set_content(doc, wait_until="networkidle", timeout=20000)
            except Exception: pg.set_content(doc, wait_until="load", timeout=20000)   # fonts unreachable: system font
            pg.evaluate("document.fonts.ready.then(()=>1)")
            over = pg.evaluate("""() => [...document.querySelectorAll('.safe,.list,.it,.mid,h1,.ft')].filter(e => e.scrollHeight > e.clientHeight + 2 || e.scrollWidth > e.clientWidth + 2).length""")
            if over: print(f"share_top10: warning, {over} element(s) overflow in {out_png.name}")
            kw = dict(type="jpeg", quality=88) if out_png.suffix == ".jpg" else {}
            pg.screenshot(path=str(out_png), clip={"x": 0, "y": 0, "width": W, "height": H}, **kw)
        finally:
            b.close()


def quiz_page(q, W=1080, H=1920):
    """One question of the day's quiz as a story. The shop is not named; the answer is on the website."""
    css = CSS % dict(W=W, H=H, T=250, B=300, h1=84, h1m=70, gap=40, pad=18, nw=68, nf=34, phw=150, nm=34, st=25, pr=44, pc=40, sp=22, ft=34)
    css += """.q{background:#fff;border-radius:24px;padding:52px 48px}.q .nm{font-size:46px;-webkit-line-clamp:3;line-height:1.2}
.q s{display:block;margin-top:44px;font-size:48px;color:#5B6B62;font-weight:600}.q .p{display:flex;align-items:baseline;gap:28px;font-weight:800;font-size:124px;letter-spacing:-.045em;line-height:1.15;white-space:nowrap}
.q .p small{font-size:42px;letter-spacing:0;margin-left:-14px}.q .p i{font-style:normal;font-size:58px;letter-spacing:-.02em;color:#B3261E}
.yn{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin-top:36px}.yn div{border-radius:24px;padding:44px 10px;text-align:center;font-weight:800;font-size:40px;background:#CDEBD9;color:#1F6B45}.yn div+div{background:#FBEAE8;color:#B3261E}.ft{margin-top:auto}"""
    return (f'<!doctype html><html lang="sr"><head><meta charset="utf-8"><link href="https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&display=block" rel="stylesheet">'
            f'<style>{css}</style></head><body><div class="safe">{brand.LOCKUP}<h1>Pravi popust ili ne?</h1>'
            f'<div class="q"><div class="nm">{html.escape(short(brand.clean_name(q["n"]), 80))}</div><s>{nf(q["o"])} din</s><div class="p"><span>{nf(q["p"])}</span><small>din</small><i>−{round((1 - q["p"] / q["o"]) * 100)}%</i></div></div>'
            '<div class="yn"><div>Stvarno sniženje</div><div>Nije sniženje</div></div>'
            '<div class="ft"><span>Odgovor i još četiri pitanja: <b>cene.babl.cc</b></span><span>Link je u opisu profila. Nova petorka svakog dana.</span></div></div></body></html>')


def quiz_story(site):
    """share/quiz-story.jpg from the quiz in data.js (pw_site.quiz); no quiz today: no file, so nothing is posted."""
    try:
        m = re.match(r"window\.DATA=(\{.*\});window\.DATA\.rows=\[\];$", (site / "data.js").read_text(encoding="utf-8").strip(), re.S)
        qz = json.loads(m.group(1)).get("quiz") or {}
        if not qz.get("q"): print("share_top10: no quiz today"); return
        q = min(qz["q"], key=lambda x: len(x["n"]))          # the shortest name reads best in a story
        (site / "share").mkdir(parents=True, exist_ok=True)
        render(site / "share" / "quiz-story.jpg", quiz_page(q), 1080, 1920); print("share_top10: wrote quiz-story.jpg")
    except Exception as e: print(f"share_top10: quiz story failed: {type(e).__name__}: {e}")


def stories(share):
    """Fixed Instagram highlight stories from social/stories.html (one 1080x1920 div.s per story) -> share/stories/<id>.jpg.
    JPEG because the Instagram API only accepts JPEG; the files are public, so a posting tool can use their URLs."""
    src = Path(__file__).resolve().parent / "social" / "stories.html"
    if not src.exists(): return
    out = share / "stories"; out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                pg = b.new_page(viewport={"width": 1100, "height": 2000}, device_scale_factor=1)
                try: pg.set_content(src.read_text(encoding="utf-8"), wait_until="networkidle", timeout=30000)
                except Exception: pg.set_content(src.read_text(encoding="utf-8"), wait_until="load", timeout=20000)
                pg.evaluate("document.fonts.ready.then(()=>1)")
                ids = pg.evaluate("() => [...document.querySelectorAll('div.s[id]')].map(e => e.id)")
                for i in ids:
                    pg.locator("#" + i).screenshot(path=str(out / f"{i}.jpg"), type="jpeg", quality=88)
                print(f"share_top10: wrote {len(ids)} highlight stories to {out}")
            finally:
                b.close()
    except Exception as e:
        print(f"share_top10: stories failed: {type(e).__name__}: {e}")


def caption(top, day):
    lines = [f"🔥 Prava sniženja tehnike danas – {day.day}. {MON[day.month - 1]}"]
    for i, a in enumerate(top[:3], 1):
        lines.append(f"{i}. {short(brand.clean_name(a['name']))} – {nf(a['price'])} din umesto {nf(a['low30'])} (−{nf(a['low30'] - a['price'])} din, {a['store']})")
    lines += ["", f"Proverili smo: svaka cena je ispod najniže cene iz poslednjih 30 dana. {brand.SLOGAN}", f"Svih 10: {LINK}", FOOT, "", "#tehnika #pravosnizenje #popusti #akcije #srbija #babl"]
    return "\n".join(lines) + "\n"


def live_posted():
    """Last posted date from the live site: '' when the file does not exist yet, None when it cannot be read."""
    try:
        with urllib.request.urlopen(f"{SITE_URL}/share/posted.txt?t={uuid.uuid4().hex[:8]}", timeout=15) as r:
            return r.read().decode("utf-8", "replace").strip()[:10]
    except urllib.error.HTTPError as e:
        return "" if e.code == 404 else None
    except Exception:
        return None


def telegram(share, png, cap, day):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not chat: return   # secrets not set: skip silently
    last = live_posted()
    if last: (share / "posted.txt").write_text(last + "\n", encoding="utf-8")   # carry the marker forward
    if last is None:   # unknown: skip, and mark today so the next run cannot double-post after a lost marker
        (share / "posted.txt").write_text(day.isoformat() + "\n", encoding="utf-8")
        print("share_top10: live posted.txt unreadable – not posting to Telegram this run"); return
    if last == day.isoformat(): print("share_top10: already posted to Telegram today"); return
    if png is None: return   # images failed: nothing to post (marker already carried forward)
    b = uuid.uuid4().hex
    parts = []
    for k, v in (("chat_id", chat), ("caption", cap[:1024])):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="top10.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                 + png.read_bytes() + b"\r\n")
    body = b"".join(parts) + f"--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            ok = json.loads(r.read()).get("ok")
    except urllib.error.HTTPError as e:   # never print the URL (it contains the token)
        print(f"share_top10: Telegram refused the post (HTTP {e.code}): {e.read()[:300].decode('utf-8', 'replace')}"); return
    except Exception as e:
        print(f"share_top10: Telegram post failed ({type(e).__name__})"); return
    if ok:
        (share / "posted.txt").write_text(day.isoformat() + "\n", encoding="utf-8")
        print("share_top10: posted to Telegram")


def main():
    site = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
    stories(site / "share")
    quiz_story(site)
    try: top = json.loads((site / "top10.json").read_text(encoding="utf-8"))
    except Exception: top = []
    top = [a for a in top if a.get("price") and a.get("low30") and a["low30"] > a["price"]]
    if not top:
        print("share_top10: no top10.json data – no images"); return
    day = data_date(site)
    share = site / "share"; share.mkdir(parents=True, exist_ok=True)
    story = share / "top10-story.png"
    cap = caption(top, day)
    (share / "caption.txt").write_text(cap, encoding="utf-8")
    try:
        render(story, page(top[:5], day, 1080, 1920, 250, 300,
                           dict(h1=60, h1m=34, gap=22, pad=18, nw=68, nf=34, phw=150, nm=34, st=25, pr=44, pc=40, sp=22, ft=24)), 1080, 1920)
        shutil.copy(story, share / f"top10-story-{day.isoformat()}.png")
        render(share / "top10-story.jpg", page(top[:5], day, 1080, 1920, 250, 300,
                                               dict(h1=60, h1m=34, gap=22, pad=18, nw=68, nf=34, phw=150, nm=34, st=25, pr=44, pc=40, sp=22, ft=24)), 1080, 1920)
        render(share / "top10-square.png", page(top[:5], day, 1080, 1350, 64, 56,
                                                dict(h1=54, h1m=26, gap=16, pad=14, nw=60, nf=30, phw=128, nm=31, st=23, pr=38, pc=34, sp=20, ft=22)), 1080, 1350)
        render(share / "top10-square.jpg", page(top[:5], day, 1080, 1350, 64, 56,      # feed post as JPEG (Instagram API)
                                                dict(h1=54, h1m=26, gap=16, pad=14, nw=60, nf=30, phw=128, nm=31, st=23, pr=38, pc=34, sp=20, ft=22)), 1080, 1350)
        print(f"share_top10: wrote {share}/top10-story.png, top10-square.png, caption.txt ({day})")
    except Exception as e:
        print(f"share_top10: rendering failed: {type(e).__name__}: {e}")
        story = None
    telegram(share, story, cap, day)
    if story is None: sys.exit(1)


if __name__ == "__main__":
    main()
