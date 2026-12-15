"""Daily social videos from site/share/daily.json (written by seo.py):
  site/share/deal_day.mp4  – "Pravo sniženje dana": the day's #1 confirmed real cut, in the brand look (BRAND.md)
  site/share/fake_day.mp4  – "Lažni popust dana": the biggest gap between a claimed discount and the real one by our own
                             record, in the dark red look. The shop is not named in the video.
plus deal_day.txt / fake_day.txt (captions). 1080x1920, 30 fps, ~17 s, own synthesized music. Never blocks the deploy."""
import datetime as dt, hashlib, html, json, math, os, shutil, subprocess, sys, tempfile, wave
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import brand

FPS, W, H = 30, 1080, 1920
FONT = os.environ.get("BABL_FONT", "https://cdn.jsdelivr.net/npm/@fontsource/manrope@5.0.20/files/manrope-")
MON = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "avg", "sep", "okt", "nov", "dec"]

def nf(n): return f"{round(n):,}".replace(",", ".")
def dlabel(iso): d = dt.date.fromisoformat(iso); return f"{d.day}. {MON[d.month - 1]}"
def short(name, n=46):
    name = name.split(",")[0].split(" (")[0].strip()
    return name if len(name) <= n else name[:n].rsplit(" ", 1)[0] + "…"

def ffmpeg():
    ff = shutil.which("ffmpeg")
    if ff: return ff
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "imageio-ffmpeg"], check=False)
    import imageio_ffmpeg; return imageio_ffmpeg.get_ffmpeg_exe()

# ------------------------------------------------------------------ looks
# One brand look for the deal series (light, BRAND.md); the fake series keeps its own dark red look.
BRAND = dict(name="babl", vig="0", bg=brand.BG, ink=brand.INK, mut=brand.MUTED, acc=brand.GREEN, hot=brand.RED, card="#FFFFFF",
             line=brand.GREEN, chord=[48, 55, 60, 64], tempo=0.40)
LOOKS = [BRAND]
DEVIL = dict(name="djavo", vig=".35", bg="#0E0405", ink="#fff1ee", mut="#ffb3a8",
             acc="#ff4a3d", hot="#ff4a3d", card="rgba(255,60,50,.12)", line="#ff4a3d", chord=[38, 50, 53, 56], tempo=0.30)

HEAD = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:M;src:url(%(F)slatin-400-normal.woff2);font-weight:400}@font-face{font-family:M;src:url(%(F)slatin-ext-400-normal.woff2);font-weight:400;unicode-range:U+0100-024F}
@font-face{font-family:M;src:url(%(F)slatin-500-normal.woff2);font-weight:500}@font-face{font-family:M;src:url(%(F)slatin-ext-500-normal.woff2);font-weight:500;unicode-range:U+0100-024F}
@font-face{font-family:M;src:url(%(F)slatin-600-normal.woff2);font-weight:600}@font-face{font-family:M;src:url(%(F)slatin-ext-600-normal.woff2);font-weight:600;unicode-range:U+0100-024F}
@font-face{font-family:M;src:url(%(F)slatin-800-normal.woff2);font-weight:800}@font-face{font-family:M;src:url(%(F)slatin-ext-800-normal.woff2);font-weight:800;unicode-range:U+0100-024F}
*{box-sizing:border-box;margin:0;padding:0}html,body{width:1080px;height:1920px;overflow:hidden}
body{font-family:M,sans-serif;background:%(bg)s;color:%(ink)s;position:relative}
.sc{position:absolute;inset:0;opacity:0;display:flex;flex-direction:column;justify-content:center;padding:0 90px}
.k{font-weight:600;font-size:40px;color:%(mut)s}
.h{font-weight:800;font-size:104px;line-height:1.02;letter-spacing:-3px}
.m{font-size:48px;line-height:1.28;color:%(mut)s}
.num{font-weight:800;font-size:200px;letter-spacing:-8px;line-height:1;font-variant-numeric:tabular-nums}
.chip{display:inline-block;font-weight:600;font-size:40px;padding:18px 34px;border-radius:999px;background:%(card)s;border:2px solid rgba(127,127,127,.22)}
.acc{color:%(acc)s}.hot{color:%(hot)s}
#wm{position:absolute;top:110px;left:90px}
#grain{position:absolute;left:0;top:0;width:1080px;height:1920px;pointer-events:none;opacity:.05;mix-blend-mode:overlay}
#vig{position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse at center,rgba(0,0,0,0) 58%%,rgba(0,0,0,%(vig)s) 100%%)}
.pic{width:900px;height:720px;border-radius:44px;background:#fff;display:flex;align-items:center;justify-content:center;overflow:hidden;border:2px solid rgba(19,32,26,.08)}
.pic img{max-width:82%%;max-height:82%%;object-fit:contain}
.stamp{white-space:nowrap;display:inline-flex;flex-direction:column;align-items:flex-start;padding:22px 36px;border-radius:28px;font-weight:800;font-size:54px;line-height:1.05;letter-spacing:-1px}
.stamp small{font-size:32px;font-weight:600;letter-spacing:0;opacity:.85;margin-top:8px}
</style><style>%(lk)s</style></head><body>"""

TAIL = """<div id="wm">""" + brand.LOCKUP + """</div><canvas id="grain" width="540" height="960"></canvas><div id="vig"></div>
<script>
const $=id=>document.getElementById(id);const cl=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const E=x=>{x=cl(x);return 1-Math.pow(1-x,3)};const EI=x=>{x=cl(x);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2};const seg=(t,a,b)=>cl((t-a)/(b-a));
const fmt=n=>Math.round(n).toString().replace(/\\B(?=(\\d{3})+(?!\\d))/g,'.');
let seed=1;const rnd=()=>{seed=(seed*16807)%%2147483647;return seed/2147483647};
function grain(f){f=Math.floor(f/3);seed=f*7919+13;const c=$('grain'),x=c.getContext('2d'),d=x.createImageData(540,960);for(let i=0;i<d.data.length;i+=4){const v=rnd()*255|0;d.data[i]=d.data[i+1]=d.data[i+2]=v;d.data[i+3]=255}x.putImageData(d,0,0)}
function sc(id,t,a,b,z=.05,fin=true){const o=Math.min(fin?seg(t,a,a+.45):(t>=a?1:0),1-seg(t,b-.45,b));const el=$(id);el.style.opacity=o;el.style.transform=`scale(${1+z*seg(t,a,b)})`;return t-a}
%(js)s
render(0,0);
</script></body></html>"""

def head(L, dark=False):
    return HEAD % dict(F=FONT, lk=brand.lockup_css(44, dark), **L)

def chart_svg(hist_pts, line, hot, ink, low=None):
    """hist_pts: [(label, price), ...] -> an SVG line chart 900x520 with id'd parts for animation.
    low: the lowest price of the last 30 days, drawn as a dashed line (the rule we hold shops to)."""
    ps = [p for _, p in hist_pts]; lo, hi = min(ps + ([low] if low else [])), max(ps + ([low] if low else []))
    if hi == lo: hi = lo * 1.05 + 1
    n = len(ps); xs = [20 + i * 860 / max(1, n - 1) for i in range(n)]
    Y = lambda p: 420 - (p - lo) / (hi - lo) * 330
    ys = [Y(p) for p in ps]
    path = "M" + " L".join(f"{x:.0f} {y:.0f}" for x, y in zip(xs, ys))
    pk = max(range(n), key=lambda i: ps[i])
    lowsvg = ""
    if low:
        ly = Y(low)
        lowsvg = (f'<g id="lowg" opacity="0"><line x1="0" y1="{ly:.0f}" x2="900" y2="{ly:.0f}" stroke="{ink}" stroke-opacity=".55" stroke-width="4" stroke-dasharray="14 12"/>'
                  f'<text x="0" y="{ly - 18:.0f}" font-family="M" font-weight="600" font-size="34" fill="{ink}" fill-opacity=".7">najniža u 30 dana: {nf(low)}</text></g>')
    return (f'<svg id="ch" viewBox="0 -40 900 560" width="900" height="560"><line x1="0" y1="470" x2="900" y2="470" stroke="{ink}" stroke-opacity=".15" stroke-width="3"/>{lowsvg}'
            f'<path id="pl" d="{path}" fill="none" stroke="{line}" stroke-width="11" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle id="dotpk" cx="{xs[pk]:.0f}" cy="{ys[pk]:.0f}" r="16" fill="{hot}" opacity="0"/>'
            f'<text id="tpk" x="{min(max(xs[pk], 140), 760):.0f}" y="{ys[pk] - 34:.0f}" text-anchor="middle" font-family="M" font-weight="800" font-size="44" fill="{hot}" opacity="0">{nf(ps[pk])}</text>'
            f'<circle id="dotnow" cx="{xs[-1]:.0f}" cy="{ys[-1]:.0f}" r="20" fill="{line}" stroke="#fff" stroke-width="6" opacity="0"/>'
            f'<text id="tnow" x="{min(xs[-1], 820):.0f}" y="{min(ys[-1] + 70, 515):.0f}" text-anchor="end" font-family="M" font-weight="800" font-size="48" fill="{line}" opacity="0">{nf(ps[-1])}</text></svg>')

def hist_points(item, today):
    out = []
    for d, p in item.get("hist") or []:
        try: m, dd = int(d[:2]), int(d[3:5])
        except Exception: continue
        y = today.year - (1 if m > today.month else 0)
        day = dt.date(y, m, dd)
        if 0 <= (today - day).days <= 40: out.append((day, p))
    out.sort()
    if not out or out[-1][1] != item["price"]: out.append((today, item["price"]))
    return out

def pic(item, size_css=""):
    u = (item.get("img") or "").strip()
    if not u.startswith("http"): return ""
    return f'<div class="pic" style="{size_css}"><img src="{html.escape(u)}" onerror="this.parentNode.style.display=\'none\'"></div>'

# ------------------------------------------------------------------ deal of the day
def deal_html(item, look, today, stats):
    """Brand template: product, price and the stamp are on screen in the first second; then the 30-day line draws itself
    against the dashed 30-day low; then the proof; the logo lockup and the slogan close."""
    L = look; pts = hist_points(item, today); name = short(brand.clean_name(item['name']))
    ref = item.get("low30") or max(p for _, p in pts)  # the lowest price of the last 30 days, the same rule we hold shops to
    cut = max(0, round((1 - item["price"] / ref) * 100)) if ref else 0
    chart = chart_svg([(d.isoformat(), p) for d, p in pts] if len(pts) >= 2 else [("a", ref), ("b", item["price"])], L["line"], L["hot"], L["ink"], low=ref)
    photo = pic(item)
    a_top = "justify-content:flex-start;padding-top:250px" if photo else ""
    body = f"""
<div class="sc" id="a" style="{a_top}">{photo}
<div class="h" id="a1" style="font-size:{60 if photo else 86}px;letter-spacing:-1.5px;margin-top:{48 if photo else 0}px;line-height:1.1">{html.escape(name)}</div>
<div style="margin-top:30px"><div class="num" id="an" style="font-size:{170 if photo else 220}px">{nf(item['price'])}</div><div class="m" style="font-size:40px;margin-top:6px">dinara · {html.escape(item['store'])}</div></div>
<div style="margin-top:40px"><div class="stamp" id="as" style="background:{brand.MINT};color:{brand.GREEN};transform:rotate(-4deg)">{brand.REAL}<small>−{cut}% ispod najniže cene iz 30 dana</small></div></div></div>
<div class="sc" id="b"><div class="k">Cena u poslednjih 30 dana</div><div style="margin-top:40px">{chart}</div>
<div class="m" id="b1" style="margin-top:30px">Danas <b class="acc">{nf(item['price'])} din</b> – ispod najniže cene iz poslednjih 30 dana ({nf(ref)} din).</div></div>
<div class="sc" id="c"><div class="h" id="c1" style="font-size:92px">Proverili smo.<br><span class="acc">Ovo je pravo.</span></div>
<div class="m" id="c2" style="margin-top:50px">Od {nf(stats['n_articles'])} artikala tehnike koje pratimo, samo {nf(stats['n_real'])} danas ima pravo sniženje. Ovo je najveće.</div></div>
<div class="sc" id="d" style="text-align:center;align-items:center"><div id="d1" style="transform-origin:center">{brand.LOCKUP.replace('class="lk"', 'class="lk" style="font-size:110px;gap:28px"')}</div>
<div class="h" id="d2" style="font-size:76px;margin-top:90px;letter-spacing:-2px">{brand.SLOGAN}</div>
<div style="font-weight:600;font-size:52px;margin-top:60px;color:{brand.GREEN}" id="d3">cene.babl.cc</div></div>"""
    js = """const PL=$('pl').getTotalLength();
window.render=function(t,f){grain(f);
let l=sc('a',t,0,5.0,.035,false);$('as').style.opacity=E(seg(l,.35,.6));$('as').style.transform=`rotate(-4deg) scale(${1.35-.35*E(seg(l,.35,.75))})`;
l=sc('b',t,4.7,10.4,.02);$('pl').style.strokeDasharray=PL;$('pl').style.strokeDashoffset=PL*(1-EI(seg(l,.5,3.0)));$('lowg').style.opacity=E(seg(l,.2,.7));
$('dotpk').style.opacity=$('tpk').style.opacity=E(seg(l,1.6,2.0));$('dotnow').style.opacity=$('tnow').style.opacity=E(seg(l,2.9,3.3));$('b1').style.opacity=E(seg(l,3.3,3.9));
l=sc('c',t,10.1,13.6,.03);$('c1').style.transform=`translateY(${(1-E(seg(l,.1,.8)))*50}px)`;$('c2').style.opacity=E(seg(l,.9,1.5));
l=sc('d',t,13.3,17.5,.02);$('d1').style.transform=`scale(${.85+.15*E(seg(l,.1,.8))})`;$('d2').style.opacity=E(seg(l,.7,1.3));$('d3').style.opacity=E(seg(l,1.2,1.8));
$('wm').style.opacity=1-seg(t,13.2,13.6);document.body.style.opacity=1-seg(t,17.1,17.5)};"""
    return head(L) + body + TAIL % dict(js=js), 17.5, ref

# ------------------------------------------------------------------ fake discount of the day (devilish)
def fake_html(item, today):
    """Dark red look. Product, the claimed discount and the "Lažni popust" stamp in the first second; then our price
    history; then claimed vs real; the logo lockup closes. The shop is not named."""
    L = DEVIL; s = item["story"]; claimed = round(item["claimed"] * 100); real = round(s["real"] * 100)
    pts = hist_points(item, today); name = short(brand.clean_name(item['name']))
    chart = chart_svg([(d.isoformat(), p) for d, p in pts], L["line"], "#ffffff", L["ink"])
    photo = pic(item, "height:620px;background:#fff")
    a_top = "justify-content:flex-start;padding-top:250px" if photo else ""
    body = f"""
<div class="sc" id="a" style="{a_top}">{photo}
<div class="h" id="a1" style="font-size:{60 if photo else 86}px;letter-spacing:-1.5px;margin-top:{48 if photo else 0}px;line-height:1.1">{html.escape(name)}</div>
<div style="margin-top:30px">
<div><div class="m" style="font-size:40px">na etiketi</div><div style="position:relative"><div class="num hot" id="an" style="font-size:{170 if photo else 220}px">−{claimed}%</div>
<div id="ax" style="position:absolute;left:-10px;top:48%;height:18px;width:0;background:#fff;transform:rotate(-8deg)"></div></div></div>
<div style="margin-top:40px"><div class="stamp" id="as" style="background:#ff4a3d;color:#fff;transform:rotate(-4deg)">{brand.FAKE}<small>po našoj istoriji cena</small></div></div></div></div>
<div class="sc" id="c"><div class="k">Šta kaže naša istorija cena</div><div style="margin-top:40px">{chart}</div>
<div class="m" id="c1" style="margin-top:26px">Pre {max(1,(today - dt.date.fromisoformat(s['peak_date'])).days)} dana: <b style="color:#fff">{nf(s['peak'])}</b> · danas: <b class="hot">{nf(item['price'])}</b> · „stara” cena na etiketi: <s>{nf(item['old'])}</s></div></div>
<div class="sc" id="d"><div class="k">Pravi popust</div>
<div style="display:flex;gap:60px;align-items:flex-end;margin-top:60px;height:640px">
<div style="flex:1;text-align:center"><div id="bar1" style="height:0;background:#ff4a3d;border-radius:24px 24px 0 0"></div><div class="m" style="margin-top:20px">kažu<br><b style="font-size:72px;color:#fff">−{claimed}%</b></div></div>
<div style="flex:1;text-align:center"><div id="bar2" style="height:0;background:#ffffff;border-radius:24px 24px 0 0"></div><div class="m" style="margin-top:20px">stvarno<br><b style="font-size:72px;color:#fff">{('−' + str(real) + '%') if real else '0 din'}</b></div></div></div></div>
<div class="sc" id="e" style="text-align:center;align-items:center"><div class="h" id="e1" style="font-size:96px">Ne nasedaj<br><span class="hot">na crveno.</span></div>
<div id="e2" style="margin-top:110px">{brand.LOCKUP.replace('class="lk"', 'class="lk" style="font-size:96px;gap:24px"')}</div>
<div class="m" style="font-size:44px;margin-top:40px" id="e3">{brand.SLOGAN} · cene.babl.cc</div></div>"""
    js = """const PL=$('pl').getTotalLength();const C=%d,R=%d;
window.render=function(t,f){grain(f);
let l=sc('a',t,0,5.4,.035,false);$('as').style.opacity=E(seg(l,.35,.6));$('as').style.transform=`rotate(-4deg) scale(${1.35-.35*E(seg(l,.35,.75))})`;$('ax').style.width=(E(seg(l,1.4,1.9))*520)+'px';
l=sc('c',t,5.1,9.8,.02);$('pl').style.strokeDasharray=PL;$('pl').style.strokeDashoffset=PL*(1-EI(seg(l,.2,2.4)));$('dotpk').style.opacity=$('tpk').style.opacity=E(seg(l,1.2,1.6));$('dotnow').style.opacity=$('tnow').style.opacity=E(seg(l,2.3,2.7));$('c1').style.opacity=E(seg(l,2.8,3.4));
l=sc('d',t,9.5,12.9,.02);$('bar1').style.height=(EI(seg(l,.3,1.3))*430)+'px';$('bar2').style.height=(EI(seg(l,1.0,2.0))*430*Math.max(R,1)/Math.max(C,1))+'px';
l=sc('e',t,12.6,16.5,.02);$('e1').style.transform=`translateY(${(1-E(seg(l,.1,.8)))*50}px)`;$('e2').style.opacity=E(seg(l,.8,1.4));$('e3').style.opacity=E(seg(l,1.3,1.9));
$('wm').style.opacity=1-seg(t,12.5,12.9);document.body.style.opacity=1-seg(t,16.1,16.5)};""" % (claimed, real)
    return head(L, dark=True) + body + TAIL % dict(js=js), 16.5

# ------------------------------------------------------------------ music
def music(path, T, look, devil=False, seed=1):
    import numpy as np
    SR = 48000; t = np.arange(int(SR * T)) / SR; out = np.zeros_like(t); rng = np.random.default_rng(seed)
    n = lambda m: 440 * 2 ** ((m - 69) / 12); base = look["chord"]
    prog = [[0, 0, 0, 0], [-4, -4, -3, -4], [3, 3, 4, 3], [-2, -2, -2, -1]] if not devil else [[0, 0, 0, 0], [1, 1, 1, 1], [0, 0, 0, 0], [-1, -1, -1, -1]]
    dur = T / 4
    for k in range(4):
        a = k * dur; b = a + dur + 1.0; m = (t >= a) & (t < b); tt = t[m] - a
        env = np.minimum(1, tt / .8) * np.minimum(1, (b - t[m]) / 1.0)
        for i, (note, d) in enumerate(zip(base, prog[k])):
            f = n(note + d); amp = .11 if i == 0 else .05
            wavef = np.sin(2 * np.pi * f * tt) + (.35 * np.sign(np.sin(2 * np.pi * f * tt)) * .3 if devil else .22 * np.sin(4 * np.pi * f * tt))
            out[m] += amp * env * wavef
    step = look["tempo"]
    for k in range(int(T / step)):
        st = k * step; c = base; f = n(c[(k % 3) + 1] + 12 + prog[min(3, int(st / dur))][1])
        m = (t >= st) & (t < st + 1.0); tt = t[m] - st
        out[m] += (.05 if not devil else .035) * np.exp(-tt * (5 if not devil else 9)) * np.sin(2 * np.pi * f * tt)
        if devil and k % 2 == 0:  # heartbeat kick
            out[m] += .25 * np.exp(-tt * 14) * np.sin(2 * np.pi * (50 + 60 * np.exp(-tt * 30)) * tt)
    for at in ([4.7, 10.1, 13.3] if not devil else [5.1, 9.5, 12.6]):
        m = (t >= at - .5) & (t < at + .3); tt = t[m] - (at - .5)
        nz = np.convolve(rng.standard_normal(m.sum()), np.ones(30) / 30, "same") * 6; out[m] += .12 * nz * np.sin(np.pi * tt / .8) ** 2
    out *= np.minimum(1, t / .8) * np.minimum(1, (T - t) / 1.2); out = out / np.max(np.abs(out)) * .85
    st = np.stack([out, np.roll(out, 240)], 1)
    w = wave.open(str(path), "wb"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((st * 32767).astype("<i2").tobytes()); w.close()

# ------------------------------------------------------------------ render
def render(page_html, T, out_mp4, look, devil, seed):
    from playwright.sync_api import sync_playwright
    ff = ffmpeg(); tmp = Path(tempfile.mkdtemp()); (tmp / "v.html").write_text(page_html, encoding="utf-8")
    cuts = [0]; c = 0
    while c < T: c = min(T, c + 5); cuts.append(c)
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": W, "height": H})
        pg.goto((tmp / "v.html").as_uri(), wait_until="networkidle"); pg.evaluate("document.fonts.ready"); pg.wait_for_timeout(400)
        for s in range(len(cuts) - 1):
            d = tmp / f"s{s}"; d.mkdir()
            for i, fr in enumerate(range(round(cuts[s] * FPS), round(cuts[s + 1] * FPS))):
                pg.evaluate(f"render({fr / FPS},{fr})"); pg.screenshot(path=str(d / f"{i:04d}.jpg"), type="jpeg", quality=92)
            subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", "30", "-i", str(d / "%04d.jpg"), "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                            "-pix_fmt", "yuv420p", "-r", "30", str(tmp / f"s{s}.mp4")], check=True); shutil.rmtree(d)
        b.close()
    (tmp / "l.txt").write_text("\n".join(f"file 's{s}.mp4'" for s in range(len(cuts) - 1)))
    music(tmp / "m.wav", T, look, devil, seed)
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-i", str(tmp / "l.txt"), "-i", str(tmp / "m.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-crf", "23", "-maxrate", "3500k", "-bufsize", "7000k", "-preset", "medium", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(tmp / "o.mp4")], check=True)
    shutil.move(str(tmp / "o.mp4"), out_mp4); shutil.rmtree(tmp, ignore_errors=True)

def cat_label(c):
    return (c or "").split(" · ")[0].replace(".html", "").replace("-", " ").strip().capitalize()

def choose(cands, hist, kind, today, recent_days=30):
    """Pick today's item so the series keeps changing: not an item used in the last `recent_days` days, not yesterday's
    shop, not a category used in the last 5 days. Relaxed step by step when nothing fits. Same pick all day (re-runs)."""
    if not cands: return None
    t = today.isoformat()
    for h in hist:
        if h.get("date") == t and h.get(kind):
            same = [c for c in cands if c["id"] == h[kind]["id"]]
            if same: return same[0]
    past = [h for h in hist if h.get("date") < t and h.get(kind)]
    past.sort(key=lambda h: h["date"], reverse=True)
    ids = {h[kind]["id"] for h in past if (today - dt.date.fromisoformat(h["date"])).days <= recent_days}
    last_store = past[0][kind]["store"] if past else None
    cats = {h[kind]["cat"] for h in past[:5]}
    for test in (lambda c: c["id"] not in ids and c["store"] != last_store and (c.get("cat") or "") not in cats,
                 lambda c: c["id"] not in ids and c["store"] != last_store,
                 lambda c: c["id"] not in ids and (c.get("cat") or "") not in cats,
                 lambda c: c["id"] not in ids, lambda c: True):
        ok = [c for c in cands if test(c)]
        if ok: return ok[0]

def history(share):
    """share/daily_history.json lives only on the published site; read the live copy back (the build starts empty)."""
    try:
        import urllib.request
        return json.loads(urllib.request.urlopen(urllib.request.Request("https://cene.babl.cc/share/daily_history.json", headers={"User-Agent": "babl-build"}), timeout=30).read())
    except Exception:
        try: return json.loads((share / "daily_history.json").read_text(encoding="utf-8"))
        except Exception: return []

def main(site):
    site = Path(site); share = site / "share"
    try: D = json.loads((share / "daily.json").read_text(encoding="utf-8"))
    except Exception as e: print("make_daily: no daily.json", e); return
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "numpy"], check=False)
    today = dt.date.fromisoformat(D["date"]); stats = D
    H = history(share); picked = {"date": today.isoformat()}
    if D.get("deals"):
        # most relatable real cut: price people actually pay (5k–300k), biggest % below the 30-day reference; else the #1 deal
        pool = [x for x in D["deals"] if 5000 <= x["price"] <= 300000 and x.get("low30")] or D["deals"]
        pool.sort(key=lambda x: -(1 - x["price"] / max(x.get("low30") or x["price"], x["price"])))
        it = choose(pool, H, "deal", today, 14); picked["deal"] = {k: it.get(k) or "" for k in ("id", "store", "cat", "name")}
        it["cat_label"] = cat_label(it.get("cat")); look = BRAND
        page_html, T, ref = deal_html(it, look, today, stats)
        try:
            render(page_html, T, share / "deal_day.mp4", look, False, today.toordinal())
            link = f"https://cene.babl.cc/{it['path']}" if it.get("path") else "https://cene.babl.cc/top10.html"
            cut = round((1 - it["price"] / ref) * 100)
            (share / "deal_day.txt").write_text(
                f"✅ Pravo sniženje dana: {short(brand.clean_name(it['name']), 80)} – {nf(it['price'])} din (−{cut}% ispod najniže cene iz poslednjih 30 dana, {nf(ref)} din), {it['store']}.\n\n"
                f"Proverili smo istoriju cene: ovo je zaista ispod najniže cene iz poslednjih 30 dana. Od {nf(D['n_articles'])} artikala tehnike danas, pravo sniženje ima samo {nf(D['n_real'])}.\n\nTehniku ne kupuješ svaki dan – zato vredi znati gde je ista stvar stvarno jeftinija.\n\n"
                f"👉 {link}\n\n#tehnika #pravosnizenje #popusti #akcije #srbija #babl", encoding="utf-8")
            print("make_daily: deal_day ok", look["name"])
        except Exception as e: print("make_daily: deal_day failed", e)
    if D.get("fakes"):
        it = choose(D["fakes"], H, "fake", today, 30); picked["fake"] = {k: it.get(k) or "" for k in ("id", "store", "cat", "name")}
        it["cat_label"] = cat_label(it.get("cat"))
        try:
            page_html, T = fake_html(it, today)
            render(page_html, T, share / "fake_day.mp4", DEVIL, True, today.toordinal() + 7)
            (share / "fake_day.txt").write_text(
                f"😈 Lažni popust dana: {short(brand.clean_name(it['name']), 80)}.\n\nNa etiketi piše −{round(it['claimed'] * 100)}%. "
                f"Po našoj istoriji cena, pre {max(1, (today - dt.date.fromisoformat(it['story']['peak_date'])).days)} dana bio je {nf(it['story']['peak'])} din, danas {nf(it['price'])} din – "
                + (f"pravi popust je −{round(it['story']['real'] * 100)}%.\n\n" if round(it['story']['real'] * 100) else "cena nije pala ni za dinar.\n\n") + f"Ne nasedaj na crveno. Ista tehnika. Manje para. 👉 https://cene.babl.cc\n\n#laznipopust #tehnika #popusti #akcije #srbija #babl", encoding="utf-8")
            print("make_daily: fake_day ok")
        except Exception as e: print("make_daily: fake_day failed", e)
    try:
        H = [h for h in H if h.get("date") != picked["date"]] + [picked]
        (share / "daily_history.json").write_text(json.dumps(sorted(H, key=lambda h: h["date"])[-90:], ensure_ascii=False), encoding="utf-8")
    except Exception as e: print("make_daily: history not saved", e)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
