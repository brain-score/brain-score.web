// Homepage motion triggers. The graphics and their motion are CSS (designs/_<name>.sass);
// this script only says when: "is-inview" once a section enters the window, "is-offscreen"
// while a part of the opening (hero, quotes, opening row) is out of it (its endless motion stops), and the count-up of the numbers.
// Durations come from the motion tokens, which are zero under prefers-reduced-motion.
(function () {
    'use strict';

    var COUNTERS = '.landing-stats dd, .home-stats__value, .landing-leaderboard-preview__footer span';
    var FIGURE_SPACE = '\u2007';

    function tokenMilliseconds(name) {
        var value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
        var number = parseFloat(value);
        if (!isFinite(number)) { return 0; }
        return /ms$/.test(value) ? number : number * 1000;
    }

    // Counts the first whole number of the element up to its value. The text keeps its
    // length (figure spaces, tabular digits), so nothing moves.
    function countUp(element, duration) {
        var node = element.firstChild;
        if (!node || node.nodeType !== 3 || element.childNodes.length !== 1) { return; }
        var match = /^(\s*)(\d{1,3}(?:,\d{3})+|\d+)([\s\S]*)$/.exec(node.nodeValue);
        if (!match) { return; }
        var grouped = match[2].indexOf(',') !== -1;
        var target = Number(match[2].replace(/,/g, ''));
        if (!(target > 1)) { return; }
        var width = match[2].length;
        var from = Math.round(target * 0.6);
        var startTime = null;
        element.style.fontVariantNumeric = 'tabular-nums';
        element.style.whiteSpace = 'pre';

        function text(value) {
            var digits = grouped ? value.toLocaleString('en-US') : String(value);
            while (digits.length < width) { digits = FIGURE_SPACE + digits; }
            return match[1] + digits + match[3];
        }
        function step(now) {
            if (startTime === null) { startTime = now; }
            var progress = Math.min(1, (now - startTime) / duration);
            var eased = 1 - Math.pow(1 - progress, 3);
            node.nodeValue = text(Math.round(from + (target - from) * eased));
            if (progress < 1) {
                window.requestAnimationFrame(step);
            } else {
                node.nodeValue = match[0];
                element.style.whiteSpace = '';
            }
        }
        window.requestAnimationFrame(step);
    }

    // Direction lab: the mode button of the top bar. The inline script of landing_page.html
    // puts the mode on <html data-mode> before the first paint (stored choice, then the system
    // setting). A click changes the mode and stores the choice; with no stored choice the mode
    // follows a change of the system setting.
    var MODE_KEY = 'brainscore-lab-mode';

    function storedMode() {
        try {
            var mode = window.localStorage.getItem(MODE_KEY);
            return mode === 'dark' || mode === 'light' ? mode : null;
        } catch (error) {
            return null;
        }
    }

    function modeButton() {
        var root = document.documentElement;
        var button = document.querySelector('.landing-mode-toggle');
        if (!button || !root.hasAttribute('data-mode')) { return; }

        function show(mode) {
            root.setAttribute('data-mode', mode);
            var label = mode === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
            button.setAttribute('aria-label', label);
            button.setAttribute('title', label);
        }
        show(root.getAttribute('data-mode') === 'dark' ? 'dark' : 'light');
        button.hidden = false;
        button.addEventListener('click', function () {
            var mode = root.getAttribute('data-mode') === 'dark' ? 'light' : 'dark';
            try { window.localStorage.setItem(MODE_KEY, mode); } catch (error) { /* the choice lasts for this page only */ }
            show(mode);
        });
        var system = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
        if (system && system.addEventListener) {
            system.addEventListener('change', function (event) {
                if (!storedMode()) { show(event.matches ? 'dark' : 'light'); }
            });
        }
    }

    function start() {
        modeButton();
        var frame = document.querySelector('.landing-frame');
        if (!frame) { return; }
        var sections = Array.prototype.filter.call(frame.children, function (child) {
            return child.tagName !== 'SCRIPT';
        }).concat(Array.prototype.slice.call(frame.querySelectorAll('.landing-space, .landing-opening > *')));
        var counters = Array.prototype.slice.call(frame.querySelectorAll(COUNTERS));
        var countDuration = tokenMilliseconds('--motion-count');

        if (!('IntersectionObserver' in window)) {
            sections.forEach(function (section) { section.classList.add('is-inview'); });
            return;
        }
        var enter = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) { return; }
                enter.unobserve(entry.target);
                if (entry.target.dataset.homeCounter !== undefined) {
                    countUp(entry.target, countDuration);
                } else {
                    entry.target.classList.add('is-inview');
                }
            });
        }, { rootMargin: '0px 0px -10% 0px', threshold: 0.01 });
        sections.forEach(function (section) { enter.observe(section); });
        if (countDuration > 0) {
            counters.forEach(function (counter) {
                counter.dataset.homeCounter = '';
                enter.observe(counter);
            });
        }

        var ambient = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                entry.target.classList.toggle('is-offscreen', !entry.isIntersecting);
            });
        });
        Array.prototype.forEach.call(
            frame.querySelectorAll('.landing-dashboard__intro, .landing-opening, .home-quotes'),
            function (element) { ambient.observe(element); }
        );
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
}());
