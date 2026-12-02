const test = require('node:test');
const assert = require('node:assert/strict');
const metadata = require('../compare-metadata.js');
const dashboard = require('../compare-dashboard.js');
const correlation = require('../compare-correlation.js');
const stability = require('../compare-stability.js');

function payload() {
    return {
        domain: 'vision', datetime_range: {min: '2020-01-01', max: '2026-10-06', max_unix: 1791244800},
        benchmarks: [
            {id: 'x', type_id: 'x', is_leaf: true, versions: [{version: 0}]},
            {id: 'y', type_id: 'y', is_leaf: true, versions: [{version: 0}]}
        ],
        models: [
            {id: 1, name: 'same-name', metadata: {architecture: ['CNN'], training_data: ['ImageNet', 'LAION']},
             scores: {x: [{version: 0, value: 0.1}], y: [{version: 0, value: 0.4}]}},
            {id: 2, name: 'same-name', metadata: {architecture: ['Transformer'], training_data: ['ImageNet']},
             scores: {x: [{version: 0, value: 0.2}], y: [{version: 0, value: 0.3}]}},
            {id: 3, name: 'hybrid', metadata: {architecture: ['CNN', 'Transformer'], training_data: ['Other']},
             scores: {x: [{version: 0, value: 0.5}], y: [{version: 0, value: 0.7}]}},
            {id: 4, name: 'undocumented', scores: {x: [{version: 0, value: 0.4}], y: [{version: 0, value: 0.6}]}}
        ]
    };
}

function browser(search = '') {
    const root = {URL, URLSearchParams, location: {href: 'http://localhost/vision/compare/' + search, search}};
    root.history = {replaceState(_state, _title, url) {
        root.location.href = 'http://localhost' + url;
        root.location.search = new URL(root.location.href).search;
    }};
    return root;
}

test('uses OR within facets, AND across facets, and explicit undocumented matching', () => {
    const data = payload();
    let resolved = dashboard.resolveCohort(data, {metadataFilters: {architecture: ['CNN', 'Transformer'], training_data: ['ImageNet']}});
    assert.deepEqual(resolved.rows.map(row => row.model_id), [1, 2]);
    resolved = dashboard.resolveCohort(data, {metadataFilters: {architecture: [metadata.UNKNOWN]}});
    assert.deepEqual(resolved.rows.map(row => row.model_id), [4]);
    assert.equal(dashboard.resolveCohort(data, {}).rows.length, 4);
    assert.equal(dashboard.resolveCohort(data, {metadataFilters: {architecture: ['CNN'], training_data: ['Missing']}}).rows.length, 0);
});

test('metadata filters apply to current and latest cohorts without changing score values', () => {
    const instance = dashboard.createDashboard(payload(), browser());
    instance.setMetadataFilter('architecture', ['Transformer']);
    assert.deepEqual(instance.getComparisonData().map(row => row.model_id), [2, 3]);
    assert.deepEqual(instance.getLatestComparisonData().map(row => row.model_id), [2, 3]);
    assert.equal(instance.getRow(2)['x-score'], 0.2);
    assert.equal(instance.getRow(1), null);
    assert.deepEqual(instance.getEligibleModels().map(model => model.id), [2, 3]);
    instance.clearMetadataFilters();
    assert.equal(instance.getComparisonData().length, 4);
});

test('restores filter/color URLs, discards invalid categories and keeps unrelated parameters', () => {
    const root = browser('?architecture=CNN&architecture=Invalid&training_data=ImageNet&color_by=training_data&model_a=1');
    const instance = dashboard.createDashboard(payload(), root);
    assert.deepEqual(instance.getState().metadataFilters.architecture, ['CNN']);
    assert.deepEqual(instance.getState().metadataFilters.training_data, ['ImageNet']);
    assert.equal(instance.getState().colorBy, 'training_data');
    instance.setMetadataFilter('architecture', ['Transformer']);
    const url = new URL(root.location.href);
    assert.deepEqual(url.searchParams.getAll('architecture'), ['Transformer']);
    assert.equal(url.searchParams.get('model_a'), '1');
    instance.reset();
    assert.equal(instance.getComparisonData().length, 4);
    assert.equal(new URL(root.location.href).searchParams.has('architecture'), false);
});

test('coloring changes neither cohort nor correlations', () => {
    const instance = dashboard.createDashboard(payload(), browser());
    const before = instance.getComparisonData();
    const r = correlation.pearsonCorrelation(before.map(row => row['x-score']), before.map(row => row['y-score']), 2);
    instance.setColorBy('architecture');
    assert.deepEqual(instance.getComparisonData(), before);
    assert.deepEqual(correlation.pearsonCorrelation(instance.getComparisonData().map(row => row['x-score']),
        instance.getComparisonData().map(row => row['y-score']), 2), r);
});

test('colors dataset combinations and keeps colors stable when a cohort is filtered', () => {
    const models = payload().models;
    const categories = metadata.colorCategories(models, 'training_data');
    const unknown = categories.find(category => category.values[0] === metadata.UNKNOWN);
    assert.equal(unknown.color, '#8b9299');
    const points = models.map(model => ({model: model.name, metadata: model.metadata, x: model.id / 10, y: model.id / 20}));
    const full = metadata.groupPoints(points, 'training_data', categories);
    const filtered = metadata.groupPoints(points.slice(0, 2), 'training_data', categories);
    assert.notEqual(filtered[0].color, filtered[1].color);
    filtered.forEach(group => assert.equal(group.color, full.find(other => other.key === group.key).color));
    assert.ok(filtered.some(group => group.label === 'ImageNet + LAION'));
    assert.deepEqual(metadata.values({training_data: ['LAION', 'ImageNet', 'LAION']}, 'training_data'), ['ImageNet', 'LAION']);
});

test('scatter styling preserves points, regression and ranges and escapes metadata labels', () => {
    const points = [{model: '<b>one</b>', x: 0.1, y: 0.4}, {model: 'two', x: 0.2, y: 0.3}];
    const plain = correlation.buildPlotlyBenchmarkScatter(points, {regression: {slope: 2, intercept: 0.1}});
    const styled = correlation.buildPlotlyBenchmarkScatter(points, {regression: {slope: 2, intercept: 0.1}, pointGroups: [
        {label: '<script>bad</script>', color: '#0072b2', points: [points[0]]},
        {label: 'Transformer', color: '#d55e00', points: [points[1]]}
    ]});
    assert.deepEqual(styled.data[0], plain.data[0]);
    assert.deepEqual(styled.layout.xaxis.range, plain.layout.xaxis.range);
    assert.equal(styled.data.slice(1).reduce((n, trace) => n + trace.x.length, 0), 2);
    assert.ok(!styled.data[1].hovertemplate.includes('<script>'));
    assert.equal(styled.data[1].customdata[0], '&lt;b&gt;one&lt;/b&gt;');
});

test('stability snapshots use the same metadata-filtered models', () => {
    const series = stability.buildStabilitySeries(payload(), {
        dates: ['2026-10-06'], firstBenchmarkId: 'x', secondBenchmarkId: 'y',
        metadataFilters: {architecture: ['Transformer']}
    });
    assert.equal(series[0].n, 2);
    assert.equal(series[0].r, 1);
});

test('numeric ranges keep exact boundaries, zero and missing values distinct', () => {
    const cases = [[0, 'Under 10M'], [9999999, 'Under 10M'], [10000000, '10M–<50M'],
        [50000000, '50M–<100M'], [100000000, '100M–<500M'],
        [500000000, '500M–<1B'], [1000000000, '1B or more']];
    cases.forEach(([number, label]) => assert.deepEqual(metadata.values({parameter_count: number}, 'parameter_count'), [label]));
    [null, undefined, false, '', -1, NaN, Infinity].forEach(number =>
        assert.deepEqual(metadata.values({parameter_count: number}, 'parameter_count'), [metadata.UNKNOWN]));
    [[0, 'Under 4°'], [4, '4–<8°'], [8, '8–<12°'], [12, '12° or more']].forEach(([number, label]) =>
        assert.deepEqual(metadata.values({visual_degrees: number}, 'visual_degrees'), [label]));
    const models = cases.slice().reverse().map(([number]) => ({metadata: {parameter_count: number}}));
    assert.deepEqual(metadata.options(models, 'parameter_count').map(option => option.label), cases.map(item => item[1]).filter((label, i, labels) => labels.indexOf(label) === i));
});

test('additional fields combine across the shared cohort and restore numeric/color URLs', () => {
    const data = payload();
    Object.assign(data.models[0].metadata, {parameter_count: 100000000, supervision: ['Supervised'], recurrent: ['No'], license: ['Code: MIT']});
    Object.assign(data.models[1].metadata, {parameter_count: 50000000, supervision: ['Self-supervised'], recurrent: ['No']});
    const root = browser('?parameter_count=100M%E2%80%93%3C500M&supervision=Supervised&color_by=parameter_count');
    const instance = dashboard.createDashboard(data, root);
    assert.deepEqual(instance.getComparisonData().map(row => row.model_id), [1]);
    assert.equal(instance.getState().colorBy, 'parameter_count');
    instance.setMetadataFilter('license', ['Code: MIT']);
    assert.deepEqual(new URL(root.location.href).searchParams.getAll('license'), ['Code: MIT']);
    const copied = instance.getState(); copied.metadataFilters.license.push('Forged');
    assert.deepEqual(instance.getState().metadataFilters.license, ['Code: MIT']);
    instance.clearMetadataFilters();
    instance.setMetadataFilter('recurrent', ['No']);
    assert.deepEqual(instance.getComparisonData().map(row => row.model_id), [1, 2]);
    instance.setMetadataFilter('parameter_count', ['50M–<100M']);
    assert.deepEqual(instance.getLatestComparisonData().map(row => row.model_id), [2]);
});

test('numeric color groups and legends preserve numeric range order and missing grey', () => {
    const models = [1e9, 5e7, null, 0, 1e8].map(number => ({metadata: {parameter_count: number}}));
    const categories = metadata.colorCategories(models, 'parameter_count');
    assert.deepEqual(categories.map(category => category.label), ['Under 10M', '50M–<100M', '100M–<500M', '1B or more', 'Not documented']);
    assert.equal(categories.at(-1).color, '#8b9299');
    const points = models.map(model => ({metadata: model.metadata, x: 0.1, y: 0.2}));
    assert.deepEqual(metadata.groupPoints(points, 'parameter_count', categories).map(group => group.label), categories.map(category => category.label));
});
