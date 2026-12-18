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
  rows.forEach(row => row.querySelectorAll('[data-lineage-name]').forEach(input => { input.list = datalist; }));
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
  fire('input', field(typed, 'identifier'));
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

// The user types into the identifier field: the value changes and an input event fires.
function typeIdentifier(fire, row, value) {
  field(row, 'identifier').value = value;
  fire('input', field(row, 'identifier'));
}

function chooseName(fire, row, value) {
  field(row, 'name').value = value;
  fire('input', field(row, 'name'));
}

test('an identifier that the user cleared stays empty', () => {
  const row = lineageRow(0);
  const { fire } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  assert.equal(field(row, 'identifier').value, 'resnet-50');
  typeIdentifier(fire, row, 'my_identifier');
  typeIdentifier(fire, row, '');
  chooseName(fire, row, 'alexnet');
  assert.equal(field(row, 'identifier').value, '');
});

test('an identifier that the user typed back to the filled value is kept', () => {
  const row = lineageRow(0);
  const { fire } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  typeIdentifier(fire, row, 'my_identifier');
  typeIdentifier(fire, row, 'resnet-50');
  chooseName(fire, row, 'alexnet');
  assert.equal(field(row, 'identifier').value, 'resnet-50');
});

test('an untouched identifier follows each name change, also to empty', () => {
  const row = lineageRow(0);
  const { fire } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  assert.equal(field(row, 'identifier').value, 'resnet-50');
  chooseName(fire, row, 'alexnet');
  assert.equal(field(row, 'identifier').value, 'alexnet');
  chooseName(fire, row, 'ZZLE Multi');
  assert.equal(field(row, 'identifier').value, '');
});

test('the button does not write an identifier that the user cleared', () => {
  const row = lineageRow(0);
  const { fire, button, total } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  typeIdentifier(fire, row, '');
  chooseName(fire, row, '');
  fire('click', button);
  assert.equal(total.value, '1');  // the empty row is used, no new row
  assert.equal(field(row, 'name').value, 'ResNet-50');
  assert.equal(field(row, 'identifier').value, '');
});

// A validation error: the server returns the edit form of the same submission.
test('after a form error, a cleared identifier stays empty and a filled one follows the name', async () => {
  const cleared = lineageRow(0);
  const automatic = lineageRow(1);
  const { fire, form, answer, requests } = setup([cleared, automatic]);
  chooseName(fire, cleared, 'ResNet-50');
  chooseName(fire, automatic, 'ResNet-50');
  typeIdentifier(fire, cleared, '');
  assert.equal(field(automatic, 'identifier').value, 'resnet-50');
  const rows = await answer([
    lineageRow(0, { name: 'ResNet-50', identifier: '' }),
    lineageRow(1, { name: 'ResNet-50', identifier: 'resnet-50' }),
  ], () => fire('submit', form));
  assert.deepEqual(requests.map(request => request.method), ['POST']);
  assert.notEqual(rows[0], cleared);  // new inputs from the response
  chooseName(fire, rows[0], 'alexnet');
  chooseName(fire, rows[1], 'alexnet');
  assert.equal(field(rows[0], 'identifier').value, '');
  assert.equal(field(rows[1], 'identifier').value, 'alexnet');
});

test('after a form error, a filled value that the server changed is the user\'s', async () => {
  const row = lineageRow(0);
  const { fire, form, answer } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  const rows = await answer([lineageRow(0, { name: 'ResNet-50', identifier: 'server_value' })],
    () => fire('submit', form));
  chooseName(fire, rows[0], 'alexnet');
  assert.equal(field(rows[0], 'identifier').value, 'server_value');
});

test('a fresh form from the server starts with no carried state', async () => {
  const row = lineageRow(0);
  const { fire, retry, answer, requests } = setup([row]);
  chooseName(fire, row, 'ResNet-50');
  typeIdentifier(fire, row, '');
  // a new load of the editor (GET), not the answer to a submit
  const rows = await answer([lineageRow(0, { name: 'ResNet-50', identifier: '' })], () => fire('click', retry));
  assert.deepEqual(requests.map(request => request.method), ['GET']);
  assert.deepEqual({ ...field(rows[0], 'identifier').dataset }, {});
  chooseName(fire, rows[0], 'alexnet');
  assert.equal(field(rows[0], 'identifier').value, 'alexnet');
});
