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
    DJANGO_DATA: { domain: 'vision', is_profile_view: false, ...djangoData },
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

test('a private rank-1 row on the public leaderboard never gets the mark', () => {
  const rows = [
    { id: 21, rank: 1, public: false, model: { id: 21, name: 'hidden', submitter: 'Me' } },
    { id: 22, rank: 2, public: true, model: { id: 22, name: 'public', submitter: 'X' } },
  ];
  const { champion } = load({ rows });
  assert.equal(champion.findChampionId(), null);
  for (const row of rows) assert.equal(markOf(renderRank(champion, row)), null);
});

// What applyCombinedFilters does on reset: fresh copies of window.originalRowData.
const rebuild = window => window.originalRowData.map(row => ({ ...row }));

for (const includePublic of [true, false]) {
  for (const startPublic of [true, false]) {
    test(`profile view (include_public ${includePublic}, rank 1 ${startPublic ? 'public' : 'private'}): ` +
         'no mark before or after a toggle and reset', () => {
      const rows = [
        { id: 51, rank: 1, public: startPublic, is_owner: true, model: { id: 51, name: 'mine', submitter: 'Ada Lab' } },
        { id: 52, rank: 2, public: true, model: { id: 52, name: 'other', submitter: 'Bo' } },
      ];
      const { window, champion } = load({ rows, djangoData: { is_profile_view: true, include_public: includePublic } });
      const check = row => {
        assert.equal(champion.isChampionRow(row), false);
        assert.equal(markOf(renderRank(champion, row)), null);
      };
      rows.forEach(check);
      const shown = rebuild(window);
      shown[0].public = !startPublic;  // what the toggle does to the displayed copy
      shown.forEach(check);
      rows[0].public = !startPublic;   // and if the source row also changed
      rebuild(window).forEach(check);
      window.activeFilters = defaultFilters();  // reset
      rebuild(window).forEach(check);
      // The same rows on the public leaderboard: the mark follows the current visibility.
      window.DJANGO_DATA.is_profile_view = false;
      assert.equal(champion.isChampionRow(rows[0]), !startPublic);
    });
  }
}


// The ordinary model cell renderer, cut from ag-grid-leaderboard.js and run in the same window.
const GRID_SOURCE = fs.readFileSync(path.join(__dirname, '../ag-grid-leaderboard.js'), 'utf8');
const MODEL_RENDERER_START = GRID_SOURCE.indexOf('function ModelCellRenderer() {}');
const MODEL_RENDERER_END_MARK = 'ModelCellRenderer.prototype.getGui = function() {\n  return this.eGui;\n};';
const MODEL_RENDERER = GRID_SOURCE.slice(
  MODEL_RENDERER_START, GRID_SOURCE.indexOf(MODEL_RENDERER_END_MARK) + MODEL_RENDERER_END_MARK.length);

function renderModel(window, row) {
  const context = { window, document: { createElement: fakeElement } };
  vm.runInNewContext(`${MODEL_RENDERER}\nwindow.__ModelCellRenderer = ModelCellRenderer;`, context);
  const renderer = new window.__ModelCellRenderer();
  renderer.init({ data: row, value: row.model });
  return renderer.getGui();
}

function submitterOf(gui) {
  return gui.children.find(child => /model-submitter/.test(child.className)) || null;
}

const EMAIL_FORMS = [
  'ada@example.org', 'ada\uFF20example.org', 'ada\uFE6Bexample.org',
  'ada\u{E0040}example.org', 'ada \u200B@\u200B example.org',
];

test('model cell renderer source is found in ag-grid-leaderboard.js', () => {
  assert.ok(MODEL_RENDERER_START >= 0);
  assert.ok(MODEL_RENDERER.endsWith(MODEL_RENDERER_END_MARK));
});

for (const text of EMAIL_FORMS) {
  test(`ordinary renderer writes no email-form name (${JSON.stringify(text)}), default and search`, () => {
    const rows = [
      { id: 11, rank: 1, public: true, model: { id: 11, name: 'top', submitter: text } },
      { id: 12, rank: 2, public: true, model: { id: 12, name: 'second', submitter: text } },
    ];
    const { window } = load({ rows });
    // Default view: rank 1 is the champion row; rank 2 is an ordinary row.
    for (const row of rows) assert.equal(submitterOf(renderModel(window, row)), null);
    // A search that retains the rank-1 row removes the mark; the ordinary path runs.
    window.currentSearchQuery = 'top';
    assert.equal(window.LeaderboardChampion.isChampionRow(rows[0]), false);
    const gui = renderModel(window, rows[0]);
    assert.equal(submitterOf(gui), null);
    assert.ok(!JSON.stringify(gui).includes('example.org'));
  });
}

test('ordinary renderer keeps an ordinary name; prominent only on the champion row', () => {
  const { window, rows } = load();
  const champion = submitterOf(renderModel(window, rows[0]));
  assert.equal(champion.className, 'model-submitter champion-submitter');
  assert.equal(champion.textContent, 'Ada Lab');
  assert.equal(submitterOf(renderModel(window, rows[1])).className, 'model-submitter');
  window.currentSearchQuery = 'top';
  const searched = submitterOf(renderModel(window, rows[0]));
  assert.equal(searched.className, 'model-submitter');
  assert.equal(searched.textContent, 'Ada Lab');
  assert.equal(submitterOf(renderModel(window, rows[2])), null);
});

test('client name rule matches the server rule on hidden and cleaned names', () => {
  const { champion } = load();
  assert.equal(champion.publicSubmitterName('Ada\u200B Lab\u0007'), 'Ada Lab');
  assert.equal(champion.publicSubmitterName('Anonymous_User'), null);
  assert.equal(champion.publicSubmitterName('---'), null);
  assert.equal(champion.publicSubmitterName(42), null);
});

test('ordinary rows keep "Anonymous User" as sent; the champion row shows no anonymous name', () => {
  const rows = [
    { id: 11, rank: 1, public: true, model: { id: 11, name: 'top', submitter: 'Anonymous User' } },
    { id: 12, rank: 2, public: true, model: { id: 12, name: 'second', submitter: 'Anonymous User' } },
    { id: 13, rank: 3, public: true, model: { id: 13, name: 'third', submitter: null } },
  ];
  const { window } = load({ rows });
  assert.equal(submitterOf(renderModel(window, rows[0])), null);
  const ordinary = submitterOf(renderModel(window, rows[1]));
  assert.equal(ordinary.className, 'model-submitter');
  assert.equal(ordinary.textContent, 'Anonymous User');
  assert.equal(submitterOf(renderModel(window, rows[2])), null);
  // A search that keeps rank 1 removes the mark: the row looks as on the feature branch.
  window.currentSearchQuery = 'top';
  assert.equal(submitterOf(renderModel(window, rows[0])).textContent, 'Anonymous User');
});
