// Minimal DOM for running the trend page scripts in Node: elements, text nodes, simple
// selectors (tag, #id, .class, [attr], [attr="v"], [attr^="v"], descendant, comma),
// bubbling events, focus and a Tab order over buttons and links.
'use strict';

const VOID = new Set(['br', 'img', 'input', 'hr', 'meta', 'link']);

class Text {
  constructor(data) { this.nodeType = 3; this.data = String(data); this.parentNode = null; }
  get textContent() { return this.data; }
  get nodeValue() { return this.data; }
}

class Element {
  constructor(document, tag) {
    this.ownerDocument = document;
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.childNodes = [];
    this.parentNode = null;
    this.listeners = [];
    this.hidden = false;
    this.value = '';
    const self = this;
    this.style = { setProperty() {} };
    this.classList = {
      add: (...names) => names.forEach(n => { if (!self.classList.contains(n)) self.className = (self.className + ' ' + n).trim(); }),
      remove: (...names) => { self.className = self.className.split(/\s+/).filter(c => c && !names.includes(c)).join(' '); },
      contains: n => self.className.split(/\s+/).includes(n),
      toggle: (n, force) => { const on = force === undefined ? !self.classList.contains(n) : force; on ? self.classList.add(n) : self.classList.remove(n); return on; },
    };
  }
  get id() { return this.attrs.id || ''; }
  set id(v) { this.attrs.id = String(v); }
  get className() { return this.attrs.class || ''; }
  set className(v) { this.attrs.class = String(v); }
  get href() { return this.attrs.href; }
  set href(v) { this.attrs.href = String(v); }
  get type() { return this.attrs.type; }
  set type(v) { this.attrs.type = String(v); }
  get dataset() {
    const out = {};
    Object.keys(this.attrs).filter(k => k.startsWith('data-')).forEach(k => {
      out[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = this.attrs[k];
    });
    return out;
  }
  get children() { return this.childNodes.filter(n => n.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === this.ownerDocument.body; }
  get offsetWidth() { return 0; }
  get offsetParent() { return null; }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  hasAttribute(name) { return name in this.attrs; }
  get textContent() { return this.childNodes.map(n => n.textContent).join(''); }
  set textContent(value) { this.childNodes.forEach(n => { n.parentNode = null; }); this.childNodes = []; if (value !== '') this.appendChild(new Text(value)); }
  set innerHTML(html) { this.textContent = ''; parseInto(this.ownerDocument, this, String(html)); }
  appendChild(child) { return this.insertBefore(child, null); }
  insertBefore(child, ref) {
    if (child.parentNode) child.parentNode.removeChild(child);
    const kids = child.isFragment ? child.childNodes.slice() : [child];
    if (child.isFragment) child.childNodes = [];
    const at = ref ? this.childNodes.indexOf(ref) : this.childNodes.length;
    this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, ...kids);
    kids.forEach(k => { k.parentNode = this; });
    return child;
  }
  removeChild(child) { this.childNodes.splice(this.childNodes.indexOf(child), 1); child.parentNode = null; return child; }
  replaceChild(next, old) { this.insertBefore(next, old); return this.removeChild(old); }
  contains(node) { for (let n = node; n; n = n.parentNode) if (n === this) return true; return false; }
  cloneNode(deep) {
    const copy = new Element(this.ownerDocument, this.tagName.toLowerCase());
    copy.attrs = Object.assign({}, this.attrs);
    if (deep) this.childNodes.forEach(n => copy.appendChild(n.nodeType === 3 ? new Text(n.data) : n.cloneNode(true)));
    return copy;
  }
  matches(selector) { return selector.split(',').some(s => matchesChain(this, s.trim().split(/\s+/))); }
  closest(selector) { for (let n = this; n && n.nodeType === 1; n = n.parentNode) if (n.matches(selector)) return n; return null; }
  querySelectorAll(selector) { const out = []; walk(this, el => { if (el !== this && el.matches(selector)) out.push(el); }); return out; }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  addEventListener(type, handler, opts) { this.listeners.push({ type, handler, capture: opts === true || !!(opts && opts.capture) }); }
  removeEventListener(type, handler) { this.listeners = this.listeners.filter(l => l.type !== type || l.handler !== handler); }
  dispatchEvent(event) { return dispatch(this, event); }
  click() { return dispatch(this, makeEvent('click', { button: 0 })); }
  focus() { this.ownerDocument.activeElement = this; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }
}

function walk(root, fn) { root.childNodes.forEach(n => { if (n.nodeType === 1) { fn(n); walk(n, fn); } }); }

function matchesCompound(el, compound) {
  const re = /([#.]?[\w-]+)|\[([\w-]+)(?:(\^?=)"([^"]*)")?\]/g;
  let m;
  let consumed = '';
  while ((m = re.exec(compound))) {
    consumed += m[0];
    if (m[1]) {
      const t = m[1];
      if (t[0] === '#') { if (el.id !== t.slice(1)) return false; }
      else if (t[0] === '.') { if (!el.classList.contains(t.slice(1))) return false; }
      else if (el.tagName !== t.toUpperCase()) return false;
    } else {
      const value = el.getAttribute(m[2]);
      if (value === null) return false;
      if (m[3] === '=' && value !== m[4]) return false;
      if (m[3] === '^=' && !value.startsWith(m[4])) return false;
    }
  }
  if (consumed !== compound) throw new Error('fake-dom: unsupported selector ' + compound);
  return true;
}

function matchesChain(el, parts) {
  if (!matchesCompound(el, parts[parts.length - 1])) return false;
  if (parts.length === 1) return true;
  for (let n = el.parentNode; n && n.nodeType === 1; n = n.parentNode) {
    if (matchesChain(n, parts.slice(0, -1))) return true;
  }
  return false;
}

function parseInto(document, parent, html) {
  const stack = [parent];
  const re = /<\/([\w-]+)\s*>|<([\w-]+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/g;
  let m;
  while ((m = re.exec(html))) {
    const top = stack[stack.length - 1];
    if (m[1]) { stack.pop(); continue; }
    if (m[4]) { top.appendChild(new Text(m[4])); continue; }
    const el = document.createElement(m[2]);
    (m[3] || '').replace(/([\w-]+)(?:="([^"]*)")?/g, (_, k, v) => { el.setAttribute(k, v === undefined ? '' : v); });
    if ('hidden' in el.attrs) el.hidden = true;
    top.appendChild(el);
    if (!VOID.has(m[2]) && !m[0].endsWith('/>')) stack.push(el);
  }
}

function makeEvent(type, props) {
  const event = Object.assign({ type, defaultPrevented: false, propagationStopped: false }, props || {});
  event.preventDefault = () => { event.defaultPrevented = true; };
  event.stopPropagation = () => { event.propagationStopped = true; };
  return event;
}

function dispatch(target, event) {
  event.target = event.target || target;
  const path = [];
  for (let n = target; n; n = n.parentNode) path.push(n);
  if (path[path.length - 1] === target.ownerDocument.body) path.push(target.ownerDocument);
  event.composedPath = () => path.slice();
  const run = (node, capture) => node.listeners.slice().forEach(l => {
    if (l.type === event.type && l.capture === capture) { event.currentTarget = node; l.handler.call(node, event); }
  });
  for (let i = path.length - 1; i >= 0 && !event.propagationStopped; i--) run(path[i], true);
  for (let i = 0; i < path.length && !event.propagationStopped; i++) run(path[i], false);
  return !event.defaultPrevented;
}

function createDocument() {
  const document = {
    readyState: 'complete',
    listeners: [],
    activeElement: null,
    createElement: tag => new Element(document, tag),
    createTextNode: data => new Text(data),
    createDocumentFragment: () => { const f = new Element(document, 'fragment'); f.isFragment = true; return f; },
    getElementById: id => document.body.querySelector('#' + id),
    querySelector: s => document.body.querySelector(s),
    querySelectorAll: s => document.body.querySelectorAll(s),
    addEventListener(type, handler, opts) { Element.prototype.addEventListener.call(document, type, handler, opts); },
    removeEventListener(type, handler) { Element.prototype.removeEventListener.call(document, type, handler); },
    dispatchEvent: event => dispatch(document, event),
  };
  document.body = new Element(document, 'body');
  document.body.parentNode = null;
  document.activeElement = document.body;
  return document;
}

/** Elements that the Tab key visits, in document order: buttons, links with href, tabindex >= 0. */
function focusable(document) {
  return document.body.querySelectorAll('button, a, [tabindex]').filter(el => {
    for (let n = el; n && n.nodeType === 1; n = n.parentNode) if (n.hidden) return false;
    if (el.tagName === 'A' && !el.hasAttribute('href')) return false;
    return el.getAttribute('tabindex') !== '-1';
  });
}

/** Move focus as one press of Tab does. */
function pressTab(document) {
  const order = focusable(document);
  const next = order[order.indexOf(document.activeElement) + 1] || null;
  if (next) next.focus();
  return next;
}

/** Activate the focused element as Enter does for a button or a link. */
function pressEnter(document) {
  const el = document.activeElement;
  dispatch(el, makeEvent('keydown', { key: 'Enter' }));
  if (el.tagName === 'BUTTON' || el.tagName === 'A') dispatch(el, makeEvent('click', { button: 0 }));
}

function pressEscape(document) {
  dispatch(document.activeElement || document.body, makeEvent('keydown', { key: 'Escape' }));
}

module.exports = { createDocument, makeEvent, pressTab, pressEnter, pressEscape, focusable };
