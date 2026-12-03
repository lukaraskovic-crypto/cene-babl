"""Link lookup index for "Proveri link" (proveri.html) and the babl browser extension.

share/lk/<xx>.json: 256 small shards. Key = shop host (without www.) + "/" + last path segment of the product URL,
lower-cased and URL-decoded (e.g. "gigatron.rs/kenwood-kfc-s1676ex-auto-zvucnici-0019048222862").
Shard = djb2 over the key's UTF-16 code units, modulo 256, as two hex digits. The JavaScript in proveri.html and
in the extension computes exactly the same thing (see key()/shard() there).
"""
import json
from urllib.parse import urlsplit, unquote


def key(u):
    try:
        s = urlsplit((u or "").strip())
        host = s.netloc.lower().split(":")[0]
        if host.startswith("www."): host = host[4:]
        segs = [x for x in unquote(s.path).lower().split("/") if x]
        return f"{host}/{segs[-1]}" if host and segs else ""
    except Exception:
        return ""


def shard(k):
    h, b = 5381, k.encode("utf-16-le")
    for i in range(0, len(b), 2): h = (h * 33 + (b[i] | b[i + 1] << 8)) & 0xFFFFFFFF
    return format(h % 256, "02x")


def build(site, arts, date, log=print):
    try:
        out = {}
        hosts = set()
        for a in arts:
            k = key(a.get("url"))
            if not k: continue
            hosts.add(k.split("/")[0])
            rec = {"n": a["name"], "s": a["store"], "p": a["price"], "o": a.get("old") or 0, "l": a.get("low30") or 0,
                   "g": a.get("g") or "none", "x": a.get("xs") or 0, "xs": a.get("xss") or "", "h": (a.get("hist") or [])[-60:],
                   "i": a["id"], "u": a.get("path") or "", "c": a.get("cat") or ""}
            out.setdefault(shard(k), {})[k] = rec
        d = site / "share" / "lk"; d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("*.json"): f.unlink()
        total = 0
        for sh, m in out.items():
            t = json.dumps(m, ensure_ascii=False, separators=(",", ":")); total += len(t)
            (d / f"{sh}.json").write_text(t, encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"date": date, "hosts": sorted(hosts), "n": sum(len(m) for m in out.values())}), encoding="utf-8")
        log(f"lookup index: {sum(len(m) for m in out.values())} links in {len(out)} shards, {total / 1e6:.1f} MB")
    except Exception as ex:
        log(f"lookup index skipped: {ex!r}")
