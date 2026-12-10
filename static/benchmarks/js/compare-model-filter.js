// Model filter of the Compare Benchmarks tab. It only edits the dashboard's
// model filter state; CompareDashboard applies it with the other cohort
// filters, so every analysis gets the same model set.
(function (root, factory) {
    'use strict';
    var core = factory();
    if (typeof module === 'object' && module.exports) module.exports = core;
    root.CompareModelFilterCore = core;

    var APPLY_DELAY_MS = 250;
    var MAX_OPTIONS = 50;

    function initialize() {
        var document = root.document;
        var container = document && document.getElementById('compare-model-filter');
        var dashboard = root.CompareDashboard;
        if (!container || !dashboard || container.dataset.initialized) return;
        container.dataset.initialized = 'true';
        var index = core.buildIndex(root.compare_dashboard_data.models);
        var input = document.getElementById('compare-model-filter-input');
        var list = document.getElementById('compare-model-filter-list');
        var chips = document.getElementById('compare-model-filter-chips');
        var clear = document.getElementById('compare-model-filter-clear');
        var count = document.getElementById('compare-model-filter-count');
        var status = document.getElementById('compare-model-filter-status');
        var modeButtons = Array.prototype.slice.call(container.querySelectorAll('[data-model-filter-mode]'));

        var initial = dashboard.getState().modelFilter;
        var known = initial.ids.filter(function (id) { return index.byId[id]; });
        var pending = {mode: initial.mode, ids: known};
        var matches = [];
        var active = -1;
        var timer = null;
        var message = known.length < initial.ids.length
            ? (initial.ids.length - known.length) + ' model id(s) in the address are unknown and were ignored.' : '';

        var overflowText = '';
        var resetCount = dashboard.getState().resetCount;
        function renderStatus() {
            status.textContent = [message, overflowText].filter(Boolean).join(' ');
        }
        // Each edit replaces the previous status message (paste sets its own after).
        function schedule() {
            message = '';
            renderStatus();
            root.clearTimeout(timer);
            renderChips();
            // One recompute of the plots after the last change, not one per chip.
            timer = root.setTimeout(function () {
                timer = null;
                dashboard.setModelFilter(pending);
            }, APPLY_DELAY_MS);
        }
        function select(ids) {
            var seen = {};
            pending.ids.forEach(function (id) { seen[id] = true; });
            pending = {mode: pending.mode, ids: pending.ids.concat(ids.filter(function (id) {
                if (seen[id]) return false;
                seen[id] = true;
                return true;
            }))};
            schedule();
        }
        function remove(id) {
            pending = {mode: pending.mode, ids: pending.ids.filter(function (item) { return item !== id; })};
            schedule();
        }
        function renderChips() {
            chips.textContent = '';
            pending.ids.forEach(function (id) {
                var item = document.createElement('li');
                item.className = 'compare-model-chip';
                var name = index.byId[id] ? index.byId[id].name : id;
                var label = document.createElement('span');
                label.textContent = name;
                label.title = name;
                item.appendChild(label);
                var button = document.createElement('button');
                button.type = 'button';
                button.className = 'delete is-small';
                button.setAttribute('aria-label', 'Remove ' + name);
                button.addEventListener('click', function () { remove(id); input.focus(); });
                item.appendChild(button);
                chips.appendChild(item);
            });
            clear.hidden = !pending.ids.length;
            renderPlaceholder();
            markChosen();
            modeButtons.forEach(function (button) {
                var selected = button.dataset.modelFilterMode === pending.mode;
                button.setAttribute('aria-pressed', selected ? 'true' : 'false');
                button.classList.toggle('is-selected', selected);
            });
        }
        // Focus changes only touch the placeholder: rebuilding the chips would
        // drop the keyboard focus from a chip's remove button.
        function renderPlaceholder() {
            input.placeholder = pending.ids.length ? 'Add models'
                : (document.activeElement === input ? 'Search models or paste a list' : 'All');
        }
        function renderList() {
            list.textContent = '';
            var query = input.value.trim();
            matches = query ? core.searchModels(index, query) : [];
            var open = !!query;
            list.hidden = !open;
            input.setAttribute('aria-expanded', open ? 'true' : 'false');
            active = -1;
            input.removeAttribute('aria-activedescendant');
            if (!open) return;
            var options = [];
            if (matches.length > 1) options.push({id: '*', label: ''});
            matches.slice(0, MAX_OPTIONS).forEach(function (model) {
                options.push({id: model.id, label: model.name});
            });
            if (!matches.length) options.push({id: '', label: 'No model name contains "' + query + '"'});
            options.forEach(function (option, position) {
                var item = document.createElement('li');
                item.id = 'compare-model-filter-option-' + position;
                item.setAttribute('role', 'option');
                item.dataset.modelId = option.id;
                item.textContent = option.label;
                item.setAttribute('aria-selected', 'false');
                if (!option.id) item.setAttribute('aria-disabled', 'true');
                if (option.id === '*') item.className = 'is-select-all';
                item.addEventListener('mousedown', function (event) { event.preventDefault(); });
                item.addEventListener('click', function () { choose(item); });
                list.appendChild(item);
            });
            if (matches.length > MAX_OPTIONS) {
                var more = document.createElement('li');
                more.className = 'is-more';
                more.textContent = (matches.length - MAX_OPTIONS) + ' more; type more of the name.';
                list.appendChild(more);
            }
            markChosen();
        }
        // Marks the chosen options in place, so the scroll position and the
        // active option stay. "Select all" becomes "Remove all" when all match.
        function markChosen() {
            var chosen = {};
            pending.ids.forEach(function (id) { chosen[id] = true; });
            var all = matches.every(function (model) { return chosen[model.id]; });
            options().forEach(function (item) {
                var id = item.dataset.modelId;
                if (id === '*') item.textContent = (all ? 'Remove all ' : 'Select all ') + matches.length + ' matches';
                item.setAttribute('aria-selected', (id === '*' ? all : chosen[id]) ? 'true' : 'false');
            });
        }
        function options() {
            return Array.prototype.slice.call(list.querySelectorAll('[role="option"]:not([aria-disabled])'));
        }
        function setActive(next) {
            var items = options();
            if (!items.length) return;
            active = (next + items.length) % items.length;
            items.forEach(function (item, position) { item.classList.toggle('is-active', position === active); });
            input.setAttribute('aria-activedescendant', items[active].id);
            items[active].scrollIntoView({block: 'nearest'});
        }
        function choose(item) {
            var id = item && item.dataset.modelId;
            if (!id) return;
            // The query and the open list stay, to choose more of the same matches.
            var choice = id === '*' ? matches.map(function (model) { return model.id; }) : [id];
            pending = {mode: pending.mode, ids: core.toggleChoice(pending.ids, choice)};
            schedule();
            input.focus();
        }
        function setStatus(text) {
            message = text;
            renderStatus();
        }

        input.addEventListener('focus', function () {
            renderPlaceholder();
            if (list.hidden && input.value.trim()) renderList();
        });
        input.addEventListener('blur', function () {
            renderPlaceholder();
            root.setTimeout(function () { if (document.activeElement !== input) { list.hidden = true; input.setAttribute('aria-expanded', 'false'); } }, 0);
        });
        input.addEventListener('input', renderList);
        input.addEventListener('paste', function (event) {
            var text = (event.clipboardData || root.clipboardData).getData('text');
            if (!/[,\n]/.test(text)) return;
            event.preventDefault();
            var result = core.parsePastedNames(index, text);
            select(result.ids);
            setStatus(result.ids.length + ' pasted model(s) selected.' + (result.unmatched.length
                ? ' No exact match for: ' + result.unmatched.join(', ') + '.' : ''));
        });
        input.addEventListener('keydown', function (event) {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                if (list.hidden) renderList();
                setActive(active + (event.key === 'ArrowDown' ? 1 : -1));
            } else if (event.key === 'Enter') {
                event.preventDefault();
                var items = options();
                choose(items[active >= 0 ? active : (items.length === 1 ? 0 : -1)]);
            } else if (event.key === 'Escape') {
                input.value = '';
                renderList();
            } else if (event.key === 'Backspace' && !input.value && pending.ids.length) {
                remove(pending.ids[pending.ids.length - 1]);
            }
        });
        container.querySelector('.compare-model-filter-field').addEventListener('click', function (event) {
            if (event.target === event.currentTarget || event.target === chips) input.focus();
        });
        modeButtons.forEach(function (button) {
            button.addEventListener('click', function () {
                pending = {mode: button.dataset.modelFilterMode, ids: pending.ids};
                schedule();
            });
        });
        clear.addEventListener('click', function () {
            pending = {mode: pending.mode, ids: []};
            schedule();
            input.focus();
        });

        if (known.length !== initial.ids.length) dashboard.setModelFilter(pending);
        dashboard.subscribe(function (resolved, state) {
            // Reset cohort wins over an edit that waits for the debounce.
            if (state.resetCount !== resetCount) {
                resetCount = state.resetCount;
                root.clearTimeout(timer);
                timer = null;
                message = '';
            }
            // With no edit waiting, follow the dashboard.
            if (timer === null) pending = {mode: state.modelFilter.mode, ids: state.modelFilter.ids.slice()};
            renderChips();
            count.textContent = resolved.rows.length === resolved.cohortCount
                ? resolved.rows.length + ' models'
                : resolved.rows.length + ' of ' + resolved.cohortCount + ' models';
            overflowText = state.modelUrlOverflow
                ? 'This selection is too long for the page address (over ' +
                    root.CompareDashboardCore.modelUrlMaxChars + ' characters); a reload or a shared link does not keep it.'
                : '';
            renderStatus();
        });
    }

    if (root.document) {
        root.document.addEventListener('compare-dashboard:ready', initialize);
        initialize();
    }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function buildIndex(models) {
        var byId = {};
        var byName = {};
        var entries = (models || []).map(function (model) {
            var entry = {id: String(model.id), name: String(model.name || model.id)};
            entry.key = entry.name.toLowerCase();
            byId[entry.id] = entry;
            (byName[entry.key] = byName[entry.key] || []).push(entry.id);
            return entry;
        }).sort(function (left, right) {
            return left.key.localeCompare(right.key) || left.id.localeCompare(right.id);
        });
        return {entries: entries, byId: byId, byName: byName};
    }

    // Case-insensitive substring match; names that start with the query first.
    function searchModels(index, query) {
        var needle = String(query || '').trim().toLowerCase();
        if (!needle) return [];
        var starts = [];
        var contains = [];
        index.entries.forEach(function (entry) {
            var position = entry.key.indexOf(needle);
            if (position === 0) starts.push(entry);
            else if (position > 0) contains.push(entry);
        });
        return starts.concat(contains);
    }

    // Exact (case-insensitive) names, separated by commas or new lines. A name
    // that several models share selects all of them.
    function parsePastedNames(index, text) {
        var ids = [];
        var unmatched = [];
        String(text || '').split(/[,\n\r]+/).map(function (name) { return name.trim(); })
            .filter(Boolean).forEach(function (name) {
                var found = index.byName[name.toLowerCase()];
                if (found) ids.push.apply(ids, found);
                else if (unmatched.indexOf(name) < 0) unmatched.push(name);
            });
        return {ids: ids.filter(function (id, position) { return ids.indexOf(id) === position; }), unmatched: unmatched};
    }

    // Adds the missing ids of a choice; when all are already chosen, removes them.
    function toggleChoice(ids, choice) {
        var all = choice.every(function (id) { return ids.indexOf(id) >= 0; });
        if (all) return ids.filter(function (id) { return choice.indexOf(id) < 0; });
        return ids.concat(choice.filter(function (id, position) {
            return ids.indexOf(id) < 0 && choice.indexOf(id) === position;
        }));
    }

    return {buildIndex: buildIndex, searchModels: searchModels, parsePastedNames: parsePastedNames,
        toggleChoice: toggleChoice};
}));
