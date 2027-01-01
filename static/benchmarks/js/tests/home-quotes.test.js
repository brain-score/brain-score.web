const test = require('node:test');
const assert = require('node:assert/strict');

const {createRotation, scrollStops, nearestStop, init} = require('../home-quotes.js');

function fakeTimers() {
    const timers = {
        list: [],
        set(fn, ms) { timers.list.push({fn, ms, cleared: false}); return timers.list.length; },
        clear(id) { if (id) timers.list[id - 1].cleared = true; },
        active() { return timers.list.filter((timer) => !timer.cleared && !timer.fired); },
        fire() {
            const timer = timers.active().pop();
            timer.fired = true;
            timer.fn();
        }
    };
    return timers;
}

function rotation(options = {}) {
    const timers = fakeTimers();
    const shown = [];
    const states = [];
    const api = createRotation({
        count: 5, interval: 1000,
        setTimer: timers.set, clearTimer: timers.clear,
        show: (index) => shown.push(index),
        onChange: (state) => states.push(state),
        ...options
    });
    return {api, timers, shown, states};
}

test('advances by itself and wraps to the first quote', () => {
    const {api, timers, shown} = rotation({count: 3});
    assert.equal(timers.active().length, 1);
    assert.equal(timers.active()[0].ms, 1000);
    timers.fire();
    timers.fire();
    timers.fire();
    assert.deepEqual(shown, [1, 2, 0]);
    assert.equal(api.state().index, 0);
    assert.equal(timers.active().length, 1);
});

test('pauses while focus is in the section and resumes after', () => {
    const {api, timers, states} = rotation();
    api.setFocus(true);
    assert.equal(timers.active().length, 0);
    assert.equal(states.at(-1).running, false);
    api.setFocus(false);
    assert.equal(timers.active().length, 1);
    assert.equal(states.at(-1).running, true);
});

test('pauses while the pointer is over the section', () => {
    const {api, timers} = rotation();
    api.setHover(true);
    assert.equal(timers.active().length, 0);
    api.setHover(false);
    assert.equal(timers.active().length, 1);
});

test('the pause button stops the rotation until pressed again, also after focus leaves', () => {
    const {api, timers, states} = rotation();
    assert.equal(api.togglePause(), true);
    assert.equal(states.at(-1).userPaused, true);
    api.setFocus(true);
    api.setFocus(false);
    assert.equal(timers.active().length, 0);
    assert.equal(api.togglePause(), false);
    assert.equal(timers.active().length, 1);
});

test('previous and next buttons move one quote, wrap, and restart the timer', () => {
    const {api, timers, shown} = rotation({count: 4});
    const first = timers.active()[0];
    api.previous();
    assert.equal(first.cleared, true);
    api.next();
    api.next();
    assert.deepEqual(shown, [3, 0, 1]);
    assert.equal(timers.active().length, 1);
});

test('buttons still move the quotes while paused, without a timer', () => {
    const {api, timers, shown} = rotation();
    api.togglePause();
    api.next();
    assert.deepEqual(shown, [1]);
    assert.equal(timers.active().length, 0);
});

test('reduced motion: no automatic movement, buttons still work', () => {
    const {api, timers, shown, states} = rotation({reducedMotion: true});
    assert.equal(timers.active().length, 0);
    assert.equal(states.at(-1).reducedMotion, true);
    api.next();
    assert.deepEqual(shown, [1]);
    assert.equal(timers.active().length, 0);
    api.setReducedMotion(false);
    assert.equal(timers.active().length, 1);
});

test('a scroll by the reader becomes the current quote without a move', () => {
    const {api, shown} = rotation();
    api.sync(3);
    assert.equal(api.state().index, 3);
    api.sync(9);
    assert.equal(api.state().index, 3);
    assert.deepEqual(shown, []);
});

test('one stop gives no rotation', () => {
    const {timers} = rotation({count: 1});
    assert.equal(timers.active().length, 0);
});

test('scroll stops join the items that fit at the end of the row', () => {
    const items = [0, 300, 600, 900, 1200].map((offsetLeft) => ({offsetLeft: offsetLeft + 20}));
    const list = {scrollWidth: 1500, clientWidth: 900};
    assert.deepEqual(scrollStops(list, items), [0, 300, 600]);
    assert.equal(nearestStop([0, 300, 600], 420), 1);
    assert.equal(nearestStop([0, 300, 600], 590), 2);
});

function fakeElement(extra = {}) {
    const listeners = {};
    const attributes = {};
    return {
        listeners, attributes, hidden: false,
        addEventListener(type, fn) { listeners[type] = fn; },
        setAttribute(name, value) { attributes[name] = value; },
        ...extra
    };
}

function fakeSection(count, reduced = false) {
    const items = Array.from({length: count}, (_, i) => ({offsetLeft: i * 300}));
    const scrolled = [];
    const list = fakeElement({
        scrollLeft: 0, scrollWidth: count * 300, clientWidth: 300,
        querySelectorAll: () => items,
        scrollTo(options) { scrolled.push(options); this.scrollLeft = options.left; }
    });
    const parts = {
        '.home-quotes__list': list,
        '[data-quotes-controls]': fakeElement({hidden: true}),
        '[data-quotes-pause]': fakeElement(),
        '[data-quotes-pause-label]': fakeElement({textContent: 'Pause quotes'}),
        '[data-quotes-previous]': fakeElement(),
        '[data-quotes-next]': fakeElement()
    };
    const section = fakeElement({
        querySelector: (selector) => parts[selector],
        contains: (node) => Object.values(parts).includes(node)
    });
    const timers = fakeTimers();
    const win = fakeElement({
        setTimeout: timers.set, clearTimeout: timers.clear,
        matchMedia: () => fakeElement({matches: reduced})
    });
    return {section, parts, list, scrolled, timers, win};
}

test('init shows the controls and wires the buttons', () => {
    const {section, parts, scrolled, win} = fakeSection(6);
    const api = init(section, win);
    assert.equal(parts['[data-quotes-controls]'].hidden, false);
    assert.equal(parts['[data-quotes-pause]'].hidden, false);
    parts['[data-quotes-next]'].listeners.click();
    assert.deepEqual(scrolled.at(-1), {left: 300, behavior: 'smooth'});
    parts['[data-quotes-pause]'].listeners.click();
    assert.equal(parts['[data-quotes-pause]'].attributes['aria-pressed'], 'true');
    assert.equal(parts['[data-quotes-pause-label]'].textContent, 'Play quotes');
    assert.equal(parts['.home-quotes__list'].attributes['aria-live'], 'polite');
    assert.equal(api.state().userPaused, true);
});

test('init pauses on focus and announces only while paused', () => {
    const {section, list, win} = fakeSection(4);
    const api = init(section, win);
    assert.equal(list.attributes['aria-live'], 'off');
    section.listeners.focusin();
    assert.equal(api.state().running, false);
    assert.equal(list.attributes['aria-live'], 'polite');
    section.listeners.focusout({relatedTarget: null});
    assert.equal(api.state().running, true);
});

test('init with reduced motion hides the pause button and jumps without smooth scroll', () => {
    const {section, parts, scrolled, win} = fakeSection(5, true);
    const api = init(section, win);
    assert.equal(api.state().running, false);
    assert.equal(parts['[data-quotes-pause]'].hidden, true);
    parts['[data-quotes-next]'].listeners.click();
    assert.deepEqual(scrolled.at(-1), {left: 300, behavior: 'auto'});
});

test('init does nothing for fewer than four quotes', () => {
    const {section, parts, win} = fakeSection(3);
    assert.equal(init(section, win), null);
    assert.equal(parts['[data-quotes-controls]'].hidden, true);
});
