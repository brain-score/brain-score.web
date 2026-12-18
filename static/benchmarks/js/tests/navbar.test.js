const test = require('node:test');
const assert = require('node:assert/strict');

const {bindNavbarBurger} = require('../navbar.js');

function classList() {
    const set = new Set();
    return {
        contains(name) { return set.has(name); },
        toggle(name, force) {
            const on = force === undefined ? !set.has(name) : force;
            if (on) set.add(name); else set.delete(name);
            return on;
        }
    };
}

function setup() {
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
    const burger = element();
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

test('Space on the burger toggles the menu', () => {
    const {burger, nav} = setup();
    let prevented = false;
    burger.listeners.keydown({key: ' ', preventDefault() { prevented = true; }});
    assert.equal(prevented, true);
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
