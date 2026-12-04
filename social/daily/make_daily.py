"""Daily social videos from site/share/daily.json (written by seo.py):
  site/share/deal_day.mp4  – "Pravo sniženje dana": the day's #1 confirmed real cut, in one of 3 looks that rotate by date
  site/share/fake_day.mp4  – "Lažni popust dana": the biggest gap between a claimed discount and the real one by our own
                             record, in the devilish red/black look. The shop is not named in the video.
plus deal_day.txt / fake_day.txt (captions). 1080x1920, 30 fps, ~17 s, own synthesized music. Never blocks the deploy."""
import datetime as dt, hashlib, html, json, math, os, shutil, subprocess, sys, tempfile, wave
from pathlib import Path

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
LOOKS = [  # deal-of-the-day looks, rotated by date
    dict(name="noc", vig=".45", bg="radial-gradient(1200px 900px at 50% 38%,#17331f 0%,#0a120d 55%,#040705 100%)", ink="#f2f5f0", mut="#b9cbbf",
         acc="#7ee2a0", hot="#ff5a4e", card="rgba(255,255,255,.07)", line="#7ee2a0", chord=[45, 57, 60, 64], tempo=0.46),
    dict(name="papir", vig=".12", bg="linear-gradient(160deg,#f6f1e7 0%,#efe6d6 100%)", ink="#1d1a16", mut="#6b6257",
         acc="#2e6b47", hot="#c8361e", card="rgba(0,0,0,.05)", line="#2e6b47", chord=[48, 55, 60, 64], tempo=0.40),
    dict(name="neon", vig=".45", bg="radial-gradient(1100px 1000px at 30% 20%,#13235a 0%,#070b1f 60%,#03040c 100%)", ink="#eef3ff", mut="#9fb0e0",
         acc="#53e6ff", hot="#ff4fd8", card="rgba(120,160,255,.10)", line="#53e6ff", chord=[50, 57, 62, 65], tempo=0.36),
]
DEVIL = dict(name="djavo", vig=".55", bg="radial-gradient(1000px 1000px at 50% 45%,#3a0507 0%,#120203 55%,#000 100%)", ink="#fff1ee", mut="#ffb3a8",
             acc="#ff2a2a", hot="#ff2a2a", card="rgba(255,40,40,.10)", line="#ff2a2a", chord=[38, 50, 53, 56], tempo=0.30)

HEAD = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:M;src:url(%(F)slatin-400-normal.woff2);font-weight:400}@font-face{font-family:M;src:url(%(F)slatin-ext-400-normal.woff2);font-weight:400;unicode-range:U+0100-024F}
@font-face{font-family:M;src:url(%(F)slatin-600-normal.woff2);font-weight:600}@font-face{font-family:M;src:url(%(F)slatin-ext-600-normal.woff2);font-weight:600;unicode-range:U+0100-024F}
@font-face{font-family:M;src:url(%(F)slatin-800-normal.woff2);font-weight:800}@font-face{font-family:M;src:url(%(F)slatin-ext-800-normal.woff2);font-weight:800;unicode-range:U+0100-024F}
*{box-sizing:border-box;margin:0;padding:0}html,body{width:1080px;height:1920px;overflow:hidden}
body{font-family:M,sans-serif;background:%(bg)s;color:%(ink)s;position:relative}
.sc{position:absolute;inset:0;opacity:0;display:flex;flex-direction:column;justify-content:center;padding:0 90px}
.k{font-weight:600;font-size:34px;letter-spacing:9px;text-transform:uppercase;color:%(acc)s}
.h{font-weight:800;font-size:104px;line-height:1.02;letter-spacing:-4px}
.m{font-size:48px;line-height:1.28;color:%(mut)s}
.num{font-weight:800;font-size:230px;letter-spacing:-11px;line-height:1;font-variant-numeric:tabular-nums}
.chip{display:inline-block;font-weight:600;font-size:40px;padding:18px 34px;border-radius:999px;background:%(card)s;border:1px solid rgba(127,127,127,.25)}
.acc{color:%(acc)s}.hot{color:%(hot)s}
#wm{position:absolute;top:110px;left:90px;font-weight:800;font-size:44px;letter-spacing:-1px}#wm b{color:%(acc)s}
#grain{position:absolute;left:0;top:0;width:1080px;height:1920px;pointer-events:none;opacity:.07;mix-blend-mode:overlay}
#vig{position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse at center,rgba(0,0,0,0) 58%%,rgba(0,0,0,%(vig)s) 100%%)}
</style></head><body>"""

TAIL = """<div id="wm">babl <b>cene</b></div><canvas id="grain" width="540" height="960"></canvas><div id="vig"></div>
<script>
const $=id=>document.getElementById(id);const cl=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const E=x=>{x=cl(x);return 1-Math.pow(1-x,3)};const EI=x=>{x=cl(x);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2};const seg=(t,a,b)=>cl((t-a)/(b-a));
const fmt=n=>Math.round(n).toString().replace(/\\B(?=(\\d{3})+(?!\\d))/g,'.');
let seed=1;const rnd=()=>{seed=(seed*16807)%%2147483647;return seed/2147483647};
function grain(f){f=Math.floor(f/3);seed=f*7919+13;const c=$('grain'),x=c.getContext('2d'),d=x.createImageData(540,960);for(let i=0;i<d.data.length;i+=4){const v=rnd()*255|0;d.data[i]=d.data[i+1]=d.data[i+2]=v;d.data[i+3]=255}x.putImageData(d,0,0)}
function sc(id,t,a,b,z=.05){const o=Math.min(seg(t,a,a+.45),1-seg(t,b-.45,b));const el=$(id);el.style.opacity=o;el.style.transform=`scale(${1+z*seg(t,a,b)})`;return t-a}
%(js)s
render(0,0);
</script></body></html>"""

def chart_svg(hist_pts, line, hot, ink):
    """hist_pts: [(label, price), ...] -> an SVG polyline chart 900x520 with id'd parts for animation."""
    ps = [p for _, p in hist_pts]; lo, hi = min(ps), max(ps)
    if hi == lo: hi = lo * 1.05 + 1
    n = len(ps); xs = [20 + i * 860 / max(1, n - 1) for i in range(n)]
    ys = [420 - (p - lo) / (hi - lo) * 330 for p in ps]
    path = "M" + " L".join(f"{x:.0f} {y:.0f}" for x, y in zip(xs, ys))
    pk = max(range(n), key=lambda i: ps[i])
    return (f'<svg id="ch" viewBox="0 0 900 520" width="900" height="520"><line x1="0" y1="470" x2="900" y2="470" stroke="{ink}" stroke-opacity=".2" stroke-width="3"/>'
            f'<path id="pl" d="{path}" fill="none" stroke="{line}" stroke-width="11" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle id="dotpk" cx="{xs[pk]:.0f}" cy="{ys[pk]:.0f}" r="16" fill="{hot}" opacity="0"/>'
            f'<text id="tpk" x="{min(max(xs[pk], 140), 760):.0f}" y="{ys[pk] - 34:.0f}" text-anchor="middle" font-family="M" font-weight="800" font-size="44" fill="{hot}" opacity="0">{nf(ps[pk])}</text>'
            f'<circle id="dotnow" cx="{xs[-1]:.0f}" cy="{ys[-1]:.0f}" r="18" fill="{line}" opacity="0"/>'
            f'<text id="tnow" x="{min(xs[-1], 820):.0f}" y="{min(ys[-1] + 66, 520):.0f}" text-anchor="end" font-family="M" font-weight="800" font-size="44" fill="{ink}" opacity="0">{nf(ps[-1])}</text></svg>')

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

# ------------------------------------------------------------------ deal of the day
def deal_html(item, look, today, stats):
    L = look; pts = hist_points(item, today)
    peak_d, peak = max(pts, key=lambda z: z[1]) if pts else (today, item["low30"] or item["price"])
    ref = item.get("low30") or peak      # always compare with the lowest price of the last 30 days, the same rule we hold shops to
    cut = max(0, round((1 - item["price"] / ref) * 100)) if ref else 0
    chart = chart_svg([(d.isoformat(), p) for d, p in pts] if len(pts) >= 2 else [("a", ref), ("b", item["price"])], L["line"], L["hot"], L["ink"])
    body = f"""
<div class="sc" id="a"><div class="k" id="a1">{html.escape(dlabel(today.isoformat()))} · pravo sniženje dana</div>
<div class="h" id="a2" style="margin-top:34px">Danas je<br><span class="acc">zaista jeftinije.</span></div>
<div class="m" id="a3" style="margin-top:40px">Od {nf(stats['n_articles'])} artikala tehnike koje pratimo, samo {nf(stats['n_real'])} ima pravo sniženje. Ovo je najveće.</div></div>
<div class="sc" id="b"><div class="k">{html.escape(item.get('cat_label') or '')}</div>
<div class="h" id="b1" style="font-size:86px;margin-top:24px">{html.escape(short(item['name']))}</div>
<div class="num" id="bn" style="margin-top:60px">0</div><div class="m" style="margin-top:10px">dinara danas</div>
<div style="margin-top:50px"><span class="chip" id="bc">−{cut}% <span style="opacity:.7">ispod najniže iz 30 dana</span></span></div></div>
<div class="sc" id="c"><div class="k">cena u poslednjih 30 dana</div><div style="margin-top:50px">{chart}</div>
<div class="m" id="c1" style="margin-top:30px">Najviša: <b class="hot">{nf(peak)}</b> ({html.escape(dlabel(peak_d.isoformat()))}) → danas <b class="acc">{nf(item['price'])}</b></div></div>
<div class="sc" id="d" style="text-align:center;align-items:center"><div class="h" id="d1" style="font-size:92px">Proverili smo.<br><span class="acc">Ovo je stvarno.</span></div>
<div style="margin-top:60px"><span class="chip" id="d2">{html.escape(item['store'])}</span></div>
<div style="font-weight:800;font-size:96px;margin-top:110px;letter-spacing:-3px" id="d3">cene.babl.cc</div>
<div class="m" style="font-size:40px;margin-top:16px" id="d4">Ista tehnika. Manje para. · svaki dan</div></div>"""
    js = """const PL=$('pl').getTotalLength();const PRICE=%d, REF=%d;
window.render=function(t,f){grain(f);
let l=sc('a',t,0,3.9,.06);$('a2').style.transform=`translateY(${(1-E(seg(l,.2,1.1)))*60}px)`;$('a3').style.opacity=E(seg(l,1.2,1.9));
l=sc('b',t,3.6,8.4,.04);$('b1').style.opacity=E(seg(l,.2,.9));$('bn').textContent=fmt(REF+(PRICE-REF)*EI(seg(l,.6,2.8)));$('bc').style.opacity=E(seg(l,2.8,3.4));$('bc').style.transform=`scale(${1.3-.3*E(seg(l,2.8,3.3))})`;
l=sc('c',t,8.1,13.0,.03);$('pl').style.strokeDasharray=PL;$('pl').style.strokeDashoffset=PL*(1-EI(seg(l,.3,2.6)));
$('dotpk').style.opacity=$('tpk').style.opacity=E(seg(l,1.4,1.8));$('dotnow').style.opacity=$('tnow').style.opacity=E(seg(l,2.5,2.9));$('c1').style.opacity=E(seg(l,3.0,3.6));
l=sc('d',t,12.7,17.5,.04);$('d1').style.transform=`translateY(${(1-E(seg(l,.1,.9)))*50}px)`;$('d2').style.opacity=E(seg(l,.8,1.3));$('d3').style.opacity=E(seg(l,1.4,2.0));$('d4').style.opacity=E(seg(l,1.9,2.5));
$('wm').style.opacity=1-seg(t,12.6,13.1);document.body.style.opacity=1-seg(t,17.0,17.5)};""" % (item["price"], ref)
    return HEAD % dict(F=FONT, **L) + body + TAIL % dict(js=js), 17.5, ref

# ------------------------------------------------------------------ fake discount of the day (devilish)
def fake_html(item, today):
    L = DEVIL; s = item["story"]; claimed = round(item["claimed"] * 100); real = round(s["real"] * 100)
    pts = hist_points(item, today)
    chart = chart_svg([(d.isoformat(), p) for d, p in pts], L["line"], "#ffffff", L["ink"])
    body = f"""
<style>.glitch{{position:relative}}.sh{{position:absolute;left:0;top:0;opacity:.75;mix-blend-mode:screen}}</style>
<div class="sc" id="a" style="text-align:center;align-items:center"><div style="font-size:190px" id="a0">😈</div>
<div class="h glitch" id="a1" style="font-size:112px;margin-top:30px">LAŽNI<br>POPUST<br><span class="hot">DANA</span></div>
<div class="m" id="a2" style="margin-top:40px">Etiketa kaže jedno. Istorija cene – drugo.</div></div>
<div class="sc" id="b"><div class="k">{html.escape(item.get('cat_label') or 'danas na akciji')}</div>
<div class="h" style="font-size:80px;margin-top:22px" id="b1">{html.escape(short(item['name']))}</div>
<div style="position:relative;margin-top:70px;height:300px"><div class="num hot" id="bc" style="font-size:300px;text-shadow:0 0 70px rgba(255,40,40,.7)">−{claimed}%</div>
<div id="bx" style="position:absolute;left:-20px;top:150px;height:22px;width:0;background:#fff;transform:rotate(-8deg);box-shadow:0 0 30px #fff"></div></div>
<div class="m" id="b2" style="margin-top:30px">piše na etiketi. „Stara” cena: <s>{nf(item['old'])}</s></div></div>
<div class="sc" id="c"><div class="k">šta kaže naša istorija cena</div><div style="margin-top:40px">{chart}</div>
<div class="m" id="c1" style="margin-top:26px">Pre {max(1,(today - dt.date.fromisoformat(s['peak_date'])).days)} dana: <b style="color:#fff">{nf(s['peak'])}</b> · danas: <b class="hot">{nf(item['price'])}</b></div></div>
<div class="sc" id="d"><div class="k">pravi popust</div>
<div style="display:flex;gap:60px;align-items:flex-end;margin-top:60px;height:640px">
<div style="flex:1;text-align:center"><div id="bar1" style="height:0;background:#ff2a2a;border-radius:24px 24px 0 0;box-shadow:0 0 60px rgba(255,40,40,.6)"></div><div class="m" style="margin-top:20px">kažu<br><b style="font-size:72px;color:#fff">−{claimed}%</b></div></div>
<div style="flex:1;text-align:center"><div id="bar2" style="height:0;background:#ffffff;border-radius:24px 24px 0 0"></div><div class="m" style="margin-top:20px">stvarno<br><b style="font-size:72px;color:#fff">{('−' + str(real) + '%') if real else '0 din'}</b></div></div></div></div>
<div class="sc" id="e" style="text-align:center;align-items:center"><div class="h" id="e1" style="font-size:96px">Ne nasedaj<br><span class="hot">na crveno.</span> 😈</div>
<div style="font-weight:800;font-size:96px;margin-top:120px;letter-spacing:-3px" id="e2">cene.babl.cc</div>
<div class="m" style="font-size:40px;margin-top:16px" id="e3">Ista tehnika – proveri gde je stvarno jeftinija</div></div>"""
    js = """const PL=$('pl').getTotalLength();const C=%d,R=%d;
const glitch=(el,t,amt)=>{const g=(Math.sin(t*93.1)*Math.sin(t*41.7))>0.55?amt:0;el.style.transform=`translate(${g*(rnd()-.5)*40}px,${g*(rnd()-.5)*14}px) skewX(${g*(rnd()-.5)*12}deg)`;el.style.textShadow=g?`${8*g}px 0 #ff0040,${-8*g}px 0 #00e5ff`:'0 0 40px rgba(255,40,40,.5)'};
window.render=function(t,f){grain(f);document.body.style.filter=`brightness(${1-.25*((Math.sin(t*37)>0.93)?1:0)})`;
let l=sc('a',t,0,3.9,.08);$('a0').style.transform=`scale(${.4+.6*E(seg(l,.1,.7))}) rotate(${Math.sin(l*6)*6}deg)`;glitch($('a1'),t,1);$('a2').style.opacity=E(seg(l,1.6,2.3));
l=sc('b',t,3.6,8.6,.05);$('b1').style.opacity=E(seg(l,.1,.7));const st=seg(l,.6,1.0);$('bc').style.transform=`scale(${st>0?2-1*E(st):2}) rotate(${-4*(1-E(st))}deg)`;$('bc').style.opacity=st>0?1:0;
$('bx').style.width=(E(seg(l,2.4,2.9))*740)+'px';$('b2').style.opacity=E(seg(l,1.4,2.0));
l=sc('c',t,8.3,12.8,.03);$('pl').style.strokeDasharray=PL;$('pl').style.strokeDashoffset=PL*(1-EI(seg(l,.2,2.4)));$('dotpk').style.opacity=$('tpk').style.opacity=E(seg(l,1.2,1.6));$('dotnow').style.opacity=$('tnow').style.opacity=E(seg(l,2.3,2.7));$('c1').style.opacity=E(seg(l,2.8,3.4));
l=sc('d',t,12.5,15.9,.03);$('bar1').style.height=(EI(seg(l,.3,1.3))*560*C/Math.max(C,1))+'px';$('bar2').style.height=(EI(seg(l,1.0,2.0))*560*Math.max(R,1)/Math.max(C,1))+'px';
l=sc('e',t,15.6,19.5,.04);glitch($('e1'),t+1.3,.6);$('e2').style.opacity=E(seg(l,.8,1.4));$('e3').style.opacity=E(seg(l,1.3,1.9));
$('wm').style.opacity=1-seg(t,15.5,16);document.body.style.opacity=1-seg(t,19.0,19.5)};""" % (claimed, real)
    return HEAD % dict(F=FONT, **L) + body + TAIL % dict(js=js), 19.5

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
    for at in ([3.6, 8.1, 12.7] if not devil else [3.6, 8.3, 12.5, 15.6]):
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
        it["cat_label"] = cat_label(it.get("cat")); look = LOOKS[today.toordinal() % len(LOOKS)]
        page_html, T, ref = deal_html(it, look, today, stats)
        try:
            render(page_html, T, share / "deal_day.mp4", look, False, today.toordinal())
            link = f"https://cene.babl.cc/{it['path']}" if it.get("path") else "https://cene.babl.cc/top10.html"
            cut = round((1 - it["price"] / ref) * 100)
            (share / "deal_day.txt").write_text(
                f"✅ Pravo sniženje dana: {short(it['name'], 80)} – {nf(it['price'])} din (−{cut}% ispod najniže cene iz poslednjih 30 dana, {nf(ref)} din), {it['store']}.\n\n"
                f"Proverili smo istoriju cene: ovo je zaista ispod najniže cene iz poslednjih 30 dana. Od {nf(D['n_articles'])} artikala tehnike danas, pravo sniženje ima samo {nf(D['n_real'])}.\n\nTehniku ne kupuješ svaki dan – zato vredi znati gde je ista stvar stvarno jeftinija.\n\n"
                f"👉 {link}\n\n#tehnika #popusti #akcije #srbija #pravipopust #babl", encoding="utf-8")
            print("make_daily: deal_day ok", look["name"])
        except Exception as e: print("make_daily: deal_day failed", e)
    if D.get("fakes"):
        it = choose(D["fakes"], H, "fake", today, 30); picked["fake"] = {k: it.get(k) or "" for k in ("id", "store", "cat", "name")}
        it["cat_label"] = cat_label(it.get("cat"))
        try:
            page_html, T = fake_html(it, today)
            render(page_html, T, share / "fake_day.mp4", DEVIL, True, today.toordinal() + 7)
            (share / "fake_day.txt").write_text(
                f"😈 Lažni popust dana: {short(it['name'], 80)}.\n\nNa etiketi piše −{round(it['claimed'] * 100)}%. "
                f"Po našoj istoriji cena, pre {max(1, (today - dt.date.fromisoformat(it['story']['peak_date'])).days)} dana bio je {nf(it['story']['peak'])} din, danas {nf(it['price'])} din – "
                + (f"pravi popust je −{round(it['story']['real'] * 100)}%.\n\n" if round(it['story']['real'] * 100) else "cena nije pala ni za dinar.\n\n") + f"Ne nasedaj na crveno. Ista tehnika – proveri gde je stvarno jeftinija: 👉 https://cene.babl.cc\n\n#laznipopust #tehnika #popusti #akcije #srbija #babl", encoding="utf-8")
            print("make_daily: fake_day ok")
        except Exception as e: print("make_daily: fake_day failed", e)
    try:
        H = [h for h in H if h.get("date") != picked["date"]] + [picked]
        (share / "daily_history.json").write_text(json.dumps(sorted(H, key=lambda h: h["date"])[-90:], ensure_ascii=False), encoding="utf-8")
    except Exception as e: print("make_daily: history not saved", e)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
