const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '../leaderboard/renderers/cell-renderers.js'), 'utf8');
const RANGE = { min_unix: 1598486400, max_unix: 1797608325 };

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
    max_wayback_timestamp: RANGE.max_unix - 3600,
  };
}

function load({ rows, djangoData = {}, displayed } = {}) {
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

test('wayback end date on the last day counts as the full range', () => {
  const { window, champion } = load();
  window.activeFilters.max_wayback_timestamp = RANGE.max_unix - 86400 + 60;
  assert.equal(champion.isRankingFiltered(), false);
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
