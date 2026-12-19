// Keyboard access to recorded benchmark version changes in the trend side panels:
// the real page scripts run on a fake DOM; keys move focus and activate as in a browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const { createDocument, pressTab, pressEnter, pressEscape } = require('./fake-dom.js');

// Deferred page callbacks run on the next turns of the event loop, not after a fixed wait:
// setTimeout -> setImmediate (keeps the deferred retry order), animation frame -> microtask.
const tick = () => new Promise(resolve => setImmediate(() => setImmediate(resolve)));

function run(document, scripts, extra) {
  const context = Object.assign({
    document, console, clearTimeout, Promise, AbortController,
    setTimeout: fn => setImmediate(fn), requestAnimationFrame: fn => queueMicrotask(fn),
    Plotly: {
      newPlot: () => Promise.resolve(), react: () => Promise.resolve(),
      relayout() {}, Plots: { resize() {} },
    },
  }, extra || {});
  context.window = context;
  vm.createContext(context);
  ['../trend-hover.js'].concat(scripts).forEach(file => {
    vm.runInContext(fs.readFileSync(path.join(__dirname, file), 'utf8'), context, { filename: file });
  });
  return context;
}

const CHANGE = { date: '2026-01-15', version: 4, summary: 'Normalization <b>corrected</b>.',
                 link: '/blog/noise_ceiling_corrections/', benchmarks: ['MajajHong2015.IT-pls'] };

function trendSpec(withChanges, kind) {
  const points = [
    { lines: ['Dec 2025: 0.30'] },
    { lines: ['Jan 2026: 0.32'] },
    { lines: ['Feb 2026: 0.33'] },
    { lines: ['Dec 2026: 0.35'] },
  ];
  if (withChanges) {
    points[1].versionChanges = [CHANGE];
    points[3].versionChanges = [Object.assign({}, CHANGE, { date: '2026-12-19', version: 2, link: '//evil.example/x',
                                                           benchmarks: ['Zerbe2026_fmri.V1-tau-ridgecv'] })];
  }
  return {
    data: [{ x: ['2025-12-31', '2026-01-31', '2026-02-28', '2026-12-19'], y: [0.3, 0.32, 0.33, 0.35] }],
    layout: {}, config: {},
    trendMeta: Object.assign({ kind, defaultLines: ['Overall summary.'], points, nameColors: [] },
                             withChanges ? { versionChangeHint: 'Diamond markers: benchmark version changes.' } : {}),
  };
}

function texts(ul) { return ul.children.map(li => li.textContent); }

/** Keyboard path through one side panel: select a month, Tab to Details, Esc, select, Release. */
function checkPanel(document, asideSelector, listId) {
  const aside = document.querySelector(asideSelector);
  const ul = document.getElementById(listId);
  const buttons = aside.querySelectorAll('.trend-version-month');
  assert.deepEqual(buttons.map(b => b.textContent), ['2026-01', '2026-12']);
  assert.equal(buttons[0].getAttribute('aria-label'), 'Show the benchmark version changes of 2026-01');
  assert.deepEqual(texts(ul), ['Overall summary.', 'Diamond markers: benchmark version changes.']);

  // Keyboard: focus the first month and press Enter.
  buttons[0].focus();
  pressEnter(document);
  assert.equal(aside.classList.contains('trend-attribution-panel--pinned'), true);
  assert.deepEqual(texts(ul).slice(0, 2), ['Jan 2026: 0.32', 'Benchmark version change:']);
  const item = ul.querySelector('.attr-version-change');
  assert.equal(item.childNodes[0].nodeType, 3);
  assert.equal(item.childNodes[0].data,
    '2026-01-15, version 4: Normalization <b>corrected</b>. (MajajHong2015.IT-pls)');

  // Tab: the next month, then the Details link of the pinned month.
  assert.equal(pressTab(document), buttons[1]);
  const details = pressTab(document);
  assert.equal(details.tagName, 'A');
  assert.equal(details.textContent, 'Details');
  assert.equal(details.getAttribute('href'), '/blog/noise_ceiling_corrections/');
  assert.equal(details.getAttribute('aria-label'), 'Details on the version 4 change of 2026-01-15');

  // Esc releases the pin and restores the summary.
  pressEscape(document);
  assert.equal(aside.classList.contains('trend-attribution-panel--pinned'), false);
  assert.deepEqual(texts(ul), ['Overall summary.', 'Diamond markers: benchmark version changes.']);

  // The second month has an unsafe link: no anchor. Release (a button in the panel) clears.
  buttons[1].focus();
  pressEnter(document);
  assert.equal(ul.querySelector('.attr-version-change a'), null);
  const release = aside.querySelector('.js-trend-reason-release');
  release.focus();
  pressEnter(document);
  assert.equal(aside.classList.contains('trend-attribution-panel--pinned'), false);
  assert.deepEqual(texts(ul), ['Overall summary.', 'Diamond markers: benchmark version changes.']);
}

function comparePage(document) {
  document.body.innerHTML =
    '<select id="model-x-select"></select><select id="model-y-select"></select>' +
    '<section id="compare-trend-box" data-trend-endpoint="/vision/compare/trend_pair/">' +
    '<p id="compare-trend-empty"></p><div id="compare-trend-content">' +
    '<div id="compare-trend-tabs"><ul><li class="is-active" data-tab="score"><a href="#" class="js-compare-trend-tab" data-tab="score">Score</a></li>' +
    '<li data-tab="rank"><a href="#" class="js-compare-trend-tab" data-tab="rank">Rank</a></li></ul></div>' +
    ['score', 'rank'].map(kind =>
      '<div id="compare-trend-panel-' + kind + '" class="trend-tab-panel"><div id="compare-' + kind + '-trend-plot"></div>' +
      '<aside class="trend-attribution-panel" id="aside-' + kind + '"><div class="trend-attribution-title">' + kind + '</div>' +
      '<ul id="compare-' + kind + '-attribution-list"></ul></aside></div>').join('') +
    '</div></section>';
  document.getElementById('model-x-select').value = '1';
  document.getElementById('model-y-select').value = '2';
}

async function loadCompare(withChanges, payload) {
  const document = createDocument();
  comparePage(document);
  const requests = [];
  payload = payload || { score: trendSpec(withChanges, 'score'), rank: trendSpec(withChanges, 'rank') };
  run(document, ['../compare-trend.js'], {
    fetch: url => { requests.push(url); return Promise.resolve({ ok: true, json: () => Promise.resolve(payload) }); },
  });
  await tick();
  assert.match(requests[0], /mid_a=1&mid_b=2/);
  return document;
}

test('compare trend: keyboard reaches the recorded change and its Details link on Score and Rank', async () => {
  const document = await loadCompare(true);
  checkPanel(document, '#aside-score', 'compare-score-attribution-list');
  checkPanel(document, '#aside-rank', 'compare-rank-attribution-list');
});

test('compare trend: no month control without a recorded change', async () => {
  const document = await loadCompare(false);
  assert.equal(document.querySelector('.trend-version-months'), null);
  // Without a record the summary is the server's lines only, with no marker hint.
  assert.deepEqual(texts(document.getElementById('compare-score-attribution-list')), ['Overall summary.']);
});

function modelPage(document, kind, spec) {
  const plotId = 'model-' + kind + '-trend-plot';
  document.body.innerHTML =
    '<div id="trend-tabs"><ul><li class="is-active" data-tab="' + kind + '"><a href="#" class="js-trend-tab" data-tab="' + kind + '">Tab</a></li></ul></div>' +
    '<div id="trend-tab-' + kind + '" class="trend-tab-panel"><div id="' + plotId + '"></div>' +
    '<aside class="trend-attribution-panel" id="model-' + kind + '-attribution-aside"><div class="trend-attribution-title">Why this line moves</div>' +
    '<ul id="model-' + kind + '-attribution-list"></ul></aside></div>' +
    '<div id="trend-tab-rankings" data-defer-rank-hover="false"></div>' +
    '<script id="' + plotId + '-data"></script>';
  document.getElementById(plotId + '-data').textContent = JSON.stringify(spec);
}

async function loadModel(kind, withChanges) {
  const document = createDocument();
  modelPage(document, kind, trendSpec(withChanges, kind));
  run(document, ['../model-score-trend.js']);
  await tick();
  return document;
}

for (const kind of ['score', 'rank']) {
  test(`model trend (${kind}): keyboard reaches the recorded change and its Details link`, async () => {
    const document = await loadModel(kind, true);
    checkPanel(document, `#model-${kind}-attribution-aside`, `model-${kind}-attribution-list`);
  });

  test(`model trend (${kind}): no month control without a recorded change`, async () => {
    const document = await loadModel(kind, false);
    assert.equal(document.querySelector('.trend-version-months'), null);
    assert.deepEqual(texts(document.getElementById(`model-${kind}-attribution-list`)), ['Overall summary.']);
  });
}

test('compare trend: per-model entries name the model and buttons use the model month', async () => {
  const spec = trendSpec(false, 'score');
  spec.trendMeta.versionChangeHint = 'Diamond markers: benchmark version changes.';
  // The same change entered model B's history in January and model A's in February.
  spec.trendMeta.points[1].versionChanges = [Object.assign({}, CHANGE, { month: '2026-01', model: 'model-b' })];
  spec.trendMeta.points[2].versionChanges = [Object.assign({}, CHANGE, { month: '2026-02', model: 'model-a' })];
  const document = await loadCompare(false, { score: spec, rank: null });
  const aside = document.querySelector('#aside-score');
  const buttons = aside.querySelectorAll('.trend-version-month');
  assert.deepEqual(buttons.map(b => b.textContent), ['2026-01', '2026-02']);
  buttons[1].focus();
  pressEnter(document);
  const item = aside.querySelector('.attr-version-change');
  assert.equal(item.childNodes[0].data,
    'model-a: 2026-01-15, version 4: Normalization <b>corrected</b>. (MajajHong2015.IT-pls)');
  assert.equal(pressTab(document).textContent, 'Details');
});
