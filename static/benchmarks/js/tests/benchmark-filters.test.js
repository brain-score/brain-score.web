// Job W2: leaderboard region, species and task filters read the stored tokens
// (infrastructure design web/metadata/benchmarks/design.md, section 7.2).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const LEADERBOARD = path.join(__dirname, '..', 'leaderboard');

// A small stand-in for the DOM: elements record what the script sets on them.
function element(tag) {
  return {
    tagName: tag, children: [], className: '', type: '', value: '', checked: false,
    _text: '', innerHTMLWrites: 0,
    set textContent(text) { this._text = text; },
    get textContent() { return this._text + this.children.map(c => c.textContent).join(''); },
    set innerHTML(_) { this.innerHTMLWrites += 1; },
    append(...nodes) { this.children.push(...nodes); },
    appendChild(node) { this.children.push(node); },
    replaceChildren() { this.children = []; },
    addEventListener() {},
  };
}

function load({ search = '', speciesBox = false } = {}) {
  const containers = { regionFilter: element('div'), taskFilter: element('div') };
  if (speciesBox) containers.speciesFilter = element('div');
  const document = {
    getElementById: id => containers[id] || null,
    createElement: tag => element(tag),
    querySelector: selector => (selector === '.species-checkbox' && speciesBox ? element('input') : null),
    querySelectorAll: () => [],
  };
  const context = { window: { location: { search } }, document, URLSearchParams, console };
  context.window.activeFilters = {};
  vm.createContext(context);
  for (const file of ['filters/benchmark-filters.js', 'navigation/url-state.js']) {
    vm.runInContext(fs.readFileSync(path.join(LEADERBOARD, file), 'utf8'), context, { filename: file });
  }
  for (const name of ['applySearchFromURL', 'applyFiltersToUI', 'updateBenchmarkTreeFromURL',
                      'decodeBenchmarkFilters']) {
    context[name] = () => [];
  }
  return { context, containers };
}

test('region and species compare without case; null is excluded when active', () => {
  const { context } = load();
  const match = context.matchesBenchmarkMetadata;
  const filters = { benchmark_regions: ['v1', 'it'], benchmark_species: [], benchmark_tasks: [] };
  assert.equal(match({ region: 'v1' }, filters), true);
  assert.equal(match({ region: 'IT' }, filters), true);
  assert.equal(match({ region: 'v4' }, filters), false);
  assert.equal(match({ region: null }, filters), false);
  assert.equal(match({ region: null }, { benchmark_regions: [], benchmark_species: [], benchmark_tasks: [] }), true);
  const species = { benchmark_regions: [], benchmark_species: ['macaque'], benchmark_tasks: [] };
  assert.equal(match({ species: 'Macaque' }, species), true);
  assert.equal(match({ species: null }, species), false);
});

test('task filter reads a list; an empty list and null are excluded when active', () => {
  const { context } = load();
  const filters = { benchmark_regions: [], benchmark_species: [], benchmark_tasks: ['fixation'] };
  assert.equal(context.matchesBenchmarkMetadata({ task: ['passive-viewing', 'fixation'] }, filters), true);
  assert.equal(context.matchesBenchmarkMetadata({ task: ['passive-viewing'] }, filters), false);
  assert.equal(context.matchesBenchmarkMetadata({ task: [] }, filters), false);
  assert.equal(context.matchesBenchmarkMetadata({ task: null }, filters), false);
});

test('checkboxes come from the option lists, with the token as value and the label as text', () => {
  const { context, containers } = load();
  context.setupBenchmarkCheckboxes({
    benchmark_regions: [{ value: 'v1', label: 'V1' }, { value: 'it', label: 'IT' }],
    benchmark_species: [{ value: 'macaque', label: 'Macaque' }],
    benchmark_tasks: ['<img src=x onerror=alert(1)>'],
  });
  const boxes = containers.regionFilter.children.map(label => label.children);
  assert.deepEqual(boxes.map(([input]) => [input.value, input.className]),
                   [['v1', 'region-checkbox'], ['it', 'region-checkbox']]);
  assert.deepEqual(boxes.map(([, span]) => span.textContent), ['V1', 'IT']);
  const [task] = containers.taskFilter.children;
  assert.equal(task.children[1].textContent, '<img src=x onerror=alert(1)>');
  assert.equal(task.innerHTMLWrites, 0);
  assert.equal(containers.taskFilter.innerHTMLWrites, 0);
});

test('old links: uppercase regions and primate are read as the stored tokens', () => {
  const { context } = load({ search: '?benchmark_regions=V1,IT,v1&benchmark_species=primate,Human', speciesBox: true });
  context.parseURLFilters();
  assert.deepEqual([...context.window.activeFilters.benchmark_regions], ['v1', 'it']);
  assert.deepEqual([...context.window.activeFilters.benchmark_species], ['macaque', 'human']);
});

test('a species value in a link is not applied while the species filter is hidden', () => {
  const { context } = load({ search: '?benchmark_species=primate' });
  context.parseURLFilters();
  assert.deepEqual([...context.window.activeFilters.benchmark_species], []);
});
