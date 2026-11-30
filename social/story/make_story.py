"""Renders social/story/scenes.html (7 scenes, 1080x1920) into site/share/babl_story.mp4 (24 s, H.264, no audio),
the feature-explainer Instagram story for new followers. Needs Playwright Chromium and ffmpeg. Never blocks the deploy."""
import shutil, subprocess, sys, tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
DUR = [3, 4, 3.5, 3, 3.5, 3, 4]

def main(site):
    out = Path(site) / "share"; out.mkdir(parents=True, exist_ok=True)
    ff = shutil.which("ffmpeg")
    if not ff:  # GitHub's runner image has no ffmpeg: use the static build that ships with imageio-ffmpeg
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "imageio-ffmpeg"], check=False)
        try:
            import imageio_ffmpeg; ff = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as e:
            print("make_story: no ffmpeg – skipped", e); return
    tmp = Path(tempfile.mkdtemp())
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.goto((HERE / "scenes.html").resolve().as_uri(), wait_until="networkidle"); pg.evaluate("document.fonts.ready"); pg.wait_for_timeout(500)
        for i in range(1, 8): pg.locator(f"#s{i}").screenshot(path=str(tmp / f"s{i}.png"))
        b.close()
    lines = []
    for i, d in enumerate(DUR, 1):
        vf = f"format=yuv420p,loop=-1:1,trim=duration={d},fade=in:st=0:d=0.3,fade=out:st={d-0.3}:d=0.3"
        subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", "30", "-i", str(tmp / f"s{i}.png"), "-vf", vf, "-c:v", "libx264",
                        "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", str(tmp / f"c{i}.mp4")], check=True)
        lines.append(f"file 'c{i}.mp4'")
    (tmp / "list.txt").write_text("\n".join(lines))
    subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-i", str(tmp / "list.txt"), "-c", "copy", "-movflags", "+faststart",
                    str(tmp / "story.mp4")], check=True)
    shutil.move(str(tmp / "story.mp4"), out / "babl_story.mp4")
    print("make_story: wrote", out / "babl_story.mp4")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
