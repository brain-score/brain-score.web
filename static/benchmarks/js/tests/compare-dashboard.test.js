const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const dashboard = require('../compare-dashboard.js');

function payload() {
    return {
        domain: 'vision',
        datetime_range: {min_unix: 1598486400, max_unix: 1785715200},
        benchmarks: [
            {id: 'average_vision_v0', type_id: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'neural_vision_v0', type_id: 'neural_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'behavior_vision_v0', type_id: 'behavior_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'engineering_vision_v0', type_id: 'engineering_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: true, versions: [{version: 0}]},
            {
                id: 'neural-leaf_v1', type_id: 'neural-leaf', parent_id: 'neural_vision_v0',
                is_leaf: true, is_engineering: false,
                versions: [
                    {version: 0, valid_from: '2020-01-01T00:00:00Z', valid_to: '2022-01-01T00:00:00Z'},
                    {version: 1, valid_from: '2022-01-01T00:00:00Z', valid_to: null}
                ]
            },
            {id: 'behavior-leaf_v0', type_id: 'behavior-leaf', parent_id: 'behavior_vision_v0', is_leaf: true, is_engineering: false, versions: [{version: 0}]},
            {id: 'engineering-leaf_v0', type_id: 'engineering-leaf', parent_id: 'engineering_vision_v0', is_leaf: true, is_engineering: true, versions: [{version: 0}]}
        ],
        models: [
            {
                id: 1, name: 'duplicate-name', submission_timestamp: '2020-02-01T00:00:00Z',
                scores: {
                    'neural-leaf': [
                        {version: 0, value: 0.4, timestamp: '2020-03-01T00:00:00Z'},
                        {version: 1, value: 0.8, timestamp: '2022-03-01T00:00:00Z'}
                    ],
                    'behavior-leaf': [{version: 0, value: 0.5, timestamp: '2020-03-01T00:00:00Z'}],
                    'engineering-leaf': [{version: 0, value: 0.9, timestamp: '2020-03-01T00:00:00Z'}]
                }
            },
            {
                id: 2, name: 'duplicate-name', submission_timestamp: '2020-02-01T00:00:00Z',
                scores: {
                    'neural-leaf': [{version: 0, value: 0, timestamp: '2020-03-01T00:00:00Z'}],
                    'behavior-leaf': [{version: 0, value: 'NaN', timestamp: '2020-03-01T00:00:00Z'}],
                    'engineering-leaf': [{version: 0, value: 0.7, timestamp: '2020-03-01T00:00:00Z'}]
                }
            },
            {
                id: 3, name: 'future-model', submission_timestamp: '2023-01-01T00:00:00Z',
                scores: {}
            }
        ]
    };
}

function addLaterNeuralLeaf(data) {
    data.benchmarks.push({
        id: 'neural-late_v0', type_id: 'neural-late', parent_id: 'neural_vision_v0',
        is_leaf: true, is_engineering: false,
        versions: [{version: 0, valid_from: '2022-01-01T00:00:00Z', valid_to: null}]
    });
    data.models[0].scores['neural-late'] = [
        {version: 0, value: 0.6, timestamp: '2022-03-01T00:00:00Z'}
    ];
    return data;
}

test('defaults benchmark comparisons to neural versus behavior', () => {
    assert.deepEqual(
        dashboard.defaultComparisonBenchmarkTypes('vision'),
        ['neural_vision', 'behavior_vision']
    );
    assert.deepEqual(
        dashboard.defaultComparisonBenchmarkTypes('language'),
        ['neural_language', 'behavior_language']
    );
});

test('uses the latest benchmark version from the first version start date', () => {
    const oldCohort = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    assert.equal(oldCohort.rows[0]['neural-leaf_v1-score'], 0.8);
    assert.equal(oldCohort.rows[0]['neural-leaf_v1-active_version'], 1);

    const currentCohort = dashboard.resolveCohort(payload(), {
        asOfDate: '2023-06-01'
    });
    assert.equal(currentCohort.rows[0]['neural-leaf_v1-score'], 0.8);
    assert.equal(currentCohort.rows[0]['neural-leaf_v1-active_version'], 1);
});

test('does not expose a benchmark before its first version existed', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2019-06-01'
    });
    assert.equal(result.activeBenchmarkIds['neural-leaf_v1'], undefined);
});

test('removes models submitted after the wayback date', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    assert.deepEqual(result.rows.map(row => row.model_id), [1, 2]);
});

test('does not backdate a score recorded after the cutoff', () => {
    const data = payload();
    data.models[0].scores['behavior-leaf'][0].timestamp = '2022-01-01T00:00:00Z';
    const result = dashboard.resolveCohort(data, {
        asOfDate: '2021-06-01'
    });
    const row = result.rows.find(item => item.model_id === 1);
    assert.equal(row['behavior-leaf_v0-score'], '');
    assert.equal(row.completeness, 50);
});

test('excludes engineering from completedness but retains its scores', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    const complete = result.rows.find(row => row.model_id === 1);
    const incomplete = result.rows.find(row => row.model_id === 2);
    assert.equal(result.completenessBenchmarkCount, 2);
    assert.equal(complete.completeness, 100);
    assert.equal(incomplete.completeness, 0);
    assert.equal(incomplete['engineering-leaf_v0-score'], 0.7);
});

test('treats zero and NaN as incomplete without removing the model', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    assert.deepEqual(result.rows.map(row => row.model_id), [1, 2]);
    assert.equal(result.rows.find(row => row.model_id === 2).completeness, 0);
});

test('filters the benchmark cohort by an inclusive completedness threshold', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2023-06-01', minimumCompleteness: 100
    });
    assert.deepEqual(
        result.rows.map(row => row.model_id),
        [1]
    );
});

test('selects the top two ranked models for language comparison defaults', () => {
    const modelIds = dashboard.topRankedModelIds([
        {model_id: 4, model: 'unranked', rank: null},
        {model_id: 3, model: 'third', rank: 3},
        {model_id: 2, model: 'second', rank: 2},
        {model_id: 1, model: 'first', rank: 1}
    ], 2);

    assert.deepEqual(modelIds, [1, 2]);
});

test('calculates completedness from the two selected benchmark subtrees', () => {
    const data = addLaterNeuralLeaf(payload());
    data.models.push({
        id: 4, name: 'selected-pair-only', submission_timestamp: '2020-02-01T00:00:00Z',
        scores: {
            'neural-leaf': [{version: 1, value: 0.3, timestamp: '2020-03-01T00:00:00Z'}],
            'behavior-leaf': [{version: 0, value: 0.4, timestamp: '2020-03-01T00:00:00Z'}]
        }
    });

    const selectedPair = dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01',
        minimumCompleteness: 100,
        comparisonBenchmarkIds: ['neural-leaf_v1', 'behavior-leaf_v0']
    });
    assert.deepEqual(selectedPair.completenessBenchmarkIds, [
        'neural-leaf_v1', 'behavior-leaf_v0'
    ]);
    assert.deepEqual(selectedPair.rows.map(row => row.model_id), [1, 4]);
    assert.equal(selectedPair.rows.find(row => row.model_id === 4).completeness, 100);

    const fullSuite = dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01', minimumCompleteness: 100
    });
    assert.equal(fullSuite.completenessBenchmarkCount, 3);
    assert.deepEqual(fullSuite.rows.map(row => row.model_id), [1]);
});

test('updates parent-category completedness as active descendants change', () => {
    const data = addLaterNeuralLeaf(payload());
    const selectedParents = ['neural_vision_v0', 'behavior_vision_v0'];
    const historical = dashboard.resolveCohort(data, {
        asOfDate: '2021-06-01', comparisonBenchmarkIds: selectedParents
    });
    const current = dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01', comparisonBenchmarkIds: selectedParents
    });
    assert.deepEqual(historical.completenessBenchmarkIds, [
        'neural-leaf_v1', 'behavior-leaf_v0'
    ]);
    assert.deepEqual(current.completenessBenchmarkIds, [
        'neural-leaf_v1', 'behavior-leaf_v0', 'neural-late_v0'
    ]);

    const overlappingSelection = dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01',
        comparisonBenchmarkIds: ['neural_vision_v0', 'neural-leaf_v1']
    });
    assert.deepEqual(overlappingSelection.completenessBenchmarkIds, [
        'neural-leaf_v1', 'neural-late_v0'
    ]);
});

test('keeps duplicate model names distinct by model id', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    assert.equal(result.rows.length, 2);
    assert.deepEqual(result.rows.map(row => row.model_id), [1, 2]);
});

test('rebuilds historical parent aggregates from active leaves', () => {
    const result = dashboard.resolveCohort(payload(), {
        asOfDate: '2021-06-01'
    });
    const row = result.rows.find(item => item.model_id === 1);
    assert.equal(row['neural_vision_v0-score'], 0.8);
    assert.equal(row['behavior_vision_v0-score'], 0.5);
    assert.equal(row['engineering_vision_v0-score'], 0.9);
    assert.equal(row['average_vision_v0-score'], (0.8 + 0.5 + 0.9) / 3);
});

test('restores the date but starts completedness at zero', () => {
    let currentHref = 'http://localhost/vision/compare/?as_of=2021-06-01&min_complete=50';
    const fakeRoot = {
        location: {
            href: currentHref,
            search: '?as_of=2021-06-01&min_complete=50'
        },
        URL,
        URLSearchParams,
        history: {
            replaceState(_state, _title, value) {
                currentHref = 'http://localhost' + value;
                fakeRoot.location.href = currentHref;
                fakeRoot.location.search = new URL(currentHref).search;
            }
        }
    };
    const instance = dashboard.createDashboard(payload(), fakeRoot);
    assert.equal(instance.getState().asOfDate, '2021-06-01');
    assert.equal(instance.getState().minimumCompleteness, 0);
    assert.doesNotMatch(currentHref, /min_complete/);
    assert.deepEqual(
        instance.getComparisonData().map(row => row.model_id),
        [1, 2]
    );
    assert.deepEqual(
        instance.getLatestComparisonData().map(row => row.model_id),
        [1, 2, 3]
    );
    assert.equal(instance.getLatestRow(3).model, 'future-model');
    assert.equal(instance.getBenchmarkTypeId('neural-leaf_v1'), 'neural-leaf');
    assert.equal(instance.getBenchmarkIdByTypeId('neural-leaf'), 'neural-leaf_v1');
    instance.setComparisonBenchmarks('neural-leaf_v1', 'neural-leaf_v1');
    assert.deepEqual(instance.getState().comparisonBenchmarkIds, ['neural-leaf_v1']);
    assert.equal(instance.getResolved().completenessBenchmarkCount, 1);
    instance.reset();
    assert.doesNotMatch(currentHref, /as_of|min_complete/);
});

test('converts wayback slider days without local timezone drift', () => {
    const day = dashboard.dateToUtcDay('2021-06-01');
    assert.equal(dashboard.utcDayToDate(day), '2021-06-01');
    assert.equal(dashboard.utcDayToDate(day + 1), '2021-06-02');
});

test('initializes the UI after a deferred script creates the dashboard API', () => {
    const elements = {};
    function element(id) {
        elements[id] = {
            id,
            style: {},
            value: '',
            textContent: '',
            innerHTML: '',
            addEventListener() {},
            setAttribute(name, value) { this[name] = value; }
        };
        return elements[id];
    }
    [
        'compare-dashboard', 'compare-wayback-range',
        'compare-wayback-value', 'compare-wayback-min-label',
        'compare-completeness-range', 'compare-completeness-number',
        'compare-dashboard-reset', 'compare-kpi-models',
        'compare-kpi-benchmarks', 'compare-kpi-date',
        'compare-kpi-median', 'compare-completeness-histogram',
        'compare-dashboard-empty'
    ].forEach(element);

    const context = {
        compare_dashboard_data: payload(),
        document: {
            readyState: 'interactive',
            getElementById(id) { return elements[id] || null; },
            dispatchEvent() {}
        },
        location: {
            href: 'http://localhost/vision/compare/',
            search: ''
        },
        history: {replaceState() {}},
        URL,
        URLSearchParams,
        setTimeout,
        clearTimeout
    };
    context.globalThis = context;

    const source = fs.readFileSync(require.resolve('../compare-dashboard.js'), 'utf8');
    vm.runInNewContext(source, context);

    assert.ok(context.CompareDashboard);
    assert.equal(elements['compare-kpi-models'].textContent, '3');
    assert.equal(elements['compare-kpi-benchmarks'].textContent, '2');
    assert.equal(elements['compare-kpi-median'].textContent, '0.0%');
    assert.equal(elements['compare-completeness-range'].value, 0);
    assert.equal(elements['compare-wayback-value'].textContent, '2026-08-03');
    assert.equal(elements['compare-wayback-min-label'].textContent, '2020-08-27');
});

test('fetches dashboard data and announces when asynchronous initialization completes', async () => {
    const elements = {
        'compare-dashboard': {style: {}, addEventListener() {}},
        'compare-dashboard-loading': {style: {}},
        'compare-dashboard-load-error': {style: {}},
        'compare-dashboard-empty': {style: {}},
        'compare-completeness-histogram': {style: {}, innerHTML: ''}
    };
    const events = [];
    const context = {
        compare_dashboard_data: null,
        compare_dashboard_data_url: '/vision/compare/data/',
        document: {
            readyState: 'interactive',
            getElementById(id) { return elements[id] || null; },
            dispatchEvent(event) { events.push(event.type); }
        },
        location: {href: 'http://localhost/vision/compare/', search: ''},
        history: {replaceState() {}},
        URL,
        URLSearchParams,
        CustomEvent: class CustomEvent {
            constructor(type, options) {
                this.type = type;
                this.detail = options.detail;
            }
        },
        fetch(url) {
            assert.equal(url, '/vision/compare/data/');
            return Promise.resolve({ok: true, json: () => Promise.resolve(payload())});
        },
        setTimeout,
        clearTimeout
    };
    context.globalThis = context;

    const source = fs.readFileSync(require.resolve('../compare-dashboard.js'), 'utf8');
    vm.runInNewContext(source, context);
    assert.equal(context.CompareDashboard, undefined);

    await new Promise(resolve => setImmediate(resolve));

    assert.ok(context.CompareDashboard);
    assert.equal(context.compare_dashboard_data.domain, 'vision');
    assert.equal(elements['compare-dashboard-loading'].style.display, 'none');
    assert.deepEqual(events, ['compare-dashboard:ready']);
});

test('retains documented architecture through historical cohort resolution without changing scores', () => {
    const data = payload();
    data.models[0].architecture_family = 'vision_transformer';
    data.models[0].architecture_source = 'metadata_record';
    const current = dashboard.resolveCohort(data, {asOfDate: '2023-06-01'});
    const historical = dashboard.resolveCohort(data, {asOfDate: '2021-06-01'});
    for (const result of [current, historical]) {
        const row = result.rows.find(row => row.model_id === 1);
        assert.equal(row.architecture_family, 'vision_transformer');
        assert.equal(row.architecture_source, 'metadata_record');
        assert.equal(row['neural-leaf_v1-score'], 0.8);
    }
});

test('combines metadata cohort filters with completeness and preserves unknown models', () => {
    const data = payload();
    Object.assign(data.models[0], {parameter_count: '10000000', supervision: 'supervised', training_data: 'ImageNet'});
    const result = dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01', minimumCompleteness: 100,
        metadataFilters: {parameter_count: '10M–100M', supervision: 'supervised', training_data: 'ImageNet'}
    });
    assert.deepEqual(result.rows.map(row => row.model_id), [1]);
    assert.equal(result.rows[0].training_data, 'ImageNet');
    assert.deepEqual(dashboard.resolveCohort(data, {
        asOfDate: '2023-06-01', metadataFilters: {supervision: 'Unknown'}
    }).rows.map(row => row.model_id), [2, 3]);
    assert.equal(dashboard.metadataValue({parameter_count: 1000000000}, 'parameter_count'), '≥1B');
});

test('every listed metadata field reaches the cohort rows and works as a filter', () => {
    const data = payload();
    dashboard.metadataFieldNames().forEach(field => { data.models[0][field] = field === 'parameter_count' ? 5000000 : 'value-' + field; });
    const state = {asOfDate: '2023-06-01', minimumCompleteness: 0};
    const row = dashboard.resolveCohort(data, state).rows.find(item => item.model_id === data.models[0].id);
    dashboard.metadataFieldNames().forEach(field => {
        assert.equal(row[field], data.models[0][field]);
        const value = dashboard.metadataFilterValue(row, field);
        assert.deepEqual(dashboard.resolveCohort(data, {...state, metadataFilters: {[field]: [value]}}).rows.map(item => item.model_id), [row.model_id]);
    });
    assert.ok(dashboard.metadataFieldNames().includes('recurrent'));
    assert.equal(dashboard.metadataFields.find(entry => entry.field === 'architecture_family').colorValue, 'architecture');
});

test('metadata filters accept several values per field and apply before the completedness threshold', () => {
    const data = payload();
    data.models.forEach((model, i) => { model.supervision = ['supervised', 'self_supervised', 'weakly_supervised'][i % 3]; });
    const state = {asOfDate: '2023-06-01', minimumCompleteness: 0};
    const all = dashboard.resolveCohort(data, state);
    const two = dashboard.resolveCohort(data, {...state, metadataFilters: {supervision: ['supervised', 'self_supervised']}});
    assert.deepEqual(two.rows.map(row => row.model_id),
        all.rows.filter(row => row.supervision !== 'weakly_supervised').map(row => row.model_id));
    assert.ok(two.rows.length < all.rows.length);
    assert.deepEqual(all.metadataRows, all.availableRows);
    // The histogram source keeps the metadata filter but ignores the completedness threshold.
    const filters = {supervision: ['supervised']};
    const loose = dashboard.resolveCohort(data, {...state, metadataFilters: filters});
    const strict = dashboard.resolveCohort(data, {...state, minimumCompleteness: 100, metadataFilters: filters});
    assert.ok(strict.metadataRows.length > 0);
    assert.ok(strict.metadataRows.every(row => row.supervision === 'supervised'));
    assert.deepEqual(strict.metadataRows.map(row => row.model_id), loose.rows.map(row => row.model_id));
});

test('training cohort filter includes aliases and extensions from the same family', () => {
    const data = payload();
    data.models.forEach((model, i) => {
        model.training_data = i === 0 ? 'ImageNet ILSVRC-2012' : 'ImageNet-1k + THINGS EEG2 human EEG data';
    });
    const state = {asOfDate: '2023-06-01', minimumCompleteness: 0};
    const all = dashboard.resolveCohort(data, state);
    const filtered = dashboard.resolveCohort(data, {...state, metadataFilters: {training_data: 'ImageNet'}});
    assert.ok(all.rows.length > 0);
    assert.deepEqual(filtered.rows.map(row => row.model_id), all.rows.map(row => row.model_id));
    assert.equal(dashboard.metadataFilterValue({training_data: 'ImageNet (ILSVRC2012), full training set'}, 'training_data'), 'ImageNet');
    assert.equal(dashboard.metadataValue({training_data: 'ImageNet + THINGS'}, 'training_data'), 'ImageNet + THINGS');
    assert.equal(dashboard.metadataFilterValue({training_data: 'LAION-2B'}, 'training_data'), 'LAION');
});


test('training categories split dataset lists and fine-tuning stages without prose categories', () => {
    assert.deepEqual(dashboard.trainingDataCategories('ImageNet-1k + THINGS EEG2'), ['ImageNet', 'THINGS']);
    assert.deepEqual(dashboard.trainingDataCategories('Pretrain: LAION-2B; Fine-tune: ImageNet-1k'), ['LAION', 'ImageNet']);
    assert.deepEqual(dashboard.trainingDataCategories('ImageNet-21k -> ImageNet-1k'), ['ImageNet-21K', 'ImageNet']);
    assert.deepEqual(dashboard.trainingDataCategories('ImageNet (ILSVRC2012), full training set'), ['ImageNet']);
    assert.deepEqual(dashboard.trainingDataCategories('ImageNet, COCO, ImageNet-1k'), ['ImageNet', 'COCO']);
    assert.deepEqual(dashboard.trainingDataCategories('Unknown'), ['Unknown']);
    const data = payload();
    data.models[0].training_data = 'ImageNet-1k + THINGS EEG2';
    const result = dashboard.resolveCohort(data, {asOfDate: '2023-06-01', metadataFilters: {training_data: 'THINGS'}});
    assert.deepEqual(result.rows.map(row => row.model_id), [1]);
});

test('changing dashboard completedness changes the fitted PCA sample', () => {
    const embedding = require('../compare-embedding.js');
    const data = addLaterNeuralLeaf(payload());
    const timestamp = '2022-03-01T00:00:00Z';
    data.models = Array.from({length: 5}, (_, i) => ({
        id: i + 1,
        name: 'model ' + i,
        submission_timestamp: timestamp,
        scores: {
            'neural-leaf': [{version: 1, value: (i + 1) / 5, timestamp}],
            'behavior-leaf': [{version: 0, value: (i % 2 + 1) / 2, timestamp}],
            'neural-late': i === 4 ? [] : [{version: 0, value: (i % 3 + 1) / 3, timestamp}]
        }
    }));
    const controller = dashboard.createDashboard(data, {
        URL, URLSearchParams, location: new URL('https://example.com/compare/'),
        history: {replaceState() {}}
    });
    const samples = [];
    controller.subscribe(resolved => {
        const eligible = embedding.selectBenchmarks(data.benchmarks, resolved.activeBenchmarkIds, 'all');
        samples.push(embedding.project(resolved.rows, eligible, 0).points.length);
    });
    controller.setMinimumCompleteness(100);
    assert.deepEqual(samples, [5, 4]);
});

test('parseTimestamp gives the same result for a repeated string as a new Date', () => {
    const values = ['2020-03-01T00:00:00Z', '2026-10-05T14:57:14.271547', '2024-06-30', 'not a date', ''];
    values.forEach(value => {
        const fresh = value ? new Date(value).getTime() : NaN;
        const expected = Number.isFinite(fresh) ? fresh : null;
        assert.equal(dashboard.parseTimestamp(value), expected);
        // The second call reads the kept result; it must not differ.
        assert.equal(dashboard.parseTimestamp(value), expected);
    });
    assert.equal(dashboard.parseTimestamp(null), null);
    assert.equal(dashboard.parseTimestamp(undefined), null);
    const unix = Date.UTC(2021, 4, 2);
    assert.equal(dashboard.parseTimestamp(unix), unix);
});

function initRoot(search) {
    const root = {
        location: {href: 'http://localhost/vision/compare/' + search, search},
        URL,
        URLSearchParams,
        history: {replaceState() {}}
    };
    return root;
}

test('a dashboard created with the comparison pair equals one that gets the pair later', () => {
    ['', '?as_of=2021-06-01', '?models=1.2&model_mode=include'].forEach(search => {
        const later = dashboard.createDashboard(payload(), initRoot(search));
        let notified = 0;
        later.subscribe(() => { notified += 1; });
        later.setComparisonBenchmarks('neural-leaf_v1', 'behavior-leaf_v0');
        assert.equal(notified, 2, 'the later pair needs a second notify');
        const initial = dashboard.createDashboard(payload(), initRoot(search), {
            comparisonBenchmarkIds: ['neural-leaf_v1', 'behavior-leaf_v0']
        });
        assert.deepEqual(initial.getResolved(), later.getResolved());
        assert.deepEqual(initial.getLatestComparisonData(), later.getLatestComparisonData());
        assert.deepEqual(initial.getState(), later.getState());
        let initialNotified = 0;
        initial.subscribe(() => { initialNotified += 1; });
        initial.setComparisonBenchmarks('neural-leaf_v1', 'behavior-leaf_v0');
        assert.equal(initialNotified, 1, 'the same pair again does not notify');
    });
});

function fakeSelect(values, selected) {
    return {options: values.map(value => ({value})), value: selected};
}

test('initialComparisonBenchmarkIds makes the choice of compare.js and sets the selects', () => {
    const data = payload();
    data.benchmarks.push({id: 'neural_vision_v9', type_id: 'neural_vision', parent_id: null, is_leaf: false, versions: []});
    function documentWith(x, y) {
        return {getElementById: id => (id === 'xlabel' ? x : id === 'ylabel' ? y : null)};
    }
    // Defaults: domain types map to the first benchmark of that type.
    let x = fakeSelect(['neural_vision_v0', 'behavior_vision_v0', 'neural-leaf_v1'], 'neural-leaf_v1');
    let y = fakeSelect(['neural_vision_v0', 'behavior_vision_v0', 'neural-leaf_v1'], 'neural-leaf_v1');
    assert.deepEqual(dashboard.initialComparisonBenchmarkIds(data, documentWith(x, y), ''),
        ['neural_vision_v0', 'behavior_vision_v0']);
    assert.equal(x.value, 'neural_vision_v0');
    assert.equal(y.value, 'behavior_vision_v0');
    // Parameters: an option value is used as it is; a type maps to its benchmark.
    x = fakeSelect(['neural_vision_v0', 'neural-leaf_v1'], 'neural_vision_v0');
    y = fakeSelect(['neural_vision_v0', 'neural-leaf_v1', 'behavior-leaf_v0'], 'neural_vision_v0');
    assert.deepEqual(dashboard.initialComparisonBenchmarkIds(data,
        documentWith(x, y), '?benchmark_x=neural-leaf_v1&benchmark_y=behavior-leaf'),
    ['neural-leaf_v1', 'behavior-leaf_v0']);
    // A same pair gives one id, as setComparisonBenchmarks keeps it.
    x = fakeSelect(['neural-leaf_v1'], 'neural-leaf_v1');
    y = fakeSelect(['neural-leaf_v1'], 'neural-leaf_v1');
    assert.deepEqual(dashboard.initialComparisonBenchmarkIds(data, documentWith(x, y),
        '?benchmark_x=unknown&benchmark_y=unknown'), ['neural-leaf_v1']);
    // No selects: no pair.
    assert.deepEqual(dashboard.initialComparisonBenchmarkIds(data, documentWith(null, null), ''), []);
});

function fakeObserverRoot() {
    const root = {observers: [], listeners: {}};
    root.IntersectionObserver = function (callback, options) {
        this.callback = callback;
        this.options = options;
        this.observe = element => { this.element = element; };
        root.observers.push(this);
    };
    root.addEventListener = (name, handler) => { (root.listeners[name] = root.listeners[name] || []).push(handler); };
    root.intersect = isIntersecting => root.observers.forEach(o => o.callback([{isIntersecting}]));
    return root;
}

test('createVisibilityGate defers work while hidden and runs it once when visible', () => {
    const root = fakeObserverRoot();
    let runs = 0;
    const gate = dashboard.createVisibilityGate({id: 'panel'}, () => { runs += 1; }, root);
    assert.equal(root.observers[0].options.rootMargin, '400px 0px');
    gate.request();
    gate.request();
    assert.equal(runs, 0, 'nothing runs before the panel is near the view');
    assert.equal(gate.isDue(), true);
    root.intersect(true);
    assert.equal(runs, 1, 'two requests while hidden run once');
    assert.equal(gate.isDue(), false);
    gate.request();
    assert.equal(runs, 2, 'a request while visible runs at once');
    root.intersect(false);
    gate.request();
    assert.equal(runs, 2);
    root.intersect(false);
    assert.equal(runs, 2, 'still hidden: still due');
    assert.equal(gate.flush(), true, 'flush runs due work (export, expand)');
    assert.equal(runs, 3);
    assert.equal(gate.flush(), false, 'nothing due: flush does nothing');
    gate.request();
    root.listeners.beforeprint.forEach(handler => handler());
    assert.equal(runs, 4, 'due work runs before printing');
    gate.request();
    gate.markDone();
    root.intersect(true);
    assert.equal(runs, 4, 'work done by a direct draw is not run again');
});

test('createVisibilityGate without IntersectionObserver runs every request at once', () => {
    let runs = 0;
    const gate = dashboard.createVisibilityGate({id: 'panel'}, () => { runs += 1; }, {});
    gate.request();
    gate.request();
    assert.equal(runs, 2);
    assert.equal(gate.isVisible(), true);
    const noElement = dashboard.createVisibilityGate(null, () => { runs += 1; }, fakeObserverRoot());
    noElement.request();
    assert.equal(runs, 3);
});

function loadContext(early, fetchCalls, errors) {
    const elements = {
        'compare-dashboard': {style: {}, addEventListener() {}},
        'compare-dashboard-loading': {style: {}},
        'compare-dashboard-load-error': {style: {display: 'none'}},
        'compare-dashboard-empty': {style: {}},
        'compare-completeness-histogram': {style: {}, innerHTML: ''}
    };
    const context = {
        compare_dashboard_data: null,
        compare_dashboard_data_url: '/vision/compare/data/',
        compare_dashboard_request: early,
        document: {
            readyState: 'interactive',
            getElementById(id) { return elements[id] || null; },
            dispatchEvent() {}
        },
        location: {href: 'http://localhost/vision/compare/', search: ''},
        history: {replaceState() {}},
        URL,
        URLSearchParams,
        CustomEvent: class CustomEvent {
            constructor(type, options) { this.type = type; this.detail = options.detail; }
        },
        console: {error: (...args) => errors.push(args)},
        fetch(url) {
            fetchCalls.push(url);
            return Promise.resolve({ok: true, json: () => Promise.resolve(payload())});
        },
        setTimeout,
        clearTimeout
    };
    context.globalThis = context;
    vm.runInNewContext(fs.readFileSync(require.resolve('../compare-dashboard.js'), 'utf8'), context);
    return {context, elements};
}

test('uses the request that the page head started and sends no second one', async () => {
    const fetchCalls = [];
    const errors = [];
    const early = Promise.resolve({ok: true, json: () => Promise.resolve(payload())});
    const {context} = loadContext(early, fetchCalls, errors);
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(context.CompareDashboard);
    assert.deepEqual(fetchCalls, []);
    assert.equal(context.compare_dashboard_request, null);
    assert.deepEqual(errors, []);
});

test('a failed early request shows the same load error as a failed fetch', async () => {
    for (const early of [Promise.reject(new Error('offline')), Promise.resolve({ok: false, status: 500})]) {
        early.catch(() => {});
        const fetchCalls = [];
        const errors = [];
        const {context, elements} = loadContext(early, fetchCalls, errors);
        await new Promise(resolve => setImmediate(resolve));
        assert.equal(context.CompareDashboard, undefined);
        assert.deepEqual(fetchCalls, []);
        assert.equal(elements['compare-dashboard-load-error'].style.display, '');
        assert.equal(elements['compare-dashboard-loading'].style.display, 'none');
        assert.equal(errors.length, 1);
        assert.equal(errors[0][0], 'Unable to load comparison data');
    }
});
