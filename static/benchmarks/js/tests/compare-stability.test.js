const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const stability = require('../compare-stability.js');
const correlation = require('../compare-correlation.js');

test('builds historical snapshots and preserves the latest date', () => {
    assert.deepEqual(
        stability.stabilitySnapshotDates('2020-08-27', '2020-10-14'),
        ['2020-08-31', '2020-09-30', '2020-10-14']
    );
});

test('uses quarterly snapshots before the latest year', () => {
    const dates = stability.stabilitySnapshotDates('2020-01-01', '2022-08-02');

    assert.equal(dates.includes('2020-01-31'), false);
    assert.equal(dates.includes('2020-03-31'), true);
    assert.equal(dates.includes('2021-09-30'), true);
    assert.equal(dates.includes('2021-10-31'), true);
    assert.equal(dates.at(-1), '2022-08-02');
});

test('uses the scatterplot paired-score rule for historical correlations', () => {
    const result = stability.pairedCorrelation([
        {'left-score': 1, 'left-is_complete': 1, 'right-score': 2, 'right-is_complete': 1},
        {'left-score': 2, 'left-is_complete': 1, 'right-score': 4, 'right-is_complete': 1},
        {'left-score': 0, 'left-is_complete': 1, 'right-score': 0, 'right-is_complete': 1},
        {'left-score': '', 'left-is_complete': 0, 'right-score': 8, 'right-is_complete': 1}
    ], 'left', 'right');

    assert.equal(result.r, 1);
    assert.equal(result.n, 3);
});

test('builds stability snapshots incrementally between scheduled tasks', async () => {
    const payload = {
        domain: 'vision',
        datetime_range: {min: '2025-01-01', max: '2025-02-28'},
        benchmarks: [
            {id: 'average_vision_v0', type_id: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'left_v0', type_id: 'left', parent_id: 'average_vision_v0', is_leaf: true, is_engineering: false, versions: [{version: 0}]},
            {id: 'right_v0', type_id: 'right', parent_id: 'average_vision_v0', is_leaf: true, is_engineering: false, versions: [{version: 0}]}
        ],
        models: [
            {id: 1, name: 'one', submission_timestamp: null, scores: {left: [{version: 0, value: 1}], right: [{version: 0, value: 2}]}},
            {id: 2, name: 'two', submission_timestamp: null, scores: {left: [{version: 0, value: 2}], right: [{version: 0, value: 4}]}}
        ]
    };
    const options = {
        firstBenchmarkId: 'left_v0',
        secondBenchmarkId: 'right_v0',
        dates: ['2025-01-31', '2025-02-28']
    };
    const tasks = [];
    const resultPromise = stability.buildStabilitySeriesIncrementally(
        payload,
        options,
        callback => tasks.push(callback)
    );

    assert.equal(tasks.length, 1);
    while (tasks.length) tasks.shift()();
    const result = await resultPromise;

    assert.deepEqual(result, stability.buildStabilitySeries(payload, options));
    assert.equal(result.length, 2);
});

test('resolves the correlation helper after stability initializes', () => {
    const source = fs.readFileSync(path.join(__dirname, '../compare-stability.js'), 'utf8');
    const browserContext = {CompareDashboardCore: {}};
    vm.createContext(browserContext);
    vm.runInContext(source, browserContext);

    browserContext.CompareCorrelationCore = correlation;
    browserContext.CompareSampleSize = require('../compare-sample-size.js');
    const result = browserContext.CompareStabilityCore.pairedCorrelation([
        {'left-score': 1, 'left-is_complete': 1, 'right-score': 2, 'right-is_complete': 1},
        {'left-score': 2, 'left-is_complete': 1, 'right-score': 4, 'right-is_complete': 1},
        {'left-score': 3, 'left-is_complete': 1, 'right-score': 6, 'right-is_complete': 1}
    ], 'left', 'right');

    assert.equal(result.r, 1);
    assert.equal(result.n, 3);
});

test('exports readable stability data without benchmark ids', () => {
    const csv = stability.stabilityToCsv([
        {date: '2026-07-31', r: 0.42, n: 18},
        {date: '2026-08-02', r: null, n: 1}
    ], {
        firstLabel: 'Neural',
        secondLabel: 'Behavioral',
        minimumCompleteness: 50
    });

    assert.match(csv, /horizontal_benchmark,vertical_benchmark/);
    assert.match(csv, /Neural,Behavioral,50/);
    assert.equal(csv.includes('_id'), false);
});

test('reduces compact timeline dates to three readable ticks', () => {
    assert.deepEqual(stability.compactDateTicks([
        '2020-03-31', '2021-03-31', '2022-03-31', '2023-03-31', '2024-03-31'
    ]), [
        {value: '2020-03-31', label: '2020-03'},
        {value: '2022-03-31', label: '2022-03'},
        {value: '2024-03-31', label: '2024-03'}
    ]);
});

test('makes the compact timeline static and the expanded timeline interactive', () => {
    const series = [
        {date: '2025-03-31', r: 0.4, n: 20},
        {date: '2026-08-02', r: 0.6, n: 40}
    ];
    const compact = stability.buildPlotlyStability(series, {compact: true});
    const expanded = stability.buildPlotlyStability(series, {compact: false});

    assert.equal(compact.config.staticPlot, true);
    assert.equal(compact.config.displayModeBar, false);
    assert.deepEqual(compact.layout.yaxis.tickvals, [-1, 0, 1]);
    assert.equal(compact.layout.xaxis.tickvals.length, 2);
    assert.equal(expanded.config.staticPlot, false);
    assert.equal(expanded.config.displayModeBar, true);
    assert.equal(expanded.layout.hovermode, 'x unified');
    assert.equal(expanded.layout.xaxis.title, 'Wayback date');
    assert.equal(expanded.layout.yaxis.title.text, 'Pearson r');
    assert.equal(expanded.layout.yaxis2.title.text, 'Paired models');
    assert.equal(expanded.layout.yaxis.automargin, true);
    assert.equal(expanded.layout.yaxis2.automargin, true);
});

// 60 models: resolveCohortSteps yields inside each snapshot, so one snapshot spans several tasks.
function manyModelPayload() {
    const models = Array.from({length: 60}, (_, i) => ({
        id: i + 1, name: 'model-' + i,
        submission_timestamp: i % 3 ? '2025-01-1' + (i % 9) + 'T00:00:00Z' : null,
        architecture_family: i % 2 ? 'cnn' : 'vit',
        scores: {
            left: [{version: 0, value: (i * 7) % 11 / 10, timestamp: '2025-0' + (1 + i % 2) + '-05T00:00:00Z'}],
            right: [{version: 0, value: (i * 5) % 13 / 10, timestamp: '2025-01-0' + (1 + i % 8) + 'T00:00:00Z'}]
        }
    }));
    return {
        domain: 'vision',
        datetime_range: {min: '2025-01-01', max: '2025-02-28'},
        benchmarks: [
            {id: 'average_vision_v0', type_id: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'left_v0', type_id: 'left', parent_id: 'average_vision_v0', is_leaf: true, is_engineering: false, versions: [{version: 0}]},
            {id: 'right_v0', type_id: 'right', parent_id: 'average_vision_v0', is_leaf: true, is_engineering: false, versions: [{version: 0}]}
        ],
        models
    };
}

test('resolveCohortSteps returns the same cohort as resolveCohort and yields inside the model loop', () => {
    const dashboard = require('../compare-dashboard.js');
    const payload = manyModelPayload();
    const state = {asOfDate: '2025-01-31', comparisonBenchmarkIds: ['left_v0', 'right_v0'], minimumCompleteness: 50};
    const steps = dashboard.resolveCohortSteps(payload, state);
    let count = 0;
    let step = steps.next();
    while (!step.done) { count++; step = steps.next(); }
    assert.deepEqual(step.value, dashboard.resolveCohort(payload, state));
    assert.equal(count, 3);  // after models 25 and 50, and before the ranking
});

test('an incremental series with one step per task equals the series built at once', async () => {
    const payload = manyModelPayload();
    const options = {firstBenchmarkId: 'left_v0', secondBenchmarkId: 'right_v0', metadataFilters: {architecture_family: ['cnn']},
        dates: ['2025-01-10', '2025-01-20', '2025-01-31', '2025-02-28']};
    const tasks = [];
    const noTime = {didTimeout: false, timeRemaining: () => 0};  // an idle period that is already over
    const resultPromise = stability.buildStabilitySeriesIncrementally(payload, options, callback => tasks.push(callback));
    let count = 0;
    while (tasks.length) { count++; tasks.shift()(noTime); }
    assert.deepEqual(await resultPromise, stability.buildStabilitySeries(payload, options));
    assert.equal(count, 4 * 4);  // 4 steps per snapshot, one step per task
});

test('an incremental series stops when it is cancelled between steps', async () => {
    const payload = manyModelPayload();
    const options = {firstBenchmarkId: 'left_v0', secondBenchmarkId: 'right_v0', dates: ['2025-01-31', '2025-02-28']};
    const tasks = [];
    let cancelled = false;
    const resultPromise = stability.buildStabilitySeriesIncrementally(payload, options, callback => tasks.push(callback), () => cancelled);
    tasks.shift()({didTimeout: false, timeRemaining: () => 0});
    cancelled = true;
    while (tasks.length) tasks.shift()();
    assert.equal(await resultPromise, null);
});

test('one click on a stability export of a due series builds it and downloads it', async () => {
    const payload = manyModelPayload();
    const elements = {};
    function element(id, extra) {
        elements[id] = Object.assign({
            id, style: {}, disabled: false, handlers: {}, classList: {toggle() {}},
            parentNode: {insertBefore() {}}, setAttribute() {}, querySelector() { return null; },
            addEventListener(type, handler) { (this.handlers[type] = this.handlers[type] || []).push(handler); }
        }, extra);
        return elements[id];
    }
    ['benchmark-correlation-stability', 'benchmark-correlation-stability-empty', 'benchmark-stability-download-svg',
        'benchmark-stability-download-csv', 'benchmark-stability-expand', 'benchmark-correlation-stability-panel']
        .forEach(id => element(id));
    element('xlabel', {value: 'left_v0', selectedIndex: 0, options: [{text: 'Left'}]});
    element('ylabel', {value: 'right_v0', selectedIndex: 0, options: [{text: 'Right'}]});
    const downloads = [];
    const root = {
        Plotly: {react: () => Promise.resolve(), purge() {}, downloadImage: () => { downloads.push('svg'); return Promise.resolve(); }},
        setTimeout: callback => setImmediate(callback),
        Blob: class { constructor(parts) { this.text = parts.join(''); } },
        URL: {createObjectURL: blob => { downloads.push(blob.text); return 'blob:stability'; }, revokeObjectURL() {}},
        IntersectionObserver: class { observe() {} },  // the panel never comes into view
        addEventListener() {}, innerHeight: 800
    };
    const document = {
        defaultView: root, getElementById: id => elements[id] || null,
        createElement: () => ({style: {}, click() {}, setAttribute() {}}),
        body: {appendChild() {}, removeChild() {}, classList: {toggle() {}}}, addEventListener() {}
    };
    const subscribers = [];
    const state = {asOfDate: '2025-02-28', minimumCompleteness: 0, metadataFilters: {}};
    stability.createStabilityPlot(payload, {
        subscribe: fn => subscribers.push(fn), getState: () => state,
        getResolved: () => ({rows: payload.models}), setAsOfDate() {}
    }, document);
    subscribers.forEach(fn => fn(null, state));  // a change while the panel is off screen: the build is due
    const settle = async () => { for (let i = 0; i < 400; i++) await new Promise(resolve => setImmediate(resolve)); };
    const csv = elements['benchmark-stability-download-csv'];
    csv.handlers.click.forEach(handler => handler());
    await settle();
    assert.equal(downloads.length, 1, 'the first click downloads');
    assert.match(downloads[0], /left_v0|Left/);
    csv.handlers.click.forEach(handler => handler());  // the series is ready: a direct export
    await settle();
    assert.deepEqual(downloads, [downloads[0], downloads[0]]);
    elements['benchmark-stability-download-svg'].handlers.click.forEach(handler => handler());
    await settle();
    assert.equal(downloads[2], 'svg');
});
