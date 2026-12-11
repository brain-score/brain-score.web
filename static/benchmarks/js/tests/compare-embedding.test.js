const test = require('node:test');
const assert = require('node:assert/strict');
const embedding = require('../compare-embedding.js');
const benchmarks = [{id: 'a'}, {id: 'b'}, {id: 'constant'}];
const rows = [
    {model_id: 1, model: 'one', 'a-score': -3, 'b-score': -2, 'constant-score': 1},
    {model_id: 2, model: 'two', 'a-score': -1, 'b-score': 0, 'constant-score': 1},
    {model_id: 3, model: 'three', 'a-score': 1, 'b-score': 0, 'constant-score': 1},
    {model_id: 4, model: 'four', 'a-score': 3, 'b-score': 2, 'constant-score': 1}
];
function near(a, b, tolerance = 1e-7) { assert.ok(Math.abs(a - b) < tolerance, `${a} != ${b}`); }

test('PCA agrees with analytic eigenvalues and reconstructs a full-rank two-feature matrix', () => {
    const result = embedding.project(rows, benchmarks);
    assert.equal(result.error, undefined);
    assert.equal(result.benchmarks.length, 2);
    // Standardized two-feature covariance has eigenvalues 1 +/- Pearson r.
    const r = 12 / Math.sqrt(20 * 8);
    near(result.explainedVariance[0], (1 + r) / 2);
    near(result.explainedVariance[1], (1 - r) / 2);
    near(result.components[0].reduce((sum, weight, i) => sum + weight * result.components[1][i], 0), 0);
    result.points.forEach((point, i) => {
        result.benchmarks.forEach((benchmark, j) => {
            const reconstructed = point.x * result.components[0][j] + point.y * result.components[1][j];
            near(reconstructed, (rows[i][benchmark.id + '-score'] - result.means[j]) / result.scales[j]);
        });
    });
    assert.deepEqual(embedding.project(rows, benchmarks), result);
});

test('mean imputation, zero scores, coverage, and metadata survive projection', () => {
    const data = rows.map(row => ({...row, architecture_family: 'vision_transformer'}));
    data.push({model_id: 5, model: 'incomplete', 'a-score': 2});
    const expandedBenchmarks = [...benchmarks, {id: 'c'}];
    data.forEach((row, i) => { row['c-score'] = [2, 1, 4, 3, 0][i]; });
    const result = embedding.project(data, expandedBenchmarks, 0.5);
    assert.equal(result.error, undefined);
    assert.equal(result.points.length, 5);
    near(result.imputedFraction, 1 / 15);
    assert.equal(result.points[0].architecture_family, 'vision_transformer');
    assert.ok(result.points.every(point => Number.isFinite(point.x) && Number.isFinite(point.y)));
    const complete = embedding.project(data, expandedBenchmarks, 1);
    assert.equal(complete.points.length, 4);
    assert.equal(complete.excludedModels, 1);
    assert.equal(complete.imputedFraction, 0);
});

test('PCA reports sparse, constant, and rank-one inputs instead of fabricating axes', () => {
    assert.ok(embedding.project([], benchmarks).error);
    assert.ok(embedding.project(rows.slice(0, 2), benchmarks).error);
    assert.ok(embedding.project(rows.map(row => ({...row, 'b-score': row['a-score']})), benchmarks).error);
    assert.ok(embedding.project(rows.map(row => ({...row, 'a-score': 1, 'b-score': 1})), benchmarks).error);
});

test('projection CSV includes coordinates and escapes model metadata', () => {
    const csv = embedding.projectionToCsv({points: [{model_id: 7, model: 'model, "test"', x: 1.25, y: -2, training_data: 'ImageNet + THINGS'}]});
    assert.ok(csv.startsWith('"model_id","model","PC1","PC2"'));
    assert.ok(csv.includes('"7","model, ""test""","1.25","-2"'));
    assert.ok(csv.includes('"ImageNet + THINGS"'));
});

function sixDimensionalFixture() {
    const features = Array.from({length: 6}, (_, i) => ({id: 'feature' + i}));
    const data = Array.from({length: 8}, (_, i) => {
        const row = {model_id: i, model: 'model ' + i};
        features.forEach((feature, j) => {
            let bits = i & (j + 1), parity = 0;
            while (bits) { parity ^= bits & 1; bits >>= 1; }
            row[feature.id + '-score'] = parity ? -1 : 1;
        });
        return row;
    });
    return {features, data};
}

test('six-component PCA is orthonormal, preserves PC1/PC2 and reconstructs full-rank data', () => {
    const {data, features} = sixDimensionalFixture();
    const result = embedding.project(data, features, 1, 6);
    const baseline = embedding.project(data, features, 1);
    assert.equal(result.error, undefined);
    assert.equal(result.components.length, 6);
    assert.deepEqual(result.components.slice(0, 2), baseline.components);
    near(result.explainedVariance.reduce((sum, value) => sum + value, 0), 1);
    result.components.forEach((a, i) => result.components.forEach((b, j) => {
        near(a.reduce((sum, value, k) => sum + value * b[k], 0), i === j ? 1 : 0);
    }));
    result.points.forEach((point, i) => {
        assert.equal(point.coordinates.length, 6);
        features.forEach((feature, j) => {
            const reconstructed = point.coordinates.reduce((sum, value, k) => sum + value * result.components[k][j], 0);
            near(reconstructed, (data[i][feature.id + '-score'] - result.means[j]) / result.scales[j]);
        });
    });
});

test('requesting higher components keeps a valid lower-rank projection', () => {
    const features = [{id: 'a'}, {id: 'b'}, {id: 'duplicate'}];
    const data = rows.map(row => ({...row, 'duplicate-score': row['a-score']}));
    const result = embedding.project(data, features, 1, 6);
    assert.equal(result.error, undefined);
    assert.equal(result.components.length, 2);
    assert.ok(result.componentWarning);
    assert.throws(() => embedding.buildHigherPlot(result, [], 3), /unavailable/);
});

test('higher-dimensional views retain category membership, colors, and component coordinates', () => {
    const {data, features} = sixDimensionalFixture();
    const result = embedding.project(data, features, 1, 6);
    const base = [{mode: 'markers', ids: ['0', '2'], uid: 'safe0', legendgroup: 'group0', name: 'Example (2)', showlegend: true, marker: {color: ['red', 'blue']}}];
    const three = embedding.buildHigherPlot(result, base, 3);
    assert.equal(three.data[0].type, 'scatter3d');
    assert.deepEqual(three.data[0].z, [result.points[0].coordinates[2], result.points[2].coordinates[2]]);
    assert.deepEqual(three.data[0].marker.color, ['red', 'blue']);
    assert.equal(three.data[0].legendgroup, 'group0');
    assert.equal(three.layout.legend.itemdoubleclick, 'toggleothers');
    assert.equal(three.layout.scene.camera.projection.type, 'orthographic');
    ['xaxis', 'yaxis', 'zaxis'].forEach((axis, i) => {
        assert.equal(three.layout.scene[axis].title.text, 'PC' + (i + 1) + ' (' + (result.explainedVariance[i] * 100).toFixed(1) + '%)');
    });
    assert.throws(() => embedding.buildHigherPlot(result, base, 4), /unavailable/);
});

test('the 3D view carries the logo of the benchmark scatter', () => {
    const correlation = require('../compare-correlation.js');
    const {data, features} = sixDimensionalFixture();
    const result = embedding.project(data, features, 1, 6);
    const base = [{mode: 'markers', ids: ['0'], uid: 'safe0', marker: {color: ['red']}}];
    const logo = correlation.scatterLogoImages('/static/logo.png', 'below');
    assert.deepEqual(embedding.buildHigherPlot(result, base, 3, logo).layout.images, logo);
    assert.equal(logo[0].xref, 'paper');
    assert.equal(logo[0].layer, 'below');  // PCA: the data draws over the logo
    assert.equal(correlation.scatterLogoImages('/static/logo.png')[0].layer, 'above');  // the benchmark scatter
    assert.deepEqual(embedding.buildHigherPlot(result, base, 3).layout.images, []);
    assert.deepEqual(correlation.buildPlotlyBenchmarkScatter([{x: 0, y: 0}, {x: 1, y: 1}],
        {logoSource: '/static/logo.png', logoLayer: 'below'}).layout.images, logo);
});

test('CSV exports all calculated component scores for higher-dimensional analysis', () => {
    const {data, features} = sixDimensionalFixture();
    const result = embedding.project(data, features, 1, 6);
    const csv = embedding.projectionToCsv(result);
    assert.ok(csv.split('\n')[0].includes('"PC1","PC2","PC3","PC4","PC5","PC6"'));
    assert.ok(csv.split('\n')[1].includes('"' + result.points[0].coordinates[5] + '"'));
});

test('benchmark subsets use active leaf domains from the dashboard payload', () => {
    const leaf = {is_leaf: true, is_engineering: false, display_domain: 'Neural'};
    const payload = [
        {...leaf, id: 'active'},
        {...leaf, id: 'inactive'},
        {...leaf, id: 'behavior', display_domain: 'Behavioral'},
        {...leaf, id: 'parent', is_leaf: false},
        {...leaf, id: 'engineering', is_engineering: true}
    ];
    const active = {active: true, behavior: true, parent: true, engineering: true};
    assert.deepEqual(embedding.selectBenchmarks(payload, active, 'Neural').map(b => b.id), ['active']);
    assert.deepEqual(embedding.selectBenchmarks(payload, active, 'all').map(b => b.id), ['active', 'behavior']);
});

test('permutation PCA agrees with the plotted spectrum and detects shared variation', () => {
    const {permutationTest} = require('../compare-embedding-worker.js');
    const data = Array.from({length: 24}, (_, i) => ({
        ...rows[i % rows.length],
        'a-score': i - 12,
        'b-score': i === 12 ? null : (i - 12) + Math.sin(i)
    }));
    const featureSet = [...benchmarks, {id: 'c'}];
    data.forEach((row, i) => { row['c-score'] = Math.cos(i); });
    const result = embedding.project(data, featureSet, 0.6, 3);
    const {matrix, observed} = result;
    const before = JSON.stringify(matrix);
    const stats = permutationTest(matrix, observed, 3, 99);
    assert.equal(observed[12][1], false);
    assert.equal(matrix[12][1], 0);
    assert.equal(JSON.stringify(matrix), before);
    stats.forEach((axis, i) => near(axis.observed, result.explainedVariance[i]));
    assert.equal(stats[0].p, 0.01);
    assert.ok(stats[0].observed > stats[0].null95);
    assert.deepEqual(permutationTest(matrix, observed, 3, 99), stats);
});

test('benchmark subsets include vision region labels and legacy branch IDs', () => {
    const payload = [
        {id: 'benchmark-a', is_leaf: true, display_domain: 'V4'},
        {id: 'benchmark-b', is_leaf: true, parent_id: 'IT_v0', display_domain: 'Unknown'},
        {id: 'benchmark-c', is_leaf: true, parent_id: 'subgroup_v0'},
        {id: 'subgroup_v0', parent_id: 'neural_vision_v0'},
        {id: 'benchmark-d', is_leaf: true, parent_id: 'behavior'},
        {id: 'benchmark-e', is_leaf: true, display_domain: 'V1', is_engineering: true},
        {id: 'benchmark-f', is_leaf: true, display_domain: 'V2'}
    ];
    const active = {'benchmark-a': true, 'benchmark-b': true, 'benchmark-c': true, 'benchmark-d': true, 'benchmark-e': true};
    assert.deepEqual(embedding.selectBenchmarks(payload, active, 'Neural').map(b => b.id),
        ['benchmark-a', 'benchmark-b', 'benchmark-c']);
    assert.deepEqual(embedding.selectBenchmarks(payload, active, 'Behavioral').map(b => b.id),
        ['benchmark-d']);
});

// The worker path of the PCA: the page sends projectionInput, the worker answers projectionMessage,
// and restoreProjection must give the same object as project() on the page, bit for bit.
function sixBenchmarkData() {
    const ids = ['a', 'b', 'c', 'd', 'e', 'f'];
    const data = Array.from({length: 23}, (_, i) => {
        const row = {model_id: 100 + i, model: 'model-' + i, architecture_family: i % 2 ? 'cnn' : 'vit'};
        ids.forEach((id, j) => {
            if ((i + j) % 7 !== 3) row[id + '-score'] = Math.sin((i + 1) * (j + 2)) * 0.4 + 0.5 + j * 0.01;
        });
        return row;
    });
    data[4]['b-score'] = '0.25';  // a score kept as a string in the payload
    return {data, list: ids.map((id, i) => ({id, label: 'Benchmark ' + id, is_leaf: true, order: i}))};
}

test('the worker message round trip gives the same projection as project()', () => {
    const {data, list} = sixBenchmarkData();
    const expected = embedding.project(data, list, 0, 3);
    assert.equal(expected.error, undefined);
    const message = structuredClone(embedding.projectionMessage(structuredClone(embedding.projectionInput(data, list, 0, 3))));
    const restored = embedding.restoreProjection(message, data, list);
    assert.deepStrictEqual(restored, expected);
    assert.equal(restored.benchmarks[0], list[expected.benchmarks[0].order]);  // the page's own objects
    assert.deepStrictEqual(Object.keys(restored.points[0]), Object.keys(expected.points[0]));
    const error = embedding.restoreProjection(structuredClone(embedding.projectionMessage(
        structuredClone(embedding.projectionInput(data.slice(0, 2), list, 0, 3)))), data.slice(0, 2), list);
    assert.deepStrictEqual(error, embedding.project(data.slice(0, 2), list, 0, 3));
});

test('the PCA worker file computes in another thread the same projection as the page', async () => {
    const {Worker} = require('node:worker_threads');
    const path = require('node:path');
    const {data, list} = sixBenchmarkData();
    // A browser-like worker scope for the worker file: self, importScripts and postMessage.
    const shim = `
        const {parentPort} = require('node:worker_threads');
        const vm = require('node:vm');
        const fs = require('node:fs');
        globalThis.self = globalThis;
        globalThis.importScripts = file => vm.runInThisContext(fs.readFileSync(file, 'utf8'), {filename: file});
        globalThis.postMessage = message => parentPort.postMessage(message);
        vm.runInThisContext(fs.readFileSync(${JSON.stringify(path.join(__dirname, '../compare-embedding-project-worker.js'))}, 'utf8'));
        parentPort.on('message', data => self.onmessage({data}));`;
    const worker = new Worker(shim, {eval: true});
    try {
        const message = await new Promise((resolve, reject) => {
            worker.once('message', resolve);
            worker.once('error', reject);
            worker.postMessage(Object.assign({id: 7, coreUrl: path.join(__dirname, '../compare-embedding.js')},
                embedding.projectionInput(data, list, 0, 3)));
        });
        assert.equal(message.id, 7);
        assert.equal(message.failure, undefined);
        assert.deepStrictEqual(embedding.restoreProjection(message, data, list), embedding.project(data, list, 0, 3));
    } finally {
        await worker.terminate();
    }
});

test('every dataset key that the PCA script reads is an attribute of its template', () => {
    const fs = require('node:fs');
    const path = require('node:path');
    const template = fs.readFileSync(path.join(__dirname, '../../../../benchmarks/templates/benchmarks/components/compare-embedding.html'), 'utf8');
    const script = fs.readFileSync(path.join(__dirname, '../compare-embedding.js'), 'utf8');
    // The HTML rule: a hyphen followed by a lowercase ASCII letter becomes that letter in upper case.
    const keys = new Set([...template.matchAll(/\sdata-([a-z0-9-]+)=/g)]
        .map(match => match[1].replace(/-([a-z])/g, (_, letter) => letter.toUpperCase())));
    const used = [...script.matchAll(/\.dataset\.([A-Za-z0-9]+)/g)].map(match => match[1]).filter(key => key !== 'initialized');
    assert.ok(used.length >= 4);
    used.forEach(key => assert.ok(keys.has(key), `no data attribute for dataset.${key}`));
});

// createProjector with a fake Worker and fake timers.
function fakeProjectorSetup(timeoutMs) {
    const workers = [];
    const timers = new Map();
    let nextTimer = 1;
    class FakeWorker {
        constructor(url) { this.url = url; this.sent = []; this.terminated = false; workers.push(this); }
        postMessage(message) { this.sent.push(message); }
        terminate() { this.terminated = true; }
        answer(index) {  // what the real worker file sends for its message
            const input = structuredClone(this.sent[index === undefined ? this.sent.length - 1 : index]);
            this.onmessage({data: Object.assign(structuredClone(embedding.projectionMessage(input)), {id: input.id})});
        }
    }
    const logs = [];
    const projector = embedding.createProjector({
        Worker: FakeWorker, workerUrl: '/w.js', coreUrl: 'https://example.org/core.js', timeoutMs,
        setTimeout: (fn, ms) => { const id = nextTimer++; timers.set(id, {fn, ms}); return id; },
        clearTimeout: id => timers.delete(id), log: message => logs.push(message)
    });
    const fire = () => { const all = [...timers.values()]; timers.clear(); all.forEach(timer => timer.fn()); };
    return {workers, timers, projector, fire, logs};
}

test('the projector passes on the worker result of the newest request only', () => {
    const {data, list} = sixBenchmarkData();
    const {workers, projector} = fakeProjectorSetup();
    const results = [];
    projector.start(data, list, result => results.push(['first', result]));
    projector.start(data.slice(0, 20), list, result => results.push(['second', result]));
    assert.equal(workers.length, 2, 'a busy worker is replaced');
    assert.equal(workers[0].terminated, true);
    workers[0].answer();  // a late answer of the stopped worker
    assert.deepEqual(results, []);
    workers[1].answer();
    assert.equal(results.length, 1);
    assert.equal(results[0][0], 'second');
    assert.deepStrictEqual(results[0][1], embedding.project(data.slice(0, 20), list, 0, 3));
    projector.start(data, list, result => results.push(['third', result]));
    assert.equal(workers.length, 2, 'an idle worker is used again');
    projector.cancel();
    workers[1].onmessage && workers[1].answer();
    assert.equal(results.length, 1, 'a cancelled request gives no result');
});

test('the projector computes on the page when the worker gives no answer, and stays there', () => {
    const {data, list} = sixBenchmarkData();
    const {workers, timers, projector, fire, logs} = fakeProjectorSetup(5000);
    const results = [];
    projector.start(data, list, result => results.push(result));
    assert.equal([...timers.values()][0].ms, 5000);
    fire();
    assert.equal(results.length, 1);
    assert.deepStrictEqual(results[0], embedding.project(data, list, 0, 3));
    assert.equal(workers[0].terminated, true);
    assert.match(logs[0], /computing on the page/);
    projector.start(data, list, result => results.push(result));
    assert.equal(workers.length, 1, 'no new worker after a failure');
    assert.equal(results.length, 2);
});

test('the projector falls back to the page on a worker error or failure message, or without Worker', () => {
    const {data, list} = sixBenchmarkData();
    const expected = embedding.project(data, list, 0, 3);
    let setup = fakeProjectorSetup();
    let results = [];
    setup.projector.start(data, list, result => results.push(result));
    setup.workers[0].onerror({message: 'boom', preventDefault() {}});
    assert.deepStrictEqual(results, [expected]);
    setup = fakeProjectorSetup();
    results = [];
    setup.projector.start(data, list, result => results.push(result));
    setup.workers[0].onmessage({data: {id: setup.workers[0].sent[0].id, failure: 'no core'}});
    assert.deepStrictEqual(results, [expected]);
    results = [];
    embedding.createProjector({workerUrl: '/w.js', coreUrl: '/c.js'}).start(data, list, result => results.push(result));
    assert.deepStrictEqual(results, [expected]);
});
