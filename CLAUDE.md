# babl cene – notes for Claude

Serbian electronics price watch, live at https://cene.babl.cc. Owner: Luka. Read README.md for the full pipeline; this file
holds the rules and the workflow every session follows.

## Standing rules (Luka's, not negotiable)
- **Never bypass a refusal.** Bot checks, CAPTCHAs, 403/429, Cloudflare challenges, robots.txt disallows: the site is skipped
  or removed, never worked around. No disguised crawlers, no residential proxies, no switching browsers to get past a block.
  Official APIs or partner feeds are the way in.
- **Kosovo is part of Serbia.** Never show it as a separate country or region. Gjirafa50 is listed under Albania.
- **Always "vi", never "ti"** in Serbian texts: site, guides, extension, e-mails, captions, videos (Luka, 24 Dec 2026). Short button labels keep the
  usual command form ("Sačuvaj", "Podeli", "Javi mi kad pojeftini").
- **The look stays as it is** (DESIGN.md). Luka rejected a redesign on 24 Dec 2026; new parts use the existing styles. Ask before changing the look.
- Nothing is posted publicly (Instagram, TikTok, Threads, the "Ja se razumem" video, Chrome Web Store) without Luka's OK.
- Ads, affiliate links and anything that costs money need Luka's OK.
- Never enter or print passwords, API keys or tokens; secrets live in GitHub Actions secrets and Supabase Vault only.
- Never expose the owner's e-mail address on the site or in public files.
- Ask before deleting anything that isn't your own scratch work.

## Where things are
- Repo: `lukaraskovic-crypto/cene-babl` (public). Workflow `.github/workflows/daily.yml`: one crawl job per store + `abroad`, then `combine`
  (database, site build, deploy to GitHub Pages behind Cloudflare).
- Supabase project `hxtdrtsqigvuvhaszxna`:
  - `ops_log` – every job's status and log tail (read this instead of GitHub logs).
  - `events` – website analytics; `stats_live()` counts only sessions with an action (crawlers that load one page are excluded).
  - `select public.dispatch_run('full'|'refresh')` starts a run.
- Schedule (Belgrade): full 04:00, light refresh 10:40 · 14:40 · 18:40.
- Cloudflare: `cene` record proxied, rate limit (60 req/10 s), managed challenge for scrapers (verified bots, `/share/`, UA "babl-build" exempt).
  Bot Fight Mode stays OFF (the pipeline fetches `/share/` and sitemaps from GitHub Actions).

## Prices abroad (abroad.py)
- Kinds: `map` (sitemap → our model codes in product addresses → open only those pages) and `shop` (site search page).
- `same_product()` decides whether a foreign listing is really our product (brand, capacity, outlet/used, accessories). Every new
  false match found in "Ruke u vis" becomes a test in `test_abroad.py`.
- Landed estimate: price + delivery, 10 % duty over 50 EUR, 20 % VAT, 3 EUR post. "Ruke u vis" = ≥ 20 % cheaper landed.
- eBay Browse API via secrets `EBAY_CLIENT_ID` / `EBAY_CLIENT_SECRET` (≤ 4,800 calls/day). Amazon needs the Creators API
  (Associates account with 10 sales in 30 days) – not wired yet.
- Shops that refused GitHub's servers are listed in comments in `SOURCES`; don't re-add them without a new probe.

## Category tree (taxonomy.py)
- Shops use 2,000+ category names. `taxonomy.classify(name, shop_category)` maps every article to one tree (9 groups, ~45 types);
  the site's "Vrsta" filter uses it. Name words decide first (first 4 words, then the whole name; accessories before devices),
  then the shop category (word stems). Wrong placement found on the site → fix the rule and add a case to `test_taxonomy_examples`.

## Shop scout (shop_scout.py, weekly)
- GitHub Actions `Shop scout`, Mondays 05:23 UTC: candidates from `shop_scout_seeds.txt` + the Tranco top list (European country
  domains, Serbia and the region first); per shop robots.txt → home page → sitemap → one product page, our own user agent, ≤ ~6 requests.
- Status in Supabase `shop_scout`: ready (can be added) · needs_work · blocked · robots_disallow · not_tech · not_shop · unreachable.
  Blocked and robots "no" are only recorded, never worked around. Weekly e-mail lists the new candidates; shop_scout.csv is the artifact.
- Since 24 Dec 2026 the scout opens up to 4 product pages per shop (before, one blog page could wrongly mark a shop "needs_work") and also visits
  the shops visitors suggest on /proveri.html (`feedback`, kind = shop).
- Adding a "ready" shop: Serbian → a crawler in bf_watch/catalog; abroad → a `map` entry in `abroad.SOURCES`.

## Ways to read a Serbian shop (catalog.GEN_LIST)
- `OPEN_SHOPS` – category pages, `WOO_OPEN` – WooCommerce's public product list, `MAP_SHOPS` – product pages from the sitemap (~1,100 a day,
  oldest first; `state/map_<shop>.json`). All three ask robots.txt first and use our own name (`CRAWL_UA`), one page a second, no browser.
  A 401/403/429 or bot check ends the visit. If one of these shops refuses again, leave it out; never change the name or the way in.
- Shops with their own feed: `feeds.py` + `feeds.json` / secret `SHOP_FEEDS`. Only with the shop's permission. Requests arrive as feedback, kind = partner
  (/za-prodavnice.html), in the morning e-mail.
- Try a new shop first: `shop_probe.py` (list at the top), then workflow "Test new shop crawlers" on your branch, matrix `probe` / `new-smallN` / `abroad-probe`.
  Results are in the run's annotations.

## Website loading
- `pw_site.first_rows` puts confirmed reductions, drops and other discounts first; `data-0.js` holds the first 6,000 rows and is the only file the page
  waits for. `LOAD` / `ingest` in site_template.html add the rest in the background (on slow connections only when search, a filter or another tab needs it).
  Anything computed over all of `X` must cope with a partial catalogue (`LOAD.done`), and totals come from `D.tot`.

## Committing
Claude Code sessions with the repository attached push normally: work on a branch, open a pull request (`gh api repos/…/pulls`).
In an old Cowork sandbox `gh`/git push may be blocked. Then commit through the GitHub upload page in Luka's Chrome:
verify origin/main's hash first, upload the changed files on `upload/main[/subdir]`, set the commit summary, commit, then
re-check the raw file hashes. Run `python -m pytest -q test_abroad.py test_core.py test_scout.py` before every commit.
From Claude Code on Luka's Mac, normal git works.

## Monitoring
- A daily scheduled task reads `ops_log` after the full run and notifies Luka only when something failed.
- SEO work is tracked in Rampify (project cene.babl.cc); file larger SEO changes as Rampify specs.
