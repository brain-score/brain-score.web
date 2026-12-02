(function (root, factory) {
    'use strict';
    var core = factory();
    if (typeof module === 'object' && module.exports) module.exports = core;
    root.CompareMetadataCore = core;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    var UNKNOWN = '__not_documented__';
    var FIELD_DEFINITIONS = [
        {key: 'architecture', label: 'Architecture', group: 'Model'},
        {key: 'parameter_count', label: 'Parameter count', group: 'Model', bands: [
            {max: 1e7, label: 'Under 10M'}, {max: 5e7, label: '10M–<50M'},
            {max: 1e8, label: '50M–<100M'}, {max: 5e8, label: '100M–<500M'},
            {max: 1e9, label: '500M–<1B'}, {max: Infinity, label: '1B or more'}]},
        {key: 'recurrent', label: 'Recurrent', group: 'Model'},
        {key: 'supervision', label: 'Supervision', group: 'Training and data'},
        {key: 'training_data', label: 'Training data', group: 'Training and data'},
        {key: 'pretraining_data', label: 'Pretraining data', group: 'Training and data'},
        {key: 'fine_tuning_data', label: 'Fine-tuning data', group: 'Training and data'},
        {key: 'evaluation_data', label: 'Evaluation data', group: 'Training and data'},
        {key: 'input_modality', label: 'Input modality', group: 'Input and evaluation'},
        {key: 'input_resolution', label: 'Input resolution', group: 'Input and evaluation'},
        {key: 'visual_degrees', label: 'Visual angle', group: 'Input and evaluation', bands: [
            {max: 4, label: 'Under 4°'}, {max: 8, label: '4–<8°'},
            {max: 12, label: '8–<12°'}, {max: Infinity, label: '12° or more'}]},
        {key: 'license', label: 'License', group: 'Provenance'},
        {key: 'organizations', label: 'Organizations', group: 'Provenance'},
        {key: 'weights_provider', label: 'Weights provider', group: 'Provenance'},
        {key: 'lineage', label: 'Model lineage', group: 'Provenance'},
        {key: 'metadata_source', label: 'Metadata source', group: 'Provenance'}
    ];
    var FIELDS = FIELD_DEFINITIONS.map(function (field) { return field.key; });

    function definition(field) {
        return FIELD_DEFINITIONS.find(function (item) { return item.key === field; });
    }

    function compareLabels(a, b, field) {
        if (a === b) return 0;
        if (a === UNKNOWN) return 1;
        if (b === UNKNOWN) return -1;
        var item = definition(field);
        if (item && item.bands) {
            var labels = item.bands.map(function (band) { return band.label; });
            return labels.indexOf(a) - labels.indexOf(b);
        }
        return a.localeCompare(b);
    }
    var PALETTE = ['#0072b2', '#d55e00', '#009e73', '#cc79a7', '#e69f00', '#56b4e9', '#7b3294', '#8c564b'];

    function values(metadata, field) {
        var supplied = metadata && metadata[field];
        var item = definition(field);
        if (item && item.bands) {
            if (typeof supplied !== 'number' || !Number.isFinite(supplied) || supplied < 0) return [UNKNOWN];
            return [item.bands.find(function (band) { return supplied < band.max; }).label];
        }
        var labels = Array.isArray(supplied) ? supplied.filter(function (label) {
            return typeof label === 'string' && label.trim();
        }) : [];
        labels = Array.from(new Set(labels.map(function (label) { return label.trim(); }))).sort(function (a, b) { return a.localeCompare(b); });
        return labels.length ? labels : [UNKNOWN];
    }

    function matches(metadata, filters) {
        return FIELDS.every(function (field) {
            var selected = filters && filters[field] || [];
            return !selected.length || values(metadata, field).some(function (value) {
                return selected.indexOf(value) !== -1;
            });
        });
    }

    function options(models, field) {
        var counts = new Map();
        (models || []).forEach(function (model) {
            values(model.metadata, field).forEach(function (label) {
                counts.set(label, (counts.get(label) || 0) + 1);
            });
        });
        return Array.from(counts, function (item) {
            return {value: item[0], label: item[0] === UNKNOWN ? 'Not documented' : item[0], count: item[1]};
        }).sort(function (a, b) {
            return compareLabels(a.value, b.value, field);
        });
    }

    function sanitizeFilters(filters, models) {
        var result = {};
        FIELDS.forEach(function (field) {
            var allowed = new Set(options(models, field).map(function (option) { return option.value; }));
            result[field] = Array.from(new Set(Array.isArray(filters && filters[field]) ? filters[field] : []))
                .filter(function (value) { return allowed.has(value); }).sort();
        });
        return result;
    }

    function colorCategories(models, field) {
        if (FIELDS.indexOf(field) === -1) return [];
        var groups = new Map();
        (models || []).forEach(function (model) {
            var labels = values(model.metadata, field);
            var key = JSON.stringify(labels);
            if (!groups.has(key)) groups.set(key, {key: key, values: labels,
                label: labels[0] === UNKNOWN ? 'Not documented' : labels.join(' + ')});
        });
        var categories = Array.from(groups.values()).sort(function (a, b) {
            return compareLabels(a.values[0], b.values[0], field) || a.label.localeCompare(b.label);
        });
        var index = 0;
        return categories.map(function (category) {
            var color;
            if (category.values[0] === UNKNOWN) color = '#8b9299';
            else {
                color = PALETTE[index] || 'hsl(' + Math.round((index * 137.508) % 360) + ', 65%, 42%)';
                index++;
            }
            return Object.assign({}, category, {color: color});
        });
    }

    function groupPoints(points, field, categories) {
        if (FIELDS.indexOf(field) === -1) return [];
        var byKey = new Map((categories || []).map(function (category) { return [category.key, category]; }));
        var groups = new Map();
        (points || []).forEach(function (point) {
            var key = JSON.stringify(values(point.metadata, field));
            var category = byKey.get(key);
            if (!groups.has(key)) groups.set(key, Object.assign({}, category || {
                key: key, values: values(point.metadata, field), label: 'Not documented', color: '#8b9299'
            }, {points: []}));
            groups.get(key).points.push(point);
        });
        return Array.from(groups.values()).sort(function (a, b) {
            return compareLabels(a.values[0], b.values[0], field) || a.label.localeCompare(b.label);
        });
    }

    function initializeControls(browserRoot) {
        var document = browserRoot.document;
        var dashboard = browserRoot.CompareDashboard;
        if (!document || !dashboard) return;
        var models = browserRoot.compare_dashboard_data.models;
        var container = document.getElementById('compare-metadata-filters');
        var picker = document.getElementById('compare-metadata-add');
        var color = document.getElementById('compare-color-by');
        if (!container) return;
        var panels = new Map();
        var inputs = [];
        var defaults = ['architecture', 'training_data'];
        var currentState = dashboard.getState();
        container.textContent = '';

        function optionElement(value, label) {
            var option = document.createElement('option');
            option.value = value;
            option.textContent = label;
            return option;
        }

        function refreshPicker() {
            if (!picker) return;
            Array.from(picker.options).forEach(function (option) {
                if (option.value) option.disabled = panels.has(option.value);
            });
            picker.value = '';
        }

        function updatePanels(state) {
            inputs.forEach(function (input) {
                input.checked = state.metadataFilters[input.dataset.field].indexOf(input.value) !== -1;
            });
            panels.forEach(function (panel, field) {
                var selected = state.metadataFilters[field].length;
                panel.count.textContent = selected ? selected + ' selected' : 'All';
                panel.details.classList.toggle('has-selection', !!selected);
            });
        }

        function addPanel(field, open) {
            if (panels.has(field)) return;
            var item = definition(field);
            if (!item) return;
            var details = document.createElement('details');
            details.className = 'compare-metadata-filter';
            details.dataset.field = field;
            details.open = !!open;
            var summary = document.createElement('summary');
            summary.appendChild(document.createTextNode(item.label));
            var count = document.createElement('span');
            count.id = 'compare-filter-count-' + field;
            summary.appendChild(count);
            if (defaults.indexOf(field) === -1) {
                var remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'delete is-small compare-metadata-remove';
                remove.setAttribute('aria-label', 'Remove ' + item.label + ' filter');
                remove.addEventListener('click', function (event) {
                    event.preventDefault(); event.stopPropagation();
                    inputs = inputs.filter(function (input) { return input.dataset.field !== field; });
                    panels.delete(field); details.remove(); refreshPicker();
                    dashboard.setMetadataFilter(field, []);
                });
                summary.appendChild(remove);
            }
            details.appendChild(summary);
            var body = document.createElement('div');
            body.className = 'compare-metadata-filter-body';
            var searchLabel = document.createElement('label');
            searchLabel.className = 'is-sr-only';
            searchLabel.htmlFor = 'compare-filter-search-' + field;
            searchLabel.textContent = 'Search ' + item.label.toLowerCase();
            var search = document.createElement('input');
            search.id = searchLabel.htmlFor;
            search.className = 'input is-small'; search.type = 'search';
            search.placeholder = searchLabel.textContent;
            var list = document.createElement('div');
            list.id = 'compare-filter-' + field;
            list.className = 'compare-metadata-options';
            list.setAttribute('role', 'group');
            list.setAttribute('aria-label', item.label + ' filters');
            options(models, field).forEach(function (option) {
                var label = document.createElement('label');
                label.className = 'compare-metadata-option';
                var input = document.createElement('input');
                input.type = 'checkbox'; input.value = option.value; input.dataset.field = field;
                var text = document.createElement('span'); text.textContent = option.label;
                var number = document.createElement('span');
                number.className = 'compare-metadata-option-count'; number.textContent = String(option.count);
                label.appendChild(input); label.appendChild(text); label.appendChild(number);
                list.appendChild(label); inputs.push(input);
                input.addEventListener('change', function () {
                    dashboard.setMetadataFilter(field, inputs.filter(function (input) {
                        return input.dataset.field === field && input.checked;
                    }).map(function (input) { return input.value; }));
                });
            });
            search.addEventListener('input', function () {
                var query = search.value.trim().toLowerCase();
                Array.from(list.children).forEach(function (label) {
                    label.hidden = !!query && label.textContent.toLowerCase().indexOf(query) === -1;
                });
            });
            body.appendChild(searchLabel); body.appendChild(search); body.appendChild(list);
            if (item.bands) {
                var help = document.createElement('p'); help.className = 'help';
                help.textContent = field === 'parameter_count'
                    ? 'M = million; B = billion parameters. Approximate counts keep their reported value.'
                    : 'Reported field of view in visual degrees.';
                body.appendChild(help);
            }
            details.appendChild(body); container.appendChild(details);
            panels.set(field, {details: details, count: count});
            updatePanels(dashboard.getState()); refreshPicker();
        }

        if (picker) {
            picker.textContent = ''; picker.appendChild(optionElement('', 'Add filter…'));
        }
        if (color) {
            color.textContent = ''; color.appendChild(optionElement('none', 'Default'));
        }
        var pickerGroups = new Map(), colorGroups = new Map();
        FIELD_DEFINITIONS.forEach(function (item) {
            [[picker, pickerGroups], [color, colorGroups]].forEach(function (target) {
                if (!target[0]) return;
                if (!target[1].has(item.group)) {
                    var group = document.createElement('optgroup'); group.label = item.group;
                    target[0].appendChild(group); target[1].set(item.group, group);
                }
                target[1].get(item.group).appendChild(optionElement(item.key, item.label));
            });
        });
        defaults.forEach(function (field) { addPanel(field, false); });
        FIELDS.forEach(function (field) {
            if (currentState.metadataFilters[field].length) addPanel(field, false);
        });
        if (picker) picker.addEventListener('change', function () { addPanel(picker.value, true); });
        var clear = document.getElementById('compare-metadata-clear');
        if (clear) clear.addEventListener('click', function () { dashboard.clearMetadataFilters(); });
        if (color) color.addEventListener('change', function () { dashboard.setColorBy(color.value); });
        dashboard.subscribe(function (resolved, state) {
            updatePanels(state);
            if (color) color.value = state.colorBy;
            if (clear) clear.disabled = !FIELDS.some(function (field) { return state.metadataFilters[field].length; });
            var summary = document.getElementById('compare-metadata-summary');
            if (summary) summary.textContent = resolved.rows.length + ' models in the benchmark cohort';
        });
    }

    function renderLegend(container, groups) {
        if (!container) return;
        var document = container.ownerDocument;
        container.textContent = '';
        container.hidden = !groups.length;
        if (!groups.length) return;
        var summary = document.createElement('summary');
        summary.textContent = 'Color legend (' + groups.length + ' groups)';
        container.appendChild(summary);
        var list = document.createElement('div');
        list.className = 'compare-color-legend-items';
        groups.forEach(function (group) {
            var item = document.createElement('span');
            item.className = 'compare-color-legend-item';
            var swatch = document.createElement('span');
            swatch.className = 'compare-color-swatch';
            swatch.style.backgroundColor = group.color;
            swatch.setAttribute('aria-hidden', 'true');
            item.appendChild(swatch);
            item.appendChild(document.createTextNode(group.label + ' (' + group.points.length + ')'));
            list.appendChild(item);
        });
        container.appendChild(list);
    }

    return {UNKNOWN: UNKNOWN, FIELDS: FIELDS, FIELD_DEFINITIONS: FIELD_DEFINITIONS, values: values, matches: matches,
        options: options, sanitizeFilters: sanitizeFilters, colorCategories: colorCategories,
        groupPoints: groupPoints, initializeControls: initializeControls, renderLegend: renderLegend};
}));
