/**
 * Stands in for the Google Apps Script server when the page is a static site
 * (GitHub Pages). Items come from data.json, rebuilt on GitHub every few hours.
 * Stars, notes, hidden and deleted items, who you follow, people you add and
 * items you add by hand are kept in this browser's local storage only.
 */
(function () {
  var CFG = window.RADAR_STATIC || {};
  var KEY = 'leag-radar:';

  function get(k, d) {
    try { var v = JSON.parse(localStorage.getItem(KEY + k)); return v == null ? d : v; } catch (e) { return d; }
  }
  function put(k, v) { localStorage.setItem(KEY + k, JSON.stringify(v)); }

  var base = null;
  function loadBase() {
    if (!base) {
      base = fetch('data.json', { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error('Could not load data.json (HTTP ' + r.status + ')');
        return r.json();
      });
    }
    return base;
  }

  function allPeople() {
    var unfollowed = get('unfollowed', []), extra = get('extraPeople', []), byName = {};
    (window.PEOPLE_DIRECTORY || []).forEach(function (p) { byName[p.name] = Object.assign({ origin: 'directory' }, p); });
    extra.forEach(function (p) { byName[p.name] = Object.assign({ origin: 'manual', aliases: [], autoMatch: true }, p); });
    return Object.keys(byName).sort().map(function (n) {
      var p = byName[n]; p.following = unfollowed.indexOf(n) < 0; return p;
    });
  }
  function matchers() {
    var m = {};
    allPeople().forEach(function (p) {
      if (p.following && p.autoMatch !== false) m[p.name] = [p.name].concat(p.aliases || []);
    });
    return m;
  }

  /** Items from data.json plus items added by hand, with this browser's stars and notes. */
  function items(data) {
    var flags = get('flags', {}), deleted = get('deleted', []), unfollowed = get('unfollowed', []);
    var known = {};
    allPeople().forEach(function (p) { known[p.name] = p.following; });
    return get('manual', []).concat(data.items).filter(function (it) {
      return deleted.indexOf(it.id) < 0;
    }).map(function (it) {
      var f = flags[it.id] || {};
      var people = String(it.people || '').split(',').filter(function (n) { return n && unfollowed.indexOf(n) < 0; });
      return Object.assign({}, it, {
        starred: f.starred ? 1 : 0, hidden: f.hidden ? 1 : 0, notes: f.notes || it.notes || '',
        people: people.join(',')
      });
    });
  }
  function setFlagValue(id, key, value) {
    var flags = get('flags', {});
    flags[id] = flags[id] || {};
    flags[id][key] = value;
    put('flags', flags);
  }

  // ---- calendar files ------------------------------------------------------
  function icsText(s) {
    return String(s || '').replace(/\\/g, '\\\\').replace(/;/g, '\;').replace(/,/g, '\\,').replace(/\n/g, '\\n').slice(0, 900);
  }
  function ymd(iso) { return iso.replace(/-/g, ''); }
  function nextDay(iso) {
    var d = new Date(iso + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10).replace(/-/g, '');
  }
  function ics(list) {
    var stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z';
    var out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//LEAG Radar//EN', 'CALSCALE:GREGORIAN', 'X-WR-CALNAME:LEAG Radar'];
    list.forEach(function (it) {
      [['deadline', 'Deadline: '], ['event_date', '']].forEach(function (pair) {
        var field = pair[0], label = pair[1];
        if (!it[field]) return;
        var desc = [it.url, it.location ? 'Where: ' + it.location : '', it.notes ? 'Notes: ' + it.notes : '',
          String(it.summary || '').slice(0, 500), 'Saved from LEAG Radar'].filter(String).join('\n\n');
        out.push('BEGIN:VEVENT', 'UID:' + it.id + '-' + field + '@leag-radar', 'DTSTAMP:' + stamp,
          'DTSTART;VALUE=DATE:' + ymd(it[field]), 'DTEND;VALUE=DATE:' + nextDay(it[field]),
          'SUMMARY:' + icsText(label + it.title), 'URL:' + it.url, 'DESCRIPTION:' + icsText(desc));
        if (it.location) out.push('LOCATION:' + icsText(it.location));
        (field === 'deadline' ? ['-P7D', '-P1D'] : ['-P1D']).forEach(function (t) {
          out.push('BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:' + t, 'DESCRIPTION:' + icsText(label + it.title), 'END:VALARM');
        });
        out.push('END:VEVENT');
      });
    });
    out.push('END:VCALENDAR');
    return out.join('\r\n') + '\r\n';
  }
  function download(name, text) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/calendar' }));
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
  }
  var IMPORT_HELP = 'To add it to Google Calendar, open Google Calendar on a computer and go to ' +
    'Settings › Import & export › Import. Apple Calendar and Outlook open the file directly.';

  function refreshMessage() {
    if (CFG.actionsUrl) window.open(CFG.actionsUrl, '_blank', 'noopener');
    return 'This site is rebuilt on GitHub every ' + (CFG.refreshHours || 6) + ' hours. ' +
      (CFG.actionsUrl ? 'To refresh now, click "Run workflow" on the GitHub page that just opened. ' : '') +
      'The new data shows up here a few minutes after the run finishes.';
  }

  // ---- what the page calls ---------------------------------------------------
  var API = {
    getData: function () {
      return loadBase().then(function (data) {
        return JSON.stringify({
          items: items(data), sources: data.sources || [], people: allPeople(),
          journals: window.JOURNALS || [], blogs: window.BLOGS || [],
          lastSummary: data.lastSummary || '', sheetUrl: CFG.actionsUrl || '#'
        });
      });
    },
    setFlag: function (id, flag, value) {
      if (['starred', 'hidden'].indexOf(flag) < 0) throw new Error('bad flag');
      setFlagValue(id, flag, !!value);
      return true;
    },
    saveNotes: function (id, notes) { setFlagValue(id, 'notes', String(notes || '').slice(0, 2000)); return true; },
    deleteItem: function (id) {
      var manual = get('manual', []), left = manual.filter(function (i) { return i.id !== id; });
      if (left.length !== manual.length) { put('manual', left); return true; }
      var deleted = get('deleted', []);
      if (deleted.indexOf(id) < 0) deleted.push(id);
      put('deleted', deleted);
      return true;
    },
    setFollowing: function (name, value) {
      var unfollowed = get('unfollowed', []).filter(function (n) { return n !== name; });
      if (!value) unfollowed.push(name);
      put('unfollowed', unfollowed);
      return true;
    },
    addPerson: function (p) {
      var name = String(p.name || '').trim();
      if (!name) throw new Error('A name is needed.');
      var extra = get('extraPeople', []).filter(function (x) { return x.name !== name; });
      extra.push({ name: name, institution: String(p.institution || ''), country: String(p.country || ''),
        fields: p.fields || [], focus: String(p.focus || ''),
        aliases: String(p.aliases || '').split(';').map(function (s) { return s.trim(); }).filter(String) });
      put('extraPeople', extra);
      return true;
    },
    removePerson: function (name) {
      put('extraPeople', get('extraPeople', []).filter(function (x) { return x.name !== name; }));
      return true;
    },
    addManual: function (form) {
      var title = String(form.title || '').trim(), url = String(form.url || '').trim();
      if (!title || !/^https?:\/\//.test(url)) throw new Error('A title and a link starting with http(s):// are needed.');
      var t = window.classifyItem(title, form.summary || '', { url: url, people: matchers() });
      var today = new Date().toISOString().slice(0, 10);
      var manual = get('manual', []);
      manual.unshift({
        id: 'm' + Date.now().toString(36), title: title, url: url, summary: String(form.summary || ''),
        source: form.source || 'Added by hand', kind: form.kind || t.kind, region: form.region || t.region,
        topics: (form.topics && form.topics.length ? form.topics : t.topics).join(','),
        deadline: form.deadline || t.deadline || '', event_date: form.event_date || t.event || '',
        published: today, first_seen: new Date().toISOString(), score: t.score + 2, notes: form.notes || '',
        prestige: t.prestige ? 1 : 0, people: (t.people || []).join(','), location: ''
      });
      put('manual', manual);
      return true;
    },
    addToCalendar: function (id) {
      return API.getData().then(function (json) {
        var it = JSON.parse(json).items.filter(function (i) { return i.id === id; })[0];
        if (!it) throw new Error('Item not found');
        download('leag-radar-' + id + '.ics', ics([it]));
        return 'Calendar file downloaded, with reminders. ' + IMPORT_HELP;
      });
    },
    addStarredToCalendar: function () {
      return API.getData().then(function (json) {
        var today = new Date().toISOString().slice(0, 10);
        var list = JSON.parse(json).items.filter(function (i) {
          return i.starred && ((i.deadline && i.deadline >= today) || (i.event_date && i.event_date >= today));
        });
        if (!list.length) return 'No upcoming starred items with a date.';
        download('leag-radar-starred.ics', ics(list));
        return 'Calendar file with ' + list.length + ' starred item(s) downloaded. ' + IMPORT_HELP;
      });
    },
    refreshNow: function () { return refreshMessage(); }
  };

  function runner() {
    var ok = function () {}, bad = function (e) { alert(e && e.message || e); };
    var r = {
      withSuccessHandler: function (f) { ok = f; return r; },
      withFailureHandler: function (f) { bad = f; return r; }
    };
    Object.keys(API).forEach(function (name) {
      r[name] = function () {
        var args = arguments, value;
        try { value = API[name].apply(null, args); } catch (e) { setTimeout(function () { bad(e); }, 0); return; }
        Promise.resolve(value).then(function (v) { ok(v); }, function (e) { bad(e); });
      };
    });
    return r;
  }
  window.google = { script: { get run() { return runner(); } } };

  // ---- wording that differs from the Google version ---------------------------
  document.addEventListener('DOMContentLoaded', function () {
    var b = document.getElementById('refresh');
    if (b) { b.textContent = 'Refresh on GitHub'; b.title = 'Opens the GitHub page where you can start a refresh'; }
    var sheet = document.getElementById('sheetLink');
    if (sheet && sheet.parentNode) {
      sheet.parentNode.innerHTML = 'This site is rebuilt on GitHub every ' + (CFG.refreshHours || 6) + ' hours. ' +
        'To change the sources, edit <code>sources.toml</code> in the repository. ' +
        '<a id="sheetLink" target="_blank" rel="noopener">See the runs on GitHub</a>.';
    }
    [].forEach.call(document.querySelectorAll('a[onclick^="addAllStarred"]'), function (a) {
      a.textContent = 'Download starred as a calendar file (.ics)';
    });
    var main = document.querySelector('main');
    if (main) {
      var note = document.createElement('p');
      note.className = 'muted';
      note.style.margin = '0 0 .75rem';
      note.textContent = 'Stars, notes, hidden items, people you follow and anything you add are saved in this browser only.';
      main.insertBefore(note, main.firstChild);
    }
  });
})();
