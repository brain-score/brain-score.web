// "All benchmark details" dialog of the benchmark card (Layout round 3).
// The details are server rendered inside a <details> element at the end of the
// at-a-glance grid, so that they open in place without JavaScript. This script
// moves them into the native <dialog> of the schema dialog pattern: showModal
// gives Escape, the focus trap and an inert page; the script returns the focus
// to the control, and the fragments #details and #details-<section> open it.
(function () {
    'use strict';

    var PREFIX = 'details-';

    function init(doc, win) {
        var disclosure = doc.querySelector('[data-benchmark-details]');
        var dialog = doc.getElementById('bmc-details-dialog');
        if (!disclosure || !dialog || typeof dialog.showModal !== 'function') return null;
        var body = disclosure.querySelector('[data-benchmark-details-body]');
        var target = dialog.querySelector('[data-benchmark-details-target]');
        var control = disclosure.querySelector('[data-benchmark-details-open]');
        var toggleAll = dialog.querySelector('[data-details-toggle-all]');
        if (!body || !target || !control) return null;
        target.appendChild(body);
        disclosure.open = false;
        var opener = null;

        function sections() {
            return Array.prototype.slice.call(target.querySelectorAll('.bmc-section'));
        }

        function updateToggle() {
            if (!toggleAll) return;
            var anyOpen = sections().some(function (section) { return section.open; });
            toggleAll.textContent = anyOpen ? 'Collapse all' : 'Expand all';
            toggleAll.setAttribute('aria-pressed', String(!anyOpen));
        }

        function setHash(hash) {
            if (!win.history || typeof win.history.replaceState !== 'function') return;
            var base = win.location.pathname + win.location.search;
            win.history.replaceState(null, '', hash ? base + '#' + hash : base);
        }

        // Open the dialog; with a section slug, open that section and scroll to it.
        function open(slug) {
            if (!dialog.open) {
                opener = doc.activeElement;
                dialog.showModal();
            }
            var section = slug ? doc.getElementById(PREFIX + slug) : null;
            if (section && target.contains(section)) {
                section.open = true;
                if (typeof section.scrollIntoView === 'function') section.scrollIntoView({block: 'start'});
            } else {
                dialog.scrollTop = 0;
            }
            updateToggle();
            return section;
        }

        function fromHash() {
            var hash = win.location.hash || '';
            if (hash === '#details') return open(null) || true;
            if (hash.indexOf('#' + PREFIX) === 0) {
                var slug;
                try { slug = decodeURIComponent(hash.slice(PREFIX.length + 1)); } catch (error) { return false; }
                return open(slug) || true;
            }
            return false;
        }

        control.addEventListener('click', function (event) {
            event.preventDefault();  // the dialog replaces the inline disclosure
            open(null);
            setHash('details');
        });
        dialog.addEventListener('close', function () {
            if ((win.location.hash || '').indexOf('#details') === 0) setHash('');
            var focus = opener && typeof opener.focus === 'function' ? opener : control;
            opener = null;
            focus.focus();
        });
        if (toggleAll) {
            toggleAll.addEventListener('click', function () {
                var anyOpen = sections().some(function (section) { return section.open; });
                sections().forEach(function (section) { section.open = !anyOpen; });
                updateToggle();
            });
        }
        target.addEventListener('toggle', updateToggle, true);
        win.addEventListener('hashchange', fromHash);
        fromHash();
        return {open: open, fromHash: fromHash, dialog: dialog};
    }

    window.BenchmarkDetails = {init: init};
    if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('DOMContentLoaded', function () { init(document, window); });
    }
})();
