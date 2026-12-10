const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const dashboard = require('../compare-dashboard.js');
const filter = require('../compare-model-filter.js');
const sampleSize = require('../compare-sample-size.js');
const correlation = require('../compare-correlation.js');
const stability = require('../compare-stability.js');
const embedding = require('../compare-embedding.js');

const NAMES = ['alexnet', 'AlexNet-robust', 'resnet50', 'resnet50', 'vit_b_16', 'cornet_s'];

function payload() {
    return {
        domain: 'vision',
        datetime_range: {min: '2020-01-01', max: '2025-01-01', min_unix: 1577836800, max_unix: 1735689600},
        benchmarks: [
            {id: 'avg', type_id: 'average_vision', parent_id: null, is_leaf: false, is_engineering: false, versions: [{version: 0}]},
            {id: 'a', type_id: 'a', parent_id: 'avg', is_leaf: true, is_engineering: false, versions: [{version: 0}]},
            {id: 'b', type_id: 'b', parent_id: 'avg', is_leaf: true, is_engineering: false, versions: [{version: 0}]}
        ],
        models: NAMES.map((name, i) => ({
            id: 10 + i, name, submission_timestamp: null,
            architecture_family: i < 2 ? 'AlexNet' : 'Other',
            scores: {a: [{version: 0, value: 0.1 * (i + 1)}], b: [{version: 0, value: 0.05 * (i + 1) + (i % 2) * 0.01}]}
        }))
    };
}

function fakeRoot(search) {
    let href = 'http://localhost/vision/compare/' + (search || '');
    const root = {
        URL, URLSearchParams,
        location: {href, search: search || ''},
        history: {replaceState(_s, _t, value) {
            href = 'http://localhost' + value;
            root.location.href = href;
            root.location.search = new URL(href).search;
        }}
    };
    return root;
}

const ids = rows => rows.map(row => row.model_id);

test('include keeps only chosen models, exclude drops them, no ids means all', () => {
    const rows = [{model_id: 1}, {model_id: 2}, {model_id: 3}];
    assert.deepEqual(ids(dashboard.filterRowsByModels(rows, {mode: 'include', ids: ['2']})), [2]);
    assert.deepEqual(ids(dashboard.filterRowsByModels(rows, {mode: 'exclude', ids: ['2']})), [1, 3]);
    assert.deepEqual(ids(dashboard.filterRowsByModels(rows, {mode: 'include', ids: []})), [1, 2, 3]);
    assert.deepEqual(ids(dashboard.filterRowsByModels(rows, {mode: 'exclude', ids: []})), [1, 2, 3]);
});

test('the model filter narrows the cohort of the other filters and reports both counts', () => {
    const resolved = dashboard.resolveCohort(payload(), {
        metadataFilters: {architecture_family: ['Other']},
        modelFilter: {mode: 'exclude', ids: ['12', '10']}
    });
    // 10 is outside the metadata cohort, so excluding it changes nothing.
    assert.deepEqual(ids(resolved.rows), [13, 14, 15]);
    assert.equal(resolved.cohortCount, 4);
    const unfiltered = dashboard.resolveCohort(payload(), {});
    assert.equal(unfiltered.cohortCount, unfiltered.rows.length);
});

test('address state uses ids, survives a reload and has a length limit', () => {
    assert.deepEqual(dashboard.encodeModelFilter({mode: 'exclude', ids: ['3', '1', '3']}),
        {models: '3.1', mode: 'exclude', overflow: false});
    assert.deepEqual(dashboard.encodeModelFilter({mode: 'include', ids: []}),
        {models: null, mode: null, overflow: false});
    const many = Array.from({length: 500}, (_v, i) => String(10000 + i));
    assert.equal(dashboard.encodeModelFilter({ids: many}).overflow, true);
    assert.deepEqual(dashboard.decodeModelFilter('3.1,x.', 'exclude'), {mode: 'exclude', ids: ['3', '1']});
    assert.deepEqual(dashboard.decodeModelFilter(null, 'bogus'), {mode: 'include', ids: []});

    const root = fakeRoot('?models=11.14&model_mode=exclude');
    const instance = dashboard.createDashboard(payload(), root);
    assert.deepEqual(instance.getState().modelFilter, {mode: 'exclude', ids: ['11', '14']});
    assert.deepEqual(ids(instance.getComparisonData()), [10, 12, 13, 15]);
    // The Compare Models tab is not filtered.
    assert.equal(instance.getLatestComparisonData().length, 6);

    instance.setModelFilter({mode: 'include', ids: ['12']});
    assert.match(root.location.href, /models=12/);
    assert.doesNotMatch(root.location.href, /model_mode/);
    assert.deepEqual(ids(instance.getComparisonData()), [12]);

    instance.setModelFilter({mode: 'include', ids: many});
    assert.equal(instance.getState().modelUrlOverflow, true);
    assert.doesNotMatch(root.location.href, /models=/);

    instance.reset();
    assert.deepEqual(instance.getState().modelFilter, {mode: 'include', ids: []});
    assert.equal(instance.getComparisonData().length, 6);
});

test('search ignores case and finds every name that contains the query', () => {
    const index = filter.buildIndex(payload().models);
    assert.deepEqual(filter.searchModels(index, 'ALEXNET').map(m => m.name), ['alexnet', 'AlexNet-robust']);
    assert.deepEqual(filter.searchModels(index, 'net').map(m => m.name),
        ['alexnet', 'AlexNet-robust', 'cornet_s', 'resnet50', 'resnet50']);
    assert.deepEqual(filter.searchModels(index, '  '), []);
});

test('a pasted list selects exact matches, all ids of a shared name, and reports the rest', () => {
    const index = filter.buildIndex(payload().models);
    const result = filter.parsePastedNames(index, 'AlexNet\nresnet50, missing_model,,vit\r\ncornet_s');
    assert.deepEqual(result.ids, ['10', '12', '13', '15']);
    assert.deepEqual(result.unmatched, ['missing_model', 'vit']);
});

test('sample size helper: block below hard, caution below soft, no message above', () => {
    assert.deepEqual([0, 1, 2, 3, 9, 10].map(n => sampleSize.check('correlation', n).status),
        ['block', 'block', 'block', 'caution', 'caution', 'ok']);
    assert.equal(sampleSize.check('correlation', 2, 5).message,
        'Needs at least 3 models; 5 selected (2 models with scores on both benchmarks).');
    assert.equal(sampleSize.check('pca', 1).message, 'Needs at least 3 models; 1 selected.');
    assert.equal(sampleSize.check('matrix', 7).status, 'block');
    assert.equal(sampleSize.check('matrix', 19).status, 'caution');
    assert.equal(sampleSize.check('pca', 50, 50, 'Extra.').status, 'caution');
    assert.throws(() => sampleSize.check('unknown', 3));
});

test('the helper puts the message in place of a blocked plot', () => {
    const made = [];
    const parent = {insertBefore(node) { made.push(node); }};
    const plot = {id: 'plot', parentNode: parent, style: {}};
    const document = {
        getElementById: id => made.find(node => node.id === id) || null,
        createElement: () => ({style: {}, setAttribute() {}})
    };
    assert.equal(sampleSize.apply(document, plot, sampleSize.check('pca', 2)), true);
    assert.equal(plot.style.display, 'none');
    assert.equal(made[0].textContent, 'Needs at least 3 models; 2 selected.');
    assert.equal(sampleSize.apply(document, plot, sampleSize.check('pca', 5)), false);
    assert.equal(plot.style.display, '');
    assert.match(made[0].className, /is-warning/);
    sampleSize.apply(document, plot, sampleSize.check('pca', 40));
    assert.equal(made[0].style.display, 'none');
});

function rowsFor(count, options) {
    options = options || {};
    return Array.from({length: count}, (_v, i) => ({
        model_id: i, model: 'm' + i,
        'a-score': options.missingA && i === 0 ? '' : (options.flat ? 0.5 : 0.1 * (i + 1)),
        'a-is_complete': options.missingA && i === 0 ? 0 : 1,
        'b-score': 0.2 * (i + 1) + (i % 2) * 0.03, 'b-is_complete': 1
    }));
}

test('stability correlations need three paired models and never return NaN', () => {
    [0, 1, 2].forEach(count => {
        assert.deepEqual(stability.pairedCorrelation(rowsFor(count), 'a', 'b').r, null);
    });
    const three = stability.pairedCorrelation(rowsFor(3), 'a', 'b');
    assert.equal(three.n, 3);
    assert.ok(Number.isFinite(three.r));
    // Missing scores lower the paired count below the minimum.
    assert.deepEqual(stability.pairedCorrelation(rowsFor(3, {missingA: true}), 'a', 'b'), {r: null, n: 2});
    // Identical scores have no correlation.
    assert.equal(stability.pairedCorrelation(rowsFor(5, {flat: true}), 'a', 'b').r, null);
});

test('matrix paired range covers few models, missing scores and identical scores', () => {
    const benchmarks = [
        {id: 'a', parent_id: null}, {id: 'b', parent_id: null}
    ];
    const modes = {a: 'select', b: 'select'};
    const active = {a: true, b: true};
    [0, 1, 2, 3].forEach(count => {
        const matrix = correlation.buildCorrelationMatrix(rowsFor(count), benchmarks, modes, active, 8);
        assert.equal(matrix.cells[0][1].r, null);
        assert.equal(sampleSize.check('matrix', correlation.matrixPairedRange(matrix).max).status, 'block');
    });
    const flat = correlation.buildCorrelationMatrix(rowsFor(12, {flat: true}), benchmarks, modes, active, 8);
    assert.equal(flat.cells[0][1].r, null);
    const twelve = correlation.buildCorrelationMatrix(rowsFor(12, {missingA: true}), benchmarks, modes, active, 8);
    assert.deepEqual(correlation.matrixPairedRange(twelve), {max: 11, min: 11});
    assert.equal(sampleSize.check('matrix', 11).status, 'caution');
});

test('PCA returns a message, not an exception or NaN, for 0 to 3 models', () => {
    const benchmarks = [{id: 'a'}, {id: 'b'}];
    [0, 1, 2].forEach(count => {
        const result = embedding.project(rowsFor(count), benchmarks, 0, 3);
        assert.ok(result.error, 'count ' + count);
    });
    const three = embedding.project(rowsFor(3), benchmarks, 0, 3);
    assert.equal(three.error, undefined);
    three.points.forEach(point => {
        assert.ok(Number.isFinite(point.x) && Number.isFinite(point.y));
    });
    assert.ok(embedding.project(rowsFor(6, {flat: true}), benchmarks, 0, 3).error);
});

test('the scatter regression line is left out when it is undefined', () => {
    const plot = correlation.buildPlotlyBenchmarkScatter([
        {model: 'x', model_id: 1, x: 0.5, y: 0.1}, {model: 'y', model_id: 2, x: 0.5, y: 0.2},
        {model: 'z', model_id: 3, x: 0.5, y: 0.3}
    ], {xLabel: 'X', yLabel: 'Y', regression: null});
    assert.deepEqual(plot.data[0].x, []);
    assert.deepEqual(plot.data[0].y, []);
});

// Real scores of the deit models: equal floats whose mean is not exact.
const NEURAL = 0.0300952380952381;
const BEHAVIOR = 0.028444444444444446;

function pairedRows(xs, ys) {
    return xs.map((x, i) => ({model_id: i, 'a-score': x, 'a-is_complete': 1, 'b-score': ys[i], 'b-is_complete': 1}));
}

test('equal real-shaped floats have no correlation in every analysis', () => {
    // The mean of three copies is not the value, so an exact zero test fails.
    assert.notEqual((NEURAL + NEURAL + NEURAL) / 3, NEURAL);
    [3, 9].forEach(count => {
        const xs = Array(count).fill(NEURAL);
        const ys = Array(count).fill(BEHAVIOR);
        assert.equal(correlation.scoresVary(xs), false);
        assert.deepEqual(correlation.pearsonCorrelation(xs, ys, 2), {r: null, n: count});
        assert.equal(stability.pairedCorrelation(pairedRows(xs, ys), 'a', 'b').r, null);
        const matrix = correlation.buildCorrelationMatrix(pairedRows(xs, ys),
            [{id: 'a', parent_id: null}, {id: 'b', parent_id: null}],
            {a: 'select', b: 'select'}, {a: true, b: true}, 2);
        assert.equal(matrix.cells[0][1].r, null);
    });
});

test('one constant benchmark gives no r; both varying, even in the 4th decimal, give an r', () => {
    const constant = Array(9).fill(NEURAL);
    const varying = Array.from({length: 9}, (_v, i) => BEHAVIOR + i * 0.01);
    assert.equal(correlation.pearsonCorrelation(constant, varying, 2).r, null);
    assert.equal(correlation.pearsonCorrelation(varying, constant, 2).r, null);
    const small = [NEURAL, NEURAL + 0.0001, NEURAL + 0.0003, NEURAL + 0.0002];
    const other = [BEHAVIOR, BEHAVIOR + 0.0002, BEHAVIOR + 0.0005, BEHAVIOR + 0.0001];
    assert.equal(correlation.scoresVary(small), true);
    const result = correlation.pearsonCorrelation(small, other, 2);
    assert.ok(Number.isFinite(result.r) && Math.abs(result.r) < 1);
    // Noise at float precision does not count as variation.
    assert.equal(correlation.scoresVary([NEURAL, NEURAL + 1e-17, NEURAL - 1e-17]), false);
    // Spearman: equal values get equal mid-ranks, also no r.
    assert.equal(correlation.pearsonCorrelation([2, 2, 2], [1, 2, 3], 2).r, null);
});

test('PCA leaves out a benchmark with equal real-shaped scores', () => {
    const rows = Array.from({length: 6}, (_v, i) => ({
        model_id: i, 'a-score': NEURAL, 'b-score': 0.1 * i, 'c-score': 0.05 * i * i
    }));
    const result = embedding.project(rows, [{id: 'a'}, {id: 'b'}, {id: 'c'}], 0, 3);
    assert.deepEqual(result.benchmarks.map(b => b.id), ['b', 'c']);
});

test('messages use singular and plural model counts', () => {
    assert.equal(sampleSize.check('correlation', 1, 4).message,
        'Needs at least 3 models; 4 selected (1 model with scores on both benchmarks).');
    assert.match(sampleSize.check('matrix', 2, 9).message, /\(2 models with scores/);
});

test('reset is counted so that a waiting filter edit can yield to it', () => {
    const root = fakeRoot('?models=11');
    const instance = dashboard.createDashboard(payload(), root);
    const before = instance.getState().resetCount;
    instance.reset();
    assert.equal(instance.getState().resetCount, before + 1);
    assert.deepEqual(instance.getState().modelFilter.ids, []);
});

test('a second choice of the same ids removes them; new ids are added once', () => {
    assert.deepEqual(filter.toggleChoice(['1'], ['2', '2']), ['1', '2']);
    assert.deepEqual(filter.toggleChoice(['1', '2'], ['2']), ['1']);
    assert.deepEqual(filter.toggleChoice(['1', '2'], ['1', '2']), []);
});

// A minimal DOM: enough for the combobox of compare-model-filter.js.
function fakeElement(tag) {
    const element = {
        tagName: tag, children: [], dataset: {}, attributes: {}, listeners: {}, hidden: false, value: '', scrollTop: 0,
        classList: {toggle() {}},
        set textContent(value) { this.children = []; this.text = value; },
        get textContent() { return this.text; },
        appendChild(child) { this.children.push(child); },
        setAttribute(name, value) { this.attributes[name] = String(value); },
        getAttribute(name) { return this.attributes[name]; },
        removeAttribute(name) { delete this.attributes[name]; },
        addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); },
        fire(type, event) { (this.listeners[type] || []).forEach(handler => handler(Object.assign({preventDefault() {}}, event))); },
        focus() {}, scrollIntoView() {},
        querySelector() { return fakeElement('div'); },
        querySelectorAll() { return this.children.filter(child => child.attributes.role === 'option' && !('aria-disabled' in child.attributes)); }
    };
    return element;
}

function mountFilter() {
    const elements = {};
    const document = {
        getElementById: id => (elements[id] = elements[id] || fakeElement('div')),
        createElement: fakeElement, addEventListener() {}, activeElement: null
    };
    const container = document.getElementById('compare-model-filter');
    container.querySelectorAll = () => [];
    const state = {modelFilter: {mode: 'include', ids: []}, resetCount: 0};
    const context = {
        document, setTimeout: () => 1, clearTimeout() {},
        compare_dashboard_data: {models: NAMES.map((name, i) => ({id: 10 + i, name}))},
        CompareDashboard: {getState: () => state, setModelFilter() {}, subscribe() {}}
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../compare-model-filter.js'), 'utf8'), context);
    return {input: elements['compare-model-filter-input'], list: elements['compare-model-filter-list'],
        chips: elements['compare-model-filter-chips']};
}

test('the option list stays open with the query after a choice, and a second choice removes the model', () => {
    const {input, list, chips} = mountFilter();
    input.value = 'alex';
    input.fire('input');
    const [all, first] = list.children;
    assert.equal(all.text, 'Select all 2 matches');
    list.scrollTop = 40;
    first.fire('click');
    assert.equal(input.value, 'alex');
    assert.equal(list.hidden, false);
    assert.equal(list.children[1], first, 'the list is not rebuilt');
    assert.equal(list.scrollTop, 40);
    assert.equal(first.attributes['aria-selected'], 'true');
    assert.equal(chips.children.length, 1);
    input.fire('keydown', {key: 'ArrowDown'});
    input.fire('keydown', {key: 'ArrowDown'});
    input.fire('keydown', {key: 'Enter'});
    assert.equal(first.attributes['aria-selected'], 'false');
    assert.equal(chips.children.length, 0);
    assert.equal(list.hidden, false);
});

test('select all keeps the list open and then offers to remove all matches', () => {
    const {input, list, chips} = mountFilter();
    input.value = 'alex';
    input.fire('input');
    list.children[0].fire('click');
    assert.equal(list.hidden, false);
    assert.equal(chips.children.length, 2);
    assert.equal(list.children[0].text, 'Remove all 2 matches');
    assert.ok(list.children.every(item => item.attributes['aria-selected'] === 'true'));
    list.children[0].fire('click');
    assert.equal(chips.children.length, 0);
    assert.equal(list.children[0].text, 'Select all 2 matches');
    input.fire('keydown', {key: 'Escape'});
    assert.equal(list.hidden, true);
    assert.equal(input.value, '');
});
