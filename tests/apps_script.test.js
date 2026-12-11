// Run with: node --test tests/apps_script.test.js
// Loads the Apps Script files into a sandbox (no Google services needed for these parts).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { execFileSync } = require('child_process');

const dir = path.join(__dirname, '..', 'apps-script');
const ctx = vm.createContext({ console });
for (const f of ['Classify.gs', 'People.gs', 'Journals.gs', 'Code.gs']) {
  vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), ctx, { filename: f });
}

const SAMPLES = [
  ['Call for Papers: Workshop on AI, Law and Mechanism Design', 'Submissions on algorithmic regulation and game theory. Deadline 15 January 2027.'],
  ['Annual Conference on Law and Economics, NLSIU Bengaluru', 'Abstracts due Feb 1, 2027. Conference March 29 – April 2, 2027.'],
  ['Webinar: Competition law and pricing algorithms', 'A panel on Zoom, 4-6 May 2027'],
  ['He said the Thai court ruled', 'nothing else'],
  ['EMLE scholarships', 'Applications open until 2027-03-01 for the master programme in law and economics'],
  ['Postdoctoral position in AI governance', 'Oxford Internet Institute. Apply by 1 Feb 2027.'],
  ['Berkman Klein Center Fellowship 2027-28', 'For work on law and AI'],
  ['Certificate Course on AI and Law', 'NALSAR Pro, online, starts 5 March 2027'],
  ['New paper on kidney exchange and market design', 'by Alvin Roth'],
  ['Rothschild report on markets', 'nothing about people'],
];
const PEOPLE = ['Alvin Roth', 'Gillian Hadfield'];

test('JS tagging matches the Python version', () => {
  const py = execFileSync('python3', ['-c', `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(__dirname, '..'))})
from radar.classify import classify
out = []
for t, s in json.load(sys.stdin):
    r = classify(t, s, people=${JSON.stringify(PEOPLE)})
    out.append(dict(topics=r.topics, kind=r.kind, region=r.region,
        deadline=r.deadline.isoformat() if r.deadline else '',
        event=r.event_date.isoformat() if r.event_date else '', score=r.score,
        prestige=r.prestige, people=r.people))
print(json.dumps(out))`], { input: JSON.stringify(SAMPLES) });
  const expected = JSON.parse(py);
  SAMPLES.forEach(([t, s], i) => {
    const js = JSON.parse(JSON.stringify(ctx.classifyItem(t, s, { people: PEOPLE })));
    assert.deepStrictEqual(js, expected[i], t);
  });
});

test('iCal parsing', () => {
  const ics = 'BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20270410\r\nSUMMARY:Panel: Antitrust\\, Algorithms\r\nDESCRIPTION:On algorithmic\r\n collusion\r\nURL:https://x.edu/e/\r\nEND:VEVENT';
  const [it] = ctx.parseIcs_(ics, 'https://x.edu/');
  assert.strictEqual(it.title, 'Panel: Antitrust, Algorithms');
  assert.strictEqual(it.event, '2027-04-10');
  assert.strictEqual(it.summary, 'On algorithmiccollusion');  // RFC 5545 folding drops CRLF + one space
  assert.strictEqual(it.url, 'https://x.edu/e/');
});

test('HTML link picking', () => {
  const html = `<nav><a href="/c">Annual Conference (nav)</a></nav>
    <div><h2><a href="/events/2027-annual-meeting">2027 Annual Meeting call for papers</a></h2>
    <p>Deadline: 20 January 2027.</p></div>
    <a href="https://www.google.com/calendar/event?x=1">Add this conference to Google Calendar</a>
    <a href="https://www.linkedin.com/company/x">Follow our conference on LinkedIn</a>
    <a href="/about">About the association and members</a>`;
  const items = ctx.parseHtmlLinks_(html, 'https://society.org/');
  const courses = ctx.parseHtmlLinks_('<a href="/learn/law/harvard-university-contract-law">Contract Law: From Trust to Promise</a>',
    'https://www.edx.org/learn/law', '/learn/[a-z0-9-]+/[a-z0-9-]+');
  assert.strictEqual(courses.length, 1);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(items.map(i => i.url))), ['https://society.org/events/2027-annual-meeting']);
  assert.match(items[0].summary, /20 January 2027/);
});

test('URL joining', () => {
  assert.strictEqual(ctx.absoluteUrl_('/a', 'https://x.org/b/c'), 'https://x.org/a');
  assert.strictEqual(ctx.absoluteUrl_('d', 'https://x.org/b/c'), 'https://x.org/b/d');
  assert.strictEqual(ctx.absoluteUrl_('//y.org/z', 'https://x.org/'), 'https://y.org/z');
});

test('people directory and aliases', () => {
  const names = JSON.parse(JSON.stringify(ctx.PEOPLE_DIRECTORY.map(p => p.name)));
  assert.ok(names.length > 150);
  assert.strictEqual(new Set(names).size, names.length);
  const m = { 'Alvin Roth': ['Alvin Roth', 'Al Roth'], 'Sandra Wachter': ['Sandra Wachter'] };
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.peopleIn('Keynote by Al Roth', m))), ['Alvin Roth']);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.peopleIn('Rothschild', m))), []);
});

test('arXiv goes through the API URL, capped at 100 results', () => {
  const u = ctx.arxivUrl_('cat:cs.GT AND abs:law', 500);
  assert.ok(u.startsWith('https://export.arxiv.org/api/query?search_query=cat%3Acs.GT%20AND%20abs%3Alaw'));
  assert.match(u, /max_results=100&sortBy=submittedDate/);
  const arxiv = ctx.SOURCES.filter(s => s.type === 'arxiv');
  assert.strictEqual(arxiv.length, 3);
  assert.ok(ctx.SOURCES.every(s => !(s.url || '').includes('arxiv.org/api')));
});

test('adding to Google Calendar: all-day events, reminders, no duplicates', () => {
  const made = [];
  const cal = {
    createAllDayEvent(title, day, opts) {
      const ev = { id: 'ev' + made.length, title, day, opts, reminders: [],
        getId() { return this.id; }, removeAllReminders() { this.reminders = []; },
        addPopupReminder(m) { this.reminders.push(m); }, setTitle(t) { this.title = t; },
        setAllDayDate(d) { this.day = d; }, setDescription(d) { this.opts.description = d; } };
      made.push(ev); return ev;
    },
    getEventById(id) { return made.find(e => e.id === id) || null; }
  };
  const it = { title: 'AI & Law Conference', url: 'https://x.org', deadline: '2027-01-31', event_date: '2027-03-04',
    summary: 'Two days', notes: '', location: 'Delhi', calendar_ids: '' };
  const msg = ctx.addItemToCalendar_(cal, it);
  assert.match(msg, /deadline 2027-01-31 and event 2027-03-04/);
  assert.strictEqual(made.length, 2);
  assert.strictEqual(made[0].title, 'Deadline: AI & Law Conference');
  assert.deepStrictEqual(made[0].reminders, [10080, 1440]);
  assert.deepStrictEqual(made[1].reminders, [1440]);
  assert.strictEqual(made[0].day.getFullYear(), 2027);
  assert.strictEqual(made[0].day.getMonth(), 0);
  assert.strictEqual(made[0].day.getDate(), 31);
  it.deadline = '2027-02-02';                 // date changed: same event is moved, not duplicated
  ctx.addItemToCalendar_(cal, it);
  assert.strictEqual(made.length, 2);
  assert.strictEqual(made[0].day.getDate(), 2);
  assert.match(ctx.addItemToCalendar_(cal, { title: 'x', url: 'u' }), /No date/);
});

// ---- arXiv spacing / retries and skipping unchanged pages, with Google services faked ----
function gasSandbox(responses) {
  const props = {}, sleeps = [], fetched = [];
  let now = 1e12;
  const c = vm.createContext({
    console,
    Date: class extends Date { constructor(...a) { a.length ? super(...a) : super(now); } static now() { return now; } },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => props[k] ?? null, setProperty: (k, v) => { props[k] = v; } }) },
    Utilities: {
      sleep: ms => { sleeps.push(ms); now += ms; },
      formatDate: (d, tz, f) => d.toISOString().slice(0, 10).replace(/-/g, ''),
      computeDigest: (alg, text) => Array.from(require('crypto').createHash('sha256').update(text).digest()),
      base64Encode: bytes => Buffer.from(bytes.map(b => b & 0xff)).toString('base64'),
      DigestAlgorithm: { SHA_256: 'sha256' }, Charset: { UTF_8: 'utf8' }
    },
    UrlFetchApp: { fetch: (url, opts) => {
      fetched.push({ url, headers: opts.headers });
      const r = responses.shift();
      return { getResponseCode: () => r.code, getHeaders: () => r.headers || {}, getContentText: () => r.body || '' };
    } },
    XmlService: null
  });
  for (const f of ['Classify.gs', 'People.gs', 'Journals.gs', 'Code.gs']) vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), c);
  c.parseFeed_ = () => [{ title: 'paper', url: 'u' }];   // XML parsing is Google's; not under test here
  return { c, props, sleeps, fetched, advance: ms => { now += ms; } };
}

test('Apps Script: arXiv calls spaced, retried after Retry-After, only new papers asked for', () => {
  const g = gasSandbox([{ code: 200 }, { code: 429, headers: { 'Retry-After': '20' } }, { code: 503 }, { code: 200 }]);
  g.c.fetchArxiv_({ query: 'cat:cs.GT' }, null);
  g.advance(1000);
  g.c.fetchArxiv_({ query: 'cat:cs.GT' }, new Date(Date.UTC(2026, 11, 1)));
  assert.deepStrictEqual(g.sleeps, [4000, 20000, 5000, 30000, 5000]);
  assert.match(decodeURIComponent(g.fetched[1].url), /\(cat:cs\.GT\) AND submittedDate:\[202612010000 TO /);
  assert.ok(Number(g.props.ARXIV_LAST_CALL) > 0);            // shared with the next run
});

test('Apps Script: unchanged pages are recognised', () => {
  const g = gasSandbox([{ code: 200, body: 'same', headers: { ETag: '"v1"' } }, { code: 304 }, { code: 200, body: 'same' }]);
  const map = {}; let pending = {};
  const state = { get: u => map[u] || null, stage: (u, v) => { pending[u] = v; },
    commit() { Object.assign(map, pending); pending = {}; }, discard() { pending = {}; } };
  assert.strictEqual(g.c.fetchText_('https://x.org/feed', state), 'same');
  state.commit();
  assert.throws(() => g.c.fetchText_('https://x.org/feed', state), e => e.notModified === true);   // 304
  assert.strictEqual(g.fetched[1].headers['If-None-Match'], '"v1"');
  assert.throws(() => g.c.fetchText_('https://x.org/feed', state), e => e.notModified === true);   // same bytes
});

test('Journals.gs matches journals.csv and blogs.csv, and every blog is watched', () => {
  const fromCsv = JSON.parse(execFileSync('python3', ['-c',
    'import json; from radar import journals; print(json.dumps([journals.load_journals(), journals.load_blogs()]))'],
    { cwd: path.join(__dirname, '..') }).toString());
  const plain = x => JSON.parse(JSON.stringify(x));
  assert.deepStrictEqual(plain(ctx.JOURNALS), fromCsv[0], 'run python tools/make_journals.py');
  assert.deepStrictEqual(plain(ctx.BLOGS), fromCsv[1], 'run python tools/make_journals.py');
  const names = ctx.SOURCES.map(s => s.name.toLowerCase());
  for (const b of ctx.BLOGS) {
    assert.ok(names.some(n => n.includes(b.radar_source.toLowerCase())), b.name + ' is not in SOURCES');
  }
});

test('static site: the browser shim keeps stars, notes and hand-added items in local storage', async () => {
  const store = {};
  const data = { items: [{ id: 'a', title: 'CFP: AI and law', url: 'https://x.org/a', topics: 'law,ai',
    people: 'Alvin Roth', starred: 0, hidden: 0, notes: '', source: 'WikiCFP: law' }], sources: [], lastSummary: 'now' };
  const page = () => {
    const c = vm.createContext({
      console, alert: () => {}, RADAR_STATIC: { actionsUrl: 'https://github.com/o/r/actions' },
      localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
      fetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve(JSON.parse(JSON.stringify(data))) }),
      document: { addEventListener() {} }
    });
    c.window = c;                                // as in a browser, top-level vars are on window
    for (const f of ['Classify.gs', 'People.gs', 'Journals.gs']) vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), c);
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'radar', 'site', 'shim.js'), 'utf8'), c);
    return c;
  };
  const call = (c, name, ...args) => new Promise((ok, bad) => {
    const r = c.window.google.script.run.withSuccessHandler(ok).withFailureHandler(bad);
    r[name](...args);
  });
  let c = page();
  await call(c, 'setFlag', 'a', 'starred', true);
  await call(c, 'saveNotes', 'a', 'apply by Friday');
  await call(c, 'addManual', { title: 'Workshop on law and game theory, Delhi', url: 'https://y.org/w',
    summary: 'Abstracts due 15 March 2027. Workshop 4-5 May 2027 at NLU Delhi.', topics: [] });
  await call(c, 'setFollowing', 'Alvin Roth', false);
  c = page();                                    // a fresh page load reads local storage again
  const d = JSON.parse(await call(c, 'getData'));
  const a = d.items.find(i => i.id === 'a'), w = d.items.find(i => i.source === 'Added by hand');
  assert.strictEqual(a.starred, 1);
  assert.strictEqual(a.notes, 'apply by Friday');
  assert.strictEqual(a.people, '');              // unfollowed people lose their badge
  assert.strictEqual(w.deadline, '2027-03-15');
  assert.strictEqual(w.region, 'india');
  assert.ok(d.journals.length > 30 && d.people.length > 150);
  await call(c, 'deleteItem', 'a');
  assert.ok(!JSON.parse(await call(c, 'getData')).items.some(i => i.id === 'a'));
  await assert.rejects(call(c, 'addManual', { title: 'x', url: 'not a link' }));
});
