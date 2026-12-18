const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const LEADERBOARD = path.join(__dirname, '../leaderboard');
const SOURCE = fs.readFileSync(path.join(LEADERBOARD, 'renderers/cell-renderers.js'), 'utf8');
const RANGE = { min_unix: 1598486400, max_unix: 1797608325 };
// UTC midnight of the last day: the end value the language slider starts with.
const LANGUAGE_DEFAULT_MAX = 1797552000;

function fakeElement(tag) {
  return {
    tag, className: '', textContent: '', title: '', children: [], attributes: {}, style: {},
    appendChild(child) { this.children.push(child); return child; },
    setAttribute(name, value) { this.attributes[name] = String(value); },
  };
}

function defaultFilters() {
  return {
    architecture: [], model_family: [], training_dataset: [], task_specialization: [],
    runnable_only: false, benchmark_regions: [], benchmark_species: [], benchmark_tasks: [],
    public_data_only: false, min_wayback_timestamp: RANGE.min_unix,
    max_wayback_timestamp: LANGUAGE_DEFAULT_MAX,
  };
}

function load({ rows, djangoData = {}, displayed, urlState = false } = {}) {
  rows = rows || [
    { id: 11, rank: 1, public: true, model: { id: 11, name: 'top', submitter: 'Ada Lab' } },
    { id: 12, rank: 2, public: true, model: { id: 12, name: 'second', submitter: 'Bo' } },
    { id: 13, rank: 3, public: false, model: { id: 13, name: 'third', submitter: null } },
  ];
  const window = {
    DJANGO_DATA: { domain: 'vision', is_profile_view: false, include_public: true, ...djangoData },
    originalRowData: rows,
    activeFilters: defaultFilters(),
    filterOptions: { datetime_range: { ...RANGE } },
    currentSearchQuery: null,
    filteredOutBenchmarks: new Set(),
    globalGridApi: { getDisplayedRowCount: () => (displayed == null ? rows.length : displayed) },
  };
  // Vision loads the URL state module; language does not.
  if (urlState) window.LeaderboardURLState = {};
  vm.runInNewContext(SOURCE, { window, document: { createElement: fakeElement }, console });
  return { window, champion: window.LeaderboardChampion, rows };
}

function renderRank(champion, row) {
  const renderer = new champion.RankCellRenderer();
  renderer.init({ data: row, value: row.rank });
  return renderer.getGui();
}

function markOf(gui) {
  return gui.children.find(child => child.attributes['data-champion'] === 'true') || null;
}

test('default view marks only the public rank-1 row with an accessible gold #1', () => {
  const { champion, rows } = load();
  const mark = markOf(renderRank(champion, rows[0]));
  assert.ok(mark);
  assert.equal(mark.className, 'champion-mark');
  assert.equal(mark.textContent, '1');  // CSS draws the "#"; the text stays a parseable rank
  assert.match(mark.attributes['aria-label'], /current #1 model overall/);
  for (const row of rows.slice(1)) {
    const gui = renderRank(champion, row);
    assert.equal(markOf(gui), null);
    assert.equal(gui.textContent, String(row.rank));
  }
  assert.equal(champion.isChampionRow(rows[0]), true);
  assert.equal(champion.isChampionRow(rows[1]), false);
});

const FILTERS = {
  'model property list': w => { w.activeFilters.architecture = ['DCNN']; },
  'runnable only': w => { w.activeFilters.runnable_only = true; },
  'public data only': w => { w.activeFilters.public_data_only = true; },
  'benchmark region': w => { w.activeFilters.benchmark_regions = ['V1']; },
  'benchmark selection': w => { w.filteredOutBenchmarks.add('MajajHong2015.IT-pls'); },
  'search': w => { w.currentSearchQuery = { type: 'OR', parts: [] }; },
  'wayback start date': w => { w.activeFilters.min_wayback_timestamp = RANGE.min_unix + 86400 * 30; },
  'wayback end date': w => { w.activeFilters.max_wayback_timestamp = RANGE.max_unix - 86400 * 30; },
  'wayback end on the previous day, no row removed': w => {
    w.activeFilters.max_wayback_timestamp = LANGUAGE_DEFAULT_MAX - 86400;
  },
  'range slider that removes rows': w => { w.globalGridApi.getDisplayedRowCount = () => 2; },
};

for (const [name, apply] of Object.entries(FILTERS)) {
  test(`${name} removes the mark and does not move it; reset restores it`, () => {
    const { window, champion, rows } = load();
    apply(window);
    assert.equal(champion.isRankingFiltered(), true);
    for (const row of rows) assert.equal(markOf(renderRank(champion, row)), null);
    // Reset to the default state (what resetAllFilters and an empty search do)
    window.activeFilters = defaultFilters();
    window.filteredOutBenchmarks = new Set();
    window.currentSearchQuery = null;
    window.globalGridApi.getDisplayedRowCount = () => rows.length;
    assert.equal(champion.isRankingFiltered(), false);
    assert.ok(markOf(renderRank(champion, rows[0])));
  });
}

// The real default of each domain, produced by the real filter code.
function languageDefaultFromSlider() {
  // range-filters.js reads the date inputs that template-initialization.js fills.
  const day = ts => new Date(ts * 1000).toISOString().split('T')[0];
  const el = (extra = {}) => ({ dataset: {}, style: {}, classList: { add() {} }, addEventListener() {}, ...extra });
  const minInput = el({ value: day(RANGE.min_unix) });
  const maxInput = el({ value: day(RANGE.max_unix) });
  const group = { querySelector: sel => ({ '#waybackDateMin': minInput, '.range-input-min': minInput,
                                          '.range-input-max': maxInput }[sel] || null) };
  const parts = { '.handle-min': el({ dataset: { value: String(RANGE.min_unix) } }),
                  '.handle-max': el({ dataset: { value: String(RANGE.max_unix) } }), '.slider-range': el() };
  const container = { dataset: { min: String(RANGE.min_unix), max: String(RANGE.max_unix) },
                      querySelector: sel => parts[sel], closest: () => group };
  const window = { activeFilters: {} };
  const context = { window, document: { addEventListener() {} }, console, setTimeout, clearTimeout };
  vm.runInNewContext(fs.readFileSync(path.join(LEADERBOARD, 'filters/range-filters.js'), 'utf8'), context);
  window.LeaderboardRangeFilters.initializeDualHandleSlider(container);
  return window.activeFilters;
}

function visionDefaultFromURLState() {
  const window = { location: { search: '' }, activeFilters: {}, filterOptions: { datetime_range: { ...RANGE } } };
  const document = { getElementById: () => null, querySelector: () => null, querySelectorAll: () => [] };
  const context = { window, document, URLSearchParams, console, setTimeout: () => {} };
  vm.runInNewContext(fs.readFileSync(path.join(LEADERBOARD, 'navigation/url-state.js'), 'utf8'), context);
  window.LeaderboardURLState.parseURLFilters();
  return window.activeFilters;
}

test('language: the real slider default is no filter; one second earlier is a filter', () => {
  const real = languageDefaultFromSlider();
  assert.equal(real.max_wayback_timestamp, LANGUAGE_DEFAULT_MAX);
  const { window, champion, rows } = load();
  window.activeFilters.min_wayback_timestamp = real.min_wayback_timestamp;
  window.activeFilters.max_wayback_timestamp = real.max_wayback_timestamp;
  assert.equal(champion.isRankingFiltered(), false);
  assert.ok(markOf(renderRank(champion, rows[0])));
  window.activeFilters.max_wayback_timestamp = real.max_wayback_timestamp - 1;
  assert.equal(champion.isRankingFiltered(), true);
});

test('vision: the real URL-state default is no filter; the last-day midnight is a filter', () => {
  const real = visionDefaultFromURLState();
  assert.equal(real.max_wayback_timestamp, RANGE.max_unix);
  const { window, champion, rows } = load({ urlState: true });
  window.activeFilters.min_wayback_timestamp = real.min_wayback_timestamp;
  window.activeFilters.max_wayback_timestamp = real.max_wayback_timestamp;
  assert.equal(champion.isRankingFiltered(), false);
  assert.ok(markOf(renderRank(champion, rows[0])));
  // Exact timestamps: the real filter cuts scores after this point, so the mark hides.
  window.activeFilters.max_wayback_timestamp = LANGUAGE_DEFAULT_MAX;
  assert.equal(champion.isRankingFiltered(), true);
});

test('wayback values cleared by reset are no filter', () => {
  const { window, champion } = load({ urlState: true });
  window.activeFilters.min_wayback_timestamp = null;
  window.activeFilters.max_wayback_timestamp = null;
  assert.equal(champion.isRankingFiltered(), false);
});

test('visibility change on the same row and array: mark goes and comes back', () => {
  const { champion, rows } = load();
  assert.equal(champion.findChampionId(), 11);
  rows[0].public = false;  // what the profile toggle does in place
  assert.equal(champion.findChampionId(), null);
  assert.equal(champion.isChampionRow(rows[0]), false);
  assert.equal(markOf(renderRank(champion, rows[0])), null);
  rows[0].public = true;
  assert.equal(champion.findChampionId(), 11);
  assert.ok(markOf(renderRank(champion, rows[0])));
});

test('a filtered copy of the row that the toggle made private gets no mark', () => {
  const { champion, rows } = load();
  const copy = { ...rows[0], public: false };
  assert.equal(champion.isChampionRow(copy), false);
  assert.equal(markOf(renderRank(champion, copy)), null);
});

test('the profile toggle redraws its row after a visibility change', async () => {
  const redrawn = [];
  let resolveDone;
  const done = new Promise(resolve => { resolveDone = resolve; });
  const toggle = fakeElement('button');
  const eGui = fakeElement('div');
  const window = { globalGridApi: { redrawRows: arg => { redrawn.push(arg); resolveDone(); } } };
  const document = {
    createElement: fakeElement, cookie: '',
    body: { appendChild() {} },
  };
  const context = {
    window, document, console, setTimeout: () => {},
    fetch: async () => ({ ok: true, json: async () => ({}) }),
  };
  vm.runInNewContext(SOURCE, context);
  const renderer = new window.LeaderboardRenderers.PublicToggleCellRenderer();
  renderer.eGui = Object.assign(eGui, { querySelector: () => toggle });
  renderer.getCookie = () => '';
  const node = { id: 'n1' };
  const params = { node, data: { id: 11, public: true, model: { name: 'top' } } };
  renderer.handleToggle(params);
  await done;
  assert.equal(params.data.public, false);
  assert.equal(redrawn.length, 1);
  assert.equal(redrawn[0].rowNodes.length, 1);
  assert.equal(redrawn[0].rowNodes[0], node);
});

test('a private rank-1 row never gets the mark', () => {
  const rows = [
    { id: 21, rank: 1, public: false, is_owner: true, model: { id: 21, name: 'mine', submitter: 'Me' } },
    { id: 22, rank: 2, public: true, model: { id: 22, name: 'public', submitter: 'X' } },
  ];
  const { champion } = load({ rows, djangoData: { is_profile_view: true, include_public: true } });
  assert.equal(champion.findChampionId(), null);
  for (const row of rows) assert.equal(markOf(renderRank(champion, row)), null);
});

test('a profile view of only the owner models shows no mark', () => {
  const rows = [{ id: 31, rank: 1, public: true, is_owner: true, model: { id: 31, name: 'mine', submitter: 'Me' } }];
  const { champion } = load({ rows, djangoData: { is_profile_view: true, include_public: false } });
  assert.equal(champion.findChampionId(), null);
  assert.equal(markOf(renderRank(champion, rows[0])), null);
});

test('a tied or absent rank 1 shows no mark', () => {
  const tied = [
    { id: 41, rank: 1, public: true, model: { id: 41, name: 'a' } },
    { id: 42, rank: 1, public: true, model: { id: 42, name: 'b' } },
  ];
  assert.equal(load({ rows: tied }).champion.findChampionId(), null);
  const absent = [{ id: 43, rank: 2, public: true, model: { id: 43, name: 'c' } }];
  assert.equal(load({ rows: absent }).champion.findChampionId(), null);
});

test('champion submitter shows the display name, never an anonymous one', () => {
  const { champion } = load();
  assert.equal(champion.championSubmitterName({ model: { submitter: ' Ada Lab ' } }), 'Ada Lab');
  assert.equal(champion.championSubmitterName({ model: { submitter: 'Anonymous User' } }), null);
  assert.equal(champion.championSubmitterName({ model: { submitter: 'anonymous user' } }), null);
  assert.equal(champion.championSubmitterName({ model: { submitter: null } }), null);
  assert.equal(champion.championSubmitterName({ model: { submitter: '  ' } }), null);
});

test('champion submitter never shows text in the form of an email address', () => {
  const { champion } = load();
  for (const text of ['ada@example.org', 'ADA@EXAMPLE.ORG', ' ada @ example . org ', 'Ada Lab <ada@lab.edu>',
                      '@lab.edu', 'ada\uFF20example.org', 'ada\uFE6Bexample.org']) {
    assert.equal(champion.championSubmitterName({ model: { submitter: text } }), null, text);
  }
  assert.equal(champion.championSubmitterName({ model: { submitter: 'Ada Lab (MIT)' } }), 'Ada Lab (MIT)');
});

// Real toggle on a displayed copy, as vision renders after computeFilteredScores.
async function toggleCopy(window, copy, node) {
  let resolveDone;
  const done = new Promise(resolve => { resolveDone = resolve; });
  window.globalGridApi.redrawRows = () => resolveDone();
  const renderer = new window.LeaderboardRenderers.PublicToggleCellRenderer();
  renderer.eGui = Object.assign(fakeElement('div'), { querySelector: () => fakeElement('button') });
  renderer.getCookie = () => '';
  renderer.handleToggle({ node, data: copy });
  await done;
}

function loadWithToggle() {
  const rows = [
    { id: 11, rank: 1, public: true, is_owner: true, model: { id: 11, name: 'top', submitter: 'Ada Lab' } },
    { id: 12, rank: 2, public: true, model: { id: 12, name: 'second', submitter: 'Bo' } },
  ];
  const window = {
    DJANGO_DATA: { domain: 'vision', is_profile_view: true, include_public: true, row_data: rows },
    originalRowData: rows, activeFilters: defaultFilters(), filterOptions: { datetime_range: { ...RANGE } },
    currentSearchQuery: null, filteredOutBenchmarks: new Set(),
    globalGridApi: { getDisplayedRowCount: () => rows.length },
  };
  const context = {
    window, console, setTimeout: () => {},
    document: { createElement: fakeElement, cookie: '', body: { appendChild() {} } },
    fetch: async () => ({ ok: true, json: async () => ({}) }),
  };
  vm.runInNewContext(SOURCE, context);
  return { window, rows, champion: window.LeaderboardChampion };
}

// What applyCombinedFilters does on reset: fresh copies of window.originalRowData.
const rebuild = window => window.originalRowData.map(row => ({ ...row }));

test('toggle on a copy, then rebuild from the original rows: private, then public', async () => {
  const { window, rows, champion } = loadWithToggle();
  const copy = rebuild(window)[0];
  assert.notEqual(copy, rows[0]);
  await toggleCopy(window, copy, { id: 'n1' });
  assert.equal(rows[0].public, false);
  const afterPrivate = rebuild(window)[0];
  assert.notEqual(afterPrivate, copy);
  assert.equal(champion.isChampionRow(afterPrivate), false);
  assert.equal(markOf(renderRank(champion, afterPrivate)), null);

  await toggleCopy(window, afterPrivate, { id: 'n1' });
  assert.equal(rows[0].public, true);
  const afterPublic = rebuild(window)[0];
  assert.equal(champion.isChampionRow(afterPublic), true);
  assert.ok(markOf(renderRank(champion, afterPublic)));
  // The server value stays the first one seen, for the Apply button.
  assert.equal(window.serverVisibilityById.get(11), true);
});

test('Apply button lists a toggled model against its server value', () => {
  const rows = [{ id: 11, public: false, model: { name: 'top' } }];  // originalRowData after a toggle
  const nodes = [{ data: { id: 11, public: false, model: { name: 'top' } } }];
  let onClick, listed;
  const button = { addEventListener: (type, fn) => { onClick = fn; } };
  const window = {
    originalRowData: rows, serverVisibilityById: new Map([[11, true]]),
    globalGridApi: { forEachNode: fn => nodes.forEach(fn) },
  };
  const document = {
    readyState: 'complete', getElementById: () => button, addEventListener() {},
    createElement: () => { throw Error('modal'); },
  };
  const context = { window, document, console, alert: msg => { listed = msg; }, fetch: () => {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../refresh_leaderboard.js'), 'utf8'), context);
  assert.ok(onClick, 'Apply handler registered');
  assert.throws(() => onClick(), /modal/);  // a pending change opens the confirmation modal
  assert.equal(listed, undefined);          // not "No changes to apply."
});
