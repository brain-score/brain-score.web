const test = require('node:test');
const assert = require('node:assert/strict');

const {createDrawer, trapTab, markReady} = require('../mobile-nav.js');

function classList() {
    const set = new Set();
    return {
        set,
        add(name) { set.add(name); },
        remove(name) { set.delete(name); },
        contains(name) { return set.has(name); },
        toggle(name, force) {
            const on = force === undefined ? !set.has(name) : force;
            if (on) set.add(name); else set.delete(name);
            return on;
        }
    };
}

function fakeDoc() {
    const doc = {
        activeElement: null,
        listeners: {},
        documentElement: {classList: classList()},
        addEventListener(type, fn) { (doc.listeners[type] = doc.listeners[type] || []).push(fn); },
        key(key, shiftKey) {
            const event = {key, shiftKey: !!shiftKey, prevented: false, preventDefault() { this.prevented = true; }};
            (doc.listeners.keydown || []).forEach(fn => fn(event));
            return event;
        }
    };
    return doc;
}

function fakeElement(doc, name, extra) {
    const el = {
        name,
        attributes: {},
        listeners: {},
        classList: classList(),
        hidden: false,
        children: [],
        setAttribute(key, value) { el.attributes[key] = String(value); },
        addEventListener(type, fn) { el.listeners[type] = fn; },
        focus() { doc.activeElement = el; },
        click(target) { if (el.listeners.click) el.listeners.click({target: target || el}); },
        querySelectorAll() { return el.children; },
        contains(other) { return other === el || el.children.includes(other); },
        closest(selector) { return selector === 'a[href]' && el.isLink ? el : null; },
        getClientRects() { return [1]; }
    };
    return Object.assign(el, extra || {});
}

function setup() {
    const doc = fakeDoc();
    const button = fakeElement(doc, 'button');
    const panel = fakeElement(doc, 'panel');
    const close = fakeElement(doc, 'close');
    const link = fakeElement(doc, 'link', {isLink: true});
    const last = fakeElement(doc, 'last', {isLink: true});
    panel.children = [close, link, last];
    const backdrop = fakeElement(doc, 'backdrop');
    backdrop.hidden = true;
    const media = {listeners: {}, addEventListener(type, fn) { media.listeners[type] = fn; }};
    const drawer = createDrawer({
        button, panel, doc, backdrop, closeButtons: [close], rootClass: 'site-drawer-open', media
    });
    return {doc, button, panel, close, link, last, backdrop, media, drawer};
}

test('the menu button opens the drawer and moves focus into it', () => {
    const {doc, button, panel, close, backdrop, drawer} = setup();
    button.click();
    assert.equal(drawer.isOpen(), true);
    assert.equal(panel.classList.contains('is-open'), true);
    assert.equal(button.attributes['aria-expanded'], 'true');
    assert.equal(backdrop.hidden, false);
    assert.equal(doc.documentElement.classList.contains('site-drawer-open'), true);
    assert.equal(doc.activeElement, close);
});

test('Escape closes the drawer and returns focus to the menu button', () => {
    const {doc, button, panel, backdrop, drawer} = setup();
    button.click();
    const event = doc.key('Escape');
    assert.equal(event.prevented, true);
    assert.equal(drawer.isOpen(), false);
    assert.equal(panel.classList.contains('is-open'), false);
    assert.equal(button.attributes['aria-expanded'], 'false');
    assert.equal(backdrop.hidden, true);
    assert.equal(doc.documentElement.classList.contains('site-drawer-open'), false);
    assert.equal(doc.activeElement, button);
});

test('Escape does nothing while the drawer is closed', () => {
    const {doc, drawer} = setup();
    const event = doc.key('Escape');
    assert.equal(event.prevented, false);
    assert.equal(drawer.isOpen(), false);
});

test('the backdrop and the close button close the drawer', () => {
    const {button, backdrop, close, drawer} = setup();
    button.click();
    backdrop.click();
    assert.equal(drawer.isOpen(), false);
    button.click();
    close.click();
    assert.equal(drawer.isOpen(), false);
});

test('a link in the drawer closes it without moving focus', () => {
    const {doc, button, panel, link, drawer} = setup();
    button.click();
    link.focus();
    panel.click(link);
    assert.equal(drawer.isOpen(), false);
    assert.equal(doc.activeElement, link);
});

test('Tab stays inside the open drawer', () => {
    const {doc, button, close, last} = setup();
    button.click();
    last.focus();
    assert.equal(doc.key('Tab').prevented, true);
    assert.equal(doc.activeElement, close);
    assert.equal(doc.key('Tab', true).prevented, true);
    assert.equal(doc.activeElement, last);
});

test('the drawer closes when the screen becomes wide', () => {
    const {button, media, drawer} = setup();
    button.click();
    media.listeners.change({matches: true});
    assert.equal(drawer.isOpen(), true);
    media.listeners.change({matches: false});
    assert.equal(drawer.isOpen(), false);
});

test('trapTab ignores other keys and an empty panel', () => {
    const doc = fakeDoc();
    const panel = fakeElement(doc, 'panel');
    assert.equal(trapTab({key: 'Enter'}, panel, doc), false);
    assert.equal(trapTab({key: 'Tab', preventDefault() {}}, panel, doc), false);
});

test('markReady marks <html> site-nav-ready and clears the no-script checkbox', () => {
    const doc = fakeDoc();
    const toggle = {checked: true};
    markReady(doc, 'site-nav-ready', toggle);
    assert.equal(doc.documentElement.classList.contains('site-nav-ready'), true);
    assert.equal(toggle.checked, false);
    const other = fakeDoc();
    markReady(other, 'site-nav-ready', null);
    assert.equal(other.documentElement.classList.contains('site-nav-ready'), true);
});
