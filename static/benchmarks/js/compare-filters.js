(function (root) {
    'use strict';
    function initialize() {
        var document = root.document;
        var container = document.getElementById('compare-metadata-filters');
        if (!container || !root.CompareDashboard || container.dataset.initialized) return;
        container.dataset.initialized = 'true';
        var core = root.CompareDashboardCore;
        var fields = core.metadataFields.map(function (entry) { return [entry.field, entry.label]; });
        var controls = {};

        function selectedValues(field) {
            return controls[field].boxes.filter(function (box) { return box.checked; })
                .map(function (box) { return box.value; });
        }
        function describe(field) {
            var values = selectedValues(field);
            controls[field].value.textContent = !values.length ? 'All'
                : values.length === 1 ? values[0] : values.length + ' selected';
            controls[field].details.classList.toggle('is-active', values.length > 0);
        }
        function closeAll(except) {
            Object.keys(controls).forEach(function (field) {
                if (controls[field].details !== except) controls[field].details.open = false;
            });
        }
        function apply() {
            var filters = {};
            Object.keys(controls).forEach(function (field) {
                var values = selectedValues(field);
                if (values.length) filters[field] = values;
            });
            root.CompareDashboard.setMetadataFilters(filters);
        }

        fields.forEach(function (field) {
            var details = document.createElement('details');
            details.className = 'compare-metadata-filter';
            var summary = document.createElement('summary');
            summary.appendChild(document.createTextNode(field[1] + ': '));
            var value = document.createElement('span');
            value.textContent = 'All';
            summary.appendChild(value);
            var menu = document.createElement('div');
            menu.className = 'compare-metadata-filter-menu';
            menu.setAttribute('role', 'group');
            menu.setAttribute('aria-label', field[1]);
            var values = Array.from(new Set(root.compare_dashboard_data.models.flatMap(function (model) {
                return field[0] === 'training_data'
                    ? core.trainingDataCategories(model.training_data)
                    : [core.metadataFilterValue(model, field[0])];
            }))).filter(function (value) { return value !== 'Unknown'; }).sort();
            var boxes = values.map(function (optionValue) {
                var label = document.createElement('label');
                var box = document.createElement('input');
                box.type = 'checkbox';
                box.value = optionValue;
                box.addEventListener('change', apply);
                label.appendChild(box);
                label.appendChild(document.createTextNode(' ' + optionValue));
                menu.appendChild(label);
                return box;
            });
            if (!boxes.length) menu.textContent = 'No documented values';
            details.addEventListener('toggle', function () { if (details.open) closeAll(details); });
            details.appendChild(summary);
            details.appendChild(menu);
            container.appendChild(details);
            controls[field[0]] = {details: details, value: value, boxes: boxes};
        });

        var clear = document.createElement('button');
        clear.type = 'button';
        clear.className = 'button is-small is-text compare-metadata-filter-clear';
        clear.textContent = 'Clear';
        clear.addEventListener('click', function () { root.CompareDashboard.setMetadataFilters({}); });
        container.appendChild(clear);

        document.addEventListener('click', function (event) {
            if (!container.contains(event.target)) closeAll(null);
        });
        document.addEventListener('keydown', function (event) {
            if (event.key !== 'Escape') return;
            Object.keys(controls).forEach(function (field) {
                var details = controls[field].details;
                if (details.open && details.contains(document.activeElement)) details.querySelector('summary').focus();
            });
            closeAll(null);
        });

        root.CompareDashboard.subscribe(function (_resolved, state) {
            var active = false;
            Object.keys(controls).forEach(function (field) {
                var selected = state.metadataFilters[field] || [];
                controls[field].boxes.forEach(function (box) { box.checked = selected.indexOf(box.value) >= 0; });
                describe(field);
                active = active || selected.length > 0;
            });
            clear.hidden = !active;
        });
    }
    root.document.addEventListener('compare-dashboard:ready', initialize);
    initialize();
}(window));
