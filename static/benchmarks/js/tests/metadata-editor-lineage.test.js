// Lineage rows of the model metadata editor (metadata-editor.js): a parent name
// that equals a suggestion fills the identifier of its row, a value the user
// typed is kept, and "Suggested from the model name" fills an empty row.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SCRIPT = fs.readFileSync(path.join(__dirname, '..', 'metadata-editor.js'), 'utf8');

// A small stand-in for the DOM, with the selector forms that the script uses.
function matchesSimple(node, selector) {
  if (!node || !node.attrs) return false;
  const tag = selector.match(/^[a-z]+/);
  if (tag && node.tag !== tag[0]) return false;
  const rest = selector.slice(tag ? tag[0].length : 0);
  if (rest.startsWith('.')) return (node.attrs.class || '').split(' ').includes(rest.slice(1));
  const suffix = rest.match(/^\[([a-z-]+)\$="([^"]+)"\]$/i);
  if (suffix) return (node.attrs[suffix[1]] || '').endsWith(suffix[2]);
  const has = rest.match(/^\[([a-z-]+)\]$/i);
  if (has) return has[1] in node.attrs;
  return rest === '';
}

function matches(node, selector) {
  return selector.split(',').some(function (part) {
    const steps = part.trim().split(/\s+/);
    if (!matchesSimple(node, steps[steps.length - 1])) return false;
    let ancestor = node.parent;
    for (let index = steps.length - 2; index >= 0; index -= 1) {
      while (ancestor && !matchesSimple(ancestor, steps[index])) ancestor = ancestor.parent;
      if (!ancestor) return false;
      ancestor = ancestor.parent;
    }
    return true;
  });
}

function element(tag, attrs = {}, children = []) {
  const node = {
    tag, attrs: { ...attrs }, dataset: {}, children: [], parent: null, focused: 0, listeners: {},
    value: attrs.value || '', checked: false,
    appendChild(child) {
      (child.fragment ? child.children.slice() : [child]).forEach(function (item) {
        item.parent = node;
        node.children.push(item);
      });
      return child;
    },
    descendants() { return node.children.flatMap(child => [child, ...child.descendants()]); },
    querySelectorAll(selector) { return node.descendants().filter(item => matches(item, selector)); },
    querySelector(selector) { return node.querySelectorAll(selector)[0] || null; },
    matches(selector) { return matches(node, selector); },
    closest(selector) {
      for (let item = node; item; item = item.parent) if (matches(item, selector)) return item;
      return null;
    },
    hasAttribute(name) { return name in node.attrs; },
    getAttribute(name) { return node.attrs[name]; },
    setAttribute(name, value) { node.attrs[name] = String(value); },
    removeAttribute(name) { delete node.attrs[name]; },
    addEventListener(type, listener) { (node.listeners[type] = node.listeners[type] || []).push(listener); },
    focus() { node.focused += 1; },
    get firstElementChild() { return node.children[0] || null; },
  };
  children.forEach(child => node.appendChild(child));
  return node;
}

function lineageRow(index, values = {}) {
  const prefix = 'rows_9-' + index;
  return element('div', { class: 'metadata-editor-row' }, [
    element('input', { name: prefix + '-identifier', value: values.identifier || '' }),
    element('input', { name: prefix + '-name', 'data-lineage-name': '', value: values.name || '' }),
    element('select', { name: prefix + '-relationship', value: 'variant_of' }),
    element('input', { name: prefix + '-DELETE', type: 'checkbox' }),
  ]);
}

function setup(rows) {
  const datalist = {
    options: [
      { value: 'ResNet-50', dataset: { identifier: 'resnet-50' } },
      { value: 'ZZLE Multi', dataset: { identifier: '' } },
      { value: 'alexnet', dataset: { identifier: 'alexnet' } },
    ],
  };
  const total = element('input', { name: 'rows_9-TOTAL_FORMS', value: String(rows.length) });
  const template = element('template', { 'data-empty-row': '' });
  template.content = {
    cloneNode() {
      const fragment = element('fragment', {}, [lineageRow('__prefix__')]);
      fragment.fragment = true;
      return fragment;
    },
  };
  const button = element('button', {
    'data-lineage-suggest': '', 'data-lineage-suggest-name': 'ResNet-50',
    'data-lineage-suggest-relationship': 'variant_of',
  });
  button.dataset = { lineageSuggestName: 'ResNet-50', lineageSuggestRelationship: 'variant_of' };
  const group = element('fieldset', { 'data-formset': '' }, [
    button, total, element('div', { 'data-rows': '' }, rows), template,
  ]);
  group.descendants().forEach(function (item) {
    if (item.tag === 'input' && 'data-lineage-name' in item.attrs) item.list = datalist;
  });
  // the clone of the empty row gets the list when it is added
  const appendChild = group.querySelector('[data-rows]').appendChild;
  group.querySelector('[data-rows]').appendChild = function (child) {
    child.children.forEach(row => row.querySelectorAll('[data-lineage-name]').forEach(input => { input.list = datalist; }));
    return appendChild(child);
  };
  const body = element('div', {}, [group]);
  const dialog = element('dialog', { 'data-metadata-dialog': '' });
  dialog.dataset = {};
  dialog.querySelector = function (selector) {
    return { '[data-metadata-dialog-body]': body, h2: element('h2'), '[data-metadata-status]': element('p') }[selector] || null;
  };
  let ready = null;
  const document = {
    addEventListener(type, listener) { if (type === 'DOMContentLoaded') ready = listener; },
    querySelector(selector) { return selector === '[data-metadata-dialog]' ? dialog : null; },
    querySelectorAll() { return []; },
  };
  vm.runInNewContext(SCRIPT, { document, window: { location: { search: '' } }, URLSearchParams, console });
  ready();
  function fire(type, target) { (body.listeners[type] || []).forEach(listener => listener({ target })); }
  return { body, group, button, total, fire };
}

function field(row, suffix) {
  return row.querySelector('[name$="-' + suffix + '"]');
}

test('a name equal to a suggestion fills the identifier of its row', () => {
  const row = lineageRow(0);
  const { fire } = setup([row]);
  field(row, 'name').value = 'ResNet-50';
  fire('input', field(row, 'name'));
  assert.equal(field(row, 'identifier').value, 'resnet-50');
  // a parent name that records use with more than one identifier: empty
  field(row, 'name').value = 'ZZLE Multi';
  fire('input', field(row, 'name'));
  assert.equal(field(row, 'identifier').value, '');
  field(row, 'name').value = 'alexnet';
  fire('input', field(row, 'name'));
  assert.equal(field(row, 'identifier').value, 'alexnet');
  // a name that is no suggestion removes the filled value
  field(row, 'name').value = 'my own parent';
  fire('input', field(row, 'name'));
  assert.equal(field(row, 'identifier').value, '');
});

test('a value that the user typed or that was recorded is not overwritten', () => {
  const typed = lineageRow(0);
  const recorded = lineageRow(1, { name: 'Old name', identifier: 'recorded_id' });
  const { fire } = setup([typed, recorded]);
  field(typed, 'name').value = 'ResNet-50';
  fire('input', field(typed, 'name'));
  field(typed, 'identifier').value = 'my_identifier';
  field(typed, 'name').value = 'alexnet';
  fire('input', field(typed, 'name'));
  assert.equal(field(typed, 'identifier').value, 'my_identifier');
  field(recorded, 'name').value = 'ResNet-50';
  fire('input', field(recorded, 'name'));
  assert.equal(field(recorded, 'identifier').value, 'recorded_id');
});

test('the suggestion from the model name fills the first empty row', () => {
  const used = lineageRow(0, { name: 'Kept parent' });
  const empty = lineageRow(1);
  const { fire, button, total } = setup([used, empty]);
  fire('click', button);
  assert.equal(field(used, 'name').value, 'Kept parent');
  assert.equal(field(empty, 'name').value, 'ResNet-50');
  assert.equal(field(empty, 'identifier').value, 'resnet-50');
  assert.equal(field(empty, 'relationship').value, 'variant_of');
  assert.equal(field(empty, 'name').focused, 1);
  assert.equal(total.value, '2');
});

test('without an empty row the suggestion adds a row', () => {
  const used = lineageRow(0, { name: 'Kept parent' });
  const { fire, button, total, group } = setup([used]);
  fire('click', button);
  assert.equal(total.value, 2);
  const rows = group.querySelectorAll('[data-rows] .metadata-editor-row');
  assert.equal(rows.length, 2);
  assert.equal(field(rows[1], 'name').attrs.name, 'rows_9-1-name');
  assert.equal(field(rows[1], 'name').value, 'ResNet-50');
  assert.equal(field(rows[1], 'identifier').value, 'resnet-50');
  assert.equal(field(used, 'name').value, 'Kept parent');
});
