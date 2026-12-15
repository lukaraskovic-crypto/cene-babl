"""babl cene brand helpers shared by the generated images, videos and pages (see babl_social/BRAND.md).
One logo lockup, one vocabulary, clean product names."""
import re

GREEN, MINT, BG, INK, MUTED, RED = "#1F6B45", "#CDEBD9", "#F6F7F3", "#13201A", "#5B6B62", "#B3261E"
SLOGAN = "Ista tehnika. Manje para."
REAL, FAKE = "Pravo sniženje", "Lažni popust"

_JUNK = re.compile(r"\s*[-–|]\s*(fotografija|slika|photo|image|foto)\s*\d*\s*$", re.I)

def clean_name(name):
    """Shop page leftovers off a product name: "Xiaomi Monitor A27i - fotografija 1" -> "Xiaomi Monitor A27i"."""
    n = re.sub(r"\s+", " ", str(name or "")).strip()
    while True:
        m = _JUNK.sub("", n)
        if m == n: return n
        n = m

def lockup_css(size=46, dark=False):
    """CSS for the logo lockup: green square with a mint "b", then "babl" (bold, green) and "cene" (regular, muted)."""
    sq = round(size * 1.24)
    word, rest, mark_bg, mark_fg = (("#FFFFFF", "rgba(255,255,255,.72)", "#FFFFFF", GREEN) if dark else (GREEN, MUTED, GREEN, MINT))
    return (f".lk{{display:flex;align-items:center;gap:{round(size*.28)}px;font-family:Manrope,M,sans-serif;font-weight:800;font-size:{size}px;letter-spacing:-.03em;line-height:1}}"
            f".lk i{{font-style:normal;width:{sq}px;height:{sq}px;border-radius:{round(sq*.27)}px;background:{mark_bg};color:{mark_fg};display:flex;align-items:center;justify-content:center;font-size:{round(size*.72)}px;margin-right:{round(size*.08)}px}}"
            f".lk b{{color:{word}}}.lk span{{font-weight:500;color:{rest}}}")

LOCKUP = '<div class="lk"><i>b</i><b>babl</b><span>cene</span></div>'
