"""Renders social/film/film.html (a 37 s animated story about babl cene, 1080x1920, 30 fps) with a synthesized music bed
into site/share/babl_prica.mp4. Re-uses the published copy when film.html and this script are unchanged (checked by hash),
so the 3-minute render only runs after an edit. Never blocks the deploy."""
import hashlib, os, shutil, subprocess, sys, tempfile, urllib.request, wave
from pathlib import Path

HERE = Path(__file__).parent
CUTS = [0, 4.2, 10, 13.8, 17.8, 22.8, 27.4, 32, 37]; FPS = 30
URL = (os.environ.get("SITE_URL") or "https://cene.babl.cc").rstrip("/") + "/share/"

def ffmpeg():
    ff = shutil.which("ffmpeg")
    if ff: return ff
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "imageio-ffmpeg"], check=False)
    import imageio_ffmpeg; return imageio_ffmpeg.get_ffmpeg_exe()

def music(path):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "numpy"], check=False)
    import numpy as np
    SR = 48000; T = 37; t = np.arange(int(SR * T)) / SR; out = np.zeros_like(t)
    n = lambda m: 440 * 2 ** ((m - 69) / 12)
    chords = [[45, 57, 60, 64], [41, 53, 57, 60], [48, 55, 60, 64], [43, 55, 59, 62]]
    dur = 37 / 8
    for k in range(8):
        c = chords[k % 4]; a = k * dur; b = a + dur + 1.2
        m = (t >= a) & (t < b); tt = t[m] - a
        env = np.minimum(1, tt / 1.2) * np.minimum(1, (b - t[m]) / 1.2)
        for i, note in enumerate(c):
            f = n(note); amp = .10 if i == 0 else .055
            for det in (-0.12, 0.12):
                out[m] += amp * env * (np.sin(2 * np.pi * f * (1 + det / 100) * tt) + .25 * np.sin(2 * np.pi * 2 * f * tt))
    rng = np.random.default_rng(1)
    for k in range(int((37 - 13.8) / 0.46)):
        st = 13.8 + k * 0.46; c = chords[int(st / dur) % 4]; f = n(c[(k % 3) + 1] + 12)
        m = (t >= st) & (t < st + 1.2); tt = t[m] - st
        out[m] += .045 * np.exp(-tt * 5) * np.sin(2 * np.pi * f * tt)
    def boom(at, g):
        m = (t >= at) & (t < at + 2.5); tt = t[m] - at
        out[m] += g * np.exp(-tt * 3) * np.sin(2 * np.pi * (55 + 40 * np.exp(-tt * 12)) * tt)
    def whoosh(at, g=.12):
        m = (t >= at - .6) & (t < at + .4); tt = t[m] - (at - .6); nz = rng.standard_normal(m.sum())
        nz = np.convolve(nz, np.ones(40) / 40, 'same') * 6
        out[m] += g * nz * np.sin(np.pi * tt / 1.0) ** 2
    for c in CUTS[1:-1]: whoosh(c)
    boom(0.5, .35); boom(14.8, .6); boom(24.0, .4); boom(32.3, .45)
    out *= np.minimum(1, t / 1.0) * np.minimum(1, (37 - t) / 1.5)
    out = out / np.max(np.abs(out)) * .85
    st = np.stack([out, np.roll(out, 240)], 1)
    w = wave.open(str(path), 'wb'); w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((st * 32767).astype('<i2').tobytes()); w.close()

def main(site):
    out = Path(site) / "share"; out.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256((HERE / "film.html").read_bytes() + Path(__file__).read_bytes()).hexdigest()[:16]
    try:  # unchanged since the last publish: copy the live file instead of rendering again
        live = urllib.request.urlopen(URL + "babl_prica.sha", timeout=20).read().decode().strip()
        if live == h:
            urllib.request.urlretrieve(URL + "babl_prica.mp4", out / "babl_prica.mp4")
            (out / "babl_prica.sha").write_text(h); print("make_film: unchanged, reused", h); return
    except Exception as e:
        print("make_film: no live copy to reuse", e)
    from playwright.sync_api import sync_playwright
    ff = ffmpeg(); tmp = Path(tempfile.mkdtemp())
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.goto((HERE / "film.html").resolve().as_uri(), wait_until="networkidle"); pg.evaluate("document.fonts.ready"); pg.wait_for_timeout(500)
        for s in range(len(CUTS) - 1):
            d = tmp / f"s{s}"; d.mkdir()
            f0, f1 = round(CUTS[s] * FPS), round(CUTS[s + 1] * FPS)
            for i, f in enumerate(range(f0, f1)):
                pg.evaluate(f"render({f / FPS},{f})"); pg.screenshot(path=str(d / f"{i:04d}.jpg"), type="jpeg", quality=92)
            subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", "30", "-i", str(d / "%04d.jpg"), "-c:v", "libx264", "-crf", "20",
                            "-preset", "medium", "-pix_fmt", "yuv420p", "-r", "30", str(tmp / f"s{s}.mp4")], check=True)
            shutil.rmtree(d)
        b.close()
    (tmp / "list.txt").write_text("\n".join(f"file 's{s}.mp4'" for s in range(len(CUTS) - 1)))
    music(tmp / "music.wav")
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-i", str(tmp / "list.txt"), "-i", str(tmp / "music.wav"), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp / "film.mp4")], check=True)
    shutil.move(str(tmp / "film.mp4"), out / "babl_prica.mp4"); (out / "babl_prica.sha").write_text(h)
    print("make_film: rendered", h)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
