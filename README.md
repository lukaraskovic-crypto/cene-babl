# Cene · babl — Serbian electronics price watch

Website: **https://cene.babl.cc** (Serbian by default, English toggle, works on phones).

GitHub Actions crawls Gigatron, WinWin, Big Bang, Ananas, PC Practic, Eurotehna and Tehnomedia (+ Emmezeta status), checks every discount against the
store's own legally required 30-day lowest price, compares promos with all sellers on pametno.rs, stores everything in an online
database (Supabase) and publishes the site.

Runs are started on time by the database (Supabase cron jobs `cene-full`, `cene-refresh` → GitHub API; token in Vault `github_dispatch_token`, valid 1 year).

| When (Belgrade) | What |
|---|---|
| 04:00 | **full**: every store's whole catalogue in parallel + pametno.rs + database + phone notification |
| 10:40 · 14:40 · 18:40 | **light refresh**: first 2 pages of every category, laid over the morning catalogue (≈10–15 min) |

Speed-ups: one parallel job per store; each store's full crawl has a time limit (`full_store_minutes`, 60);
product pages (30-day lows) are read only for articles ≥ `low30_min_price` whose price changed – otherwise the cached value is reused;
pametno.rs is looked up again only for new terms, failed lookups, a >3% change of our price, or after `pametno_recheck_days` (7).
Specifications are read from product pages once per article (new articles only, `spec_budget` per store per day) and kept.
Duplicate listings are shown as one row – the cheapest offer – with "N ponuda": the same product from several sellers (Ananas),
the same name listed twice, and colours of one model at the same price. Verdicts belong to the exact listing (URL).

Health check: a store with 0 articles, a drop of more than 40% (`health_max_drop`), a crashed job or a database error
marks the run as failed (GitHub e-mails you), shows "⚠ problem" on the website and goes into the report.
The website is only published after `site_check.py` confirms it is complete.

Database: Supabase project `hxtdrtsqigvuvhaszxna` (tables price_points, articles, promos, watch, watch_terms, drops,
store_summary, runs, sheet_archive). Needs the GitHub secret `SUPABASE_SERVICE_KEY`. If the GitHub cache with
history.sqlite expires, it is rebuilt from the database. Google Sheets are no longer written; their old contents are
copied into the database once (table sheet_archive, plus promos / watch_terms).

Website tabs: search (filters, sort on every column, "price since" date and price-history chart per article),
deals & fake discounts, price drops, watch list (G1 Xiaomi G20 Max, G2 tablets with SIM, G3 tablets with ≥8 GB RAM + SIM and
good specs), stores, report. Owner-only tab: **https://cene.babl.cc/#admin → Kategorije**.

## Choosing categories for the detailed crawl
Open `#admin`, untick categories, press **Copy & open GitHub**, paste into `categories.json` and **Commit changes**.
Only the repository owner can commit, so only you can change it. Takes effect from the next run.

## Daily back-office e-mail
With the first run after 05:00 each day the combine job e-mails yesterday's website usage: visitors yesterday / month-to-date /
year-to-date, top searches, searches without results, most opened articles, tabs, clicks to shops, sources, filters used.
It is sent through Brevo (secret `BREVO_API_KEY`) to the Brevo account's own sender address, or to the secret `REPORT_EMAIL`.
The numbers come from the database function `usage_report(day)`. Send one by hand: `python db.py report --force`.

## babl account, saved articles and the store map
Visitors can sign in with their babl account (same login as babl.cc: Google or an e-mail link; Supabase project "babl").
Saved articles (★) are then kept in the account (table `cene_saved`, each user sees only their own rows) and synced between devices.
Signed-in users get "📍 Gde je na stanju" on Gigatron and WinWin articles and a map of all saved articles: the edge function
`cene-stock` (babl project, source in `supabase/functions/cene-stock`) asks the shop which stores have the article
(Gigatron's per-store API; WinWin's store list on the product page) and returns them with coordinates
(WinWin store locations: table `cene_store_geo`). The map (Leaflet + OpenStreetMap) sorts stores by distance from the visitor
or limits them to a city / the visible area. Tehnomedia refuses requests from the server, so it is not offered.

## Price-drop e-mails
Signed-in users can tick "🔔 Obavesti me emailom kad cena padne" in the Saved tab (table `cene_prefs`, opt-in, off by default).
After every run (full and refresh) `db.send_price_alerts` asks the babl edge function `cene-alerts` (source in
`supabase/functions/cene-alerts`; it accepts only this project's service key) for subscribers and their saved articles, and sends
one Brevo e-mail per user when an article is at least 3% and 200 din cheaper than when it was saved (or than at the last alert).
The alerted price is stored (`cene_saved.alert_price`) so the same drop is never mailed twice.

## Share images and search-engine pages
"🖼 Slika za Instagram / Viber" in an article draws a 1080×1920 image in the browser (price, verdict, chart, 30-day low) and opens
the phone's share sheet (or downloads it on a computer). `seo.py` writes plain-HTML pages after every build, also in "site" mode:
up to 5,000 article pages (`p/`), category and store pages, `popusti.html`, `crni-petak.html`, `sitemap.xml`, `robots.txt`.
Submit `https://cene.babl.cc/sitemap.xml` once in Google Search Console.

## Website analytics (anonymous)
Events go to the `events` table through the `log_events` RPC: visits, tabs, searches (with result count), filters, opened articles, clicks to
shops, saves, shares, share images, sign-ins, alerts, stock checks, time on site / scroll depth (`leave`), JavaScript errors, and page views of
the search-engine pages (`page`, via `/t.js`). No cookies, no IP addresses, no persistent visitor id: the id lives for one browser-tab session;
the browser keeps only the dates of its first and last visit and a visit counter, and sends "new / returning, nth visit, days since last".
Device facts are coarse (phone/tablet/desktop, OS and browser family, in-app browser). Do Not Track / Global Privacy Control and the footer
switch turn tracking off. Tag the links you post with `?utm_source=reddit&utm_campaign=crni-petak` (or `?ref=…`) to see campaigns.
The daily e-mail adds these from the `usage_extra(day)` RPC (service role only).

## Buying advice, matching, weekly Top 10, feedback
* **Same product in other shops** (`pw_site.match_groups`): brand + model code (codes that differ only by a short region/colour suffix match,
  QE55Q80DATXXH ~ QE55Q80DAT; memory sizes, resolutions, CPUs are never codes). Column `mg` = match group; "cheapest elsewhere" comes from it.
* **One-line advice** on every article (browser, from the price history): cheaper elsewhere · price raised before the sale · price rising
  (≥10% in 14 days) · real reduction / lowest recorded / lowest among shops · discount not real. Deals tab has "Podignuto pa sniženo" and "Poskupelo".
* **30-day low**: the shop's stated low is the legal reference (lowest price in the 30 days *before* the reduction). Our own record replaces
  it only with data from before the current price began (`History.pre_run`); a price unchanged for 30 days with a crossed-out price is not a reduction.
* **Weekly Top 10**: `/top10.html`, `/rss.xml` (for Telegram/Viber channel auto-posting), opt-in Monday e-mail for signed-in users
  (`cene_prefs.weekly`, `db.send_weekly`), and a ready-to-post text in the owner's morning e-mail.
* **Report a mistake**: button on every article + footer link → table `feedback` (RPC `log_feedback`, message only, rate-limited) → morning e-mail.
* **Clearer numbers** (review 18 Nov): cards say "ušteda X din" (vs the 30-day low, only for confirmed reductions) and "prodavnica: −41% · stvarno: −7%";
  every verdict and statistic has an explanation on hover; dates read "od 10. nov" (price since) or "viđeno 15. nov" (not on offer at the last check);
  sort by real reduction %, filter "Najjeftinije među prodavnicama"; the same-model list names the matched model code and has "Pogrešno povezan proizvod? Prijavite";
  the Stores tab shows the share of advertised discounts that are confirmed; a warning appears when prices are older than 9 hours.
* **Target price alert**: in the Saved tab ("Obavesti me kad cena padne ispod … din", `cene_saved.target`), sent with the price-drop e-mails.
* **Install on phone**: `manifest.webmanifest`, icons in `static/`.

## Reasons to come back
* **Since your last visit** (front page): saved articles whose price changed, new confirmed reductions. Dates and lists stay in the browser (`babl_lv`, `fav`).
* **Followed searches**: "Prati ovu pretragu" keeps the words and filters (`babl_follow`); the front page shows how many offers are new and the lowest price.
* **"Pravi ili ne?"**: five of the day's advertised discounts, the same for everybody (`pw_site.quiz`, kept in `state/quiz.json`), with a streak and a shareable result.
  `share_top10.py` also draws one question as `/share/quiz-story.jpg` for the daily Instagram / Facebook story (the shop is not named).
* **Weekly e-mail and price alerts** start from an e-mail field (code by e-mail, no password); Google sign-in is the second choice.

## Shops that give us a feed
`feeds.py` reads Google Merchant / Facebook / eponuda XML, CSV and TSV. Public addresses go into `feeds.json`, private ones into the secret `SHOP_FEEDS`:
`[{"store": "Name", "key": "name", "url": "https://…"}]`. Check one with `python feeds.py <address>`. Shops apply on `/za-prodavnice.html`.

## Languages
SR and EN are the main languages (buttons in the header); the 🌐 menu adds Serbian Cyrillic (ćirilica, transliterated automatically from SR),
the minority languages Hungarian, Slovak, Romanian, Rusyn, Albanian, Bosnian, Croatian, Bulgarian, Macedonian, Romani, and the migrant languages
Russian, Ukrainian, Chinese, Turkish, Arabic and Persian (right-to-left), plus Spanish. Every first visit opens in Serbian; a visitor's own choice
is remembered in the browser, and `?lang=ru` (or any code) opens a language directly.
Texts: `i18n/<code>.js` (website, loaded only when chosen) and `i18n/<code>.json` (search-engine pages and e-mails). They are machine-translated
from the Serbian original – every page says so. Check a file after editing with `node i18n/validate.js <code>`.
Search-engine pages: Serbian at the root, the other languages under `/<code>/` (all hub and store pages, the biggest `seo_cats_other` categories
and the top `seo_pages_other` articles), linked with hreflang. Price alerts and the weekly e-mail go out in the language the user had on the site.

## Accessibility
The "Aa" button in the header opens the accessibility panel: text size (4 steps), light/dark theme, high contrast, colour-blind mode
(blue/orange + ✓ ✕ symbols), easier reading (Atkinson Hyperlegible font, wider spacing), underlined links, no animations (on by default when the
device asks for reduced motion), bigger touch targets with a strong keyboard focus, and a "Read aloud" button on articles (the device's speech voices).
It works for everyone; for signed-in users the settings are also saved to the babl account (`cene_prefs.a11y`) and follow them to every device.
The page itself has a skip link, a level-one heading, labelled controls and dialog semantics for the article/sign-in sheets (checked with axe-core).

## Owner tools without AI
* **Live visitors:** open `#admin` once, then the "Posete" tab shows today's numbers live (database function `stats_live()`: anonymous aggregates only,
  search texts only when typed at least twice; refreshes every minute).
* **Data for journalists:** `press.py` builds `/podaci.html` (+ `/en/podaci.html`, `podaci.csv`, `podaci.json`) after every build: today's shares of
  confirmed / not-lower / above-low discounts, by category, methodology and citation. The morning e-mail adds "Za medije": a ready press note and the
  per-store table (owner only – not published).
* **Top 10 images:** `share_top10.py` renders `/share/top10-story.png` (1080×1920), `/share/top10-square.png` (1080×1350) and `/share/caption.txt`
  after every build. Optional Telegram auto-post once a day: add secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (bot = admin of the channel).

## Wording of the verdicts
Verdicts only compare published prices (today's price vs the lowest price the store states for the previous 30 days, which shops
must show since the 2026 amendments of the Zakon o trgovini). They are worded as facts ("Nije niže od 30 dana", "Iznad 30-dnevnog
minimuma"), never as accusations, and the footer says they are not a claim about a store's intentions nor a legal assessment.

## Files
`bf_watch.py` (crawl, verdicts, health check, `--only <store>` / `--light` / `--combine` / `--refresh`), `catalog.py` (full-catalogue
crawlers, spec reader, price history), `specs_js.js` (product-page specifications), `db.py` (database, daily e-mail, price alerts), `seo.py` (search-engine pages), `pw_site.py` +
`site_template.html` (website), `site_check.py`, `categories.json`, `config.json`, `.github/workflows/daily.yml`.

## One-time setup (done)
Pages source GitHub Actions; secret `SUPABASE_SERVICE_KEY`; optional secret `NTFY_TOPIC`
(`GOOGLE_SA_JSON` is only used for the one-time import of the old Sheets and can be deleted afterwards); variables `SITE_DOMAIN`, `SITE_URL`;
DNS CNAME `cene` → `lukaraskovic-crypto.github.io`.

Tehnomanija, DOTmarket and Bazzar show GitHub's servers a Cloudflare bot check, so they are skipped (crawlers kept in catalog.py; their prices still appear in the pametno.rs market comparison).
