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

// Recorded benchmark version changes (benchmark_changes.yaml) on the stability timeline.
function versionPayload() {
    const change = {date: '2026-01-15', summary: 'Ceiling <b>corrected</b>.', link: '/blog/noise_ceiling_corrections/'};
    return {benchmarks: [
        {id: 'neural_vision_v0', label: 'neural', is_leaf: false, parent_id: null, versions: [{version: 0}]},
        {id: 'IT_v4', label: 'MajajHong2015.IT-pls', is_leaf: true, parent_id: 'neural_vision_v0', versions: [
            {version: 3, valid_from: '2020-01-01'},
            {version: 4, valid_from: '2026-01-16T00:00:00Z', change}
        ]},
        {id: 'V1_v3', label: 'FreemanZiemba2013.V1-pls', is_leaf: true, parent_id: 'neural_vision_v0', versions: [
            {version: 3, valid_from: null, change: Object.assign({}, change, {link: '//evil.example/x'})}
        ]},
        {id: 'behavior_v0', label: 'behavior', is_leaf: false, parent_id: null, versions: [{version: 0}]},
        {id: 'Old_v2', label: 'Old2019', is_leaf: true, parent_id: 'behavior_v0', versions: [
            {version: 2, valid_from: '2019-01-01', change}
        ]}
    ]};
}

test('version change markers: leaves under the selected benchmarks, inside the plotted range', () => {
    const dates = ['2025-03-31', '2026-06-30'];
    const markers = stability.versionChangeMarkers(versionPayload(), ['neural_vision_v0', 'behavior_v0'], dates);
    // Old2019 lies before the first snapshot; V1 has no valid_from, so the recorded date is used.
    assert.deepEqual(JSON.parse(JSON.stringify(markers)), [
        {date: '2026-01-15', changes: [{benchmark: 'FreemanZiemba2013.V1-pls', version: 3,
            summary: 'Ceiling <b>corrected</b>.', link: ''}]},
        {date: '2026-01-16', changes: [{benchmark: 'MajajHong2015.IT-pls', version: 4,
            summary: 'Ceiling <b>corrected</b>.', link: '/blog/noise_ceiling_corrections/'}]}
    ]);
    assert.deepEqual(stability.versionChangeMarkers(versionPayload(), ['IT_v4'], dates).map(m => m.date), ['2026-01-16']);
    assert.deepEqual(stability.versionChangeMarkers(versionPayload(), ['behavior_v0'], dates), []);
    assert.deepEqual(stability.versionChangeMarkers(versionPayload(), ['IT_v4'], []), []);
});

test('version change markers add one escaped diamond trace and leave the plotted values alone', () => {
    const series = [{date: '2025-03-31', r: 0.4, n: 20}, {date: '2026-06-30', r: 0.6, n: 40}];
    const plain = stability.buildPlotlyStability(series, {compact: false});
    const markers = stability.versionChangeMarkers(versionPayload(), ['IT_v4'], series.map(p => p.date));
    const marked = stability.buildPlotlyStability(series, {compact: false, versionMarkers: markers});

    assert.equal(plain.data.length, 2);
    assert.equal(marked.data.length, 3);
    assert.deepEqual(marked.data.slice(0, 2), plain.data);
    assert.deepEqual(marked.layout, plain.layout);
    const trace = marked.data[2];
    assert.equal(trace.marker.symbol, 'diamond');
    assert.deepEqual(trace.x, ['2026-01-16']);
    assert.equal(trace.showlegend, false);
    assert.match(trace.text[0], /MajajHong2015\.IT-pls, version 4 \(2026-01-16\): Ceiling &lt;b&gt;corrected&lt;\/b&gt;\./);
    assert.equal(trace.text[0].includes('<b>'), false);
});

function popupPage() {
    const { createDocument } = require('./fake-dom.js');
    const document = createDocument();
    document.body.innerHTML =
        '<div><button id="info" aria-expanded="false" aria-controls="popup" hidden>i</button>' +
        '<button id="expand">Expand</button><div id="popup" role="dialog" tabindex="-1" hidden></div></div>';
    const button = document.getElementById('info');
    const popup = document.getElementById('popup');
    stability.wireVersionPopup(document, button, popup);
    return { document, button, popup };
}

test('the info popup lists the recorded changes with text nodes and safe links', () => {
    const { document, button, popup } = popupPage();
    const markers = stability.versionChangeMarkers(versionPayload(), ['neural_vision_v0'], ['2025-03-31', '2026-06-30']);
    stability.renderVersionPopup(document, button, popup, markers);

    assert.equal(button.hidden, false);
    assert.equal(popup.hidden, true);
    const items = popup.querySelectorAll('li');
    assert.equal(items.length, 2);
    assert.equal(items[0].childNodes[0].nodeType, 3);
    assert.equal(items[0].childNodes[0].data,
        '2026-01-15, FreemanZiemba2013.V1-pls, version 3: Ceiling <b>corrected</b>.');
    assert.equal(items[0].querySelector('a'), null);  // unsafe link: no anchor
    const link = items[1].querySelector('a');
    assert.equal(link.getAttribute('href'), '/blog/noise_ceiling_corrections/');
    assert.equal(link.getAttribute('aria-label'), 'Details on version 4 of MajajHong2015.IT-pls');
});

test('the info popup opens with the keyboard, closes on Escape and returns focus', () => {
    const { pressEnter, pressEscape, pressTab } = require('./fake-dom.js');
    const { document, button, popup } = popupPage();
    const markers = stability.versionChangeMarkers(versionPayload(), ['IT_v4'], ['2025-03-31', '2026-06-30']);
    stability.renderVersionPopup(document, button, popup, markers);

    button.focus();
    pressEnter(document);
    assert.equal(popup.hidden, false);
    assert.equal(button.getAttribute('aria-expanded'), 'true');
    assert.equal(document.activeElement, popup);
    assert.equal(pressTab(document).textContent, 'Details');

    let documentEscapes = 0;  // the expanded panel's own Escape handler must not also run
    document.addEventListener('keydown', () => { documentEscapes += 1; });
    pressEscape(document);
    assert.equal(popup.hidden, true);
    assert.equal(button.getAttribute('aria-expanded'), 'false');
    assert.equal(document.activeElement, button);
    assert.equal(documentEscapes, 0);

    pressEnter(document);
    assert.equal(popup.hidden, false);
    button.focus();
    pressEnter(document);  // the button toggles it closed again
    assert.equal(popup.hidden, true);
});

test('no info button without a recorded change', () => {
    const { document, button, popup } = popupPage();
    button.hidden = false;
    stability.renderVersionPopup(document, button, popup, []);
    assert.equal(button.hidden, true);
    assert.equal(popup.hidden, true);
    assert.equal(popup.childNodes.length, 0);
});
