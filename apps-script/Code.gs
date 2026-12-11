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
  refreshHours: 12,
  respectRobotsTxt: true
};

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
  // Papers
  { name: 'arXiv: game theory x law', type: 'rss', kind: 'paper', topics: ['game_theory'], minTopics: 2,
    url: 'https://export.arxiv.org/api/query?search_query=cat:cs.GT+AND+(abs:law+OR+abs:legal+OR+abs:regulation+OR+abs:court)&sortBy=submittedDate&sortOrder=descending&max_results=40' }
];

var COLUMNS = ['id', 'title', 'url', 'summary', 'source', 'kind', 'region', 'topics', 'deadline',
  'event_date', 'published', 'score', 'first_seen', 'last_seen', 'starred', 'hidden', 'manual',
  'notes', 'title_key'];
var SOURCE_COLUMNS = ['name', 'last_run', 'ok', 'found', 'kept', 'message'];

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
  return ss;
}

function ensureSheet_(ss, name, cols) {
  var sh = ss.getSheetByName(name) || ss.insertSheet(name);
  if (sh.getLastRow() === 0) {
    sh.appendRow(cols);
    sh.setFrozenRows(1);
  }
  return sh;
}

// ---------------------------------------------------------------------------
// Scraping
// ---------------------------------------------------------------------------
function scrapeAll() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return 'A refresh is already running.';
  try {
    var ss = getSpreadsheet_();
    var store = loadItems_(ss);
    var health = [];
    var today = isoToday_();
    var cutoff = isoDaysAgo_(SETTINGS.maxAgeDays);
    var yesterday = isoDaysAgo_(1);
    var totalNew = 0, totalKept = 0, failures = 0;

    SOURCES.forEach(function (src) {
      if (src.enabled === false) return;
      var raw;
      try {
        raw = fetchSource_(src);
      } catch (e) {
        failures++;
        health.push([src.name, new Date().toISOString(), false, 0, 0, String(e.message || e).slice(0, 300)]);
        return;
      }
      var kept = 0, minTopics = src.minTopics || SETTINGS.minTopics;
      raw.forEach(function (it) {
        if (it.published && it.published < cutoff) return;
        var t = classifyItem(it.title, it.summary + ' ' + (it.location || ''), {
          defaultKind: src.defaultKind || 'blog', sourceTopics: src.topics, defaultRegion: src.region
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
          published: it.published || '', score: t.score
        }, false)) totalNew++;
      });
      totalKept += kept;
      health.push([src.name, new Date().toISOString(), true, raw.length, kept, '']);
    });

    saveItems_(ss, store);
    var sh = ss.getSheetByName('Sources');
    sh.clearContents();
    sh.getRange(1, 1, 1, SOURCE_COLUMNS.length).setValues([SOURCE_COLUMNS]);
    if (health.length) sh.getRange(2, 1, health.length, SOURCE_COLUMNS.length).setValues(health);
    var summary = totalNew + ' new, ' + totalKept + ' relevant, ' + failures + ' source(s) failed';
    PropertiesService.getScriptProperties().setProperty('LAST_SUMMARY', today + ': ' + summary);
    return summary;
  } finally {
    lock.releaseLock();
  }
}

function fetchSource_(src) {
  var url = src.url;
  if (src.type === 'google_news') {
    var c = src.country || 'IN';
    url = 'https://news.google.com/rss/search?q=' + encodeURIComponent(src.query) +
      '&hl=en-' + c + '&gl=' + c + '&ceid=' + c + ':en';
  }
  var text = fetchText_(url);
  if (src.type === 'rss' || src.type === 'google_news') return parseFeed_(text);
  if (src.type === 'ical') return parseIcs_(text, url);
  if (src.type === 'html') return parseHtmlLinks_(text, url);
  throw new Error('Unknown source type ' + src.type);
}

function fetchText_(url) {
  if (SETTINGS.respectRobotsTxt && !robotsAllowed_(url)) {
    throw new Error("The site's robots.txt asks bots not to fetch this page");
  }
  var r = UrlFetchApp.fetch(url, {
    muteHttpExceptions: true, followRedirects: true,
    headers: { 'User-Agent': 'Mozilla/5.0 (compatible; LEAG-Radar/1.0; personal research aggregator)' }
  });
  var code = r.getResponseCode();
  if (code >= 400) throw new Error('The site answered HTTP ' + code);
  return r.getContentText();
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

function parseFeed_(xml) {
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
      out.push({ title: cleanText_(e.getChildText('title', atom), 300), url: link,
        summary: cleanText_(e.getChildText('summary', atom) || e.getChildText('content', atom)),
        published: updated ? isoFromDate_(new Date(updated)) : '' });
    });
  } else {
    var channel = root.getChild('channel') || root;
    channel.getChildren('item').forEach(function (i) {
      var pub = i.getChildText('pubDate');
      out.push({ title: cleanText_(i.getChildText('title'), 300), url: (i.getChildText('link') || '').trim(),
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

function parseHtmlLinks_(html, baseUrl) {
  html = html.replace(/<(script|style|noscript|nav|header|footer)[\s\S]*?<\/\1>/gi, ' ');
  var out = [], seen = {}, re = /<a\b[^>]*?href\s*=\s*["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi, m;
  while ((m = re.exec(html)) !== null) {
    var href = m[1].trim(), title = cleanText_(m[2], 300);
    if (SKIP_HREF.test(href) || title.length < 12) continue;
    if (!EVENTISH.test(title) && !EVENTISH.test(href)) continue;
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
    lastSummary: PropertiesService.getScriptProperties().getProperty('LAST_SUMMARY') || '',
    sheetUrl: ss.getUrl()
  });
}

function setFlag(id, flag, value) {
  if (['starred', 'hidden'].indexOf(flag) < 0) throw new Error('bad flag');
  return updateRow_(id, function (r) { r[flag] = value ? 1 : 0; });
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
  var t = classifyItem(title, form.summary || '');
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var ss = getSpreadsheet_(), store = loadItems_(ss);
    upsert_(store, {
      title: title, url: url, summary: String(form.summary || ''), source: form.source || 'Added by hand',
      kind: form.kind || t.kind, region: form.region || t.region,
      topics: (form.topics && form.topics.length ? form.topics : t.topics).join(','),
      deadline: form.deadline || t.deadline, event_date: form.event_date || t.event,
      published: isoToday_(), score: t.score + 2, notes: form.notes || ''
    }, true);
    saveItems_(ss, store);
  } finally { lock.releaseLock(); }
  return true;
}

function refreshNow() { return scrapeAll(); }
