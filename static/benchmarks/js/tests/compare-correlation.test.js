const test = require('node:test');
const assert = require('node:assert/strict');

const correlation = require('../compare-correlation.js');

function benchmarks() {
    return [
        {id: 'average_vision_v0', type_id: 'average_vision', label: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false},
        {id: 'neural_vision_v0', type_id: 'neural_vision', label: 'neural_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'V1_v0', type_id: 'V1', label: 'V1', parent_id: 'neural_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'v1-a_v0', type_id: 'v1-a', label: 'V1 A', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'v1-b_v0', type_id: 'v1-b', label: 'V1 B', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'V2_v0', type_id: 'V2', label: 'V2', parent_id: 'neural_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'v2-a_v0', type_id: 'v2-a', label: 'V2 A', parent_id: 'V2_v0', is_leaf: true, is_engineering: false},
        {id: 'V4_v0', type_id: 'V4', label: 'V4', parent_id: 'neural_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'v4-a_v0', type_id: 'v4-a', label: 'V4 A', parent_id: 'V4_v0', is_leaf: true, is_engineering: false},
        {id: 'IT_v0', type_id: 'IT', label: 'IT', parent_id: 'neural_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'it-a_v0', type_id: 'it-a', label: 'IT A', parent_id: 'IT_v0', is_leaf: true, is_engineering: false},
        {id: 'behavior_vision_v0', type_id: 'behavior_vision', label: 'behavior_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'behavior-a_v0', type_id: 'behavior-a', label: 'Behavior A', parent_id: 'behavior_vision_v0', is_leaf: true, is_engineering: false},
        {id: 'engineering_vision_v0', type_id: 'engineering_vision', label: 'engineering_vision', parent_id: null, is_leaf: false, is_engineering: true},
        {id: 'engineering-a_v0', type_id: 'engineering-a', label: 'Engineering A', parent_id: 'engineering_vision_v0', is_leaf: true, is_engineering: true}
    ];
}

function activeBenchmarks(items) {
    return Object.fromEntries(items.map(benchmark => [benchmark.id, true]));
}

function rows() {
    return Array.from({length: 10}, (_unused, index) => {
        const step = index + 1;
        return {
            model_id: step,
            model: `model-${step}`,
            'v1-a_v0-score': step / 10,
            'v1-b_v0-score': (step + 2) / 12,
            'v2-a_v0-score': (11 - step) / 10,
            'v4-a_v0-score': (step * 2 + 1) / 22,
            'it-a_v0-score': (step * 3 + 2) / 32,
            'behavior-a_v0-score': (step + 1) / 11,
            'engineering-a_v0-score': step / 10
        };
    });
}

function languageBenchmarks() {
    return [
        {id: 'average_language_v0', type_id: 'average_language', label: 'average_language', parent_id: null, is_leaf: false, is_engineering: false},
        {id: 'neural_language_v0', type_id: 'neural_language', label: 'neural_language', parent_id: 'average_language_v0', is_leaf: false, is_engineering: false},
        {id: 'language-neural_v0', type_id: 'language-neural', label: 'Language neural', parent_id: 'neural_language_v0', is_leaf: true, is_engineering: false},
        {id: 'behavior_language_v0', type_id: 'behavior_language', label: 'behavior_language', parent_id: 'average_language_v0', is_leaf: false, is_engineering: false},
        {id: 'language-behavior_v0', type_id: 'language-behavior', label: 'Language behavior', parent_id: 'behavior_language_v0', is_leaf: true, is_engineering: false},
        {id: 'engineering_language_v0', type_id: 'engineering_language', label: 'engineering_language', parent_id: null, is_leaf: false, is_engineering: true},
        {id: 'language-engineering_v0', type_id: 'language-engineering', label: 'Language engineering', parent_id: 'engineering_language_v0', is_leaf: true, is_engineering: true}
    ];
}

function presetBenchmarks() {
    return [
        {id: 'average_vision_v0', type_id: 'average_vision', label: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false},
        {id: 'neural_vision_v0', type_id: 'neural_vision', label: 'neural_vision', parent_id: 'average_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'V1_v0', type_id: 'V1', label: 'V1', parent_id: 'neural_vision_v0', is_leaf: false, is_engineering: false},
        {id: 'Allen2022_fmri_surface.V1_v0', type_id: 'Allen2022_fmri_surface.V1', label: 'Allen2022_fmri_surface.V1', parent_id: 'V1_v0', is_leaf: false, is_engineering: false},
        {id: 'Allen2022_fmri_surface.V1-rdm_v1', type_id: 'Allen2022_fmri_surface.V1-rdm', label: 'Allen2022_fmri_surface.V1-rdm', parent_id: 'Allen2022_fmri_surface.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Allen2022_fmri_surface.V1-ridge_v1', type_id: 'Allen2022_fmri_surface.V1-ridge', label: 'Allen2022_fmri_surface.V1-ridge', parent_id: 'Allen2022_fmri_surface.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Li2026.V1_v0', type_id: 'Li2026.V1', label: 'Li2026.V1', parent_id: 'V1_v0', is_leaf: false, is_engineering: false},
        {id: 'Li2026.V1-rdm_v1', type_id: 'Li2026.V1-rdm', label: 'Li2026.V1-rdm', parent_id: 'Li2026.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Li2026.V1-ridgecv_v1', type_id: 'Li2026.V1-ridgecv', label: 'Li2026.V1-ridgecv', parent_id: 'Li2026.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Zerbe2026_fmri.V1_v0', type_id: 'Zerbe2026_fmri.V1', label: 'Zerbe2026_fmri.V1', parent_id: 'V1_v0', is_leaf: false, is_engineering: false},
        {id: 'Zerbe2026_fmri.V1-rdm-pearson_v1', type_id: 'Zerbe2026_fmri.V1-rdm-pearson', label: 'Zerbe2026_fmri.V1-rdm-pearson', parent_id: 'Zerbe2026_fmri.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Zerbe2026_fmri.V1-ood-ridgecv_v1', type_id: 'Zerbe2026_fmri.V1-ood-ridgecv', label: 'Zerbe2026_fmri.V1-ood-ridgecv', parent_id: 'Zerbe2026_fmri.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Zerbe2026_fmri.V1-tau-ridgecv_v1', type_id: 'Zerbe2026_fmri.V1-tau-ridgecv', label: 'Zerbe2026_fmri.V1-tau-ridgecv', parent_id: 'Zerbe2026_fmri.V1_v0', is_leaf: true, is_engineering: false},
        {id: 'tong.Coggan2024_fMRI.V1-rdm_v1', type_id: 'tong.Coggan2024_fMRI.V1-rdm', label: 'tong.Coggan2024_fMRI.V1-rdm', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Hebart2023_fmri.V1-ridgecv_v1', type_id: 'Hebart2023_fmri.V1-ridgecv', label: 'Hebart2023_fmri.V1-ridgecv', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Papale2025.V1-ridgecv_v1', type_id: 'Papale2025.V1-ridgecv', label: 'Papale2025.V1-ridgecv', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'Gifford2022.IT-ridgecv_v1', type_id: 'Gifford2022.IT-ridgecv', label: 'Gifford2022.IT-ridgecv', parent_id: 'V1_v0', is_leaf: true, is_engineering: false},
        {id: 'engineering_vision_v0', type_id: 'engineering_vision', label: 'engineering_vision', parent_id: null, is_leaf: false, is_engineering: true},
        {id: 'engineering-rdm_v1', type_id: 'engineering-rdm', label: 'Engineering RDM', parent_id: 'engineering_vision_v0', is_leaf: true, is_engineering: true}
    ];
}

test('defaults to neural, region, and behavioral axes and deselects engineering', () => {
    const items = benchmarks();
    const modes = correlation.createDefaultModes(items);
    const matrix = correlation.buildCorrelationMatrix(
        rows(), items, modes, activeBenchmarks(items), 8
    );

    assert.deepEqual(matrix.axes.map(benchmark => benchmark.type_id), [
        'neural_vision', 'V1', 'V2', 'V4', 'IT', 'behavior_vision'
    ]);
    assert.equal(modes['v1-a_v0'], correlation.HIDE);
    assert.equal(modes['engineering_vision_v0'], correlation.DESELECT);
    assert.equal(modes['engineering-a_v0'], correlation.DESELECT);
});

test('defaults language axes to neural and behavioral aggregates', () => {
    const items = languageBenchmarks();
    const modes = correlation.createDefaultModes(items);

    assert.equal(modes.average_language_v0, correlation.HIDE);
    assert.equal(modes.neural_language_v0, correlation.SELECT);
    assert.equal(modes.behavior_language_v0, correlation.SELECT);
    assert.equal(modes['language-neural_v0'], correlation.HIDE);
    assert.equal(modes.engineering_language_v0, correlation.DESELECT);
    assert.equal(correlation.displayLabel(items[0]), 'Language');
});

test('select all includes active non-engineering benchmarks only', () => {
    const items = benchmarks();
    const active = activeBenchmarks(items);
    active['v1-b_v0'] = false;
    const initial = correlation.createDefaultModes(items);
    const modes = correlation.selectAllBenchmarks(initial, items, active);

    items.filter(benchmark => !benchmark.is_engineering && active[benchmark.id])
        .forEach(benchmark => assert.equal(modes[benchmark.id], correlation.SELECT));
    assert.equal(modes['v1-b_v0'], correlation.HIDE);
    assert.equal(modes['engineering_vision_v0'], correlation.DESELECT);
    assert.equal(modes['engineering-a_v0'], correlation.DESELECT);
});

test('metric and stimulus presets discover matching benchmark leaves by name', () => {
    const items = presetBenchmarks();
    items.push({
        id: 'FutureStudy.V1-rdm_cv_v1',
        type_id: 'FutureStudy.V1-rdm_cv',
        label: 'FutureStudy.V1-rdm_cv',
        parent_id: 'V1_v0',
        is_leaf: true,
        is_engineering: false
    });
    items.push({
        id: 'Zerbe2026_fmri.IT-new-metric_v2',
        type_id: 'Zerbe2026_fmri.IT-new-metric',
        label: 'Zerbe2026_fmri.IT-new-metric',
        parent_id: 'IT_v0',
        is_leaf: true,
        is_engineering: false
    });

    const rdm = correlation.matchingPresetBenchmarkIds('rdm', items);
    const ridge = correlation.matchingPresetBenchmarkIds('ridge', items);
    const nsd = correlation.matchingPresetBenchmarkIds('nsd-stimuli', items);
    const laion = correlation.matchingPresetBenchmarkIds('laion-stimuli', items);
    const things = correlation.matchingPresetBenchmarkIds('things-stimuli', items);

    assert.ok(rdm.includes('FutureStudy.V1-rdm_cv_v1'));
    assert.equal(rdm.includes('engineering-rdm_v1'), false);
    assert.ok(ridge.includes('Zerbe2026_fmri.V1-ood-ridgecv_v1'));
    assert.deepEqual(nsd, [
        'Allen2022_fmri_surface.V1-rdm_v1',
        'Allen2022_fmri_surface.V1-ridge_v1',
        'Li2026.V1-rdm_v1',
        'Li2026.V1-ridgecv_v1',
        'Zerbe2026_fmri.V1-rdm-pearson_v1',
        'Zerbe2026_fmri.V1-ood-ridgecv_v1',
        'Zerbe2026_fmri.V1-tau-ridgecv_v1',
        'Zerbe2026_fmri.IT-new-metric_v2'
    ]);
    assert.deepEqual(laion, [
        'Zerbe2026_fmri.V1-rdm-pearson_v1',
        'Zerbe2026_fmri.V1-ood-ridgecv_v1',
        'Zerbe2026_fmri.V1-tau-ridgecv_v1',
        'Zerbe2026_fmri.IT-new-metric_v2'
    ]);
    assert.deepEqual(things, [
        'Hebart2023_fmri.V1-ridgecv_v1',
        'Papale2025.V1-ridgecv_v1',
        'Gifford2022.IT-ridgecv_v1'
    ]);
    assert.equal(
        correlation.getCorrelationPresets(items)
            .some(preset => preset.id === 'rdm-ridge-pairs'),
        false
    );
});

test('preset modes select active matches, hide ancestors, and deselect everything else', () => {
    const items = presetBenchmarks();
    const active = activeBenchmarks(items);
    active['Li2026.V1-rdm_v1'] = false;
    const modes = correlation.createPresetModes('rdm', items, active);

    assert.equal(modes['Allen2022_fmri_surface.V1-rdm_v1'], correlation.SELECT);
    assert.equal(modes['Allen2022_fmri_surface.V1_v0'], correlation.HIDE);
    assert.equal(modes.V1_v0, correlation.HIDE);
    assert.equal(modes.neural_vision_v0, correlation.HIDE);
    assert.equal(modes.average_vision_v0, correlation.HIDE);
    assert.equal(modes['Li2026.V1-rdm_v1'], correlation.DESELECT);
    assert.equal(modes['Allen2022_fmri_surface.V1-ridge_v1'], correlation.DESELECT);
    assert.equal(modes.engineering_vision_v0, correlation.DESELECT);
    assert.equal(modes['engineering-rdm_v1'], correlation.DESELECT);
});

test('deselect cascades and selecting a child restores deselected ancestors', () => {
    const items = benchmarks();
    const hierarchy = correlation.buildHierarchy(items);
    let modes = correlation.createDefaultModes(items);

    modes = correlation.setBenchmarkMode(modes, 'V1_v0', correlation.DESELECT, hierarchy);
    assert.equal(modes['V1_v0'], correlation.DESELECT);
    assert.equal(modes['v1-a_v0'], correlation.DESELECT);
    assert.equal(modes['v1-b_v0'], correlation.DESELECT);

    modes = correlation.setBenchmarkMode(modes, 'v1-a_v0', correlation.SELECT, hierarchy);
    assert.equal(modes['v1-a_v0'], correlation.SELECT);
    assert.equal(modes['V1_v0'], correlation.HIDE);
    assert.equal(modes['neural_vision_v0'], correlation.SELECT);
    assert.equal(modes['v1-b_v0'], correlation.DESELECT);
});

test('restoring a deselected parent hides its descendants for aggregation', () => {
    const items = benchmarks();
    const hierarchy = correlation.buildHierarchy(items);
    let modes = correlation.createDefaultModes(items);
    modes = correlation.setBenchmarkMode(modes, 'V2_v0', correlation.DESELECT, hierarchy);
    modes = correlation.setBenchmarkMode(modes, 'V2_v0', correlation.SELECT, hierarchy);

    assert.equal(modes['V2_v0'], correlation.SELECT);
    assert.equal(modes['v2-a_v0'], correlation.HIDE);
});

test('hidden children contribute to parents while deselected children do not', () => {
    const items = benchmarks();
    const active = activeBenchmarks(items);
    const hierarchy = correlation.buildHierarchy(items);
    const sourceRows = rows();
    let modes = correlation.createDefaultModes(items);
    let aggregated = correlation.aggregateRows(sourceRows, items, modes, active);
    const expectedAverage = (sourceRows[0]['v1-a_v0-score'] + sourceRows[0]['v1-b_v0-score']) / 2;
    assert.equal(aggregated[0].values.V1_v0, expectedAverage);

    modes = correlation.setBenchmarkMode(modes, 'v1-b_v0', correlation.DESELECT, hierarchy);
    aggregated = correlation.aggregateRows(sourceRows, items, modes, active);
    assert.equal(aggregated[0].values.V1_v0, sourceRows[0]['v1-a_v0-score']);

    modes = correlation.setBenchmarkMode(modes, 'v1-a_v0', correlation.DESELECT, hierarchy);
    aggregated = correlation.aggregateRows(sourceRows, items, modes, active);
    assert.equal(aggregated[0].values.V1_v0, null);
});

test('retains missing included children in the parent denominator', () => {
    const items = benchmarks();
    const active = activeBenchmarks(items);
    const hierarchy = correlation.buildHierarchy(items);
    const sourceRows = rows();
    sourceRows[0]['v1-b_v0-score'] = '';
    sourceRows[0]['v1-b_v0-is_complete'] = 0;
    sourceRows[0]['v1-a_v0-is_complete'] = 1;
    let modes = correlation.createDefaultModes(items);
    let aggregated = correlation.aggregateRows(sourceRows, items, modes, active);
    assert.equal(aggregated[0].values.V1_v0, sourceRows[0]['v1-a_v0-score'] / 2);

    modes = correlation.setBenchmarkMode(modes, 'v1-b_v0', correlation.DESELECT, hierarchy);
    aggregated = correlation.aggregateRows(sourceRows, items, modes, active);
    assert.equal(aggregated[0].values.V1_v0, sourceRows[0]['v1-a_v0-score']);
});

test('uses finite pairwise scores including zero and enforces minimum overlap', () => {
    const left = [1, 2, 3, 4, 5, 6, 7, 8, 0, Number.NaN];
    const right = [2, 4, 6, 8, 10, 12, 14, 16, 0, 100];
    const supported = correlation.pearsonCorrelation(left, right, 9);
    const unsupported = correlation.pearsonCorrelation(left, right, 10);

    assert.equal(supported.n, 9);
    assert.equal(supported.r, 1);
    assert.deepEqual(unsupported, {r: null, n: 9});
});

test('builds an interactive branded benchmark scatter plot', () => {
    const plot = correlation.buildPlotlyBenchmarkScatter([
        {model: 'model-a', x: 0.2, y: 0.3},
        {model: 'model-b', x: 0.7, y: 0.8}
    ], {
        xLabel: 'Neural',
        yLabel: 'Behavioral',
        statsText: 'Pearson R: 1.00',
        regression: {slope: 1, intercept: 0.1},
        logoSource: '/static/logo.png',
        height: 520
    });

    assert.equal(plot.data[1].type, 'scatter');
    assert.equal(plot.data[1].mode, 'markers');
    assert.deepEqual(plot.data[1].customdata, ['model-a', 'model-b']);
    assert.equal(plot.layout.xaxis.title.text, 'Neural');
    assert.equal(plot.layout.yaxis.title.text, 'Behavioral');
    assert.equal(plot.layout.height, 520);
    assert.equal(plot.layout.images[0].source, '/static/logo.png');
    assert.ok(plot.layout.images[0].x <= 1);
    assert.equal(plot.layout.images[0].xanchor, 'right');
    assert.equal(plot.config.displayModeBar, true);
    assert.equal(plot.config.scrollZoom, true);
    assert.equal(plot.config.toImageButtonOptions.format, 'png');
});

test('pads constant score ranges so scatter axes remain visible', () => {
    assert.deepEqual(correlation.paddedScatterRange([0, 0]), [-0.05, 0.05]);
    assert.deepEqual(correlation.paddedScatterRange([1, 1]), [0.95, 1.05]);
});

test('keeps responsive scatter heights within the dashboard bounds', () => {
    assert.equal(correlation.responsiveScatterHeight(600), 480);
    assert.equal(correlation.responsiveScatterHeight(900), 600);
    assert.equal(correlation.responsiveScatterHeight(1400), 760);
});

test('starts a positive-only Plotly color scale at the lowest correlation', () => {
    const matrix = {
        axes: benchmarks().slice(0, 2),
        cells: [
            [{r: 1, n: 10}, {r: 0.25, n: 9}],
            [{r: 0.25, n: 9}, {r: 1, n: 10}]
        ],
        modelCount: 10,
        minimumOverlap: 8
    };
    const plot = correlation.buildPlotlyMatrix(matrix, '/static/logo.png', 12);

    assert.equal(plot.data[0].type, 'heatmap');
    assert.equal(plot.data[0].zmin, 0.25);
    assert.equal(plot.data[0].zmax, 1);
    assert.deepEqual(plot.data[0].colorscale, [
        [0, '#f7faf8'],
        [1, '#078930']
    ]);
    assert.equal(plot.layout.images[0].source, '/static/logo.png');
    assert.equal(plot.layout.images[0].x, 1.02);
    assert.equal(plot.layout.images[0].xanchor, 'left');
    assert.equal(plot.layout.margin.r, 150);
    assert.ok(plot.layout.images[0].y < 0.1);
    assert.equal(plot.config.displayModeBar, true);
    assert.equal(
        plot.config.toImageButtonOptions.filename,
        'brain-score-benchmark-correlation-matrix'
    );
    assert.equal('width' in plot.config.toImageButtonOptions, false);
    assert.equal('height' in plot.config.toImageButtonOptions, false);
});

test('keeps the expanded matrix logo inside the plot boundary', () => {
    const matrix = {
        axes: benchmarks().slice(0, 2),
        cells: [
            [{r: 1, n: 10}, {r: 0.25, n: 9}],
            [{r: 0.25, n: 9}, {r: 1, n: 10}]
        ],
        modelCount: 10,
        minimumOverlap: 8
    };
    const plot = correlation.buildPlotlyMatrix(matrix, '/static/logo.png', 48, true);

    assert.equal(plot.layout.images[0].x, 0.98);
    assert.equal(plot.layout.images[0].xanchor, 'right');
    assert.equal(plot.layout.margin.r, 105);
});

test('uses the full Pearson color range when the matrix contains negatives', () => {
    const matrix = {
        axes: benchmarks().slice(0, 2),
        cells: [
            [{r: 1, n: 10}, {r: -0.4, n: 9}],
            [{r: -0.4, n: 9}, {r: 1, n: 10}]
        ],
        modelCount: 10,
        minimumOverlap: 8
    };
    const plot = correlation.buildPlotlyMatrix(matrix, '/static/logo.png', 12);

    assert.equal(plot.data[0].zmin, -1);
    assert.equal(plot.data[0].zmax, 1);
    assert.deepEqual(plot.data[0].colorscale, [
        [0, '#b2182b'],
        [0.5, '#f7faf8'],
        [1, '#078930']
    ]);
});

test('chooses readable matrix text for the interpolated cell color', () => {
    const positiveConfig = correlation.matrixColorConfig([
        [{r: 0.25}, {r: 0.6}, {r: 1}]
    ]);
    const divergingConfig = correlation.matrixColorConfig([
        [{r: -1}, {r: 0}, {r: 1}]
    ]);

    assert.equal(correlation.matrixTextColor(0.25, positiveConfig), '#000000');
    assert.equal(correlation.matrixTextColor(0.6, positiveConfig), '#000000');
    assert.equal(correlation.matrixTextColor(1, positiveConfig), '#000000');
    assert.equal(correlation.matrixTextColor(-1, divergingConfig), '#ffffff');
    assert.equal(correlation.matrixTextColor(0, divergingConfig), '#000000');
    assert.equal(correlation.matrixTextColor(1, divergingConfig), '#000000');
});

test('limits dense Plotly axes while retaining the first and last labels', () => {
    const labels = Array.from({length: 139}, (_unused, index) => `Benchmark ${index + 1}`);
    const ticks = correlation.matrixAxisTicks(labels, 12);

    assert.ok(ticks.tickvals.length <= 12);
    assert.equal(ticks.tickvals[0], 0);
    assert.equal(ticks.tickvals.at(-1), 138);
});

test('shows every visible label after zooming into a small matrix range', () => {
    const labels = Array.from({length: 139}, (_unused, index) => `Benchmark ${index + 1}`);
    const forward = correlation.matrixAxisTicksForRange(labels, [40.2, 49.8], 24);
    const reversed = correlation.matrixAxisTicksForRange(labels, [49.8, 40.2], 24);

    assert.deepEqual(forward.tickvals, Array.from({length: 11}, (_unused, index) => index + 40));
    assert.deepEqual(reversed, forward);
    assert.equal(forward.ticktext[0], 'Benchmark 41');
    assert.equal(forward.ticktext.at(-1), 'Benchmark 51');
});

test('exports correlation values and paired counts as CSV', () => {
    const items = benchmarks().slice(0, 2);
    items[1] = {...items[1], label: 'Neural, aggregate'};
    const csv = correlation.matrixToCsv({
        axes: items,
        cells: [
            [{r: 1, n: 10}, {r: null, n: 7}],
            [{r: null, n: 7}, {r: 1, n: 9}]
        ]
    });
    const lines = csv.split('\n');

    assert.equal(lines.length, 5);
    assert.equal(lines[0], 'row_benchmark,column_benchmark,pearson_r,paired_models');
    assert.equal(csv.includes('_id'), false);
    assert.ok(csv.includes('Neural'));
    assert.ok(csv.includes(',,7'));
});

test('matches dashboard parent scores and paired correlation', () => {
    const items = benchmarks();
    const sourceRows = Array.from({length: 8}, (_unused, index) => {
        const first = (index + 1) / 10;
        const second = index % 2 ? '' : (index + 2) / 12;
        const v1 = (first + (second === '' ? 0 : second)) / 2;
        const v2 = Math.pow(index + 1, 2) / 100;
        return {
            model_id: index + 1,
            model: `model-${index + 1}`,
            'v1-a_v0-score': first,
            'v1-a_v0-is_complete': 1,
            'v1-b_v0-score': second,
            'v1-b_v0-is_complete': second === '' ? 0 : 1,
            'V1_v0-score': v1,
            'V1_v0-is_complete': 1,
            'v2-a_v0-score': v2,
            'v2-a_v0-is_complete': 1,
            'V2_v0-score': v2,
            'V2_v0-is_complete': 1
        };
    });
    const modes = correlation.createDefaultModes(items);
    const expected = correlation.pearsonCorrelation(
        sourceRows.map(row => row['V1_v0-score']),
        sourceRows.map(row => row['V2_v0-score']),
        8
    );
    const matrix = correlation.buildCorrelationMatrix(
        sourceRows, items, modes, activeBenchmarks(items), 8
    );
    const v1Index = matrix.axes.findIndex(benchmark => benchmark.id === 'V1_v0');
    const v2Index = matrix.axes.findIndex(benchmark => benchmark.id === 'V2_v0');

    assert.deepEqual(matrix.cells[v1Index][v2Index], expected);
});

test('deselecting behavior retains neural and its four selected regions', () => {
    const items = benchmarks();
    const hierarchy = correlation.buildHierarchy(items);
    let modes = correlation.createDefaultModes(items);
    modes = correlation.setBenchmarkMode(
        modes, 'behavior_vision_v0', correlation.DESELECT, hierarchy
    );
    const matrix = correlation.buildCorrelationMatrix(
        rows(), items, modes, activeBenchmarks(items), 8
    );

    assert.deepEqual(matrix.axes.map(benchmark => benchmark.type_id), [
        'neural_vision', 'V1', 'V2', 'V4', 'IT'
    ]);
    assert.equal(matrix.cells.length, 5);
    assert.ok(matrix.cells.every(matrixRow => matrixRow.length === 5));
});

test('architecture coloring preserves all points, ranges and the global regression', () => {
    const points = [
        {model_id: 1, model: 'same-name', x: 0.1, y: 0.2, architecture_family: 'vision_transformer', architecture_source: 'metadata_record'},
        {model_id: 2, model: 'same-name', x: 0.1, y: 0.2, architecture_family: 'convolutional_neural_network', architecture_source: 'metadata_record'},
        {model_id: 3, model: 'missing', x: 0.3, y: 0.4},
    ];
    const options = {xLabel: 'X', yLabel: 'Y', regression: {slope: 2, intercept: 0.1}, statsText: 'n=3'};
    const plain = correlation.buildPlotlyBenchmarkScatter(points, options);
    const colored = correlation.buildPlotlyBenchmarkScatter(points, {...options, colorByArchitecture: true});
    assert.deepEqual(colored.data[0], plain.data[0]);
    assert.deepEqual(colored.layout.xaxis, plain.layout.xaxis);
    assert.deepEqual(colored.layout.yaxis, plain.layout.yaxis);
    assert.deepEqual(colored.layout.title, plain.layout.title);
    assert.deepEqual(colored.data.slice(1).flatMap(trace => trace.ids).sort(), ['1', '2', '3']);
    assert.equal(colored.data.at(-1).name, 'Unknown (1)');
    assert.equal(colored.layout.legend.itemclick, 'toggle');
    assert.equal(colored.layout.legend.itemdoubleclick, 'toggleothers');
    // The legend band is a fixed addition to the margin, so the plot area does not depend on the legend size.
    assert.equal(colored.layout.margin.b - plain.layout.margin.b, correlation.scatterLegendBand);
    assert.equal(colored.layout.legend.yref, 'container');
    assert.ok(colored.layout.legend.maxheight < correlation.scatterLegendBand);
    const subset = correlation.buildPlotlyBenchmarkScatter(points.slice(0, 1), {...options, colorByArchitecture: true});
    assert.equal(subset.data[1].marker.color, colored.data[2].marker.color);
    assert.equal(subset.data[1].customdata[0][2], 'Metadata record');
});

test('metadata coloring groups models without changing regression or dropping unknowns', () => {
    const plot = correlation.buildPlotlyBenchmarkScatter([
        {model: 'one', model_id: 1, x: 0.2, y: 0.3, metadata_category: 'supervised'},
        {model: 'two', model_id: 2, x: 0.4, y: 0.5, metadata_category: 'Unknown'}
    ], {colorByMetadata: true, metadataLabel: 'Supervision', xLabel: 'X', yLabel: 'Y', regression: {slope: 1, intercept: 0.1}});
    assert.equal(plot.data.length, 3);
    assert.equal(plot.data[1].marker.color, '#9CA3AF');
    assert.deepEqual(plot.data.slice(1).flatMap(trace => trace.ids).sort(), ['1', '2']);
});

test('training dataset aliases share families while real extensions darken the shade', () => {
    const signature = correlation.trainingDataSignature;
    for (const label of ['ImageNet (ILSVRC2012)', 'ImageNet ILSVRC-2012', 'ImageNet-1k (ILSVRC2012), full training set']) {
        assert.deepEqual(signature(label), {family: 'ImageNet', extensions: 0});
    }
    assert.deepEqual(signature('ImageNet-1k + THINGS EEG2 human EEG data'), {family: 'ImageNet', extensions: 2});
    assert.deepEqual(signature('ImageNet-1k (base Noisy Student pretrained on JFT-300M) + CutMix/AugMix'), {family: 'ImageNet', extensions: 4});
    assert.deepEqual(signature('ImageNet-21k'), {family: 'ImageNet-21K', extensions: 0});
    assert.deepEqual(signature('Unknown'), {family: 'Unknown', extensions: 0});
    const lightness = n => Number(correlation.trainingDataColor('ImageNet', n).match(/, ([\d.]+)%\)$/)[1]);
    assert.ok(lightness(0) > lightness(1));
    assert.ok(lightness(1) > lightness(2));
});

test('training coloring collapses legend families and retains raw hover descriptions', () => {
    const labels = ['ImageNet ILSVRC-2012', 'ImageNet-1k + THINGS EEG2 human EEG data', 'Unknown'];
    const points = labels.map((label, i) => ({model_id: i, model: 'model ' + i, x: i, y: i, metadata_category: label}));
    const plot = correlation.buildPlotlyBenchmarkScatter(points, {colorByMetadata: true, metadataField: 'training_data', metadataLabel: 'Training data', xLabel: 'X', yLabel: 'Y', regression: {slope: 1, intercept: 0}});
    assert.equal(plot.data.length, 4);
    assert.equal(plot.data[1].name, 'ImageNet (1)');
    assert.equal(plot.data[2].name, 'ImageNet + THINGS (1)');
    assert.deepEqual(plot.data.slice(1, 3).flatMap(trace => trace.customdata.map(row => row[1])), labels.slice(0, 2));
    assert.notEqual(plot.data[1].marker.color[0], plot.data[2].marker.color[0]);
    assert.deepEqual(plot.data[3].marker.color, ['#9CA3AF']);
    assert.equal(plot.data.slice(1).flatMap(trace => trace.ids).length, points.length);
});


test('model search highlights matching names and IDs without changing base traces', () => {
    const points = [{model: 'ResNet-50', model_id: 10, x: 0.2, y: 0.4},
        {model: 'AlexNet', model_id: 20, x: 0.3, y: 0.5}];
    const options = {xLabel: 'X', yLabel: 'Y', regression: {slope: 1, intercept: 0}};
    const plain = correlation.buildPlotlyBenchmarkScatter(points, options);
    for (const query of ['resNET', '10']) {
        const result = correlation.buildPlotlyBenchmarkScatter(points, {...options, modelSearch: query});
        assert.deepEqual(result.data.slice(0, -1), plain.data);
        assert.equal(result.searchMatchCount, 1);
        assert.deepEqual(result.data.at(-1).ids, ['10']);
        assert.equal(result.data.at(-1).marker.symbol, 'square-open');
        assert.deepEqual(result.layout.xaxis, plain.layout.xaxis);
        assert.deepEqual(result.layout.yaxis, plain.layout.yaxis);
        assert.equal(result.layout.annotations[0].text, 'Search results for: ' + query);
    }
    const missing = correlation.buildPlotlyBenchmarkScatter(points, {...options, modelSearch: 'missing'});
    assert.equal(missing.searchMatchCount, 0);
    assert.deepEqual(missing.data, plain.data);
    assert.deepEqual(correlation.buildPlotlyBenchmarkScatter(points, {...options, modelSearch: ' '}).data, plain.data);
});


test('category legend groups own search overlays so isolated categories hide other boxes', () => {
    const points = [
        {model: 'test CNN', model_id: 1, x: 1, y: 2, architecture_family: 'convolutional_neural_network', metadata_category: 'A'},
        {model: 'test ViT', model_id: 2, x: 2, y: 3, architecture_family: 'vision_transformer', metadata_category: 'B'}
    ];
    for (const coloring of [{colorByArchitecture: true}, {colorByMetadata: true}]) {
        const plot = correlation.buildPlotlyBenchmarkScatter(points, {...coloring, modelSearch: 'test'});
        const categories = plot.data.filter(trace => trace.showlegend);
        const boxes = plot.data.filter(trace => trace.name === 'Search matches');
        assert.equal(boxes.length, 2);
        assert.equal(plot.layout.legend.groupclick, 'togglegroup');
        for (const category of categories) {
            const grouped = boxes.filter(box => box.legendgroup === category.legendgroup);
            assert.equal(grouped.length, 1);
            assert.deepEqual(grouped[0].ids, category.ids);
        }
    }
});

test('search export annotations escape user text', () => {
    const plot = correlation.buildPlotlyBenchmarkScatter([{model: 'x', model_id: 1, x: 1, y: 1}], {modelSearch: '<b>&hello'});
    assert.equal(plot.layout.annotations[0].text, 'Search results for: &lt;b&gt;&amp;hello');
    assert.equal(plot.config.toImageButtonOptions.format, 'png');
});

test('editing a search preserves legend isolation and hides new boxes in hidden categories', () => {
    const points = [
        {model: 'example A', model_id: 1, x: 1, y: 2, metadata_category: 'A'},
        {model: 'example B', model_id: 2, x: 2, y: 3, metadata_category: 'B'}
    ];
    const initial = correlation.buildPlotlyBenchmarkScatter(points, {colorByMetadata: true});
    const hiddenGroup = initial.data.find(trace => trace.name === 'B (1)').legendgroup;
    const result = correlation.buildPlotlyBenchmarkScatter(points, {
        colorByMetadata: true, modelSearch: 'example', legendVisibility: {[hiddenGroup]: 'legendonly'}
    });
    assert.equal(result.data.find(trace => trace.name === 'B (1)').visible, 'legendonly');
    assert.equal(result.data.find(trace => trace.name === 'Search matches' && trace.legendgroup === hiddenGroup).visible, 'legendonly');
});

test('scatter renderer serializes rebuilds and skips obsolete pending searches', async () => {
    const calls = [];
    const releases = [];
    const plotly = {
        react: (_element, data) => { calls.push(data); return new Promise(resolve => releases.push(resolve)); },
        purge: () => calls.push('purge')
    };
    const renderer = correlation.createScatterRenderer(plotly, {});
    const plot = data => ({data, layout: {}, config: {}});
    const first = renderer.render(plot('first'));
    await new Promise(resolve => setImmediate(resolve));
    const obsolete = renderer.render(plot('obsolete'));
    const latest = renderer.render(plot('alexnet'));
    assert.deepEqual(calls, ['first']);
    releases.shift()();
    await first;
    await obsolete;
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls, ['first', 'alexnet']);
    let idle = false;
    const waiting = renderer.whenIdle().then(() => { idle = true; });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(idle, false);
    releases.shift()();
    await latest;
    await waiting;
    assert.equal(idle, true);
    await renderer.render(null);
    assert.equal(calls.at(-1), 'purge');
});

test('scatter renderer exposes failures to export and recovers on the next render', async () => {
    let fail = true;
    const renderer = correlation.createScatterRenderer({
        react: () => fail ? Promise.reject(new Error('render failed')) : Promise.resolve(), purge: () => {}
    }, {});
    const plot = {data: [], layout: {}, config: {}};
    await assert.rejects(renderer.render(plot), /render failed/);
    await assert.rejects(renderer.whenIdle(), /render failed/);
    fail = false;
    await renderer.render(plot);
    await renderer.whenIdle();
});

test('image conversion holds the render queue until the snapshot is complete', async () => {
    const calls = [];
    let release;
    const renderer = correlation.createScatterRenderer({
        react: async () => { calls.push('render'); }, purge: () => {}
    }, {});
    const exporting = renderer.withPlot(() => {
        calls.push('export');
        return new Promise(resolve => { release = resolve; });
    });
    await new Promise(resolve => setImmediate(resolve));
    const typing = renderer.render({data: [], layout: {}, config: {}});
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls, ['export']);
    release();
    await exporting;
    await typing;
    assert.deepEqual(calls, ['export', 'render']);
});

test('trace IDs are CSS-safe for category counts, punctuation, and Unicode labels', () => {
    const points = ['CNN (49)', 'ImageNet + THINGS', 'a.b#c: [x]', 'CNN–Transformer hybrid', 'a b', 'a-b']
        .map((label, i) => ({model: 'model ' + i, model_id: i, x: i, y: i, metadata_category: label}));
    const plot = correlation.buildPlotlyBenchmarkScatter(points, {colorByMetadata: true, modelSearch: 'model'});
    const markers = plot.data.filter(trace => trace.mode === 'markers');
    for (const trace of markers) {
        assert.match(trace.uid, /^[A-Za-z][A-Za-z0-9_-]*$/);
        assert.match(trace.legendgroup, /^[A-Za-z][A-Za-z0-9_-]*$/);
    }
    assert.equal(new Set(markers.map(trace => trace.uid)).size, markers.length);
    assert.ok(plot.data.some(trace => trace.name === 'CNN (49) (1)'));
    const rebuilt = correlation.buildPlotlyBenchmarkScatter(points, {colorByMetadata: true, modelSearch: 'MODEL'});
    assert.deepEqual(rebuilt.data.map(trace => trace.uid), plot.data.map(trace => trace.uid));
});
