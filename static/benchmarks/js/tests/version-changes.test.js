const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const CHANGES = [
  { date: '2026-12-19', version: 2, summary: 'Divided by the noise ceiling.', link: '/blog/example/',
    fields: ['Example2026.V1-tau-ridgecv_v2', 'Example2026.IT-tau-ridgecv_v2'] },
  { date: '2026-01-15', version: 4, summary: 'Normalization corrected.', link: '',
    fields: ['Example2015.IT-pls_v4'] },
];
const day = s => Date.parse(s + 'T00:00:00Z');
// Values from the vm sandbox have their own Array prototype; compare plain copies.
const plain = value => JSON.parse(JSON.stringify(value));

// Minimal DOM: enough for renderNotice (createElement, text nodes, children, attributes).
function fakeDocument() {
  function node(tag) {
    return {
      tagName: tag, children: [], attributes: {}, hidden: false, className: '', textContent: '',
      get firstChild() { return this.children[0] || null; },
      appendChild(child) { this.children.push(child); return child; },
      removeChild(child) { this.children.splice(this.children.indexOf(child), 1); },
      setAttribute(name, value) { this.attributes[name] = value; },
      get text() {
        return this.textContent + this.children.map(c => (typeof c.text === 'string' ? c.text : '')).join('');
      },
    };
  }
  const doc = {
    createElement: node,
    createTextNode: value => ({ text: value }),
    elements: {},
    getElementById(id) { return this.elements[id] || null; },
  };
  return doc;
}

function load(extra = {}) {
  const window = { document: extra.document, DJANGO_DATA: { benchmark_changes: CHANGES } };
  const context = { window, console, Date, Set, Object, Array, Number, String, isNaN, setTimeout: () => {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../leaderboard/utilities/version-changes.js'), 'utf8'), context);
  return { context, window, api: window.LeaderboardVersionChanges };
}

test('only changes dated after the past date count', () => {
  const { api } = load();
  assert.deepEqual(plain(api.changesAfter(CHANGES, day('2026-06-30')).map(c => c.date)), ['2026-12-19']);
  assert.deepEqual(plain(api.changesAfter(CHANGES, day('2025-12-31')).map(c => c.date)), ['2026-12-19', '2026-01-15']);
  // The change day itself already shows the new version.
  assert.deepEqual(plain(api.changesAfter(CHANGES, day('2026-12-19'))), []);
  assert.deepEqual(plain(api.changesAfter(CHANGES, null)), []);
  assert.deepEqual(plain(api.changesAfter(undefined, day('2025-12-31'))), []);
});

test('summary counts distinct shown benchmarks and orders changes by date', () => {
  const { api } = load();
  const all = api.summarize(CHANGES, day('2025-12-31'));
  assert.equal(all.count, 3);
  assert.deepEqual(plain(all.items.map(i => i.date)), ['2026-01-15', '2026-12-19']);
  assert.equal(api.noticeText(all), 'Scores at this date use earlier versions of 3 benchmarks.');

  const shown = api.summarize(CHANGES, day('2025-12-31'), new Set(['Example2015.IT-pls_v4']));
  assert.equal(shown.count, 1);
  assert.equal(api.noticeText(shown), 'Scores at this date use earlier versions of 1 benchmark.');
  assert.deepEqual(plain(shown.items[0].fields), ['Example2015.IT-pls_v4']);

  assert.equal(api.summarize(CHANGES, day('2026-12-20')).count, 0);
});

test('cell note names every later change of that benchmark above the shown version', () => {
  const { api } = load();
  assert.equal(api.noteForField(CHANGES, 'Example2015.IT-pls_v4', day('2025-12-31'), '3'),
    'Earlier benchmark version shown. Version 4 from 2026-01-15: Normalization corrected.');
  assert.equal(api.noteForField(CHANGES, 'Example2015.IT-pls_v4', day('2025-12-31'), null),
    'Earlier benchmark version shown. Version 4 from 2026-01-15: Normalization corrected.');
  // Value already of the changed version, field not named, or date after the change: no note.
  assert.equal(api.noteForField(CHANGES, 'Example2015.IT-pls_v4', day('2025-12-31'), 4), null);
  assert.equal(api.noteForField(CHANGES, 'Other.IT-pls_v1', day('2025-12-31'), 0), null);
  assert.equal(api.noteForField(CHANGES, 'Example2015.IT-pls_v4', day('2026-06-30'), 3), null);
});

test('notice renders a keyboard-openable list with links, and hides when empty', () => {
  const document = fakeDocument();
  const el = document.createElement('div');
  el.hidden = true;
  document.elements.waybackVersionNotice = el;
  const { api } = load({ document });

  api.updateNotice(day('2025-12-31'), null);
  assert.equal(el.hidden, false);
  const details = el.children[0];
  assert.equal(details.tagName, 'details');
  assert.equal(details.children[0].tagName, 'summary');
  assert.equal(details.children[0].textContent, 'Scores at this date use earlier versions of 3 benchmarks.');
  const items = details.children[1].children;
  assert.equal(items.length, 2);
  assert.match(items[0].text, /^2026-01-15, version 4: Normalization corrected\. \(Example2015\.IT-pls\)$/);
  assert.match(items[1].text, /Example2026\.V1-tau-ridgecv, Example2026\.IT-tau-ridgecv\) Details$/);
  const link = items[1].children.find(c => c.tagName === 'a');
  assert.equal(link.href, '/blog/example/');
  assert.equal(link.attributes['aria-label'], 'Details on the version 2 change of 2026-12-19');
  assert.equal(items[0].children.find(c => c.tagName === 'a'), undefined);

  api.updateNotice(null, null);
  assert.equal(el.hidden, true);
  assert.equal(el.children.length, 0);
});

test('wayback filter attaches the reason to a cell that shows an earlier version', () => {
  const window = {
    DJANGO_DATA: { benchmark_changes: CHANGES },
    activeFilters: { min_wayback_timestamp: 1, max_wayback_timestamp: day('2025-12-31') / 1000 },
    filterOptions: { datetime_range: { min_unix: 1, max_unix: day('2026-12-19') / 1000 } },
  };
  const context = { window, console, Date, Set, Object, Array, Number, String, isNaN, parseFloat, Infinity,
                    setTimeout: () => {}, document: { getElementById: () => null } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../leaderboard/utilities/version-changes.js'), 'utf8'), context);
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../leaderboard/filters/filter-coordinator.js'), 'utf8'), context);

  const row = {
    id: 1,
    'Example2015.IT-pls_v4': {
      value: 0.5, version_valid_from: '2026-01-15T00:00:00Z', version_valid_to: null,
      timestamp: '2026-01-20T00:00:00Z',
      historical_versions: { 3: { value: 0.61, score_raw: 0.4, timestamp: '2024-05-01T00:00:00Z',
                                  version_valid_from: '2023-01-01T00:00:00Z', version_valid_to: '2026-01-15T00:00:00Z' } },
    },
    'Current2020.V1-pls_v1': {
      value: 0.4, version_valid_from: '2020-01-01T00:00:00Z', version_valid_to: null, timestamp: '2021-01-01T00:00:00Z',
    },
  };
  const [out] = context.applyWaybackTimestampFilter([row]);
  assert.equal(out['Example2015.IT-pls_v4'].value, '0.61');
  assert.equal(out['Example2015.IT-pls_v4'].versionNote,
    'Earlier benchmark version shown. Version 4 from 2026-01-15: Normalization corrected.');
  assert.equal(out['Current2020.V1-pls_v1'].value, 0.4);
  assert.equal(out['Current2020.V1-pls_v1'].versionNote, undefined);
});
