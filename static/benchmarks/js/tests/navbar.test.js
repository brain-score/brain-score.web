const test = require('node:test');
const assert = require('node:assert/strict');

const {bindNavbarBurger, bindNavbarBurgers} = require('../navbar.js');

function classList() {
    const set = new Set();
    return {
        contains(name) { return set.has(name); },
        add(name) { set.add(name); },
        toggle(name, force) {
            const on = force === undefined ? !set.has(name) : force;
            if (on) set.add(name); else set.delete(name);
            return on;
        }
    };
}

function setup(tagName) {
    const doc = {
        activeElement: null,
        listeners: [],
        addEventListener(type, fn) { if (type === 'keydown') doc.listeners.push(fn); },
        key(key) { doc.listeners.forEach(fn => fn({key})); }
    };
    function element(extra) {
        const el = {
            listeners: {}, attributes: {}, classList: classList(),
            addEventListener(type, fn) { el.listeners[type] = fn; },
            setAttribute(k, v) { el.attributes[k] = v; },
            focus() { doc.activeElement = el; }
        };
        return Object.assign(el, extra || {});
    }
    const burger = element({tagName: tagName || 'A'});
    const menu = element();
    const nav = bindNavbarBurger(burger, menu, doc);
    return {doc, burger, menu, nav};
}

test('the burger opens and closes the menu and keeps aria-expanded current', () => {
    const {burger, menu, nav} = setup();
    burger.listeners.click({});
    assert.equal(nav.isOpen(), true);
    assert.equal(burger.classList.contains('is-active'), true);
    assert.equal(burger.attributes['aria-expanded'], 'true');
    burger.listeners.click({});
    assert.equal(menu.classList.contains('is-active'), false);
    assert.equal(burger.attributes['aria-expanded'], 'false');
});

test('Space and Enter on an anchor burger toggle the menu', () => {
    const {burger, nav} = setup('A');
    let prevented = 0;
    burger.listeners.keydown({key: ' ', preventDefault() { prevented += 1; }});
    assert.equal(nav.isOpen(), true);
    burger.listeners.keydown({key: 'Enter', preventDefault() { prevented += 1; }});
    assert.equal(nav.isOpen(), false);
    assert.equal(prevented, 2);
    burger.listeners.keydown({key: 'a', preventDefault() { prevented += 1; }});
    assert.equal(prevented, 2);
});

test('a button burger keeps the native Enter and Space (no key handler, no double toggle)', () => {
    const {burger, nav} = setup('BUTTON');
    assert.equal(burger.listeners.keydown, undefined);
    // the browser turns Enter or Space on a button into one click
    burger.listeners.click({});
    assert.equal(nav.isOpen(), true);
});

test('Escape closes the open menu and returns focus to the burger', () => {
    const {doc, burger, nav} = setup();
    doc.key('Escape');
    assert.equal(doc.activeElement, null);
    burger.listeners.click({});
    doc.key('Escape');
    assert.equal(nav.isOpen(), false);
    assert.equal(doc.activeElement, burger);
});

test('a link in the menu closes it', () => {
    const {burger, menu, nav} = setup();
    burger.listeners.click({});
    menu.listeners.click({target: {closest: () => ({})}});
    assert.equal(nav.isOpen(), false);
    burger.listeners.click({});
    menu.listeners.click({target: {closest: () => null}});
    assert.equal(nav.isOpen(), true);
});

function fakeDocument(burgers, menus, toggles) {
    const htmlClasses = classList();
    return {
        documentElement: {classList: htmlClasses},
        addEventListener() {},
        querySelectorAll(selector) {
            if (selector === '.navbar-burger[data-target]') return burgers;
            if (selector === '.navbar-menu-toggle') return toggles;
            return [];
        },
        getElementById(id) { return menus[id] || null; }
    };
}

function fakeNode(tagName, extra) {
    const el = {
        tagName, attributes: {}, listeners: {}, classList: classList(), dataset: {},
        hasAttribute(k) { return k in el.attributes; },
        setAttribute(k, v) { el.attributes[k] = String(v); },
        addEventListener(type, fn) { el.listeners[type] = fn; }
    };
    return Object.assign(el, extra || {});
}

test('binding a burger marks <html> navbar-ready and clears the fallback checkbox', () => {
    const burger = fakeNode('BUTTON', {dataset: {target: 'navMenu'}});
    const menu = fakeNode('DIV');
    const toggle = {checked: true};
    const doc = fakeDocument([burger], {navMenu: menu}, [toggle]);
    assert.equal(bindNavbarBurgers(doc), 1);
    assert.equal(doc.documentElement.classList.contains('navbar-ready'), true);
    assert.equal(toggle.checked, false);
    // a button needs no tabindex; aria-controls names the menu
    assert.equal(burger.hasAttribute('tabindex'), false);
    assert.equal(burger.attributes['aria-controls'], 'navMenu');
});

test('an anchor burger gets a tabindex so it can take focus', () => {
    const burger = fakeNode('A', {dataset: {target: 'navMenu'}});
    const doc = fakeDocument([burger], {navMenu: fakeNode('DIV')}, []);
    bindNavbarBurgers(doc);
    assert.equal(burger.attributes.tabindex, '0');
});

test('no mark without a bound burger: the fallback stays in use', () => {
    const burger = fakeNode('BUTTON', {dataset: {target: 'missing'}});
    const toggle = {checked: true};
    const doc = fakeDocument([burger], {}, [toggle]);
    assert.equal(bindNavbarBurgers(doc), 0);
    assert.equal(doc.documentElement.classList.contains('navbar-ready'), false);
    assert.equal(toggle.checked, true);
});
