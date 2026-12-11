/**
 * LEAG Radar for Google Apps Script.
 *
 * Fetches the sources below on a timer, tags what it finds (Classify.gs),
 * stores it in a Google Sheet and serves a filterable web page (Index.html).
 * Setup steps are in the README; in short: paste the three files into a new
 * project at script.google.com, run setup() once, then Deploy > New deployment > Web app.
 */

// ---------------------------------------------------------------------------
// Settings and sources: edit freely. Same meaning as sources.toml.
// ---------------------------------------------------------------------------
var SETTINGS = {
  minTopics: 1,
  minScore: 1.0,
  maxAgeDays: 180,
  refreshHours: 6,      // 1, 2, 4, 6, 8 or 12
  // Don't fetch the same thing twice: each kind of source is checked at most this
  // often (hours); a source can override it with minHours. "Fetch everything"
  // on the Sources view ignores these.
  minHours: { arxiv: 24, rss: 6, google_news: 6, ical: 12, html: 24 },
  arxivIntervalMs: 5000,          // least time between two arXiv API calls (arXiv asks for at least 3 s)
  calendarName: 'LEAG Radar',   // events are added to this calendar (created if missing)
  starAddsToCalendar: true,     // starring an item with a date adds it to the calendar
  respectRobotsTxt: false   // true: skip pages a site's robots.txt asks bots to avoid
};

// People: the directory is in People.gs (PEOPLE_DIRECTORY). Who you follow, and
// people you add on the web page, are kept in the script's properties.
function allPeople_() {
  var props = PropertiesService.getScriptProperties();
  var unfollowed = JSON.parse(props.getProperty('UNFOLLOWED') || '[]');
  var extra = JSON.parse(props.getProperty('EXTRA_PEOPLE') || '[]');
  var byName = {};
  PEOPLE_DIRECTORY.forEach(function (p) { byName[p.name] = Object.assign({ origin: 'directory' }, p); });
  extra.forEach(function (p) { byName[p.name] = Object.assign({ origin: 'manual', aliases: [], autoMatch: true }, p); });
  return Object.keys(byName).sort().map(function (n) {
    var p = byName[n];
    p.following = unfollowed.indexOf(n) < 0;
    return p;
  });
}

/** {name: [name, other spellings]} for people followed and safe to match. */
function peopleMatchers_() {
  var out = {};
  allPeople_().forEach(function (p) {
    if (p.following && p.autoMatch !== false) out[p.name] = [p.name].concat(p.aliases || []);
  });
  return out;
}

function setFollowing(name, value) {
  var props = PropertiesService.getScriptProperties();
  var list = JSON.parse(props.getProperty('UNFOLLOWED') || '[]').filter(function (n) { return n !== name; });
  if (!value) list.push(name);
  props.setProperty('UNFOLLOWED', JSON.stringify(list));
  return true;
}

function addPerson(p) {
  var name = String(p.name || '').trim();
  if (!name) throw new Error('A name is needed.');
  var props = PropertiesService.getScriptProperties();
  var extra = JSON.parse(props.getProperty('EXTRA_PEOPLE') || '[]').filter(function (x) { return x.name !== name; });
  extra.push({ name: name, institution: String(p.institution || ''), country: String(p.country || ''),
    fields: p.fields || [], focus: String(p.focus || ''),
    aliases: String(p.aliases || '').split(';').map(function (x) { return x.trim(); }).filter(String) });
  props.setProperty('EXTRA_PEOPLE', JSON.stringify(extra));
  return true;
}

function removePerson(name) {
  var props = PropertiesService.getScriptProperties();
  var extra = JSON.parse(props.getProperty('EXTRA_PEOPLE') || '[]').filter(function (x) { return x.name !== name; });
  props.setProperty('EXTRA_PEOPLE', JSON.stringify(extra));
  return true;
}

var SOURCES = [
  // Calls for papers
  { name: 'WikiCFP: law', type: 'rss', url: 'http://www.wikicfp.com/cfp/rss?cat=law', kind: 'cfp', minTopics: 2 },
  { name: 'WikiCFP: economics', type: 'rss', url: 'http://www.wikicfp.com/cfp/rss?cat=economics', kind: 'cfp', minTopics: 2 },
  { name: 'WikiCFP: game theory', type: 'rss', url: 'http://www.wikicfp.com/cfp/rss?cat=game%20theory', kind: 'cfp', topics: ['game_theory'] },
  { name: 'WikiCFP: AI', type: 'rss', url: 'http://www.wikicfp.com/cfp/rss?cat=artificial%20intelligence', kind: 'cfp', topics: ['ai'], minTopics: 2 },
  { name: 'Lawctopus', type: 'rss', url: 'https://www.lawctopus.com/feed/', topics: ['law'], region: 'india', minTopics: 2 },
  { name: 'LawBhoomi', type: 'rss', url: 'https://lawbhoomi.com/feed/', topics: ['law'], region: 'india', minTopics: 2 },
  // Google News searches
  { name: 'News: law & economics CFPs', type: 'google_news', query: '"call for papers" "law and economics"' },
  { name: 'News: AI & law CFPs (India)', type: 'google_news', query: '"call for papers" (AI OR "artificial intelligence") law India' },
  { name: 'News: law & economics conferences', type: 'google_news', query: '"law and economics" conference 2027', country: 'US' },
  { name: 'News: game theory conferences', type: 'google_news', query: '"game theory" (conference OR workshop OR "summer school") 2027', country: 'US' },
  { name: 'News: AI governance events India', type: 'google_news', query: '"AI governance" (conference OR webinar OR symposium) India' },
  { name: 'News: law & technology CFPs India', type: 'google_news', query: '"law and technology" ("call for papers" OR conference) India' },
  { name: 'News: mechanism / market design', type: 'google_news', query: '("mechanism design" OR "market design") (conference OR workshop OR "call for papers")', country: 'US' },
  // Societies and conference series
  { name: 'American Law and Economics Association', type: 'html', url: 'https://www.amlecon.org/', topics: ['law', 'economics'] },
  { name: 'European Association of Law and Economics', type: 'html', url: 'https://eale.org/', topics: ['law', 'economics'] },
  { name: 'Game Theory Society', type: 'html', url: 'https://gametheorysociety.org/', topics: ['game_theory', 'economics'] },
  { name: 'ACM EC (Economics and Computation)', type: 'html', url: 'https://ec.sigecom.org/', topics: ['game_theory', 'economics', 'ai'], defaultKind: 'conference' },
  { name: 'IAAIL / ICAIL (AI and Law)', type: 'html', url: 'https://www.iaail.org/', topics: ['law', 'ai'], defaultKind: 'conference' },
  { name: 'JURIX', type: 'html', url: 'https://jurix.nl/', topics: ['law', 'ai'], defaultKind: 'conference' },
  { name: 'ACM CS & Law Symposium', type: 'html', url: 'https://computersciencelaw.org/', topics: ['law', 'ai'], defaultKind: 'conference' },
  { name: 'ACM FAccT', type: 'html', url: 'https://facctconference.org/', topics: ['ai', 'law'], defaultKind: 'conference' },
  // Universities, centres, programmes
  { name: 'Stanford CodeX', type: 'html', url: 'https://law.stanford.edu/codex-the-stanford-center-for-legal-informatics/', topics: ['law', 'ai'] },
  { name: 'CCG, NLU Delhi', type: 'html', url: 'https://ccgdelhi.org/', topics: ['law'], region: 'india' },
  { name: 'EMLE', type: 'html', url: 'https://www.emle.org/', topics: ['law', 'economics'], defaultKind: 'programme' },
  { name: 'EMILDAI', type: 'html', url: 'https://emildai.eu/', topics: ['law', 'ai'], defaultKind: 'programme' },
  // Blogs (only crossover posts are kept)
  { name: 'ProMarket', type: 'rss', url: 'https://www.promarket.org/feed/', topics: ['economics'], minTopics: 2, kind: 'blog' },
  { name: 'Truth on the Market', type: 'rss', url: 'https://truthonthemarket.com/feed/', minTopics: 2, kind: 'blog' },
  { name: 'LPE Project', type: 'rss', url: 'https://lpeproject.org/feed/', topics: ['law'], minTopics: 2, kind: 'blog' },
  { name: 'Marginal Revolution', type: 'rss', url: 'https://marginalrevolution.com/feed', topics: ['economics'], minTopics: 3, kind: 'blog' },
  { name: 'SpicyIP', type: 'rss', url: 'https://spicyip.com/feed', topics: ['law'], region: 'india', minTopics: 2, kind: 'blog' },
  // Blogs that go with the journals in Journals.gs
  {"name": "CLS Blue Sky Blog (Columbia Law School)", "type": "rss", "url": "https://clsbluesky.law.columbia.edu/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Harvard Law School Forum on Corporate Governance", "type": "rss", "url": "https://corpgov.law.harvard.edu/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Oxford Business Law Blog", "type": "html", "url": "https://blogs.law.ox.ac.uk/oblb", "linkPattern": "/oblb/blog-post/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Kluwer Competition Law Blog", "type": "rss", "url": "https://competitionlawblog.kluwercompetitionlaw.com/feed/", "topics": ["law", "economics"], "kind": "blog"},
  {"name": "Network Law Review", "type": "rss", "url": "https://www.networklawreview.org/feed/", "topics": ["law", "economics"], "kind": "blog"},
  {"name": "The Regulatory Review (Penn)", "type": "rss", "url": "https://www.theregreview.org/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Lawfare (AI posts, via Google News)", "type": "google_news", "query": "site:lawfaremedia.org (\"artificial intelligence\" OR AI)", "country": "US", "topics": ["law", "ai"], "kind": "blog"},
  {"name": "Freedom to Tinker (Princeton CITP)", "type": "rss", "url": "https://freedom-to-tinker.com/feed/", "topics": ["ai"], "minTopics": 2, "kind": "blog"},
  {"name": "Verfassungsblog", "type": "rss", "url": "https://verfassungsblog.de/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "European Law Blog", "type": "rss", "url": "https://www.europeanlawblog.eu/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Big Data & Society blog", "type": "rss", "url": "https://bigdatasoc.blogspot.com/feeds/posts/default", "topics": ["ai"], "minTopics": 2, "kind": "blog"},
  {"name": "JOLT Digest (Harvard Journal of Law & Technology)", "type": "html", "url": "https://jolt.law.harvard.edu/digest", "linkPattern": "/digest/[a-z0-9-]+", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "JOTWELL", "type": "rss", "url": "https://jotwell.com/feed/", "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Microeconomic Insights", "type": "rss", "url": "https://microeconomicinsights.org/feed/", "topics": ["economics"], "minTopics": 2, "kind": "blog"},
  {"name": "VoxEU (CEPR)", "type": "html", "url": "https://cepr.org/voxeu/columns", "linkPattern": "/voxeu/columns/[a-z0-9-]+", "topics": ["economics"], "minTopics": 2, "kind": "blog"},
  {"name": "Law and Other Things", "type": "rss", "url": "https://lawandotherthings.com/feed/", "topics": ["law"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "MediaNama", "type": "rss", "url": "https://www.medianama.com/feed/", "topics": ["law"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "Ideas for India", "type": "html", "url": "https://www.ideasforindia.in/", "linkPattern": "/topics/", "topics": ["economics"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "The Leap Blog", "type": "rss", "url": "https://blog.theleapjournal.org/feeds/posts/default", "topics": ["economics"], "region": "india", "minTopics": 2, "kind": "blog"},
  // People
  {"name": "Legal Theory Blog (Lawrence Solum)", "type": "rss", "url": "https://lsolum.typepad.com/legaltheory/atom.xml", "authors": ["Lawrence Solum"], "topics": ["law"], "minTopics": 2, "kind": "blog"},
  {"name": "Eric Posner's blog", "type": "rss", "url": "https://ericposner.com/feed/", "authors": ["Eric Posner"], "topics": ["law"], "kind": "blog"},
  {"name": "A Fine Theorem (Kevin Bryan)", "type": "rss", "url": "https://afinetheorem.wordpress.com/feed/", "authors": ["Kevin Bryan"], "topics": ["economics"], "kind": "blog"},
  {"name": "Turing's Invisible Hand (algorithmic game theory)", "type": "rss", "url": "https://agtb.wordpress.com/feed/", "topics": ["game_theory", "ai"], "kind": "blog"},
  {"name": "AI as Normal Technology (Arvind Narayanan & Sayash Kapoor)", "type": "rss", "url": "https://www.normaltech.ai/feed", "authors": ["Arvind Narayanan", "Sayash Kapoor"], "topics": ["ai"], "kind": "blog"},
  {"name": "Ajay Shah's blog", "type": "rss", "url": "https://ajayshahblog.blogspot.com/feeds/posts/default", "authors": ["Ajay Shah"], "topics": ["economics"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "Anticipating the Unintended (Pranay Kotasthane)", "type": "rss", "url": "https://publicpolicy.substack.com/feed", "authors": ["Pranay Kotasthane"], "topics": ["economics"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "Market Design (Alvin Roth)", "type": "rss", "url": "https://marketdesigner.blogspot.com/feeds/posts/default", "authors": ["Alvin Roth"], "topics": ["game_theory", "economics"], "kind": "blog"},
  {"name": "Indian Constitutional Law and Philosophy (Gautam Bhatia)", "type": "rss", "url": "https://indconlawphil.wordpress.com/feed/", "authors": ["Gautam Bhatia"], "topics": ["law"], "region": "india", "minTopics": 2, "kind": "blog"},
  {"name": "News: writing by people you follow", "type": "google_news", "query": "(\"Gillian Hadfield\" OR \"Alvin Roth\" OR \"Eric Posner\" OR \"Anu Bradford\" OR \"Ariel Ezrachi\" OR \"Daron Acemoglu\") (AI OR law OR market)", "country": "US", "kind": "blog"},
  // Courses
  {"name": "edX: law courses", "type": "html", "url": "https://www.edx.org/learn/law", "linkPattern": "/learn/[a-z0-9-]+/[a-z0-9-]+", "topics": ["law"], "kind": "course"},
  {"name": "edX: game theory courses", "type": "html", "url": "https://www.edx.org/learn/game-theory", "linkPattern": "/learn/[a-z0-9-]+/[a-z0-9-]+", "topics": ["game_theory"], "kind": "course"},
  {"name": "edX: AI courses (crossover only)", "type": "html", "url": "https://www.edx.org/learn/artificial-intelligence", "linkPattern": "/learn/[a-z0-9-]+/[a-z0-9-]+", "topics": ["ai"], "minTopics": 2, "kind": "course"},
  {"name": "NALSAR Pro (online certificate courses)", "type": "html", "url": "https://nalsarpro.org/", "linkPattern": "course|certificate|diploma|programme", "topics": ["law"], "region": "india", "prestige": true, "defaultKind": "course"},
  {"name": "NLSIU (professional and continuing education)", "type": "html", "url": "https://www.nls.ac.in/", "linkPattern": "course|certificate|diploma|programme|pace", "topics": ["law"], "region": "india", "prestige": true, "defaultKind": "course"},
  {"name": "Takshashila (public policy courses and fellowships)", "type": "html", "url": "https://takshashila.org.in/", "linkPattern": "course|certificate|programme|fellowship|gcpp", "topics": ["economics"], "region": "india", "defaultKind": "course"},
  {"name": "News: certificate courses abroad", "type": "google_news", "query": "(\"certificate course\" OR \"online course\" OR \"executive programme\" OR \"short course\") (\"law and economics\" OR \"AI governance\" OR \"AI and law\" OR \"game theory\" OR \"competition law\")", "country": "US", "defaultKind": "course"},
  {"name": "News: certificate courses in India", "type": "google_news", "query": "(\"certificate course\" OR \"online course\" OR \"diploma\") (\"artificial intelligence\" OR \"law and technology\" OR \"competition law\" OR \"law and economics\") (NLSIU OR NALSAR OR \"NLU Delhi\" OR IIM OR IIT)", "defaultKind": "course"},
  // Fellowships
  {"name": "Berkman Klein Center fellowships", "type": "html", "url": "https://cyber.harvard.edu/getinvolved/fellowships", "linkPattern": "fellow|apply|application", "topics": ["law", "ai"], "defaultKind": "fellowship", "prestige": true},
  {"name": "GovAI (Centre for the Governance of AI) opportunities", "type": "html", "url": "https://www.governance.ai/opportunities", "linkPattern": "fellow|research|position|apply|opportunit", "topics": ["ai", "law"], "defaultKind": "fellowship"},
  {"name": "Institute for Law & AI", "type": "html", "url": "https://law-ai.org/", "linkPattern": "fellow|position|career|apply|opportunit", "topics": ["law", "ai"], "defaultKind": "fellowship"},
  {"name": "Yale Information Society Project", "type": "html", "url": "https://law.yale.edu/isp", "linkPattern": "fellow|join|apply", "topics": ["law", "ai"], "defaultKind": "fellowship", "prestige": true},
  {"name": "News: fellowships abroad", "type": "google_news", "query": "(fellowship OR fellowships) (\"AI governance\" OR \"law and technology\" OR \"law and economics\" OR \"tech policy\" OR \"market design\")", "country": "US", "defaultKind": "fellowship"},
  {"name": "News: fellowships in India", "type": "google_news", "query": "fellowship (\"technology policy\" OR \"AI policy\" OR \"law and economics\" OR \"public policy\") India 2027", "defaultKind": "fellowship"},
  // Positions
  {"name": "jobs.ac.uk: law (crossover only)", "type": "rss", "url": "https://www.jobs.ac.uk/feeds/subject-areas/law", "topics": ["law"], "minTopics": 2, "kind": "position"},
  {"name": "jobs.ac.uk: economics (crossover only)", "type": "rss", "url": "https://www.jobs.ac.uk/feeds/subject-areas/economics", "topics": ["economics"], "minTopics": 2, "kind": "position"},
  {"name": "EconJobMarket", "type": "html", "url": "https://econjobmarket.org/positions", "linkPattern": "/positions/\\d+", "topics": ["economics"], "minTopics": 2, "kind": "position"},
  {"name": "Vidhi Centre for Legal Policy careers", "type": "html", "url": "https://vidhilegalpolicy.in/careers/", "linkPattern": "career|position|fellow|associate|analyst|intern", "topics": ["law"], "region": "india", "defaultKind": "position"},
  {"name": "News: research positions abroad", "type": "google_news", "query": "(\"research assistant\" OR postdoc OR \"postdoctoral\" OR \"research fellow\" OR \"PhD position\") (\"law and economics\" OR \"AI governance\" OR \"game theory\" OR \"AI and law\")", "country": "US", "defaultKind": "position"},
  {"name": "News: research positions in India", "type": "google_news", "query": "(\"research assistant\" OR \"research associate\" OR \"research fellow\") (law OR economics) (AI OR \"technology policy\" OR \"competition\") India", "defaultKind": "position"},
  // Papers
  {"name": "NBER new working papers (crossover only)", "type": "rss", "url": "https://www.nber.org/rss/new.xml", "topics": ["economics"], "minTopics": 2, "kind": "paper", "prestige": true},
  // arXiv: only through its official API, one call at a time, at least 3 s apart
  { name: 'arXiv: game theory x law & regulation', type: 'arxiv', kind: 'paper', topics: ['game_theory'], minTopics: 2,
    query: 'cat:cs.GT AND (abs:law OR abs:legal OR abs:regulation OR abs:court)', maxResults: 40 },
  { name: 'arXiv: AI and law', type: 'arxiv', kind: 'paper', topics: ['ai'], minTopics: 2,
    query: '(cat:cs.AI OR cat:cs.CY) AND (abs:"legal" OR abs:"law") AND (abs:economic OR abs:incentive OR abs:game)', maxResults: 40 },
  { name: 'arXiv: economics and computation', type: 'arxiv', kind: 'paper', topics: ['economics'], minTopics: 2,
    query: 'cat:econ.TH AND (abs:algorithm OR abs:"machine learning" OR abs:"artificial intelligence" OR abs:regulation)', maxResults: 40 }
];

var COLUMNS = ['id', 'title', 'url', 'summary', 'source', 'kind', 'region', 'topics', 'deadline',
  'event_date', 'published', 'score', 'first_seen', 'last_seen', 'starred', 'hidden', 'manual',
  'notes', 'title_key', 'prestige', 'people', 'calendar_ids'];
var STATE_COLUMNS = ['url', 'etag', 'last_modified', 'hash'];
var SOURCE_COLUMNS = ['name', 'last_run', 'ok', 'found', 'kept', 'message', 'last_success'];

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------
/** Run once by hand: creates the sheet and the refresh timer, then fetches. */
function setup() {
  var ss = getSpreadsheet_();
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'scrapeAll') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('scrapeAll').timeBased().everyHours(SETTINGS.refreshHours).create();
  var summary = scrapeAll();
  Logger.log('Sheet: ' + ss.getUrl());
  Logger.log('First run: ' + summary);
}

function getSpreadsheet_() {
  var props = PropertiesService.getScriptProperties();
  var id = props.getProperty('SHEET_ID');
  var ss = null;
  if (id) { try { ss = SpreadsheetApp.openById(id); } catch (e) { ss = null; } }
  if (!ss) {
    try { ss = SpreadsheetApp.getActiveSpreadsheet(); } catch (e) { ss = null; }
  }
  if (!ss) ss = SpreadsheetApp.create('LEAG Radar data');
  props.setProperty('SHEET_ID', ss.getId());
  ensureSheet_(ss, 'Items', COLUMNS);
  ensureSheet_(ss, 'Sources', SOURCE_COLUMNS);
  ensureSheet_(ss, 'State', STATE_COLUMNS);
  return ss;
}

function ensureSheet_(ss, name, cols) {
  var sh = ss.getSheetByName(name) || ss.insertSheet(name);
  // (Re)write the header, so a sheet made by an older version gains new columns.
  sh.getRange(1, 1, 1, cols.length).setValues([cols]);
  sh.setFrozenRows(1);
  return sh;
}

// ---------------------------------------------------------------------------
// Scraping
// ---------------------------------------------------------------------------
function scrapeAll(force) {
  force = force === true;
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return 'A refresh is already running.';
  try {
    var ss = getSpreadsheet_();
    var store = loadItems_(ss);
    var health = [];
    var today = isoToday_();
    var cutoff = isoDaysAgo_(SETTINGS.maxAgeDays);
    var yesterday = isoDaysAgo_(1);
    var totalNew = 0, totalKept = 0, failures = 0, skipped = 0, unchanged = 0;
    var prev = {};
    ss.getSheetByName('Sources').getDataRange().getValues().slice(1).forEach(function (r) {
      var o = {}; SOURCE_COLUMNS.forEach(function (c, i) { o[c] = r[i]; }); if (o.name) prev[o.name] = o;
    });
    var httpState = loadState_(ss);

    // Apps Script stops a run after 6 minutes. Work through the sources in a
    // circle and stop after 4.5 minutes; the next run carries on from there.
    var props = PropertiesService.getScriptProperties();
    var matchers = peopleMatchers_();
    var startAt = Number(props.getProperty('NEXT_SOURCE') || 0) % SOURCES.length;
    var began = Date.now(), done = 0;
    var order = SOURCES.slice(startAt).concat(SOURCES.slice(0, startAt));
    order.forEach(function (src) {
      if (Date.now() - began > 270000) return;
      done++;
      if (src.enabled === false) return;
      var p = prev[src.name] || {}, lastOk = p.last_success ? new Date(p.last_success) : null;
      var minH = src.minHours !== undefined ? src.minHours : (SETTINGS.minHours[src.type] || 6);
      if (!force && lastOk && !isNaN(lastOk) && (Date.now() - lastOk.getTime()) < minH * 3600e3) { skipped++; return; }
      var since = (!force && src.type === 'arxiv' && lastOk && !isNaN(lastOk)) ? new Date(lastOk.getTime() - 2 * 864e5) : null;
      var raw, nowIso = new Date().toISOString();
      try {
        raw = fetchSource_(src, { state: httpState, conditional: !force, since: since });
      } catch (e) {
        if (e && e.notModified) {
          unchanged++;
          httpState.commit();
          health.push([src.name, nowIso, true, p.found || 0, p.kept || 0, 'Unchanged since the last check', nowIso]);
          return;
        }
        httpState.discard();
        failures++;
        health.push([src.name, nowIso, false, 0, 0, String(e.message || e).slice(0, 300), p.last_success || '']);
        return;
      }
      httpState.commit();
      var kept = 0, minTopics = src.minTopics || SETTINGS.minTopics;
      raw.forEach(function (it) {
        if (it.published && it.published < cutoff) return;
        var t = classifyItem(it.title, it.summary + ' ' + (it.location || '') + ' ' + (it.author || ''), {
          defaultKind: src.defaultKind || 'blog', sourceTopics: src.topics, defaultRegion: src.region,
          url: it.url, people: matchers, sourcePeople: src.authors
        });
        if (src.kind) t.kind = src.kind;
        var eventDate = it.event || t.event;
        var latest = [t.deadline, eventDate].filter(String).sort().pop();
        if (latest && latest < yesterday) return;
        if (t.topics.length < minTopics || t.score < SETTINGS.minScore) return;
        kept++;
        if (upsert_(store, {
          title: it.title, url: it.url, summary: it.summary, source: src.name, kind: t.kind,
          region: t.region, topics: t.topics.join(','), deadline: t.deadline, event_date: eventDate,
          published: it.published || '', score: t.score,
          prestige: (t.prestige || src.prestige) ? 1 : 0, people: t.people.join(',')
        }, false)) totalNew++;
      });
      totalKept += kept;
      health.push([src.name, nowIso, true, raw.length, kept, '', nowIso]);
    });

    props.setProperty('NEXT_SOURCE', String((startAt + done) % SOURCES.length));
    saveItems_(ss, store);
    saveHealth_(ss, health);
    saveState_(ss, httpState);
    var summary = totalNew + ' new, ' + totalKept + ' relevant, ' + failures + ' source(s) failed' +
      ((unchanged || skipped) ? '; ' + unchanged + ' unchanged, ' + skipped + ' checked recently (skipped)' : '') +
      (done < SOURCES.length ? ' (' + (SOURCES.length - done) + ' sources left for the next run)' : '');
    PropertiesService.getScriptProperties().setProperty('LAST_SUMMARY', today + ': ' + summary);
    return summary;
  } finally {
    lock.releaseLock();
  }
}

/** Update the Sources sheet with this run's rows, keeping rows of sources not run. */
function saveHealth_(ss, health) {
  var sh = ss.getSheetByName('Sources');
  var old = sh.getDataRange().getValues().slice(1), byName = {};
  old.forEach(function (r) { if (r[0]) byName[r[0]] = r; });
  health.forEach(function (r) { byName[r[0]] = r; });
  var rows = SOURCES.map(function (s) { return byName[s.name]; }).filter(Boolean).map(function (r) {
    r = r.slice(0, SOURCE_COLUMNS.length);
    while (r.length < SOURCE_COLUMNS.length) r.push('');   // rows from an older version
    return r;
  });
  sh.clearContents();
  sh.getRange(1, 1, 1, SOURCE_COLUMNS.length).setValues([SOURCE_COLUMNS]);
  if (rows.length) sh.getRange(2, 1, rows.length, SOURCE_COLUMNS.length).setValues(rows);
}

var ARXIV_API = 'https://export.arxiv.org/api/query';
var arxivLastCall_ = 0;

function arxivUrl_(query, maxResults, since) {
  if (since) {
    var ymd = function (d) { return Utilities.formatDate(d, 'UTC', 'yyyyMMdd'); };
    query = '(' + query + ') AND submittedDate:[' + ymd(since) + '0000 TO ' + ymd(new Date(Date.now() + 864e5)) + '2359]';
  }
  return ARXIV_API + '?search_query=' + encodeURIComponent(query) + '&start=0&max_results=' +
    Math.max(1, Math.min(Number(maxResults) || 50, 100)) + '&sortBy=submittedDate&sortOrder=descending';
}

/** opts: state (what pages looked like last time), conditional (skip when
 *  unchanged), since (arXiv: only papers submitted from this date). */
function fetchSource_(src, opts) {
  opts = opts || {};
  var url = src.url;
  if (src.type === 'arxiv') return fetchArxiv_(src, opts.since);
  if (url && url.indexOf('arxiv.org/api') >= 0) throw new Error('Use type "arxiv" with a query for arXiv');
  if (src.type === 'google_news') {
    var c = src.country || 'IN';
    url = 'https://news.google.com/rss/search?q=' + encodeURIComponent(src.query) +
      '&hl=en-' + c + '&gl=' + c + '&ceid=' + c + ':en';
  }
  var text = fetchText_(url, opts.conditional ? opts.state : null);
  if (src.type === 'rss' || src.type === 'google_news') return parseFeed_(text);
  if (src.type === 'ical') return parseIcs_(text, url);
  if (src.type === 'html') return parseHtmlLinks_(text, url, src.linkPattern);
  throw new Error('Unknown source type ' + src.type);
}

/** One arXiv API call: spaced (SETTINGS.arxivIntervalMs, never under 3 s), one at a time
 *  (runs hold the script lock), and retried after the wait arXiv asks for when it answers
 *  429 or 503 (Retry-After), else after 15, 30, 60 s. */
function fetchArxiv_(src, since) {
  var interval = Math.max(SETTINGS.arxivIntervalMs || 5000, 3000);
  var props = PropertiesService.getScriptProperties();
  for (var attempt = 0; ; attempt++) {
    var last = Math.max(arxivLastCall_, Number(props.getProperty('ARXIV_LAST_CALL') || 0));
    var wait = interval - (Date.now() - last);
    if (wait > 0) Utilities.sleep(wait);
    try {
      return parseFeed_(fetchText_(arxivUrl_(src.query, src.maxResults, since), null), true);
    } catch (e) {
      if (!e || (e.code !== 429 && e.code !== 503) || attempt >= 3) throw e;
      var pause = e.retryAfter !== null && e.retryAfter !== undefined ? e.retryAfter * 1000 : 15000 * Math.pow(2, attempt);
      Utilities.sleep(Math.min(Math.max(pause, interval), 120000));
    } finally {
      arxivLastCall_ = Date.now();
      props.setProperty('ARXIV_LAST_CALL', String(arxivLastCall_));
    }
  }
}

function httpError_(message, code, retryAfter) {
  var e = new Error(message);
  e.code = code;
  e.retryAfter = retryAfter;
  return e;
}

/** state: when given, sends If-None-Match / If-Modified-Since and throws
 *  {notModified: true} when the page is the same as last time. */
function fetchText_(url, state) {
  if (SETTINGS.respectRobotsTxt && !robotsAllowed_(url)) {
    throw new Error("The site's robots.txt asks bots not to fetch this page");
  }
  var headers = { 'User-Agent': 'Mozilla/5.0 (compatible; LEAG-Radar/1.0; personal research aggregator)' };
  var known = state ? state.get(url) : null;
  if (known && known.etag) headers['If-None-Match'] = known.etag;
  if (known && known.last_modified) headers['If-Modified-Since'] = known.last_modified;
  var r = UrlFetchApp.fetch(url, { muteHttpExceptions: true, followRedirects: true, headers: headers });
  var code = r.getResponseCode();
  if (code === 304) throw { notModified: true };
  if (code >= 400) {
    var h = r.getHeaders() || {}, ra = h['Retry-After'] || h['retry-after'];
    var secs = ra && /^\d+$/.test(String(ra).trim()) ? Number(ra) : null;
    throw httpError_(code === 429 ? 'The site says too many requests (HTTP 429)' : 'The site answered HTTP ' + code, code, secs);
  }
  var text = r.getContentText();
  if (state) {
    var rh = r.getHeaders() || {};
    var hash = Utilities.base64Encode(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, text, Utilities.Charset.UTF_8));
    state.stage(url, { etag: rh['ETag'] || rh['Etag'] || '', last_modified: rh['Last-Modified'] || '', hash: hash });
    if (known && known.hash === hash) throw { notModified: true };
  }
  return text;
}

// ---- what pages looked like last time (the State sheet) -------------------
function loadState_(ss) {
  var rows = ss.getSheetByName('State').getDataRange().getValues().slice(1), map = {}, pending = {};
  rows.forEach(function (r) { if (r[0]) map[r[0]] = { etag: r[1], last_modified: r[2], hash: r[3] }; });
  return {
    map: map,
    get: function (url) { return map[url] || null; },
    stage: function (url, v) { pending[url] = v; },
    commit: function () { Object.keys(pending).forEach(function (u) { map[u] = pending[u]; }); pending = {}; },
    discard: function () { pending = {}; }
  };
}

function saveState_(ss, state) {
  var sh = ss.getSheetByName('State');
  var rows = Object.keys(state.map).map(function (u) { var v = state.map[u]; return [u, v.etag || '', v.last_modified || '', v.hash || '']; });
  sh.clearContents();
  sh.getRange(1, 1, 1, STATE_COLUMNS.length).setValues([STATE_COLUMNS]);
  if (rows.length) {
    var range = sh.getRange(2, 1, rows.length, STATE_COLUMNS.length);
    range.setNumberFormat('@');
    range.setValues(rows);
  }
}

/** Minimal robots.txt check: the "User-agent: *" group's Disallow lines. */
function robotsAllowed_(url) {
  var m = url.match(/^(https?:\/\/[^\/]+)(\/[^#]*)?/i);
  if (!m) return true;
  var host = m[1], path = m[2] || '/';
  var cache = CacheService.getScriptCache();
  var rules = cache.get('robots:' + host);
  if (rules === null) {
    var list = [];
    try {
      var r = UrlFetchApp.fetch(host + '/robots.txt', { muteHttpExceptions: true });
      if (r.getResponseCode() < 400) {
        var applies = false, sawRule = false;
        r.getContentText().split(/\r?\n/).forEach(function (line) {
          line = line.replace(/#.*/, '').trim();
          var kv = line.match(/^([a-z-]+)\s*:\s*(.*)$/i);
          if (!kv) return;
          var key = kv[1].toLowerCase(), val = kv[2].trim();
          if (key === 'user-agent') {
            if (sawRule) { applies = false; sawRule = false; }
            if (val === '*') applies = true;
          } else {
            sawRule = true;
            if (applies && key === 'disallow' && val) list.push(val);
          }
        });
      }
    } catch (e) { /* unreachable robots.txt: allow */ }
    rules = JSON.stringify(list);
    cache.put('robots:' + host, rules, 21600);
  }
  return !JSON.parse(rules).some(function (rule) {
    var re = new RegExp('^' + rule.replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\\\$$/, '$'));
    return re.test(path);
  });
}

// ---- parsers -------------------------------------------------------------
function cleanText_(s, limit) {
  if (!s) return '';
  s = String(s).replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;|&#8217;|&rsquo;/g, "'").replace(/&#8211;|&ndash;/g, '–')
    .replace(/&#(\d+);/g, function (_, n) { return String.fromCharCode(parseInt(n, 10)); })
    .replace(/\s+/g, ' ').trim();
  return s.slice(0, limit || 1200);
}

function isoFromDate_(d) {
  if (!d || isNaN(d.getTime())) return '';
  return d.toISOString().slice(0, 10);
}

function parseFeed_(xml, isArxiv) {
  var doc = XmlService.parse(xml), root = doc.getRootElement(), out = [];
  var atom = XmlService.getNamespace('http://www.w3.org/2005/Atom');
  if (root.getName() === 'feed') {
    root.getChildren('entry', atom).forEach(function (e) {
      var link = '';
      e.getChildren('link', atom).forEach(function (l) {
        var rel = l.getAttribute('rel');
        if (!link || (rel && rel.getValue() === 'alternate')) link = l.getAttribute('href').getValue();
      });
      var updated = e.getChildText('published', atom) || e.getChildText('updated', atom);
      var authors = e.getChildren('author', atom).map(function (a) { return a.getChildText('name', atom); }).filter(String);
      var summary = cleanText_(e.getChildText('summary', atom) || e.getChildText('content', atom));
      if (isArxiv) {
        var pc = e.getChild('primary_category', XmlService.getNamespace('arxiv', 'http://arxiv.org/schemas/atom'));
        if (pc && pc.getAttribute('term')) summary = '[' + pc.getAttribute('term').getValue() + '] ' + summary;
      }
      out.push({ title: cleanText_(e.getChildText('title', atom), 300), url: link,
        author: cleanText_(authors.join(', '), 600), summary: summary,
        published: updated ? isoFromDate_(new Date(updated)) : '' });
    });
  } else {
    var channel = root.getChild('channel') || root;
    channel.getChildren('item').forEach(function (i) {
      var pub = i.getChildText('pubDate');
      var dc = XmlService.getNamespace('dc', 'http://purl.org/dc/elements/1.1/');
      out.push({ title: cleanText_(i.getChildText('title'), 300), url: (i.getChildText('link') || '').trim(),
        author: cleanText_(i.getChildText('creator', dc) || i.getChildText('author'), 200),
        summary: cleanText_(i.getChildText('description')),
        published: pub ? isoFromDate_(new Date(pub)) : '' });
    });
  }
  return out.filter(function (x) { return x.title && x.url; });
}

function parseIcs_(text, baseUrl) {
  text = text.replace(/\r?\n[ \t]/g, '');
  var out = [], re = /BEGIN:VEVENT([\s\S]*?)END:VEVENT/g, m;
  var unesc = function (v) { return (v || '').replace(/\\n/gi, ' ').replace(/\\([,;\\])/g, '$1'); };
  while ((m = re.exec(text)) !== null) {
    var f = {};
    m[1].split(/\r?\n/).forEach(function (line) {
      var i = line.indexOf(':');
      if (i < 0) return;
      var key = line.slice(0, i).split(';')[0].toUpperCase();
      if (!(key in f)) f[key] = line.slice(i + 1);
    });
    var title = cleanText_(unesc(f.SUMMARY), 300);
    if (!title) continue;
    var d = (f.DTSTART || '').match(/(\d{4})(\d{2})(\d{2})/);
    out.push({ title: title, url: f.URL || baseUrl, summary: cleanText_(unesc(f.DESCRIPTION)),
      event: d ? d[1] + '-' + d[2] + '-' + d[3] : '', location: cleanText_(unesc(f.LOCATION), 200) });
  }
  return out;
}

var EVENTISH = /call for|cfp|conference|symposium|workshop|summer school|winter school|webinar|seminar|colloquium|lecture|panel|roundtable|annual meeting|congress|summit|fellowship|scholarship|programme|program|submission|deadline|event|talk|session/i;
var SKIP_HREF = /^(mailto:|tel:|javascript:|#)|google\.com\/calendar|[?&]ical=|\.(ics|jpg|jpeg|png|gif|zip)$|\/(login|signin|share|tag|category)\/|\/\/(?:www\.)?(?:facebook|twitter|x|linkedin|instagram|youtube)\.com/i;

function parseHtmlLinks_(html, baseUrl, linkPattern) {
  var want = linkPattern ? new RegExp(linkPattern, 'i') : EVENTISH;
  html = html.replace(/<(script|style|noscript|nav|header|footer)[\s\S]*?<\/\1>/gi, ' ');
  var out = [], seen = {}, re = /<a\b[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi, m;
  while ((m = re.exec(html)) !== null) {
    var href = m[1].trim(), title = cleanText_(m[2], 300);
    if (SKIP_HREF.test(href) || title.length < 12) continue;
    if (!want.test(title) && !want.test(href)) continue;
    var url = absoluteUrl_(href, baseUrl);
    if (seen[url] || url === baseUrl) continue;
    seen[url] = true;
    var context = cleanText_(html.slice(Math.max(0, m.index - 400), m.index + m[0].length + 600), 600);
    out.push({ title: title, url: url, summary: context });
  }
  return out;
}

function absoluteUrl_(href, base) {
  if (/^https?:\/\//i.test(href)) return href;
  var origin = base.match(/^https?:\/\/[^\/]+/i)[0];
  if (href.indexOf('//') === 0) return base.split(':')[0] + ':' + href;
  if (href.charAt(0) === '/') return origin + href;
  return base.replace(/[^\/]*$/, '') + href;
}

// ---------------------------------------------------------------------------
// Storage
// ---------------------------------------------------------------------------
function loadItems_(ss) {
  var sh = ss.getSheetByName('Items');
  var values = sh.getDataRange().getValues();
  values.shift();
  var rows = values.map(function (v) {
    var o = {};
    COLUMNS.forEach(function (c, i) { o[c] = v[i]; });
    ['deadline', 'event_date', 'published'].forEach(function (k) {
      if (o[k] instanceof Date) o[k] = Utilities.formatDate(o[k], 'UTC', 'yyyy-MM-dd');
    });
    return o;
  });
  var byId = {}, byKey = {};
  rows.forEach(function (r) { byId[r.id] = r; if (r.title_key && r.title_key.length > 25) byKey[r.title_key] = r; });
  return { rows: rows, byId: byId, byKey: byKey };
}

function saveItems_(ss, store) {
  var sh = ss.getSheetByName('Items');
  var data = store.rows.map(function (r) { return COLUMNS.map(function (c) { return r[c] === undefined ? '' : r[c]; }); });
  if (sh.getLastRow() > 1) sh.getRange(2, 1, sh.getLastRow() - 1, COLUMNS.length).clearContent();
  if (data.length) {
    var range = sh.getRange(2, 1, data.length, COLUMNS.length);
    range.setNumberFormat('@');  // keep dates as plain text
    range.setValues(data);
  }
}

function titleKey_(title) {
  return (title.toLowerCase().match(/[a-z0-9]+/g) || []).filter(function (w) { return w.length > 2; }).join(' ').slice(0, 120);
}

function itemId_(url) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_1, url)
    .map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('').slice(0, 16);
}

/** Returns true when the item is new. */
function upsert_(store, it, manual) {
  var now = new Date().toISOString(), id = itemId_(it.url), key = titleKey_(it.title);
  var row = store.byId[id] || (key.length > 25 ? store.byKey[key] : null);
  if (row) {
    row.last_seen = now;
    if (!row.manual || manual) {
      Object.keys(it).forEach(function (k) { if (k !== 'url') row[k] = it[k]; });
      row.title_key = key;
    }
    return false;
  }
  row = { id: id, first_seen: now, last_seen: now, starred: 0, hidden: 0, manual: manual ? 1 : 0,
    notes: it.notes || '', title_key: key };
  Object.keys(it).forEach(function (k) { row[k] = it[k]; });
  store.rows.push(row);
  store.byId[id] = row;
  if (key.length > 25) store.byKey[key] = row;
  return true;
}

function isoToday_() { return new Date().toISOString().slice(0, 10); }
function isoDaysAgo_(n) { return new Date(Date.now() - n * 864e5).toISOString().slice(0, 10); }

// ---------------------------------------------------------------------------
// Web app
// ---------------------------------------------------------------------------
function doGet() {
  return HtmlService.createHtmlOutputFromFile('Index')
    .setTitle('LEAG Radar')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

/** Called from the page. */
function getData() {
  var ss = getSpreadsheet_();
  var store = loadItems_(ss);
  var src = ss.getSheetByName('Sources').getDataRange().getValues();
  src.shift();
  return JSON.stringify({
    items: store.rows,
    sources: src.map(function (r) { var o = {}; SOURCE_COLUMNS.forEach(function (c, i) { o[c] = r[i]; }); return o; }),
    people: allPeople_(),
    journals: typeof JOURNALS === 'undefined' ? [] : JOURNALS,
    blogs: typeof BLOGS === 'undefined' ? [] : BLOGS,
    lastSummary: PropertiesService.getScriptProperties().getProperty('LAST_SUMMARY') || '',
    sheetUrl: ss.getUrl()
  });
}

function setFlag(id, flag, value) {
  if (['starred', 'hidden'].indexOf(flag) < 0) throw new Error('bad flag');
  updateRow_(id, function (r) { r[flag] = value ? 1 : 0; });
  if (flag === 'starred' && value && SETTINGS.starAddsToCalendar) {
    try { return addToCalendar(id); } catch (e) { return String(e.message || e); }
  }
  return true;
}

// ---------------------------------------------------------------------------
// Google Calendar
// ---------------------------------------------------------------------------
function radarCalendar_() {
  var cals = CalendarApp.getCalendarsByName(SETTINGS.calendarName);
  if (cals.length) return cals[0];
  return CalendarApp.createCalendar(SETTINGS.calendarName, {
    summary: 'Deadlines and events saved from LEAG Radar', color: CalendarApp.Color.TEAL });
}

function calendarDescription_(it) {
  return [it.url, it.location ? 'Where: ' + it.location : '', it.notes ? 'Notes: ' + it.notes : '',
    String(it.summary || '').slice(0, 500), 'Saved from LEAG Radar'].filter(String).join('\n\n');
}

function dateFromIso_(iso) {
  var p = String(iso).split('-');
  return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));  // local midnight
}

/** Puts an item's deadline and event date in your "LEAG Radar" calendar, with
 *  reminders a week and a day before a deadline and a day before an event.
 *  Running it again for the same item updates the events instead of duplicating them. */
function addToCalendar(id) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var ss = getSpreadsheet_(), store = loadItems_(ss), it = store.byId[id];
    if (!it) throw new Error('Item not found');
    var msg = addItemToCalendar_(radarCalendar_(), it);
    saveItems_(ss, store);
    return msg;
  } finally { lock.releaseLock(); }
}

function addItemToCalendar_(cal, it) {
  var ids = {};
  try { ids = JSON.parse(it.calendar_ids || '{}'); } catch (e) { ids = {}; }
  var added = [];
  [['deadline', 'Deadline: '], ['event_date', '']].forEach(function (f) {
    var iso = it[f[0]];
    if (!iso) return;
    var title = f[1] + it.title, day = dateFromIso_(iso), ev = null;
    if (ids[f[0]]) { try { ev = cal.getEventById(ids[f[0]]); } catch (e) { ev = null; } }
    if (ev) {
      ev.setTitle(title);
      ev.setAllDayDate(day);
      ev.setDescription(calendarDescription_(it));
    } else {
      ev = cal.createAllDayEvent(title, day, { description: calendarDescription_(it), location: it.location || '' });
      ev.removeAllReminders();
      (f[0] === 'deadline' ? [7 * 24 * 60, 24 * 60] : [24 * 60]).forEach(function (m) { ev.addPopupReminder(m); });
      ids[f[0]] = ev.getId();
    }
    added.push(f[1] ? 'deadline ' + iso : 'event ' + iso);
  });
  it.calendar_ids = JSON.stringify(ids);
  if (!added.length) return 'No date on this item: use the Google Calendar link to pick one.';
  return 'Added to your "' + SETTINGS.calendarName + '" calendar: ' + added.join(' and ');
}

/** Every starred item with a date, in one go. */
function addStarredToCalendar() {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var ss = getSpreadsheet_(), store = loadItems_(ss), cal = radarCalendar_(), n = 0;
    var today = new Date().toISOString().slice(0, 10);
    store.rows.forEach(function (it) {
      if (!Number(it.starred)) return;
      var latest = [it.deadline, it.event_date].filter(String).sort().pop();
      if (!latest || latest < today) return;
      addItemToCalendar_(cal, it);
      n++;
    });
    saveItems_(ss, store);
    return n + ' starred item(s) are in your "' + SETTINGS.calendarName + '" calendar.';
  } finally { lock.releaseLock(); }
}

function saveNotes(id, notes) {
  return updateRow_(id, function (r) { r.notes = String(notes).slice(0, 2000); });
}

function deleteItem(id) {
  var ss = getSpreadsheet_(), store = loadItems_(ss);
  store.rows = store.rows.filter(function (r) { return r.id !== id; });
  saveItems_(ss, store);
  return true;
}

function updateRow_(id, fn) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var ss = getSpreadsheet_(), store = loadItems_(ss), row = store.byId[id];
    if (!row) throw new Error('Item not found');
    fn(row);
    saveItems_(ss, store);
    return true;
  } finally { lock.releaseLock(); }
}

/** Add by hand, e.g. something seen on LinkedIn. */
function addManual(form) {
  var title = String(form.title || '').trim(), url = String(form.url || '').trim();
  if (!title || !/^https?:\/\//.test(url)) throw new Error('A title and a link starting with http(s):// are needed.');
  var t = classifyItem(title, form.summary || '', { url: url, people: peopleMatchers_() });
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var ss = getSpreadsheet_(), store = loadItems_(ss);
    upsert_(store, {
      title: title, url: url, summary: String(form.summary || ''), source: form.source || 'Added by hand',
      kind: form.kind || t.kind, region: form.region || t.region,
      topics: (form.topics && form.topics.length ? form.topics : t.topics).join(','),
      deadline: form.deadline || t.deadline, event_date: form.event_date || t.event,
      published: isoToday_(), score: t.score + 2, notes: form.notes || '',
      prestige: t.prestige ? 1 : 0, people: t.people.join(',')
    }, true);
    saveItems_(ss, store);
  } finally { lock.releaseLock(); }
  return true;
}

/** force: fetch everything in full, ignoring the waiting times. */
function refreshNow(force) { return scrapeAll(force === true); }
