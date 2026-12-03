(function (root) {
    'use strict';
    function initialize() {
        var container = root.document.getElementById('compare-metadata-filters');
        if (!container || !root.CompareDashboard || container.dataset.initialized) return;
        container.dataset.initialized = 'true';
        var fields = [
            ['architecture_family', 'Architecture'], ['parameter_count', 'Parameter count'],
            ['supervision', 'Supervision'], ['training_data', 'Training data']
        ];
        var controls = {};
        fields.forEach(function (field) {
            var wrapper = root.document.createElement('div');
            wrapper.className = 'field';
            var label = root.document.createElement('label');
            label.className = 'label';
            label.htmlFor = 'compare-filter-' + field[0];
            label.textContent = field[1];
            var select = root.document.createElement('select');
            select.id = label.htmlFor;
            var selectWrapper = root.document.createElement('div');
            selectWrapper.className = 'select is-fullwidth';
            var values = Array.from(new Set(root.compare_dashboard_data.models.flatMap(function (model) {
                return field[0] === 'training_data'
                    ? root.CompareDashboardCore.trainingDataCategories(model.training_data)
                    : [root.CompareDashboardCore.metadataFilterValue(model, field[0])];
            }))).filter(function (value) { return value !== 'Unknown'; }).sort();
            [['', 'All']].concat(values.map(function (value) { return [value, value]; })).forEach(function (entry) {
                var option = root.document.createElement('option');
                option.value = entry[0];
                option.textContent = entry[1];
                select.appendChild(option);
            });
            controls[field[0]] = select;
            select.addEventListener('change', function () {
                var filters = {};
                Object.keys(controls).forEach(function (key) { if (controls[key].value) filters[key] = controls[key].value; });
                root.CompareDashboard.setMetadataFilters(filters);
            });
            wrapper.appendChild(label);
            selectWrapper.appendChild(select);
            wrapper.appendChild(selectWrapper);
            container.appendChild(wrapper);
        });
        root.CompareDashboard.subscribe(function (_resolved, state) {
            Object.keys(controls).forEach(function (key) {
                controls[key].value = state.metadataFilters[key] || '';
            });
        });
    }
    root.document.addEventListener('compare-dashboard:ready', initialize);
    initialize();
}(window));
