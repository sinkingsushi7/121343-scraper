/**
 * Tagging rules: the same rules as radar/classify.py in the Python version.
 * Plain JavaScript with no Apps Script calls, so it can be tested with Node.
 */

var TOPIC_TERMS = {
  law: ['law', 'laws', 'legal', 'jurisprudence', 'regulation', 'regulatory', 'court', 'courts',
    'judicial', 'judiciary', 'constitutional', 'antitrust', 'competition law', 'contract law',
    'tort', 'torts', 'litigation', 'legislation', 'statute', 'lawyer', 'lawyers', 'legal tech',
    'legaltech', 'arbitration', 'intellectual property', 'copyright', 'patent', 'data protection',
    'privacy law', 'gdpr', 'dpdp', 'llm programme', 'll.m', 'juris', 'legal informatics',
    'rule of law'],
  economics: ['economics', 'economic', 'economist', 'economists', 'econometric', 'econometrics',
    'industrial organization', 'industrial organisation', 'behavioral economics',
    'behavioural economics', 'finance', 'financial', 'welfare', 'market', 'markets', 'pricing',
    'competition policy', 'political economy', 'public policy', 'macroeconomic',
    'microeconomic', 'fiscal', 'monetary', 'trade policy', 'development economics'],
  ai: ['artificial intelligence', 'machine learning', 'deep learning', 'large language model',
    'large language models', 'llm', 'llms', 'generative ai', 'genai', 'algorithm', 'algorithms',
    'algorithmic', 'automated decision', 'automated decision-making', 'neural network',
    'data science', 'ai governance', 'ai regulation', 'ai act', 'ai ethics', 'chatgpt',
    'foundation model', 'foundation models', 'computational'],
  game_theory: ['game theory', 'game-theoretic', 'game theoretic', 'mechanism design', 'auction',
    'auctions', 'bargaining', 'nash', 'equilibrium', 'equilibria', 'social choice',
    'voting theory', 'matching', 'market design', 'contract theory', 'incentive', 'incentives',
    'strategic behavior', 'strategic behaviour', 'cooperative games', 'repeated games',
    'information design', 'economics and computation', 'sigecom']
};

var KIND_TERMS = [
  ['cfp', ['call for papers', 'call for paper', 'call for submissions', 'call for abstracts',
    'call for proposals', 'call for chapters', 'call for contributions', 'call for participation',
    'cfp', 'c.f.p', 'submission deadline', 'submit your paper', 'submissions are invited',
    'papers are invited', 'abstracts are invited', 'abstract submission']],
  ['conference', ['conference', 'symposium', 'congress', 'annual meeting', 'summit', 'convention']],
  ['workshop', ['workshop', 'summer school', 'winter school', 'spring school', 'masterclass',
    'master class', 'bootcamp', 'training programme', 'colloquium', 'seminar series', 'seminar']],
  ['webinar', ['webinar', 'lecture', 'talk', 'panel discussion', 'panel', 'roundtable',
    'round table', 'fireside chat', 'book launch', 'session', 'in conversation']],
  ['programme', ['scholarship', 'scholarships', 'fellowship', 'fellowships', 'llm programme',
    'll.m', 'master programme', 'masters programme', "master's programme", 'phd position',
    'phd positions', 'admissions', 'applications open', 'visiting researcher',
    'research assistant', 'internship', 'grant', 'prize', 'essay competition', 'moot']]
];

var INDIA_TERMS = ['india', 'indian', 'new delhi', 'delhi', 'mumbai', 'bombay', 'bengaluru',
  'bangalore', 'kolkata', 'calcutta', 'chennai', 'madras', 'hyderabad', 'pune', 'ahmedabad',
  'gandhinagar', 'jodhpur', 'bhopal', 'kochi', 'goa', 'gurugram', 'gurgaon', 'noida', 'sonipat',
  'lucknow', 'jaipur', 'patiala', 'raipur', 'nlsiu', 'nlu', 'nalsar', 'nujs', 'nliu', 'gnlu',
  'iim', 'iit', 'isi delhi', 'igidr', 'jnu', 'jindal', 'jgls', 'ashoka university', 'icrier',
  'ncaer', 'nipfp', 'vidhi', 'ccg', 'niti aayog', 'sebi', 'rbi', 'cci'];
var ONLINE_TERMS = ['online', 'virtual', 'webinar', 'zoom', 'hybrid', 'livestream', 'live stream',
  'google meet', 'ms teams', 'microsoft teams'];

var TOPIC_ORDER = ['law', 'economics', 'ai', 'game_theory'];

function compileTerms_(terms) {
  var alts = terms.slice().sort(function (a, b) { return b.length - a.length; })
    .map(function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); });
  // No lookbehind in older engines: capture the character before instead.
  return new RegExp('(^|[^a-z0-9])(?:' + alts.join('|') + ')(?![a-z0-9])', 'i');
}

var TOPIC_RE = {};
TOPIC_ORDER.forEach(function (k) { TOPIC_RE[k] = compileTerms_(TOPIC_TERMS[k]); });
var KIND_RE = KIND_TERMS.map(function (k) { return [k[0], compileTerms_(k[1])]; });
var INDIA_RE = compileTerms_(INDIA_TERMS);
var ONLINE_RE = compileTerms_(ONLINE_TERMS);
var AI_ACRONYM = /(^|[^A-Za-z])A\.?I\.?(?![A-Za-z])/;

function topicsIn(text) {
  return TOPIC_ORDER.filter(function (k) {
    return TOPIC_RE[k].test(text) || (k === 'ai' && AI_ACRONYM.test(text));
  });
}

function kindOf(text, dflt) {
  for (var i = 0; i < KIND_RE.length; i++) if (KIND_RE[i][1].test(text)) return KIND_RE[i][0];
  return dflt;
}

function regionOf(text) {
  if (INDIA_RE.test(text)) return 'india';
  if (ONLINE_RE.test(text)) return 'online';
  return 'international';
}

// ---- dates ---------------------------------------------------------------
var MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
var MON = '(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)';
var MON2 = MON.replace('(', '(?:');
var DAY = '([0-3]?\\d)(?:st|nd|rd|th)?';
var DAY2 = '[0-3]?\\d(?:st|nd|rd|th)?';
var YEAR = '(20\\d\\d)';
// Each entry: regex, and the order of (day, month, year) groups in it. A range gives its first day.
var DATE_PATTERNS = [
  [new RegExp(MON + '\\.?\\s+' + DAY + '\\s*[–—-]\\s*(?:' + MON2 + '\\.?\\s+)?' + DAY2 + ',?\\s+' + YEAR, 'gi'), 'mdy'],
  [new RegExp(DAY + '\\s*[–—-]\\s*' + DAY2 + '\\s+' + MON + '\\.?,?\\s+' + YEAR, 'gi'), 'dmy'],
  [new RegExp(DAY + '\\s+' + MON + '\\s*[–—-]\\s*' + DAY2 + '\\s+' + MON2 + '\\.?,?\\s+' + YEAR, 'gi'), 'dmy'],
  [new RegExp(DAY + '[\\s\\-]+(?:of\\s+)?' + MON + '\\.?,?[\\s\\-]+' + YEAR, 'gi'), 'dmy'],
  [new RegExp(MON + '\\.?\\s+' + DAY + ',?\\s+' + YEAR, 'gi'), 'mdy'],
  [/(20\d\d)-([01]\d)-([0-3]\d)/g, 'ymd']
];
var DEADLINE_CUES = /deadline|due|submit(?:ted)?\s+(?:by|before|until|no later than)|last date|apply by|closes?|closing date|until|on or before|abstracts?\s+(?:by|due)|registration\s+(?:by|ends)/i;

function pad_(n) { return (n < 10 ? '0' : '') + n; }

function findDates(text) {
  var spans = [];
  DATE_PATTERNS.forEach(function (p) {
    var re = new RegExp(p[0].source, p[0].flags), m;
    while ((m = re.exec(text)) !== null) {
      var g = {}, order = p[1];
      for (var i = 0; i < 3; i++) g[order[i]] = m[i + 1];
      var month = /^\d+$/.test(g.m) ? parseInt(g.m, 10) : MONTHS[g.m.toLowerCase().slice(0, 3)];
      var day = parseInt(g.d, 10), year = parseInt(g.y, 10);
      var dt = new Date(Date.UTC(year, month - 1, day));
      if (!month || dt.getUTCDate() !== day) continue;
      var start = m.index, end = m.index + m[0].length;
      var overlaps = spans.some(function (s) { return start < s[1] && s[0] < end; });
      if (!overlaps) spans.push([start, end, year + '-' + pad_(month) + '-' + pad_(day)]);
    }
  });
  return spans.sort(function (a, b) { return a[0] - b[0]; });
}

/** Returns {deadline, event} as 'YYYY-MM-DD' strings or ''. */
function extractDates(text) {
  var out = { deadline: '', event: '' };
  findDates(text).forEach(function (s) {
    var windowText = text.slice(Math.max(0, s[0] - 60), s[0]).split(/[.;!?|\n]\s/).pop();
    if (DEADLINE_CUES.test(windowText)) { if (!out.deadline) out.deadline = s[2]; }
    else if (!out.event) out.event = s[2];
  });
  return out;
}

/** Tag one item. opts: defaultKind, sourceTopics, defaultRegion. */
function classifyItem(title, summary, opts) {
  opts = opts || {};
  var text = title + '\n' + (summary || '');
  var topics = topicsIn(text);
  (opts.sourceTopics || []).forEach(function (t) { if (topics.indexOf(t) < 0) topics.push(t); });
  topics = TOPIC_ORDER.filter(function (k) { return topics.indexOf(k) >= 0; });
  var kind = kindOf(title, '') || kindOf(summary || '', opts.defaultKind || 'blog');
  var region = regionOf(text);
  if (region === 'international' && opts.defaultRegion) region = opts.defaultRegion;
  var d = extractDates(text);
  var score = topics.length + 0.5 * topicsIn(title).length;
  if (topics.length >= 2) score += 1;
  if (['cfp', 'conference', 'workshop'].indexOf(kind) >= 0) score += 0.5;
  return { topics: topics, kind: kind, region: region, deadline: d.deadline,
    event: d.event, score: Math.round(score * 100) / 100 };
}

if (typeof module !== 'undefined') {
  module.exports = { classifyItem: classifyItem, extractDates: extractDates, topicsIn: topicsIn, regionOf: regionOf };
}
