// Job W2 layout rounds 2 and 5: the Plotly figure of the benchmark score violin plot.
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

test('vertical violin: values outside 0 to 1 are drawn at the edge; hover keeps the real value', () => {
  const { buildFigure } = load();
  const trace = buildFigure(data).data[0];
  assert.equal(trace.type, 'violin');
  assert.equal(trace.orientation, 'v');
  assert.deepEqual([...trace.y], [0, 0.3, 0.6, 1]);
  assert.equal(trace.x, undefined);
  assert.deepEqual([...trace.customdata], [-0.2, 0.3, 0.6, 1.25]);
  assert.equal(trace.points, 'all');
  assert.ok(trace.jitter > 0);  // points spread along x
  assert.equal(trace.box.visible, true);  // the box marks the median
});

test('the y axis is fixed from 0 to 1 and the ceiling is a dotted horizontal line at 1', () => {
  const { buildFigure } = load();
  const { layout } = buildFigure(data);
  assert.deepEqual([...layout.yaxis.range], [0, 1]);
  assert.equal(layout.yaxis.title.text, 'ceiled score');
  assert.equal(layout.yaxis.fixedrange, true);
  assert.equal(layout.xaxis.visible, false);  // no x axis ticks
  assert.equal(layout.shapes.length, 1);
  const line = layout.shapes[0];
  assert.deepEqual([line.y0, line.y1, line.x0, line.x1, line.xref], [1, 1, 0, 1, 'paper']);
  assert.equal(line.line.dash, 'dot');
  assert.equal(layout.annotations[0].text, 'median 0.45');
  assert.equal(layout.annotations[0].y, 0.45);
  assert.equal(layout.annotations[1].text, 'ceiling');
  assert.equal(layout.annotations[1].y, 1);
  assert.equal(layout.height, 380);
});

test('no ceiling line without a ceiling; phone height is smaller', () => {
  const { buildFigure } = load();
  const figure = buildFigure({ ...data, ceiling: null, is_engineering: true }, { phone: true });
  assert.equal(figure.layout.shapes.length, 0);
  assert.equal(figure.layout.height, 340);
  assert.equal(figure.layout.yaxis.title.text, 'score');
});

test('the median label stays inside the axis when the median is out of range', () => {
  const { buildFigure } = load();
  assert.equal(buildFigure({ ...data, median: 1.3 }).layout.annotations[0].y, 1);
});

test('model names are escaped for Plotly text', () => {
  const { buildFigure } = load();
  assert.equal(buildFigure(data).data[0].text[1], '&lt;b&gt;bold&lt;/b&gt;');
});
