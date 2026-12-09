// Job W2 layout round 2: the Plotly figure of the benchmark score violin plot.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load() {
  const context = { window: {}, console };
  vm.createContext(context);
  const file = path.join(__dirname, '..', 'benchmark-violin.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), context, { filename: 'benchmark-violin.js' });
  return context.window.BenchmarkViolin;
}

const data = {
  n: 4, values: [-0.2, 0.3, 0.6, 1.25], names: ['a', '<b>bold</b>', 'c', 'd'],
  median: 0.45, min: -0.2, max: 1.25, ceiling: 1.0, ceiling_raw: 0.8, is_engineering: false,
};

test('values outside 0 to 1 are drawn at the edge; hover keeps the real value', () => {
  const { buildFigure } = load();
  const trace = buildFigure(data).data[0];
  assert.deepEqual([...trace.x], [0, 0.3, 0.6, 1]);
  assert.deepEqual([...trace.customdata], [-0.2, 0.3, 0.6, 1.25]);
  assert.equal(trace.type, 'violin');
  assert.equal(trace.orientation, 'h');
  assert.equal(trace.points, 'all');
  assert.equal(trace.box.visible, true);  // the box marks the median
});

test('the x axis is fixed from 0 to 1 and the ceiling is a dotted line at 1', () => {
  const { buildFigure } = load();
  const { layout } = buildFigure(data);
  assert.deepEqual([...layout.xaxis.range], [0, 1]);
  assert.equal(layout.shapes.length, 1);
  assert.equal(layout.shapes[0].x0, 1);
  assert.equal(layout.shapes[0].line.dash, 'dot');
  assert.equal(layout.annotations[0].text, 'median 0.45');
  assert.equal(layout.annotations[1].text, 'ceiling');
  assert.equal(layout.xaxis.title.text, 'ceiled score');
});

test('no ceiling line without a ceiling; phone height is smaller', () => {
  const { buildFigure } = load();
  const figure = buildFigure({ ...data, ceiling: null, is_engineering: true }, { phone: true });
  assert.equal(figure.layout.shapes.length, 0);
  assert.equal(figure.layout.height, 180);
  assert.equal(figure.layout.xaxis.title.text, 'score');
});

test('model names are escaped for Plotly text', () => {
  const { buildFigure } = load();
  assert.equal(buildFigure(data).data[0].text[1], '&lt;b&gt;bold&lt;/b&gt;');
});
