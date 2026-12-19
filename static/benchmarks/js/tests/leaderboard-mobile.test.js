const test = require('node:test');
const assert = require('node:assert/strict');

const mobile = require('../leaderboard/core/mobile-layout.js');

function fakeWindow(phone, width) {
    const win = {
        innerWidth: width || 375,
        DJANGO_DATA: {domain: 'vision'},
        matchMedia(query) {
            assert.equal(query, '(max-width: 768px)');
            return {matches: phone};
        }
    };
    return win;
}

test('isPhone follows the narrow layout query', () => {
    assert.equal(mobile.isPhone(fakeWindow(true)), true);
    assert.equal(mobile.isPhone(fakeWindow(false)), false);
    assert.equal(mobile.isPhone(null), false);
    assert.equal(mobile.isPhone({}), false);
});

test('phone columns: narrow pinned rank and model, curation icon hidden', () => {
    const state = mobile.phoneColumnState(375, 'vision');
    assert.deepEqual(state[0], {colId: 'rank', width: 56});
    assert.equal(state[1].colId, 'model');
    assert.deepEqual(state[2], {colId: 'group_status', hide: true});
    assert.deepEqual(state[3], {colId: 'average_vision_v0', width: 110});
    // rank, model and the average score fit in the grid width of a 375 px screen
    assert.ok(56 + state[1].width + 110 <= 375 - 24);
});

test('the average column follows the domain', () => {
    assert.equal(mobile.phoneColumnState(375, 'language')[3].colId, 'average_language_v0');
    assert.equal(mobile.phoneColumnState(375)[3].colId, 'average_vision_v0');
});

test('phone model column width stays between the server minimum 180 and 220 px', () => {
    assert.equal(mobile.phoneColumnState(320)[1].width, 180);
    assert.equal(mobile.phoneColumnState(375)[1].width, 185);
    assert.equal(mobile.phoneColumnState(768)[1].width, 220);
});

test('phone columns change no sort and no column order', () => {
    for (const entry of mobile.phoneColumnState(375)) {
        assert.equal('sort' in entry, false);
        assert.equal('pinned' in entry, false);
    }
});

test('applyPhoneColumns applies only on a phone', () => {
    const calls = [];
    const api = {applyColumnState(arg) { calls.push(arg); }};
    assert.equal(mobile.applyPhoneColumns(api, fakeWindow(false, 1440)), false);
    assert.equal(calls.length, 0);
    assert.equal(mobile.applyPhoneColumns(api, fakeWindow(true, 375)), true);
    assert.deepEqual(calls[0].state, mobile.phoneColumnState(375, 'vision'));
    assert.equal(mobile.applyPhoneColumns(null, fakeWindow(true)), false);
});

function classList(initial) {
    const set = new Set(initial || []);
    return {
        contains(name) { return set.has(name); },
        add(name) { set.add(name); },
        remove(name) { set.delete(name); },
        toggle(name, force) {
            const on = force === undefined ? !set.has(name) : force;
            if (on) set.add(name); else set.delete(name);
            return on;
        }
    };
}

function drawerSetup(phone) {
    const doc = {
        activeElement: null,
        listeners: [],
        documentElement: {classList: classList()},
        addEventListener(type, fn) { if (type === 'keydown') doc.listeners.push(fn); },
        getElementById(id) { return id === 'advancedFiltersPanel' ? panel : id === 'advancedFilterBtn' ? button : null; },
        key(key) {
            const event = {key, prevented: false, preventDefault() { this.prevented = true; }};
            doc.listeners.forEach(fn => fn(event));
            return event;
        }
    };
    let observer = null;
    // one media query list, as in a browser: its matches follows the width and its change
    // listeners run when the width crosses 768 px
    const media = {matches: phone, listeners: [], addEventListener(type, fn) { if (type === 'change') this.listeners.push(fn); }};
    const win = Object.assign(fakeWindow(phone), {
        matchMedia(query) { assert.equal(query, '(max-width: 768px)'); return media; },
        MutationObserver: function (fn) { observer = fn; this.observe = () => {}; }
    });
    function resize(toPhone) {
        media.matches = toPhone;
        media.listeners.forEach(fn => fn({matches: toPhone}));
    }
    const close = {listeners: {}, addEventListener(t, fn) { this.listeners[t] = fn; }, focus() { doc.activeElement = close; }};
    const panel = {
        classList: classList(['hidden']),
        querySelector: () => close,
        focus() { doc.activeElement = panel; }
    };
    // the real button toggles the panel class; here the observer runs after it, as in a browser
    const button = {
        attributes: {},
        setAttribute(k, v) { this.attributes[k] = v; },
        removeAttribute(k) { delete this.attributes[k]; },
        focus() { doc.activeElement = button; },
        click() { panel.classList.toggle('hidden'); observer(); }
    };
    const drawer = mobile.setupFilterDrawer(doc, win);
    return {doc, panel, button, close, drawer, resize};
}

test('filter drawer: opening on a phone moves focus to its close button', () => {
    const {doc, button, close, drawer} = drawerSetup(true);
    button.click();
    assert.equal(drawer.isOpen(), true);
    assert.equal(doc.activeElement, close);
    assert.equal(button.attributes['aria-expanded'], 'true');
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), true);
});

test('filter drawer: Escape and the close button close it and return focus', () => {
    const {doc, panel, button, close} = drawerSetup(true);
    button.click();
    assert.equal(doc.key('Escape').prevented, true);
    assert.equal(panel.classList.contains('hidden'), true);
    assert.equal(doc.activeElement, button);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), false);
    button.click();
    close.listeners.click();
    assert.equal(panel.classList.contains('hidden'), true);
});

test('filter drawer: nothing changes on a wide screen', () => {
    const {doc, button, drawer} = drawerSetup(false);
    button.click();
    assert.equal(drawer.isOpen(), false);
    assert.equal(doc.activeElement, null);
    assert.equal(doc.key('Escape').prevented, false);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), false);
});

test('filter drawer: an open desktop panel that becomes phone width turns into the drawer', () => {
    const {doc, button, close, drawer, resize} = drawerSetup(false);
    button.click();
    assert.equal(button.attributes['aria-expanded'], undefined);
    resize(true);
    assert.equal(drawer.isOpen(), true);
    assert.equal(doc.activeElement, close);
    assert.equal(button.attributes['aria-expanded'], 'true');
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), true);
    assert.equal(doc.key('Escape').prevented, true);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), false);
});

test('filter drawer: an open drawer that becomes desktop width drops the scroll lock', () => {
    const {doc, button, close, drawer, resize} = drawerSetup(true);
    button.click();
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), true);
    resize(false);
    assert.equal(drawer.isOpen(), false);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), false);
    assert.equal(button.attributes['aria-expanded'], undefined);
    // the close button is not shown on a wide screen: focus goes to the filter button
    assert.equal(doc.activeElement, button);
    assert.equal(doc.key('Escape').prevented, false);
    // back to phone width with the panel still open: the drawer again
    resize(true);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), true);
    assert.equal(doc.activeElement, close);
});

test('filter drawer: a closed panel stays closed across the boundary', () => {
    const {doc, button, resize} = drawerSetup(true);
    assert.equal(button.attributes['aria-expanded'], 'false');
    resize(false);
    resize(true);
    assert.equal(doc.documentElement.classList.contains('filters-drawer-open'), false);
    assert.equal(doc.activeElement, null);
});
