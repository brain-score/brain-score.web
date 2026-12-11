// Explore page: dataset tiles (explore design, round 4).
// The tiles and panels are server rendered. Without this script every tile shows
// and its link opens the panel as the fragment target. The script turns the links
// into buttons with aria-expanded, opens one panel at a time below the row of its
// tile (a click anywhere on the tile does what its button does), and filters and
// orders the tiles. It reads only data attributes and moves
// existing elements; the one thing it adds is the sample images of a panel, asked
// from the server when the panel first opens (createElement, no HTML strings).
(function () {
    'use strict';

    function words(query) {
        return String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
    }

    function matches(item, state) {
        if (state.kind !== 'all' && item.kind !== state.kind) return false;
        if (state.species && item.species.split(' ').indexOf(state.species) < 0) return false;
        return words(state.q).every(function (word) { return item.search.indexOf(word) >= 0; });
    }

    // Default order: the server order (type, then name). Option: most benchmarks first.
    function compare(a, b, sort) {
        if (sort === 'benchmarks' && b.n !== a.n) return b.n - a.n;
        return a.order - b.order;
    }

    function plural(n, word) {
        return n + ' ' + word + (n === 1 ? '' : 's');
    }

    function countText(shown, all) {
        var total = function (list) { return list.reduce(function (sum, item) { return sum + item.n; }, 0); };
        if (shown.length === all.length) {
            return plural(total(all), 'benchmark') + ' from ' + plural(all.length, 'dataset');
        }
        return total(shown) + ' of ' + plural(total(all), 'benchmark') + ' from ' +
            shown.length + ' of ' + plural(all.length, 'dataset');
    }

    function asButton(doc, link) {
        var button = doc.createElement('button');
        button.type = 'button';
        button.className = link.className;
        ['aria-controls', 'data-explore-open', 'data-explore-close'].forEach(function (name) {
            if (link.hasAttribute(name)) button.setAttribute(name, link.getAttribute(name));
        });
        while (link.firstChild) button.appendChild(link.firstChild);
        link.parentNode.replaceChild(button, link);
        return button;
    }

    // The samples of a panel: one request at its first opening; the box shows only with images.
    function loadSamples(doc, win, panel) {
        var box = panel && panel.querySelector('[data-explore-samples]');
        if (!box || box.getAttribute('data-loaded') || typeof win.fetch !== 'function') return null;
        box.setAttribute('data-loaded', 'true');
        var name = box.parentNode.getAttribute('aria-label') || 'dataset';
        return win.fetch(box.getAttribute('data-explore-samples')).then(function (response) {
            return response.ok ? response.json() : {urls: []};
        }).then(function (data) {
            var urls = (data && data.urls) || [];
            if (!urls.length) return;
            var grid = box.querySelector('.explore-sample-grid');
            urls.forEach(function (url, index) {
                var img = doc.createElement('img');
                img.src = url;
                img.alt = 'Sample stimulus ' + (index + 1) + ' of ' + urls.length + ', ' + name;
                img.width = 90;
                img.height = 90;
                img.loading = 'lazy';
                img.decoding = 'async';
                grid.appendChild(img);
            });
            box.hidden = false;
            box.parentNode.hidden = false;
        }).catch(function () { return null; });
    }

    function init(doc, win) {
        var root = doc.querySelector('[data-explore]');
        if (!root) return null;
        var grid = root.querySelector('[data-explore-grid]');
        var counts = root.querySelector('[data-explore-counts]');
        var none = root.querySelector('[data-explore-none]');
        var toolbar = root.querySelector('[data-explore-toolbar]');
        var state = {kind: 'all', q: '', species: '', sort: 'type'};
        var current = null;

        var items = Array.prototype.map.call(root.querySelectorAll('[data-explore-tile]'), function (tile, index) {
            var panel = doc.getElementById(tile.getAttribute('data-panel'));
            var item = {
                tile: tile, panel: panel, order: index,
                kind: tile.getAttribute('data-kind') || '',
                species: tile.getAttribute('data-species') || '',
                search: tile.getAttribute('data-search') || '',
                n: Number(tile.getAttribute('data-n')) || 0,
            };
            item.button = asButton(doc, tile.querySelector('[data-explore-open]'));
            item.button.setAttribute('aria-expanded', 'false');
            // a click from Enter or Space has detail 0: the focus ring then shows on the panel
            item.button.addEventListener('click', function (event) { toggle(item, !(event && event.detail === 0)); });
            // The whole tile is the click target, but the button stays the one control
            // (aria-expanded, one tab stop, Enter and Space). A click on a control in the
            // tile, or one that ends a text selection, does not toggle: the text stays
            // selectable.
            tile.addEventListener('click', function (event) {
                var target = event && event.target;
                if (target && typeof target.closest === 'function' &&
                    target.closest('a, button, input, select, textarea, label, summary')) return;
                var selection = typeof win.getSelection === 'function' ? win.getSelection() : null;
                if (selection && String(selection) !== '') return;
                toggle(item, true);
            });
            var closer = panel && panel.querySelector('[data-explore-close]');
            if (closer) asButton(doc, closer).addEventListener('click', function () { close(true); });
            if (panel) {
                panel.addEventListener('keydown', function (event) {
                    if (event.key === 'Escape') close(true);
                });
            }
            return item;
        });

        function setHash(hash) {
            if (!win.history || typeof win.history.replaceState !== 'function') return;
            var base = win.location.pathname + win.location.search;
            win.history.replaceState(null, '', hash ? base + '#' + hash : base);
        }

        function toggle(item, byPointer) {
            if (current === item) close(true); else open(item, true, byPointer);
        }

        function open(item, focus, byPointer) {
            if (!item.panel) return;
            if (current && current !== item) close(false);
            current = item;
            if (byPointer) item.panel.setAttribute('data-opened-by-pointer', '');
            else item.panel.removeAttribute('data-opened-by-pointer');
            item.tile.classList.add('is-open');
            item.panel.classList.add('is-open');
            item.button.setAttribute('aria-expanded', 'true');
            setHash(item.panel.id);
            loadSamples(doc, win, item.panel);
            if (focus) item.panel.focus();
            if (typeof item.panel.scrollIntoView === 'function') item.panel.scrollIntoView({block: 'nearest'});
        }

        function close(returnFocus) {
            var item = current;
            if (!item) return;
            current = null;
            item.tile.classList.remove('is-open');
            item.panel.classList.remove('is-open');
            item.button.setAttribute('aria-expanded', 'false');
            setHash('');
            if (returnFocus) item.button.focus();
        }

        function apply() {
            var shown = items.filter(function (item) { return matches(item, state); });
            items.forEach(function (item) {
                var visible = shown.indexOf(item) >= 0;
                item.tile.hidden = !visible;
                if (!visible && current === item) close(false);
            });
            items.slice().sort(function (a, b) { return compare(a, b, state.sort); }).forEach(function (item) {
                grid.appendChild(item.tile);  // a panel follows its tile, so it opens below the row
                if (item.panel) grid.appendChild(item.panel);
            });
            if (counts) counts.textContent = countText(shown, items);
            if (none) none.hidden = shown.length > 0;
        }

        Array.prototype.forEach.call(root.querySelectorAll('[data-explore-kind]'), function (pill, index, pills) {
            pill.addEventListener('click', function () {
                state.kind = pill.getAttribute('data-explore-kind');
                Array.prototype.forEach.call(pills, function (other) {
                    other.setAttribute('aria-pressed', String(other === pill));
                });
                apply();
            });
        });
        var search = root.querySelector('[data-explore-search]');
        if (search) search.addEventListener('input', function () { state.q = search.value; apply(); });
        var species = root.querySelector('[data-explore-species]');
        if (species) species.addEventListener('change', function () { state.species = species.value; apply(); });
        var sort = root.querySelector('[data-explore-sort]');
        if (sort) sort.addEventListener('change', function () { state.sort = sort.value; apply(); });

        function fromHash() {
            var id = (win.location.hash || '').slice(1);
            var item = items.filter(function (candidate) { return candidate.panel && candidate.panel.id === id; })[0];
            if (item && item !== current) open(item, false);
        }

        root.classList.add('is-enhanced');  // the CSS stops using :target for the panels
        if (toolbar) toolbar.hidden = false;
        win.addEventListener('hashchange', fromHash);
        fromHash();
        return {open: open, close: close, apply: apply, state: state, items: items};
    }

    window.ExploreDatasets = {init: init, matches: matches, compare: compare, countText: countText,
                              loadSamples: loadSamples};
    if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('DOMContentLoaded', function () { init(document, window); });
    }
})();
