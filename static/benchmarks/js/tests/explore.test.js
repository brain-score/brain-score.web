// Explore page: the dataset tile script (filters, order, open and close).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function element(attrs = {}, extra = {}) {
  const listeners = {};
  const classes = new Set();
  const el = {
    attributes: { ...attrs }, listeners, children: [], hidden: false, focused: 0, scrolled: 0,
    childNodes: [], parentNode: null, className: '', id: attrs.id || '',
    classList: { add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c) },
    get firstChild() { return this.childNodes[0] || null; },
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; },
    setAttribute(name, value) { this.attributes[name] = String(value); },
    hasAttribute(name) { return name in this.attributes; },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    fire(type, event = {}) { (listeners[type] || []).forEach(fn => fn(event)); },
    appendChild(child) {
      if (child.parentNode && child.parentNode !== this) child.parentNode.removeChild(child);
      const list = child.isNode ? this.childNodes : this.children;
      const at = list.indexOf(child);
      if (at >= 0) list.splice(at, 1);
      list.push(child);
      child.parentNode = this;
    },
    removeChild(child) {
      for (const list of [this.childNodes, this.children]) {
        const at = list.indexOf(child);
        if (at >= 0) list.splice(at, 1);
      }
    },
    replaceChild(next, old) { this.replaced = [next, old]; next.parentNode = this; },
    focus() { this.focused += 1; },
    scrollIntoView() { this.scrolled += 1; },
    ...extra,
  };
  return el;
}

const DATA = [
  { slug: 'ds-nsd', kind: 'neural', species: 'human', n: 8, search: 'nsd allen2022 fmri v1 ridge' },
  { slug: 'ds-kar2019', kind: 'neural', species: 'macaque', n: 1, search: 'kar2019 it utah array' },
  { slug: 'ds-geirhos2021', kind: 'behavioral', species: 'human', n: 17, search: 'geirhos2021 error consistency' },
  { slug: 'ds-imagenet', kind: 'engineering', species: '', n: 1, search: 'imagenet imagenet-top1' },
];

function setup({ hash = '' } = {}) {
  const byId = {};
  const grid = element();
  const tiles = DATA.map(d => {
    const label = { isNode: true, text: `${d.n} benchmarks` };
    const open = element({ 'aria-controls': d.slug, 'data-explore-open': '' });
    open.className = 'explore-open';
    open.appendChild(label);
    const tileParent = element();
    open.parentNode = tileParent;
    const close = element({ 'data-explore-close': '' });
    close.parentNode = element();
    const panel = element({ id: d.slug }, { querySelector: s => (s === '[data-explore-close]' ? close : null) });
    panel.id = d.slug;
    byId[d.slug] = panel;
    const tile = element({ 'data-panel': d.slug, 'data-kind': d.kind, 'data-species': d.species,
      'data-n': String(d.n), 'data-search': d.search }, { querySelector: s => (s === '[data-explore-open]' ? open : null) });
    grid.appendChild(tile);
    grid.appendChild(panel);
    return { tile, open, panel, close, label, tileParent };
  });
  const pills = ['all', 'neural', 'behavioral', 'engineering'].map(kind => element({ 'data-explore-kind': kind }));
  const controls = {
    '[data-explore-grid]': grid,
    '[data-explore-counts]': element(),
    '[data-explore-none]': element(),
    '[data-explore-toolbar]': element(),
    '[data-explore-search]': element({}, { value: '' }),
    '[data-explore-species]': element({}, { value: '' }),
    '[data-explore-sort]': element({}, { value: 'type' }),
  };
  controls['[data-explore-toolbar]'].hidden = true;
  const root = element({}, {
    querySelector: s => controls[s] || null,
    querySelectorAll: s => (s === '[data-explore-tile]' ? tiles.map(t => t.tile) : s === '[data-explore-kind]' ? pills : []),
  });
  const created = [];
  const doc = {
    querySelector: s => (s === '[data-explore]' ? root : null),
    getElementById: id => byId[id] || null,
    createElement: () => { const b = element(); created.push(b); return b; },
  };
  const history = [];
  const win = element({}, {
    location: { hash, pathname: '/vision/explore/', search: '' },
    history: { replaceState: (a, b, url) => history.push(url) },
  });
  const context = { window: {}, console };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'explore.js'), 'utf8'), context);
  const lib = context.window.ExploreDatasets;
  const api = lib.init(doc, win);
  return { lib, api, tiles, pills, controls, grid, root, created, history, win };
}

const order = grid => grid.children.filter(c => c.attributes['data-panel']).map(c => c.attributes['data-panel']);
const shown = tiles => tiles.filter(t => !t.tile.hidden).map(t => t.tile.attributes['data-panel']);

test('the links become buttons with aria-expanded and the toolbar shows', () => {
  const { tiles, created, root, controls } = setup();
  const button = created[0];
  assert.equal(button.type, 'button');
  assert.equal(button.className, 'explore-open');
  assert.equal(button.attributes['aria-controls'], 'ds-nsd');
  assert.equal(button.attributes['aria-expanded'], 'false');
  assert.deepEqual(tiles[0].tileParent.replaced, [button, tiles[0].open]);
  assert.equal(button.childNodes[0], tiles[0].label);  // the text moves; no HTML is written
  assert.equal(root.classList.contains('is-enhanced'), true);
  assert.equal(controls['[data-explore-toolbar]'].hidden, false);
});

test('a tile opens its panel, one at a time, and close returns the focus', () => {
  const { api, tiles, history } = setup();
  const [nsd, kar] = api.items;
  nsd.button.fire('click');
  assert.equal(nsd.panel.classList.contains('is-open'), true);
  assert.equal(nsd.tile.classList.contains('is-open'), true);
  assert.equal(nsd.button.attributes['aria-expanded'], 'true');
  assert.equal(nsd.panel.focused, 1);
  assert.equal(history.at(-1), '/vision/explore/#ds-nsd');
  kar.button.fire('click');
  assert.equal(nsd.panel.classList.contains('is-open'), false);
  assert.equal(nsd.button.attributes['aria-expanded'], 'false');
  assert.equal(kar.panel.classList.contains('is-open'), true);
  kar.panel.fire('keydown', { key: 'Escape' });
  assert.equal(kar.panel.classList.contains('is-open'), false);
  assert.equal(kar.button.focused, 1);
  assert.equal(history.at(-1), '/vision/explore/');
  kar.button.fire('click');
  kar.button.fire('click');  // a second click closes
  assert.equal(kar.panel.classList.contains('is-open'), false);
  assert.ok(tiles);
});

test('a click anywhere on the tile toggles its panel, but not on a link or a selection', () => {
  const { api, win } = setup();
  const nsd = api.items[0];
  const text = { closest: () => null };
  nsd.tile.fire('click', { target: text });
  assert.equal(nsd.panel.classList.contains('is-open'), true);
  assert.equal(nsd.button.attributes['aria-expanded'], 'true');
  nsd.tile.fire('click', { target: text });  // a second click on the open tile closes it
  assert.equal(nsd.panel.classList.contains('is-open'), false);
  nsd.tile.fire('click', { target: { closest: s => (s.includes('a') ? {} : null) } });  // a link in the tile
  assert.equal(nsd.panel.classList.contains('is-open'), false);
  win.getSelection = () => ({ toString: () => 'NSD' });  // the click ends a text selection
  nsd.tile.fire('click', { target: text });
  assert.equal(nsd.panel.classList.contains('is-open'), false);
});

test('the close control of the panel closes it', () => {
  const { api, created } = setup();
  const nsd = api.items[0];
  nsd.button.fire('click');
  const closer = created[1];  // the second button made: the close link of the first panel
  closer.fire('click');
  assert.equal(nsd.panel.classList.contains('is-open'), false);
  assert.equal(nsd.button.focused, 1);
});

test('a fragment opens its panel at load', () => {
  const { api } = setup({ hash: '#ds-geirhos2021' });
  assert.equal(api.items[2].panel.classList.contains('is-open'), true);
  assert.equal(api.items[2].panel.focused, 0);
});

test('type pill, species and text search filter the tiles and the counts', () => {
  const { tiles, pills, controls } = setup();
  pills[1].fire('click');
  assert.deepEqual(shown(tiles), ['ds-nsd', 'ds-kar2019']);
  assert.equal(pills[1].attributes['aria-pressed'], 'true');
  assert.equal(pills[0].attributes['aria-pressed'], 'false');
  assert.equal(controls['[data-explore-counts]'].textContent, '2 of 4 datasets · 9 of 27 benchmarks');
  controls['[data-explore-species]'].value = 'macaque';
  controls['[data-explore-species]'].fire('change');
  assert.deepEqual(shown(tiles), ['ds-kar2019']);
  controls['[data-explore-search]'].value = 'nothing here';
  controls['[data-explore-search]'].fire('input');
  assert.deepEqual(shown(tiles), []);
  assert.equal(controls['[data-explore-none]'].hidden, false);
  pills[0].fire('click');
  controls['[data-explore-species]'].value = '';
  controls['[data-explore-species]'].fire('change');
  controls['[data-explore-search]'].value = '  Utah  IT ';
  controls['[data-explore-search]'].fire('input');
  assert.deepEqual(shown(tiles), ['ds-kar2019']);
  controls['[data-explore-search]'].value = '';
  controls['[data-explore-search]'].fire('input');
  assert.equal(controls['[data-explore-counts]'].textContent, '4 datasets · 27 benchmarks');
  assert.equal(controls['[data-explore-none]'].hidden, true);
});

test('a filtered-out open tile closes its panel', () => {
  const { api, pills } = setup();
  api.items[0].button.fire('click');
  pills[3].fire('click');
  assert.equal(api.items[0].panel.classList.contains('is-open'), false);
});

test('order: most benchmarks keeps each panel after its tile', () => {
  const { grid, controls } = setup();
  controls['[data-explore-sort]'].value = 'benchmarks';
  controls['[data-explore-sort]'].fire('change');
  assert.deepEqual(order(grid), ['ds-geirhos2021', 'ds-nsd', 'ds-kar2019', 'ds-imagenet']);
  const ids = grid.children.map(c => c.attributes['data-panel'] || c.id);
  assert.deepEqual(ids, ['ds-geirhos2021', 'ds-geirhos2021', 'ds-nsd', 'ds-nsd', 'ds-kar2019', 'ds-kar2019',
    'ds-imagenet', 'ds-imagenet']);
  controls['[data-explore-sort]'].value = 'type';
  controls['[data-explore-sort]'].fire('change');
  assert.deepEqual(order(grid), ['ds-nsd', 'ds-kar2019', 'ds-geirhos2021', 'ds-imagenet']);
});

test('count text uses the singular for one', () => {
  const { lib } = setup();
  assert.equal(lib.countText([{ n: 1 }], [{ n: 1 }]), '1 dataset · 1 benchmark');
});

test('no explore root: nothing happens', () => {
  const context = { window: {}, console };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'explore.js'), 'utf8'), context);
  assert.equal(context.window.ExploreDatasets.init({ querySelector: () => null }, {}), null);
});

test('the script writes no HTML', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', 'explore.js'), 'utf8');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
});
