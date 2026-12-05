"""Test one new shop's full-catalogue crawler from GitHub's servers (no database, no website, no e-mail).
    python test_crawl.py shoppster|emmezeta|uspon|laptopcentar|gstore [--light]"""
import json, os, sys, time
from collections import Counter
from playwright.sync_api import sync_playwright
import bf_watch, catalog
from bf_watch import Browser, log

key = sys.argv[1]; light = "--light" in sys.argv
catalog.FULL_MINUTES = 60; catalog.LIGHT = light; catalog.PAGES = 2 if light else None; catalog.LOW_MIN = 3000
if light: catalog.FULL_MINUTES = 15
FN = {"shoppster": lambda br: catalog.full_shoppster(br, log, known={}),
      "emmezeta": lambda br: catalog.full_emmezeta(br, log, known={}),
      "uspon": lambda br: catalog.full_shopcard(br, "Uspon", log, known={}),
      "laptopcentar": lambda br: catalog.full_shopcard(br, "Laptop Centar", log, known={}),
      "gstore": lambda br: catalog.full_shopcard(br, "G Store", log, known={})}
t0 = time.time()
with sync_playwright() as pw:
    br = Browser(pw, headless=True)
    try: its, fails, ci = FN[key](br)
    finally: br.close()
disc = [x for x in its if x.get("o")]; lows = [x for x in its if x.get("l")]
cats = Counter(x.get("cat", "") for x in its)
out = [f"## {key}{' (light)' if light else ''}: {len(its)} articles in {(time.time() - t0) / 60:.1f} min",
       f"- with crossed-out price: {len(disc)}; with 30-day low: {len(lows)}; no price: {sum(1 for x in its if not x.get('p'))}",
       f"- duplicate urls: {len(its) - len({x['u'] for x in its})}; empty names: {sum(1 for x in its if not x.get('n'))}",
       f"- problems: {fails[:5]}", f"- categories crawled: {json.dumps(ci, ensure_ascii=False)[:600]}",
       f"- top item categories: {cats.most_common(12)}", "", "| name | price | old | low30 | cat | url |", "|---|---|---|---|---|---|"]
sample = (disc[:6] + [x for x in its if not x.get("o")][:6])
out += [f"| {x['n'][:70]} | {x['p']} | {x.get('o') or ''} | {x.get('l') or ''} | {x.get('cat', '')[:30]} | {x['u'][:90]} |" for x in sample]
print("\n".join(out))
with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a", encoding="utf-8") as f: f.write("\n".join(out) + "\n")
