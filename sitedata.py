"""Compact form of the website's article rows (site/data.js + data-N.js).

Repeated text columns (store, category, verdicts, dates …) are stored as numbers that point into a list
in data.js ("enc"), and each shop URL as "<prefix number>:<rest>" (prefix list in enc["url"]).
The page decodes the rows right after loading (site_template.html, decodeRows); Python readers call decode().
About 28 % less JavaScript to parse, 7 % less to download."""
import re

DICT_COLS = ("store", "cat", "verdict", "market_verdict", "xs_store", "since", "seen", "tx")
_PFX = re.compile(r"^https?://[^/]+/(?:[^/?#]+/)?")


def encode(cols, rows):
    """rows (lists, in `cols` order) → (enc, new rows). Leaves the input untouched."""
    C = {c: i for i, c in enumerate(cols)}
    dc = [c for c in DICT_COLS if c in C]
    enc = {c: [] for c in dc}; idx = {c: {} for c in dc}
    pfx, pidx = [""], {"": 0}
    ui = C.get("url")
    out = []
    for r in rows:
        o = list(r)
        for c in dc:
            v = o[C[c]]; k = (type(v).__name__, v) if not isinstance(v, (list, dict)) else None
            if k is None: continue
            if k not in idx[c]: idx[c][k] = len(enc[c]); enc[c].append(v)
            o[C[c]] = idx[c][k]
        if ui is not None and o[ui]:
            u = o[ui]; m = _PFX.match(u); p = m.group(0) if m else ""
            if p not in pidx: pidx[p] = len(pfx); pfx.append(p)
            o[ui] = f"{pidx[p]}:{u[len(p):]}"
        out.append(o)
    enc["url"] = pfx
    return enc, out


def decode(data, rows):
    """Undo encode() in place, when data.js says the rows are encoded. Returns rows."""
    enc = data.get("enc")
    if not enc: return rows
    C = {c: i for i, c in enumerate(data["cols"])}
    dc = [(C[c], enc[c]) for c in DICT_COLS if c in C and c in enc]
    ui, pfx = C.get("url"), enc.get("url") or [""]
    for r in rows:
        for i, vals in dc:
            if isinstance(r[i], int): r[i] = vals[r[i]]
        if ui is not None and r[ui]:
            k, _, rest = r[ui].partition(":"); r[ui] = pfx[int(k)] + rest
    return rows

