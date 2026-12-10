const test = require('node:test');
const assert = require('node:assert/strict');

const {resizeAfterTransition} = require('../sidebar-toggle.js');

function fakeWindow() {
    const win = {
        events: [],
        timers: [],
        Event: function (type) { this.type = type; },
        setTimeout(fn, ms) { win.timers.push({fn, ms}); return win.timers.length; },
        clearTimeout(id) { if (id) win.timers[id - 1].cleared = true; },
        dispatchEvent(event) { win.events.push(event.type); }
    };
    return win;
}

function fakeElement() {
    const listeners = {};
    return {
        listeners,
        addEventListener(type, fn) { listeners[type] = fn; },
        removeEventListener(type, fn) { if (listeners[type] === fn) delete listeners[type]; }
    };
}

test('sends one resize event at the end of the area transition', () => {
    const win = fakeWindow();
    const area = fakeElement();
    resizeAfterTransition(area, win);
    area.listeners.transitionend({target: {}});
    assert.deepEqual(win.events, []);
    area.listeners.transitionend({target: area});
    assert.deepEqual(win.events, ['resize']);
    assert.equal(area.listeners.transitionend, undefined);
    assert.equal(win.timers[0].cleared, true);
});

test('sends the resize event from the fallback timer when no transition runs', () => {
    const win = fakeWindow();
    const area = fakeElement();
    resizeAfterTransition(area, win, 500);
    assert.equal(win.timers[0].ms, 500);
    win.timers[0].fn();
    win.timers[0].fn();
    assert.deepEqual(win.events, ['resize']);
});

test('works without a content area', () => {
    const win = fakeWindow();
    resizeAfterTransition(null, win);
    win.timers[0].fn();
    assert.deepEqual(win.events, ['resize']);
});
