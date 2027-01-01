/*
 * Homepage researcher quotes (_home_quotes.html), 4 or more quotes.
 *
 * The quotes are a list in a horizontal row with scroll snap; this script advances the row
 * one stop at a time. It stops while the pointer is over the section, while focus is in it,
 * while the pause button is pressed, and always when the reader prefers reduced motion.
 * Without this script the row is only scrolled. No library.
 */
(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) {
        module.exports = api;
    } else {
        root.HomeQuotes = api;
        if (root.document) {
            api.initAll(root.document, root);
        }
    }
}(typeof self !== 'undefined' ? self : this, function () {
    'use strict';

    const INTERVAL_MS = 7000;

    /*
     * Rotation state without the DOM. `show(index)` moves the view; `onChange(state)` gets
     * {index, running, userPaused} after each change. Timers are injected for tests.
     */
    function createRotation(options) {
        const show = options.show || function () {};
        const onChange = options.onChange || function () {};
        const setTimer = options.setTimer;
        const clearTimer = options.clearTimer;
        const interval = options.interval || INTERVAL_MS;
        let count = Math.max(0, options.count | 0);
        let index = 0;
        let userPaused = false;
        let hover = false;
        let focus = false;
        let reducedMotion = Boolean(options.reducedMotion);
        let timer = null;

        function running() {
            return count > 1 && !reducedMotion && !userPaused && !hover && !focus;
        }

        function state() {
            return {index: index, running: running(), userPaused: userPaused,
                reducedMotion: reducedMotion, count: count};
        }

        function schedule() {
            if (timer !== null) {
                clearTimer(timer);
                timer = null;
            }
            if (running()) {
                timer = setTimer(function () {
                    timer = null;
                    goTo(index + 1);
                }, interval);
            }
            onChange(state());
        }

        function goTo(target) {
            if (count < 1) {
                return;
            }
            index = ((target % count) + count) % count;
            show(index);
            schedule();
        }

        const api = {
            state: state,
            next: function () { goTo(index + 1); },
            previous: function () { goTo(index - 1); },
            goTo: goTo,
            togglePause: function () {
                userPaused = !userPaused;
                schedule();
                return userPaused;
            },
            setHover: function (value) {
                hover = Boolean(value);
                schedule();
            },
            setFocus: function (value) {
                focus = Boolean(value);
                schedule();
            },
            setReducedMotion: function (value) {
                reducedMotion = Boolean(value);
                schedule();
            },
            setCount: function (value) {
                count = Math.max(0, value | 0);
                if (index >= count) {
                    index = 0;
                }
                schedule();
            },
            // the reader scrolled: take the position as the current stop without moving
            sync: function (value) {
                if (value >= 0 && value < count && value !== index) {
                    index = value;
                    schedule();
                }
            },
            stop: function () {
                if (timer !== null) {
                    clearTimer(timer);
                    timer = null;
                }
            }
        };
        schedule();
        return api;
    }

    /* Scroll positions at which the row stops: one per item, the last ones joined at the end. */
    function scrollStops(list, items) {
        if (!items.length) {
            return [];
        }
        const first = items[0].offsetLeft;
        const max = Math.max(0, list.scrollWidth - list.clientWidth);
        const stops = [];
        for (let i = 0; i < items.length; i++) {
            const stop = Math.min(items[i].offsetLeft - first, max);
            if (!stops.length || stop - stops[stops.length - 1] > 1) {
                stops.push(stop);
            }
        }
        return stops;
    }

    function nearestStop(stops, position) {
        let best = 0;
        for (let i = 1; i < stops.length; i++) {
            if (Math.abs(stops[i] - position) < Math.abs(stops[best] - position)) {
                best = i;
            }
        }
        return best;
    }

    function init(section, win) {
        const list = section.querySelector('.home-quotes__list');
        const items = list ? Array.prototype.slice.call(list.querySelectorAll('.home-quotes__item')) : [];
        if (items.length < 4) {
            return null;
        }
        const controls = section.querySelector('[data-quotes-controls]');
        const pause = section.querySelector('[data-quotes-pause]');
        const pauseLabel = section.querySelector('[data-quotes-pause-label]');
        const previous = section.querySelector('[data-quotes-previous]');
        const next = section.querySelector('[data-quotes-next]');
        const motionQuery = win.matchMedia ? win.matchMedia('(prefers-reduced-motion: reduce)') : null;
        let stops = scrollStops(list, items);
        let scrollTimer = null;
        let programmatic = false;

        const rotation = createRotation({
            count: stops.length,
            reducedMotion: Boolean(motionQuery && motionQuery.matches),
            setTimer: function (fn, ms) { return win.setTimeout(fn, ms); },
            clearTimer: function (id) { win.clearTimeout(id); },
            show: function (index) {
                const target = stops[index] || 0;
                if (Math.abs(list.scrollLeft - target) <= 1) {
                    return;
                }
                programmatic = true;
                const smooth = !(motionQuery && motionQuery.matches);
                if (typeof list.scrollTo === 'function') {
                    list.scrollTo({left: target, behavior: smooth ? 'smooth' : 'auto'});
                } else {
                    list.scrollLeft = target;
                }
            },
            onChange: function (state) {
                // announce changes only when the row does not move by itself
                list.setAttribute('aria-live', state.running ? 'off' : 'polite');
                if (pause) {
                    pause.hidden = state.reducedMotion;
                    pause.setAttribute('aria-pressed', state.userPaused ? 'true' : 'false');
                }
                if (pauseLabel) {
                    pauseLabel.textContent = state.userPaused ? 'Play quotes' : 'Pause quotes';
                }
            }
        });

        if (controls) {
            controls.hidden = false;
        }
        if (pause) {
            pause.addEventListener('click', function () { rotation.togglePause(); });
        }
        if (previous) {
            previous.addEventListener('click', function () { rotation.previous(); });
        }
        if (next) {
            next.addEventListener('click', function () { rotation.next(); });
        }
        section.addEventListener('mouseenter', function () { rotation.setHover(true); });
        section.addEventListener('mouseleave', function () { rotation.setHover(false); });
        section.addEventListener('focusin', function () { rotation.setFocus(true); });
        section.addEventListener('focusout', function (event) {
            rotation.setFocus(Boolean(event.relatedTarget && section.contains(event.relatedTarget)));
        });
        list.addEventListener('scroll', function () {
            win.clearTimeout(scrollTimer);
            scrollTimer = win.setTimeout(function () {
                if (programmatic) {
                    programmatic = false;
                    return;
                }
                rotation.sync(nearestStop(stops, list.scrollLeft));
            }, 150);
        });
        win.addEventListener('resize', function () {
            stops = scrollStops(list, items);
            rotation.setCount(stops.length);
        });
        if (motionQuery) {
            const onMotion = function (event) { rotation.setReducedMotion(event.matches); };
            if (typeof motionQuery.addEventListener === 'function') {
                motionQuery.addEventListener('change', onMotion);
            } else if (typeof motionQuery.addListener === 'function') {
                motionQuery.addListener(onMotion);
            }
        }
        return rotation;
    }

    function initAll(doc, win) {
        const start = function () {
            const sections = doc.querySelectorAll('[data-home-quotes]');
            for (let i = 0; i < sections.length; i++) {
                init(sections[i], win);
            }
        };
        if (doc.readyState === 'loading') {
            doc.addEventListener('DOMContentLoaded', start);
        } else {
            start();
        }
    }

    return {createRotation: createRotation, scrollStops: scrollStops, nearestStop: nearestStop,
        init: init, initAll: initAll, INTERVAL_MS: INTERVAL_MS};
}));
