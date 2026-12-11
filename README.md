# LEAG Radar

LEAG stands for **L**aw, **E**conomics, **A**I and **G**ame theory. LEAG Radar is a personal website that collects,
from India and abroad, in these fields:

- **Events:** conferences, workshops and summer schools, talks and webinars
- **Calls for papers**
- **Courses:** credit and certificate courses, with a badge for top institutions
- **Fellowships**
- **Research positions:** research assistant, postdoc, PhD and faculty jobs
- **Degrees, scholarships and prizes**
- **Reading:** articles, blog posts and papers, including writing by people you follow

It shows them in one filterable list.

It comes in three versions. The first two have the same features:

| | Runs where | Data kept in | Refreshes |
|---|---|---|---|
| **A. Local** (`radar/`) | your computer, at http://127.0.0.1:8000 | `data/radar.db` (SQLite) | every 12 h while running, or on a button press |
| **B. Google Apps Script** (`apps-script/`) | script.google.com, as a private web app | a Google Sheet | every 6 h automatically, also when your computer is off |
| **C. Website on GitHub Pages** (`.github/workflows/site.yml`) | a public web address, free | GitHub's Actions cache; your stars and notes in your browser | every 6 h automatically, or on a button press on GitHub |

## What it does

- **Fetches** about 80 sources:
  - **Calls and events:** WikiCFP, Lawctopus, LawBhoomi, ALEA, EALE, Game Theory Society, ACM EC, ICAIL/IAAIL,
    JURIX, ACM CS&Law, FAccT, Stanford CodeX, CCG NLU Delhi
  - **Courses:** edX (law, game theory, AI), NALSAR Pro, NLSIU, Takshashila, and Google News searches for
    certificate courses in India and abroad
  - **Fellowships:** Berkman Klein Center (Harvard), GovAI, Institute for Law & AI, Yale ISP, and searches
  - **Positions:** jobs.ac.uk (law, economics), EconJobMarket, Vidhi Centre for Legal Policy, and searches
    for RA, postdoc and research-fellow jobs
  - **Reading:** blogs (ProMarket, Truth on the Market, LPE, SpicyIP, Marginal Revolution), personal blogs
    of scholars (Lawrence Solum, Eric Posner, Kevin Bryan, Narayanan & Kapoor, Ajay Shah, Pranay Kotasthane,
    Alvin Roth, Gautam Bhatia), the Turing's Invisible Hand blog, NBER working papers, arXiv
  - **Blogs that go with the journals list:** CLS Blue Sky, Harvard Law School Forum on Corporate Governance,
    Oxford Business Law Blog, Kluwer Competition Law Blog, Network Law Review, The Regulatory Review, Lawfare
    (AI posts), Freedom to Tinker, Verfassungsblog, European Law Blog, Big Data & Society blog, JOLT Digest,
    JOTWELL, Microeconomic Insights, VoxEU, Law and Other Things, MediaNama, Ideas for India, The Leap Blog
- **A directory of 164 people** in these fields, in `people.csv`. It covers the Delhi School of Economics,
  ISI Delhi, Stanford, LSE, Oxford, ETH Zurich, Harvard, Yale, MIT, Chicago, Berkeley, Columbia, Toronto,
  Max Planck, TSE and more, plus Indian tech-law and policy figures. Each person has an institution,
  country, fields and research focus.
  - The **People** page lets you search the directory and filter it by field, institution and country. It shows
    how many items mention each person and gives Google Scholar and web look-up links.
  - You can follow or unfollow anyone, and add people from the page.
  - Any item that mentions someone you follow, or comes from their own blog, gets a 👤 badge and ranks higher.
    Other spellings, such as "Al Roth", are matched too. Very common names, such as Ram Singh, are only shown
    in the directory and not matched in news.
- **A Journals page** with 38 indexed journals and 29 related blogs (see below).
- **Marks top institutions.** Items from or about leading universities and institutes get a 🏛 badge. Abroad
  this covers places such as Harvard, Stanford, Oxford, LSE, Max Planck and NBER. In India it covers the IITs,
  IIMs, ISI, NLSIU, NALSAR, NLU Delhi and others. You can edit the list in `radar/classify.py`.
- **Tags** each item with
  - its **fields** (Law / Economics / AI / Game theory). Items in 2 or more fields get a ✦ crossover badge and rank higher.
  - its **type**: call for papers, conference, workshop or school, talk or session, course or certificate,
    fellowship, research position, degree or scholarship or prize, blog or article, paper.
  - **where** it is: India (cities, NLUs, IITs, IIMs, ISI, IGIDR and so on), online, or international.
  - its **deadline** and **event date**, read from the text ("abstracts due 15 Feb 2027", "May 4–6, 2027").
- **Filters** by field, type, place, top institutions, people you follow, upcoming only, crossover only,
  starred, and free-text search. Shortcuts at the top switch between Events, Calls for papers, Courses,
  Fellowships, Positions, Degrees & prizes, and Reading. It sorts by best match, deadline, event date or newest.
- **Lets you** star, hide or annotate items, add items by hand, export CSV, and **add deadlines and events to
  Google Calendar** (see below).
- Drops past events and closed calls. Waits between requests to the same site.

## How pages are fetched

- **arXiv:** only through arXiv's official API at `export.arxiv.org/api/query`, with sources of `type = "arxiv"`
  and a `query` in arXiv's search syntax. Items link to the paper's page on arXiv, and the site shows arXiv's
  acknowledgement: "Thank you to arXiv for use of its open access interoperability." Feeding an arXiv API address
  to any other source type is refused, so these limits can't be bypassed by accident. arXiv's API terms are at
  https://info.arxiv.org/help/api/tou.html. To stay inside arXiv's limits:
  - **Spacing:** calls are made one at a time, at least `arxiv_interval_seconds` apart. The default is 5; arXiv
    asks for at least 3, and lower settings are raised to 3.
  - **Across processes:** the time of the last call is shared through `data/arxiv_last_call`. So the website's
    background refresh and a `python -m radar scrape` running at the same time wait for each other instead of
    doubling the rate. This works on macOS and Linux.
  - **Backing off:** if arXiv still answers "too many requests" (HTTP 429) or "busy" (503), the call waits as long
    as arXiv's `Retry-After` header asks, or 15, 30, 60, then 120 seconds. Then it tries again, up to 4 times.
  - **Fewer calls:** each arXiv search runs once a day, because arXiv announces new papers daily. It asks only for
    papers submitted since the last check, with two days of overlap, and at most 100 papers per query.
- **Everything else:** fetched with [mechanize](https://mechanize.readthedocs.io/), a programmable browser, with
  `set_handle_robots(False)`. robots.txt is not consulted. To obey it again, set
  `respect_robots_txt = true` in `sources.toml`, or `respectRobotsTxt: true` in `Code.gs`. Some sites may also
  refuse automated requests outright (HTTP 403) or have terms limiting scraping. The Sources page shows any such
  refusal, and those sources are best switched off.

## Adding to Google Calendar

Every item with a date has a **📅 Add to calendar** menu. Deadlines are added as "Deadline: …".

| | Local version | Google version |
|---|---|---|
| **Google Calendar link** | ✓ | ✓ |
| **Add straight to my calendar** | | ✓ |
| **Star to add** | | ✓ |
| **Add all starred** | | ✓ |
| **Calendar file (.ics)** | ✓ (one item, or all starred) | |

- **Google Calendar link:** opens Google Calendar with the event filled in: title, date, link, notes and
  location. You check it and press **Save**. It works without any setup.
- **Add straight to my calendar:** the Google version runs in your own Google account, so it can create events
  itself, without the Save step.
  - Events go into a separate calendar called **LEAG Radar**, created the first time. You can show, hide or
    recolour it on its own.
  - Each event gets reminders: a week and a day before a deadline, and a day before an event.
  - Adding the same item again updates its events instead of making duplicates.
  - Change the calendar's name with `calendarName` in `Code.gs`.
- **Star to add:** starring an item adds its dates to the calendar automatically. Turn this off with
  `starAddsToCalendar: false` in `Code.gs`.
- **Add all starred:** a link above the list puts every upcoming starred item in your calendar at once.
- **Calendar file (.ics):** the file carries the same reminders. To import it, open Google Calendar's
  **Settings › Import & export › Import**. Google Calendar can't subscribe to the local site, because the site
  only exists on your computer.

## Not fetching the same things again

- **Each source is checked at most every few hours.** The defaults are arXiv once a day, feeds and news searches
  every 6 hours, iCal calendars every 12, and web pages once a day. Change them under `[settings.min_hours]` in
  `sources.toml`, or per source with `min_hours = …`. A source checked more recently is skipped. The Sources page
  shows when each one is next due.
- **Unchanged pages aren't downloaded or read again.** The site remembers each page's `ETag` and `Last-Modified`
  headers and asks "has this changed since?". When the server says no (HTTP 304), or sends back exactly the same
  content as last time, the source is marked *Unchanged since the last check* and nothing is parsed.
- **Pages already in the database aren't opened again** when a society or university page lists them.
- **arXiv is asked only for papers newer than its last check.**
- **To fetch everything regardless**, run `python -m radar scrape --force`, or press **Fetch everything now** on
  the Sources page. arXiv calls stay spaced out even then. The Google version has the same rules, set in
  `SETTINGS.minHours` and `arxivIntervalMs` in `Code.gs`, with page details kept in a *State* tab of its Sheet.

## About LinkedIn

There is deliberately **no LinkedIn login or scraping**. LinkedIn's User Agreement forbids automated access to
the site, and LinkedIn regularly restricts or bans accounts it catches doing it, so this could cost you your
profile. Keeping your LinkedIn password inside a script is also a security risk. Please don't share it with
anyone, including AI tools.

What you can do instead:

- When you see something on LinkedIn, use **Add by hand**. Paste the post's link and text, and the deadline,
  dates, fields and type are filled in for you.
- Most events posted on LinkedIn are also on the organiser's website or on Lawctopus or WikiCFP, which the
  radar already watches. If an organiser you follow posts a lot, add their website as a source (see below).

## A. Run it on your computer

You need Python 3.9 or newer.

```bash
git clone https://github.com/sinkingsushi7/121343-scraper.git
```

```bash
cd 121343-scraper
```

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

On Windows, run `.venv\Scripts\activate` instead.

```bash
pip install -r requirements.txt
```

```bash
python -m radar serve
```

Open http://127.0.0.1:8000 and press **Refresh now**. The first run takes a minute or two. The **Sources** page
shows how many items each source returned, and which ones failed and why.

Other commands:

```bash
python -m radar scrape
```

```bash
python -m radar scrape -s "Game Theory Society"
```

```bash
python -m radar serve --refresh-hours 6
```

The first fetches every source once without the website. The second fetches a single source by name. The third
changes how often the site refreshes itself while it runs.

## B. Run it on script.google.com

1. Go to https://script.google.com and click **New project**. Name it "LEAG Radar".
2. Replace the contents of `Code.gs` with `apps-script/Code.gs` from this repo.
3. Click **+ › Script**, name it `Classify`, and paste in `apps-script/Classify.gs`. Do the same for
   `People`, pasting in `apps-script/People.gs`, and for `Journals`, pasting in `apps-script/Journals.gs`.
4. Click **+ › HTML**, name it `Index`, and paste in `apps-script/Index.html`.
5. Optional: under **Project Settings**, tick *Show "appsscript.json"* and paste in `apps-script/appsscript.json`.
6. Pick `setup` in the function menu and click **Run**. Allow the permissions it asks for. It creates a Google
   Sheet called *LEAG Radar data*, sets a refresh every 6 hours, and runs the first fetch. The execution log
   shows the Sheet's address.
7. Click **Deploy › New deployment › Web app**. Set *Execute as: Me* and *Who has access: **Only myself***, then
   click **Deploy** and bookmark the web app URL.

To change the sources or people, edit the `SOURCES` and `PEOPLE` lists at the top of `Code.gs`. Apps Script stops
any run after 6 minutes, so each run stops after 4½ minutes and the next run carries on from where it stopped.

**Updating an existing copy:** paste in the new `Code.gs`, `Classify.gs`, `Index.html` and `appsscript.json`, and
add `People.gs` and `Journals.gs` if you don't have them. Run `setup()` once more. This time Google also asks permission to manage your
calendars, which adding to Google Calendar needs.
Then use **Deploy › Manage deployments › Edit › New version**, so that the web app address stays the same.

## C. Put it on the web with GitHub Pages (free)

GitHub fetches the sources every 6 hours and publishes the result as a website. Nothing runs on your computer,
and nothing needs a Google sign-in.

How it differs from the other two versions:

- **The site is public.** Anyone with the address can see the list. This is the same public information the
  radar collects, plus the people directory and journals list, which are already in this repository.
- **What you do on the site stays in your browser:** stars, notes, hidden and deleted items, who you follow, and
  people and items you add by hand. Nobody else sees them, but they don't move to your other devices, and clearing
  the browser's site data removes them.
- **Calendar:** the Google Calendar links work. "Add straight to my calendar" becomes a calendar file (.ics) with
  the same reminders. Starring doesn't add to the calendar.
- **Refresh now** opens GitHub, where you press **Run workflow**.

Setting it up once:

1. Make `main` the default branch: **Settings › General › Default branch**. GitHub only runs scheduled workflows
   on the default branch.
2. Turn on Pages: **Settings › Pages › Build and deployment › Source: GitHub Actions**.
3. Start the first run: **Actions › Refresh and publish the site › Run workflow**. It takes 10 to 20 minutes.
4. The site is then at `https://<your GitHub username>.github.io/<repository name>/`. For this repository that is
   https://sinkingsushi7.github.io/121343-scraper/.

After that it refreshes every 6 hours, and again whenever you push a change to `sources.toml`, the CSV files or
the code on `main`. To change the timing, edit the `cron` line in `.github/workflows/site.yml`.

Things to know:

- **Each run's database is kept in GitHub's Actions cache**, so items found earlier stay. If the cache is ever
  cleared (GitHub clears caches unused for 7 days), the next run starts afresh.
- **GitHub pauses scheduled runs** in a public repository with no activity for 60 days. It emails you first.
  Press **Enable workflow** on the Actions page to start them again.
- **Some sites refuse requests from GitHub's servers.** The site's **Sources** page shows which ones failed.
- **To build the site on your computer**, run these two commands, then open `site/index.html` through a local
  web server (for example `python -m http.server -d site`):

```bash
python -m radar scrape
```

```bash
python -m radar build --out site
```

## Adding or changing sources

The local version reads `sources.toml`. Each `[[source]]` block is one source:

```toml
[[source]]
name = "NLSIU events"
type = "html"                 # rss | google_news | ical | html
url = "https://www.nls.ac.in/events/"
topics = ["law"]              # fields every item from here belongs to
region = "india"
min_topics = 2                # keep only items that also touch another field
follow = 5                    # open the first 5 links found to read their dates
```

```toml
[[source]]
name = "News: behavioural law & economics"
type = "google_news"
query = '"behavioural law and economics" (conference OR "call for papers")'
```

To follow a scholar's own writing, add their blog or Substack feed with `authors`. Substack feeds are at
`https://NAME.substack.com/feed`.

```toml
[[source]]
name = "Some Scholar's newsletter"
type = "rss"
url = "https://somescholar.substack.com/feed"
authors = ["Some Scholar"]
kind = "blog"
```

## The people directory

`people.csv` has one row per person, and you can open it in Excel or Google Sheets. Its columns:

| column | example | meaning |
|---|---|---|
| name | Elliott Ash | as usually written |
| institution | ETH Zurich | leave blank if unsure |
| country | Switzerland | |
| fields | law;economics;ai | any of `law`, `economics`, `ai`, `game_theory`, separated by `;` |
| focus | Law, economics and data science | a few words |
| aliases | Al Roth | other spellings, separated by `;` |
| auto_match | yes | `no` for common names that would match the wrong people in news |

The file is reloaded each time the site starts. Who you follow and the people you add on the website are kept
across reloads. **Affiliations were last checked in 2025.** Academics move, so correct the file when you notice a
change. Institutions are left blank where the current post was uncertain.

For the Google version, run this after editing the CSV, then paste the new `People.gs` into the project:

```bash
python tools/make_people_gs.py
```

Tips:

- **Look for a feed first.** Most WordPress sites have one at `/feed/`. University event calendars often offer an
  iCal link (look for "Subscribe", "iCal" or "Export"). Feeds are more reliable than reading web pages.
- Broad feeds, such as a general law blog or a job board, should get `min_topics = 2`, so that only crossover
  items come through.
- For pages that list courses or jobs instead of events, set `link_pattern` to what their links look like,
  for example `link_pattern = "course|certificate"`.
- Google Scholar, SSRN and LinkedIn are not scraped, because their terms forbid it. Use the authors' own blogs,
  Substacks, NBER or arXiv instead.
- The keyword lists for fields, types and Indian places are at the top of `radar/classify.py`, and of
  `apps-script/Classify.gs` for the Google version. Add terms you care about there, for example "competition
  law", "contract design" or "DPDP".

**Note:** some sources in the list could not be checked when this was built, because the build machine's network
blocked them. The first run's **Sources** page shows any that fail. Fix their address or set
`enabled = false`. Stanford Law's event calendar is off, because the site answers automated requests to it with
HTTP 403.

## Journals and blogs

The **Journals** page lists 38 indexed journals and 29 related blogs in these fields, with links, descriptions,
scope and indexing (SSCI, SCIE, ESCI, Scopus). You can search them and filter by field, area and index.

- Each journal shows the blogs on the same topics. Each blog shows the journals it goes with.
- The radar watches every blog on the list. **Posts** next to a blog shows what has been found from it.
- The same lists are in `JOURNALS.md`, to read on GitHub.
- The indexing labels were compiled up to 2025 and were not checked live. Indexing changes, so check a journal in
  the [Clarivate Master Journal List](https://mjl.clarivate.com) and the
  [Scopus source list](https://www.scopus.com/sources) before you submit.

The data is in `journals.csv` and `blogs.csv`, which open in Excel or Google Sheets. In `blogs.csv`,
`radar_source` is text found in the name of the source that watches the blog. After editing either file, run this.
It rewrites `JOURNALS.md` and `apps-script/Journals.gs`; paste the new `Journals.gs` into the Google version.

```bash
python tools/make_journals.py
```

**The new blog sources weren't checked** from where they were added, because the build machine's network blocked
them. Some addresses are guesses at the usual feed location. After the first refresh, the Sources page shows any
that fail.

## Tests

```bash
pip install pytest
```

```bash
python -m pytest
```

```bash
node --test tests/apps_script.test.js
```

The Node tests also check that the Google version tags items exactly like the Python version.

## Layout

```
radar/classify.py      fields, type, India/online/international, date extraction, scoring
radar/sources.py       fetching: mechanize for feeds and pages, the arXiv API (rate-limited, retried), change detection
radar/db.py            SQLite storage, de-duplication, filters
radar/journals.py      reads journals.csv and blogs.csv
radar/scrape.py        runs all sources, keeps what is relevant
radar/app.py           the website (Flask)
radar/static_site.py   writes the website as static files for GitHub Pages; radar/site/shim.js runs in the browser
.github/workflows/     site.yml: refreshes and publishes the GitHub Pages site every 6 hours
sources.toml           what to watch
people.csv             the people directory
journals.csv, blogs.csv  journals and blogs; JOURNALS.md and Journals.gs are made from them
tools/                 make_people_gs.py: copies people.csv into the Google version; make_journals.py: writes JOURNALS.md and Journals.gs
apps-script/           the Google Apps Script version
tests/                 tests for both versions
```
