// Lineage rows of the model metadata editor (metadata-editor.js): the parent
// name list is a plain name suggestion, and the script never writes an
// identifier; "Suggested from the model name" fills the name and the
// relationship of an empty row.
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
  const equal = rest.match(/^\[([a-z-]+)="([^"]*)"\]$/i);
  if (equal) return node.attrs[equal[1]] === equal[2];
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
    get parentElement() { return node.parent; },
    get childNodes() { return node.children.slice(); },
    replaceChildren(...items) {
      node.children = [];
      items.forEach(item => node.appendChild(item));
    },
    classList: { toggle() {} },
  };
  Object.keys(attrs).filter(name => name.startsWith('data-')).forEach(function (name) {
    node.dataset[name.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase())] = attrs[name];
  });
  children.forEach(child => node.appendChild(child));
  return node;
}

function lineageRow(index, values = {}) {
  const prefix = 'rows_9-' + index;
  return element('div', { class: 'metadata-editor-row' }, [
    element('input', { name: prefix + '-identifier', value: values.identifier || '' }),
    element('input', { name: prefix + '-name', list: 'metadata-lineage-names', value: values.name || '' }),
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
    if (item.tag === 'input' && 'list' in item.attrs) item.list = datalist;
  });
  // the clone of the empty row gets the list when it is added
  const appendChild = group.querySelector('[data-rows]').appendChild;
  group.querySelector('[data-rows]').appendChild = function (child) {
    child.children.forEach(row => row.querySelectorAll('[list]').forEach(input => { input.list = datalist; }));
    return appendChild(child);
  };
  const form = element('form', { 'data-metadata-form': '', action: '/model/vision/1/metadata/edit/' }, [group]);
  form.action = form.attrs.action;
  const retry = element('button', { 'data-metadata-login-retry': '' });
  const body = element('div', {}, [element('section', { 'data-metadata-stage': 'edit' }, [form]), retry]);
  const dialog = element('dialog', { 'data-metadata-dialog': '' });
  dialog.dataset = {};
  dialog.querySelector = function (selector) {
    return { '[data-metadata-dialog-body]': body, h2: element('h2'), '[data-metadata-status]': element('p') }[selector] || null;
  };
  let ready = null;
  const requests = [];
  let response = null;  // the next server response: a list of lineage rows in a new edit form
  const document = {
    createElement() {
      const holder = {};
      Object.defineProperty(holder, 'innerHTML', { set() { holder.content = editResponse(response, datalist); } });
      return holder;
    },
    addEventListener(type, listener) { if (type === 'DOMContentLoaded') ready = listener; },
    querySelector(selector) { return selector === '[data-metadata-dialog]' ? dialog : null; },
    querySelectorAll() { return []; },
  };
  async function fetch(url, options) {
    requests.push({ url, method: options.method });
    return { headers: { get: () => 'text/html; charset=utf-8' }, text: async () => '<section></section>' };
  }
  vm.runInNewContext(SCRIPT, {
    document, window: { location: { search: '' } }, URLSearchParams, console, fetch, FormData: function () {},
  });
  ready();
  function fire(type, target) {
    (body.listeners[type] || []).forEach(listener => listener({ target, preventDefault() {} }));
  }
  // The server answers with this edit form; wait until the script has put it in place.
  async function answer(rows, action) {
    response = rows;
    action();
    for (let turn = 0; turn < 5; turn += 1) await new Promise(resolve => setImmediate(resolve));
    return body.querySelectorAll('[data-rows] .metadata-editor-row');
  }
  return { body, group, button, total, fire, form, retry, requests, answer };
}

// The edit form that the server returns: rows with the values that the server sends.
function editResponse(rows, datalist) {
  rows.forEach(row => row.querySelectorAll('[list]').forEach(input => { input.list = datalist; }));
  const form = element('form', { 'data-metadata-form': '', action: '/model/vision/1/metadata/edit/' }, [
    element('ul', { class: 'errorlist' }),
    element('fieldset', { 'data-formset': '' }, [element('div', { 'data-rows': '' }, rows)]),
  ]);
  form.action = form.attrs.action;
  const fragment = element('fragment', {}, [element('section', { 'data-metadata-stage': 'edit' }, [form])]);
  fragment.fragment = true;
  return fragment;
}

function field(row, suffix) {
  return row.querySelector('[name$="-' + suffix + '"]');
}

function chooseName(fire, row, value) {
  field(row, 'name').value = value;
  fire('input', field(row, 'name'));
  fire('change', field(row, 'name'));
}

test('a name that equals a suggestion leaves the identifier unchanged', () => {
  const empty = lineageRow(0);
  const recorded = lineageRow(1, { name: 'Old name', identifier: 'recorded_id' });
  const { fire } = setup([empty, recorded]);
  for (const name of ['ResNet-50', 'alexnet', 'ZZLE Multi', 'my own parent']) {
    chooseName(fire, empty, name);
    chooseName(fire, recorded, name);
    assert.equal(field(empty, 'identifier').value, '');
    assert.equal(field(recorded, 'identifier').value, 'recorded_id');
  }
  assert.deepEqual({ ...field(empty, 'identifier').dataset }, {});
});

test('the suggestion fills name and relationship of the first empty row, not the identifier', () => {
  const used = lineageRow(0, { name: 'Kept parent' });
  const identifierOnly = lineageRow(1, { identifier: 'typed_id' });
  const empty = lineageRow(2);
  const { fire, button, total } = setup([used, identifierOnly, empty]);
  field(empty, 'relationship').value = 'derived_from';
  fire('click', button);
  assert.equal(field(used, 'name').value, 'Kept parent');
  assert.equal(field(identifierOnly, 'name').value, '');  // a row with an identifier is not empty
  assert.equal(field(identifierOnly, 'identifier').value, 'typed_id');
  assert.equal(field(empty, 'name').value, 'ResNet-50');
  assert.equal(field(empty, 'relationship').value, 'variant_of');
  assert.equal(field(empty, 'identifier').value, '');
  assert.equal(field(empty, 'name').focused, 1);
  assert.equal(total.value, '3');
});

test('without an empty row the suggestion adds a row and leaves its identifier empty', () => {
  const used = lineageRow(0, { name: 'Kept parent', identifier: 'kept_id' });
  const { fire, button, total, group } = setup([used]);
  fire('click', button);
  assert.equal(total.value, 2);
  const rows = group.querySelectorAll('[data-rows] .metadata-editor-row');
  assert.equal(rows.length, 2);
  assert.equal(field(rows[1], 'name').attrs.name, 'rows_9-1-name');
  assert.equal(field(rows[1], 'name').value, 'ResNet-50');
  assert.equal(field(rows[1], 'identifier').value, '');
  assert.equal(field(used, 'identifier').value, 'kept_id');
});
