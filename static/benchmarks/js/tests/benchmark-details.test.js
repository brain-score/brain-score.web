// Job W2 layout round 3: the "All benchmark details" dialog script.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function element(extra = {}) {
  const listeners = {};
  return {
    listeners, children: [], open: false, focused: 0, textContent: '', attributes: {},
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    fire(type, event = {}) { (listeners[type] || []).forEach(fn => fn({ preventDefault() { event.prevented = true; }, ...event })); return event; },
    appendChild(child) { this.children.push(child); child.parent = this; },
    setAttribute(name, value) { this.attributes[name] = value; },
    focus() { this.focused += 1; },
    ...extra,
  };
}

function setup({ hash = '', showModal = true } = {}) {
  const sections = ['subjects', 'recording'].map(slug => element({ id: `details-${slug}`, open: true, scrolled: 0,
    scrollIntoView() { this.scrolled += 1; } }));
  const body = element();
  const control = element();
  const target = element({
    querySelectorAll: () => sections,
    contains: node => sections.includes(node),
  });
  const toggleAll = element();
  const dialog = element({
    scrollTop: 50, modalCalls: 0,
    querySelector: s => ({ '[data-benchmark-details-target]': target, '[data-details-toggle-all]': toggleAll })[s] || null,
  });
  if (showModal) dialog.showModal = function () { this.open = true; this.modalCalls += 1; };
  const disclosure = element({
    open: false,
    querySelector: s => ({ '[data-benchmark-details-body]': body, '[data-benchmark-details-open]': control })[s] || null,
  });
  const byId = { 'bmc-details-dialog': dialog };
  sections.forEach(section => { byId[section.id] = section; });
  const doc = {
    activeElement: control,
    querySelector: s => (s === '[data-benchmark-details]' ? disclosure : null),
    getElementById: id => byId[id] || null,
  };
  const history = [];
  const win = element({
    location: { hash, pathname: '/benchmark/vision/149', search: '' },
    history: { replaceState: (a, b, url) => history.push(url) },
  });
  const context = { window: {}, console };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'benchmark-details.js'), 'utf8'), context);
  const api = context.window.BenchmarkDetails.init(doc, win);
  return { api, body, control, target, dialog, disclosure, sections, toggleAll, win, history };
}

test('the details body moves into the dialog and the control opens it', () => {
  const { api, body, target, control, dialog, history } = setup();
  assert.ok(api);
  assert.equal(body.parent, target);
  assert.equal(dialog.open, false);  // no fragment: nothing opens, nothing moves on the page
  const event = {};
  control.fire('click', event);
  assert.equal(event.prevented, true);  // the inline disclosure does not open
  assert.equal(dialog.modalCalls, 1);
  assert.equal(dialog.scrollTop, 0);
  assert.deepEqual(history, ['/benchmark/vision/149#details']);
});

test('closing returns the focus to the control and clears the fragment', () => {
  const { control, dialog, history, win } = setup();
  control.fire('click');
  win.location.hash = '#details';
  dialog.open = false;
  dialog.fire('close');
  assert.equal(control.focused, 1);
  assert.equal(history.at(-1), '/benchmark/vision/149');
});

test('#details and #details-<section> open the dialog; a section fragment opens that section', () => {
  const opened = setup({ hash: '#details' });
  assert.equal(opened.dialog.modalCalls, 1);
  const section = setup({ hash: '#details-recording' });
  assert.equal(section.dialog.modalCalls, 1);
  section.sections[1].open = false;
  section.win.location.hash = '#details-recording';
  section.win.fire('hashchange');
  assert.equal(section.sections[1].open, true);
  assert.equal(section.sections[1].scrolled, 2);
  assert.equal(section.dialog.modalCalls, 1);  // an open dialog is not opened again
  const unknown = setup({ hash: '#details-%3Cimg%3E' });
  assert.equal(unknown.dialog.modalCalls, 1);  // unknown section: only the dialog opens
  const other = setup({ hash: '#scores' });
  assert.equal(other.dialog.modalCalls, 0);
});

test('collapse all and expand all', () => {
  const { sections, toggleAll, control } = setup();
  control.fire('click');
  assert.equal(toggleAll.textContent, 'Collapse all');
  toggleAll.fire('click');
  assert.deepEqual(sections.map(s => s.open), [false, false]);
  assert.equal(toggleAll.textContent, 'Expand all');
  toggleAll.fire('click');
  assert.deepEqual(sections.map(s => s.open), [true, true]);
});

test('without dialog support the content stays in the inline disclosure', () => {
  const { api, body } = setup({ showModal: false });
  assert.equal(api, null);
  assert.equal(body.parent, undefined);
});
