(function (root, factory) {
    'use strict';

    var core = factory();
    if (typeof module === 'object' && module.exports) {
        module.exports = core;
    }
    root.CompareDashboardCore = core;

    function setLoadState(error) {
        if (!root.document) return;
        var loading = root.document.getElementById('compare-dashboard-loading');
        var failure = root.document.getElementById('compare-dashboard-load-error');
        if (loading) loading.style.display = error ? 'none' : '';
        if (failure) failure.style.display = error ? '' : 'none';
    }

    function initialize(payload) {
        if (!payload || root.CompareDashboard) return;
        root.compare_dashboard_data = payload;
        // Start with the benchmark pair that compare.js would select, so that the
        // first cohort already has it and init needs no second notify.
        root.CompareDashboard = core.createDashboard(payload, root, {
            comparisonBenchmarkIds: core.initialComparisonBenchmarkIds(
                payload, root.document, root.location && root.location.search
            )
        });
        core.initializeDashboardUi(root);
        setLoadState(null);
        var loading = root.document && root.document.getElementById('compare-dashboard-loading');
        if (loading) loading.style.display = 'none';
        if (root.document && typeof root.CustomEvent === 'function') {
            root.document.dispatchEvent(new root.CustomEvent(
                'compare-dashboard:ready',
                {detail: {dashboard: root.CompareDashboard, payload: payload}}
            ));
        }
    }

    function load() {
        if (!root.document) return;
        if (root.compare_dashboard_data) {
            initialize(root.compare_dashboard_data);
            return;
        }
        if (!root.compare_dashboard_data_url || typeof root.fetch !== 'function') {
            setLoadState(new Error('Compare dashboard data URL is unavailable'));
            return;
        }
        setLoadState(null);
        // The page head can start the same request early (compare.html); use it once.
        var early = root.compare_dashboard_request;
        root.compare_dashboard_request = null;
        var request = early && typeof early.then === 'function'
            ? early
            : root.fetch(root.compare_dashboard_data_url, {
                credentials: 'same-origin',
                headers: {'Accept': 'application/json'}
            });
        request.then(function (response) {
            if (!response.ok) throw new Error('Compare dashboard request failed: ' + response.status);
            return response.json();
        }).then(initialize).catch(function (error) {
            setLoadState(error);
            if (root.console && typeof root.console.error === 'function') {
                root.console.error('Unable to load comparison data', error);
            }
        });
    }

    if (root.document) {
        core.populateColorSelects(root.document);
        load();
    }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    // Semantic signatures deliberately ignore prose length and documentation qualifiers.
    // Dataset aliases and distinct training additions determine family and shade.
    function trainingDataSignature(description) {
        var text = String(description || '').toLowerCase();
        if (!text.trim() || /^(unknown|n\/a|none|not documented)$/.test(text.trim())) {
            return {family: 'Unknown', extensions: 0};
        }
        var datasets = [
            ['ImageNet-21K', /imagenet[\s_-]*(?:21k|22k|21,?000|22,?000)/],
            ['ImageNet', /imagenet|ilsvrc/],
            ['Instagram', /instagram|ig[\s_-]*940m/],
            ['JFT', /\bjft(?:[\s_-]*\d+[mb]?)?\b/],
            ['LAION', /laion/], ['WebImageText', /webimagetext|web image text|\bwit[\s_-]*400m/],
            ['THINGS', /\bthings(?:[\s_-]*eeg2)?\b/],
            ['COCO', /\bcoco\b/], ['CIFAR', /cifar/],
            ['Places', /places(?:365)?/], ['OpenImages', /open[\s_-]*images/]
        ];
        var found = datasets.filter(function (entry) { return entry[1].test(text); })
            .map(function (entry) { return entry[0]; });
        // The larger ImageNet label already implies the ImageNet family.
        if (found.indexOf('ImageNet-21K') >= 0) found = found.filter(function (name) { return name !== 'ImageNet'; });
        var additions = [
            /adversarial|advprop|robustness[ -]library/,
            /stylized|stylised/, /noisy[ -]student/, /cutmix/, /augmix/,
            /(?:\bsam\b|sharpness.aware)/, /human.*eeg|eeg.*human/,
            /distill/, /pseudo[ -]label/,
            /imagenet[ -]*(?:c|a|r|sketch)\b/
        ].filter(function (pattern) { return pattern.test(text); }).length;
        if (!found.length) {
            // Conservative fallback: merge formatting aliases, never guess an unknown dataset.
            return {family: text.split(/[;(]/)[0].trim().replace(/[\s_-]+/g, ' '), extensions: additions};
        }
        return {family: found[0], extensions: found.length - 1 + additions};
    }

    function trainingDataCategories(description) {
        var text = String(description || '');
        // Protect numeric commas, then split training stages and dataset lists.
        var parts = text.replace(/(\d),(?=\d{3}\b)/g, '$1')
            .split(/\+|,|;|->|→|\bfine[ -]?tun(?:e|ing)\b\s*:?/i);
        var known = ['ImageNet', 'ImageNet-21K', 'Instagram', 'JFT', 'LAION',
            'WebImageText', 'THINGS', 'COCO', 'CIFAR', 'Places', 'OpenImages'];
        var families = parts.map(trainingDataSignature).map(function (signature) { return signature.family; })
            .filter(function (family) { return known.indexOf(family) >= 0; });
        return families.length ? Array.from(new Set(families)) : [trainingDataSignature(text).family];
    }

    function metadataValue(row, field) {
        var value = row[field];
        if (value === null || value === undefined || String(value).trim() === '') return 'Unknown';
        if (field === 'parameter_count') {
            var count = Number(value);
            if (!Number.isFinite(count) || count <= 0) return 'Unknown';
            return count < 10000000 ? '<10M' : count < 100000000 ? '10M–100M' : count < 1000000000 ? '100M–1B' : '≥1B';
        }
        return String(value).trim();
    }

    function metadataFilterValue(row, field) {
        var value = metadataValue(row, field);
        return field === 'training_data' ? trainingDataCategories(value).join(' + ') : value;
    }

    // resolveCohort parses the same score timestamps on every call (the stability
    // series calls it once per snapshot date), so keep each string's result.
    var parsedTimestamps = new Map();
    function parseTimestamp(value) {
        if (!value) return null;
        if (typeof value === 'string' && parsedTimestamps.has(value)) return parsedTimestamps.get(value);
        var timestamp = new Date(value).getTime();
        var parsed = Number.isFinite(timestamp) ? timestamp : null;
        if (typeof value === 'string') parsedTimestamps.set(value, parsed);
        return parsed;
    }

    function endOfUtcDay(value) {
        if (!value) return null;
        var dateOnly = String(value).slice(0, 10);
        var timestamp = new Date(dateOnly + 'T23:59:59.999Z').getTime();
        return Number.isFinite(timestamp) ? timestamp : null;
    }

    function dateToUtcDay(value) {
        if (!value) return null;
        var dateOnly = String(value).slice(0, 10);
        var timestamp = new Date(dateOnly + 'T00:00:00.000Z').getTime();
        return Number.isFinite(timestamp) ? Math.floor(timestamp / 86400000) : null;
    }

    function utcDayToDate(value) {
        var day = Number(value);
        if (!Number.isFinite(day)) return '';
        return new Date(day * 86400000).toISOString().slice(0, 10);
    }

    function numericScore(value) {
        if (value === null || value === undefined || value === '') return null;
        if (typeof value === 'string' && value.trim().toLowerCase() === 'x') return null;
        var number = Number(value);
        return Number.isFinite(number) ? number : null;
    }

    function defaultComparisonBenchmarkTypes(domain) {
        var normalizedDomain = String(domain || '').trim();
        if (!normalizedDomain) return [];
        return ['neural_' + normalizedDomain, 'behavior_' + normalizedDomain];
    }

    function activeVersionAt(benchmark, cutoffMs) {
        var versions = (benchmark.versions || []).slice().sort(function (a, b) {
            return Number(b.version) - Number(a.version);
        });
        if (!versions.length) return null;
        var starts = versions.map(function (version) {
            return parseTimestamp(version.valid_from);
        }).filter(function (timestamp) {
            return timestamp !== null;
        });
        var firstStart = starts.length ? Math.min.apply(null, starts) : null;
        if (firstStart !== null && cutoffMs < firstStart) return null;
        return versions[0];
    }

    function benchmarkDepth(benchmark, benchmarkById) {
        var depth = 0;
        var current = benchmark;
        var visited = {};
        while (current && current.parent_id && !visited[current.id]) {
            visited[current.id] = true;
            depth += 1;
            current = benchmarkById[current.parent_id];
        }
        return depth;
    }

    function median(values) {
        if (!values.length) return null;
        var sorted = values.slice().sort(function (a, b) { return a - b; });
        var middle = Math.floor(sorted.length / 2);
        if (sorted.length % 2) return sorted[middle];
        return (sorted[middle - 1] + sorted[middle]) / 2;
    }

    // The single list of model metadata fields. The metadata filters, both
    // "Color by" controls and the CSV exports read it, so a field added here
    // (and sent by the server payload) shows in all of them.
    var METADATA_FIELDS = [
        {field: 'architecture_family', colorValue: 'architecture', label: 'Architecture'},
        {field: 'parameter_count', colorValue: 'parameter_count', label: 'Parameter count'},
        {field: 'supervision', colorValue: 'supervision', label: 'Supervision'},
        {field: 'training_data', colorValue: 'training_data', label: 'Training data'},
        {field: 'recurrent', colorValue: 'recurrent', label: 'Recurrent'}
    ];

    function metadataFieldNames() {
        return METADATA_FIELDS.map(function (entry) { return entry.field; });
    }

    function populateColorSelects(document) {
        if (typeof document.querySelectorAll !== 'function') return;
        Array.prototype.forEach.call(document.querySelectorAll('select[data-compare-color-by]'), function (select) {
            METADATA_FIELDS.map(function (entry) { return [entry.colorValue, entry.label]; })
                .concat([['none', 'None']]).forEach(function (entry) {
                    var option = document.createElement('option');
                    option.value = entry[0];
                    option.textContent = entry[1];
                    select.appendChild(option);
                });
        });
    }

    // Values in one field are alternatives; a row must match every filtered field.
    function matchesMetadataFilters(row, filters) {
        return Object.keys(filters || {}).every(function (field) {
            var selected = [].concat(filters[field] || []).filter(Boolean);
            if (!selected.length) return true;
            var values = field === 'training_data'
                ? trainingDataCategories(row.training_data)
                : [metadataFilterValue(row, field)];
            return values.some(function (value) { return selected.indexOf(value) >= 0; });
        });
    }

    // Model filter: ids are the state, names are only for display. Include keeps
    // the chosen models, exclude drops them; no ids means all models.
    function normalizeModelFilter(filter) {
        filter = filter || {};
        var seen = {};
        var ids = [].concat(filter.ids || []).map(String).filter(function (id) {
            if (!id || seen[id]) return false;
            seen[id] = true;
            return true;
        });
        return {mode: filter.mode === 'exclude' ? 'exclude' : 'include', ids: ids};
    }

    function filterRowsByModels(rows, filter) {
        var normalized = normalizeModelFilter(filter);
        if (!normalized.ids.length) return rows || [];
        var chosen = {};
        normalized.ids.forEach(function (id) { chosen[id] = true; });
        var keep = normalized.mode === 'include';
        return (rows || []).filter(function (row) {
            return !!chosen[String(row.model_id)] === keep;
        });
    }

    // Model ids in the address: '.'-separated (no percent encoding). Past
    // MODEL_URL_MAX_CHARS the address does not keep the list; the page does.
    var MODEL_URL_MAX_CHARS = 2000;

    function encodeModelFilter(filter) {
        var normalized = normalizeModelFilter(filter);
        var value = normalized.ids.join('.');
        if (!value) return {models: null, mode: null, overflow: false};
        if (value.length > MODEL_URL_MAX_CHARS) return {models: null, mode: null, overflow: true};
        return {models: value, mode: normalized.mode === 'exclude' ? 'exclude' : null, overflow: false};
    }

    function decodeModelFilter(models, mode) {
        var ids = String(models || '').split(/[.,]/).map(function (id) { return id.trim(); })
            .filter(function (id) { return /^\d+$/.test(id); });
        return normalizeModelFilter({mode: mode, ids: ids});
    }

    function filterRowsByCompleteness(rows, minimumCompleteness) {
        var minimum = Math.max(0, Math.min(100, Number(minimumCompleteness) || 0));
        return (rows || []).filter(function (row) {
            return Number(row.completeness) >= minimum;
        });
    }

    function topRankedModelIds(rows, limit) {
        var maximum = Math.max(0, Number(limit) || 0);
        return (rows || []).filter(function (row) {
            var rank = Number(row.rank);
            return Number.isFinite(rank) && rank > 0;
        }).sort(function (left, right) {
            return Number(left.rank) - Number(right.rank) ||
                String(left.model).localeCompare(String(right.model)) ||
                String(left.model_id).localeCompare(String(right.model_id));
        }).slice(0, maximum).map(function (row) {
            return row.model_id;
        });
    }

    function completenessLeavesForSelection(
        benchmarks,
        benchmarkById,
        childrenById,
        activeBenchmarkIds,
        comparisonBenchmarkIds
    ) {
        var selectedIds = Array.isArray(comparisonBenchmarkIds)
            ? comparisonBenchmarkIds.filter(function (benchmarkId) { return !!benchmarkId; })
            : [];
        if (!selectedIds.length) {
            return benchmarks.filter(function (benchmark) {
                return benchmark.is_leaf && !benchmark.is_engineering && activeBenchmarkIds[benchmark.id];
            });
        }

        var selectedLeafIds = {};
        function addActiveLeaves(benchmarkId, visited) {
            var benchmark = benchmarkById[benchmarkId];
            if (!benchmark || !activeBenchmarkIds[benchmarkId] || visited[benchmarkId]) return;
            visited[benchmarkId] = true;
            if (benchmark.is_leaf) {
                if (!benchmark.is_engineering) selectedLeafIds[benchmarkId] = true;
                return;
            }
            (childrenById[benchmarkId] || []).forEach(function (childId) {
                addActiveLeaves(childId, visited);
            });
        }
        selectedIds.forEach(function (benchmarkId) {
            addActiveLeaves(benchmarkId, {});
        });
        return benchmarks.filter(function (benchmark) {
            return !!selectedLeafIds[benchmark.id];
        });
    }

    function resolveCohort(payload, state) {
        var steps = resolveCohortSteps(payload, state);
        var step = steps.next();
        while (!step.done) step = steps.next();
        return step.value;
    }

    // The models that one step of resolveCohortSteps adds to the cohort.
    var MODELS_PER_STEP = 25;

    // resolveCohort as steps: the generator yields after each block of models and before the
    // ranking, and returns the resolved cohort. A caller can spread one cohort over several
    // tasks (the stability series does); resolveCohort runs all steps at once.
    function* resolveCohortSteps(payload, state) {
        payload = payload || {benchmarks: [], models: []};
        state = state || {};
        var cutoffMs = endOfUtcDay(state.asOfDate);
        if (cutoffMs === null) {
            cutoffMs = Number(payload.datetime_range && payload.datetime_range.max_unix) * 1000;
        }
        var minimumCompleteness = Math.max(0, Math.min(100, Number(state.minimumCompleteness) || 0));
        var benchmarks = payload.benchmarks || [];
        var benchmarkById = {};
        var childrenById = {};
        benchmarks.forEach(function (benchmark) {
            benchmarkById[benchmark.id] = benchmark;
            childrenById[benchmark.id] = [];
        });
        benchmarks.forEach(function (benchmark) {
            if (benchmark.parent_id && childrenById[benchmark.parent_id]) {
                childrenById[benchmark.parent_id].push(benchmark.id);
            }
        });

        var activeVersionById = {};
        var activeBenchmarkIds = {};
        benchmarks.forEach(function (benchmark) {
            if (!benchmark.is_leaf) return;
            var version = activeVersionAt(benchmark, cutoffMs);
            if (!version) return;
            activeVersionById[benchmark.id] = version;
            activeBenchmarkIds[benchmark.id] = true;
        });

        var parentsByDepth = benchmarks.filter(function (benchmark) {
            return !benchmark.is_leaf;
        }).sort(function (a, b) {
            return benchmarkDepth(b, benchmarkById) - benchmarkDepth(a, benchmarkById);
        });
        parentsByDepth.forEach(function (benchmark) {
            var hasActiveChild = (childrenById[benchmark.id] || []).some(function (childId) {
                return !!activeBenchmarkIds[childId];
            });
            if (hasActiveChild) activeBenchmarkIds[benchmark.id] = true;
        });

        var completenessLeaves = completenessLeavesForSelection(
            benchmarks,
            benchmarkById,
            childrenById,
            activeBenchmarkIds,
            state.comparisonBenchmarkIds
        );

        var availableRows = [];
        var addModel = function (model) {
            var submittedAt = parseTimestamp(model.submission_timestamp);
            if (submittedAt !== null && submittedAt > cutoffMs) return;

            var row = {
                model_id: model.id,
                architecture_family: model.architecture_family || null,
                architecture_source: model.architecture_source || null,
                model: model.name,
                rank: model.rank,
                submission_timestamp: model.submission_timestamp
            };
            METADATA_FIELDS.forEach(function (entry) {
                if (!(entry.field in row)) row[entry.field] = model[entry.field];
            });

            benchmarks.forEach(function (benchmark) {
                if (!benchmark.is_leaf || !activeBenchmarkIds[benchmark.id]) return;
                var activeVersion = activeVersionById[benchmark.id];
                var versions = (model.scores && model.scores[benchmark.type_id]) || [];
                var score = null;
                for (var i = 0; i < versions.length; i++) {
                    if (Number(versions[i].version) === Number(activeVersion.version)) {
                        score = versions[i];
                        break;
                    }
                }

                var value = score ? numericScore(score.value) : null;
                var scoredVersions = versions.filter(function (versionScore) {
                    return numericScore(versionScore.value) !== null;
                });
                var hasUnknownTimestamp = scoredVersions.some(function (versionScore) {
                    return parseTimestamp(versionScore.timestamp) === null;
                });
                var scoreTimestamps = scoredVersions.map(function (versionScore) {
                    return parseTimestamp(versionScore.timestamp);
                }).filter(function (timestamp) {
                    return timestamp !== null;
                });
                var recordedAt = hasUnknownTimestamp || !scoreTimestamps.length
                    ? null
                    : Math.min.apply(null, scoreTimestamps);
                if (recordedAt !== null && recordedAt > cutoffMs) value = null;

                row[benchmark.id + '-score'] = value === null ? '' : value;
                row[benchmark.id + '-error'] = score ? score.error : null;
                row[benchmark.id + '-is_complete'] = value === null ? 0 : 1;
                row[benchmark.id + '-active_version'] = activeVersion.version;
            });

            parentsByDepth.forEach(function (benchmark) {
                if (!activeBenchmarkIds[benchmark.id]) return;
                var activeChildren = (childrenById[benchmark.id] || []).filter(function (childId) {
                    return !!activeBenchmarkIds[childId];
                });
                var values = activeChildren.map(function (childId) {
                    return numericScore(row[childId + '-score']);
                });
                var hasValidValue = values.some(function (value) { return value !== null; });
                if (!hasValidValue || !activeChildren.length) {
                    row[benchmark.id + '-score'] = '';
                    row[benchmark.id + '-error'] = null;
                    row[benchmark.id + '-is_complete'] = 0;
                    return;
                }
                var total = values.reduce(function (sum, value) {
                    return sum + (value === null ? 0 : value);
                }, 0);
                row[benchmark.id + '-score'] = total / activeChildren.length;
                row[benchmark.id + '-error'] = null;
                row[benchmark.id + '-is_complete'] = 1;
            });

            var completed = completenessLeaves.reduce(function (count, benchmark) {
                var value = numericScore(row[benchmark.id + '-score']);
                return count + (value !== null && value > 0 ? 1 : 0);
            }, 0);
            row.completeness = completenessLeaves.length
                ? Math.round((completed / completenessLeaves.length) * 1000) / 10
                : 0;
            availableRows.push(row);
        };
        var models = payload.models || [];
        for (var modelIndex = 0; modelIndex < models.length; modelIndex++) {
            if (modelIndex && modelIndex % MODELS_PER_STEP === 0) yield;
            addModel(models[modelIndex]);
        }
        yield;

        var cohortMetadataRows = availableRows.filter(function (row) {
            return matchesMetadataFilters(row, state.metadataFilters);
        });
        // The model filter narrows the set that the other filters produce.
        var metadataRows = filterRowsByModels(cohortMetadataRows, state.modelFilter);
        var rows = filterRowsByCompleteness(metadataRows, minimumCompleteness);
        var cohortCount = metadataRows === cohortMetadataRows ? rows.length
            : filterRowsByCompleteness(cohortMetadataRows, minimumCompleteness).length;
        var aggregateBenchmark = benchmarks.find(function (benchmark) {
            return benchmark.type_id === 'average_' + payload.domain;
        });
        if (aggregateBenchmark) {
            var rankable = rows.slice().sort(function (left, right) {
                var leftScore = numericScore(left[aggregateBenchmark.id + '-score']);
                var rightScore = numericScore(right[aggregateBenchmark.id + '-score']);
                if (leftScore === null && rightScore === null) return String(left.model).localeCompare(String(right.model));
                if (leftScore === null) return 1;
                if (rightScore === null) return -1;
                return rightScore - leftScore || String(left.model).localeCompare(String(right.model));
            });
            var lastScore = null;
            var lastRank = 0;
            rankable.forEach(function (row, index) {
                var score = numericScore(row[aggregateBenchmark.id + '-score']);
                if (score === null) {
                    row.rank = null;
                } else if (lastScore !== null && score === lastScore) {
                    row.rank = lastRank;
                } else {
                    row.rank = index + 1;
                    lastRank = row.rank;
                    lastScore = score;
                }
            });
        }
        var eligibleIds = {};
        rows.forEach(function (row) { eligibleIds[String(row.model_id)] = true; });

        return {
            cutoffMs: cutoffMs,
            minimumCompleteness: minimumCompleteness,
            rows: rows,
            cohortCount: cohortCount,
            availableRows: availableRows,
            metadataRows: metadataRows,
            eligibleIds: eligibleIds,
            activeBenchmarkIds: activeBenchmarkIds,
            activeVersionById: activeVersionById,
            benchmarkById: benchmarkById,
            completenessBenchmarkIds: completenessLeaves.map(function (benchmark) { return benchmark.id; }),
            completenessBenchmarkCount: completenessLeaves.length,
            activeLeafCount: Object.keys(activeVersionById).length,
            medianCompleteness: median(rows.map(function (row) { return row.completeness; }))
        };
    }

    function dateFromUnix(seconds) {
        if (!seconds) return '';
        return new Date(Number(seconds) * 1000).toISOString().slice(0, 10);
    }

    function clampDate(dateValue, minimum, maximum) {
        if (!dateValue) return maximum;
        return dateValue < minimum ? minimum : (dateValue > maximum ? maximum : dateValue);
    }

    function uniqueBenchmarkIds(requested) {
        var seen = {};
        return (requested || []).filter(function (benchmarkId) {
            if (!benchmarkId || seen[benchmarkId]) return false;
            seen[benchmarkId] = true;
            return true;
        });
    }

    function benchmarkIdByTypeId(payload, typeId) {
        var benchmarks = (payload && payload.benchmarks) || [];
        for (var i = 0; i < benchmarks.length; i++) {
            if (benchmarks[i].type_id === typeId) return benchmarks[i].id;
        }
        return null;
    }

    // The same choice as compare.js makes after init: the benchmark_x/benchmark_y
    // parameters or the domain defaults, as an option value or a benchmark type.
    // It sets the two selects, which the stability plot reads, and returns their values.
    function initialComparisonBenchmarkIds(payload, document, search) {
        var first = document && document.getElementById ? document.getElementById('xlabel') : null;
        var second = document && document.getElementById ? document.getElementById('ylabel') : null;
        if (!first || !second || typeof URLSearchParams !== 'function') return [];
        var params = new URLSearchParams(search || '');
        var defaults = defaultComparisonBenchmarkTypes(payload && payload.domain);
        function choose(select, requested) {
            if (!requested) return;
            var hasOption = Array.prototype.some.call(select.options || [], function (option) {
                return option.value === requested;
            });
            var benchmarkId = hasOption ? requested : benchmarkIdByTypeId(payload, requested);
            if (benchmarkId) select.value = benchmarkId;
        }
        choose(first, params.get('benchmark_x') || defaults[0]);
        choose(second, params.get('benchmark_y') || defaults[1]);
        return uniqueBenchmarkIds([first.value, second.value]);
    }

    // Runs render() for a panel only when the panel is in or near the viewport.
    // While it is hidden (another tab) or far off screen, request() only marks the
    // work as due; the work runs when the panel comes near the viewport, before
    // printing, or at once with flush() (expand and export call it). Without
    // IntersectionObserver, request() runs at once, as before.
    function createVisibilityGate(element, render, browserRoot, options) {
        browserRoot = browserRoot || {};
        options = options || {};
        var Observer = browserRoot.IntersectionObserver;
        var visible = !element || typeof Observer !== 'function';
        var due = false;
        function run() {
            due = false;
            render();
        }
        if (!visible) {
            var observer = new Observer(function (entries) {
                var entry = entries[entries.length - 1];
                visible = !!(entry && entry.isIntersecting);
                if (visible && due) run();
            }, {rootMargin: options.rootMargin || '400px 0px'});
            observer.observe(element);
        }
        if (typeof browserRoot.addEventListener === 'function') {
            browserRoot.addEventListener('beforeprint', function () {
                if (due) run();
            });
        }
        return {
            request: function () {
                if (visible) run();
                else due = true;
            },
            flush: function () {
                if (!due) return false;
                run();
                return true;
            },
            markDone: function () { due = false; },
            isDue: function () { return due; },
            isVisible: function () { return visible; }
        };
    }

    function createDashboard(payload, browserRoot, options) {
        var range = payload.datetime_range || {};
        var minimumDate = String(range.min || dateFromUnix(range.min_unix)).slice(0, 10);
        var maximumDate = String(range.max || dateFromUnix(range.max_unix)).slice(0, 10);
        var params = new browserRoot.URLSearchParams(browserRoot.location.search);
        var state = {
            asOfDate: clampDate(params.get('as_of'), minimumDate, maximumDate),
            minimumCompleteness: 0,
            metadataFilters: {},
            modelFilter: decodeModelFilter(params.get('models'), params.get('model_mode')),
            comparisonBenchmarkIds: uniqueBenchmarkIds(options && options.comparisonBenchmarkIds)
        };
        var modelUrlOverflow = false;
        var resetCount = 0;
        var resolved = resolveCohort(payload, state);
        // The Compare Models tab reads this; the model filter does not apply to it.
        // It never had the comparison pair: keep it without the pair.
        var latestResolved = state.asOfDate === maximumDate && state.minimumCompleteness === 0 &&
            !state.modelFilter.ids.length
            ? (state.comparisonBenchmarkIds.length
                ? resolveCohort(payload, Object.assign({}, state, {comparisonBenchmarkIds: []}))
                : resolved)
            : resolveCohort(payload, {
                asOfDate: maximumDate,
                minimumCompleteness: 0
            });
        var subscribers = [];

        function updateUrl() {
            var current = new browserRoot.URL(browserRoot.location.href);
            if (state.asOfDate === maximumDate) current.searchParams.delete('as_of');
            else current.searchParams.set('as_of', state.asOfDate);
            current.searchParams.delete('min_complete');
            var encoded = encodeModelFilter(state.modelFilter);
            modelUrlOverflow = encoded.overflow;
            ['models', 'model_mode'].forEach(function (key) {
                var value = encoded[key === 'models' ? 'models' : 'mode'];
                if (value) current.searchParams.set(key, value);
                else current.searchParams.delete(key);
            });
            browserRoot.history.replaceState({}, '', current.pathname + current.search + current.hash);
        }

        function notify() {
            resolved = resolveCohort(payload, state);
            browserRoot.comparison_data = resolved.rows;
            updateUrl();
            subscribers.slice().forEach(function (subscriber) {
                subscriber(resolved, getState());
            });
            if (browserRoot.document && typeof browserRoot.CustomEvent === 'function') {
                browserRoot.document.dispatchEvent(new browserRoot.CustomEvent(
                    'compare-dashboard:change',
                    {detail: {resolved: resolved, state: getState()}}
                ));
            }
        }

        function getState() {
            return {
                asOfDate: state.asOfDate,
                minimumCompleteness: state.minimumCompleteness,
                metadataFilters: Object.assign({}, state.metadataFilters),
                modelFilter: normalizeModelFilter(state.modelFilter),
                modelUrlOverflow: modelUrlOverflow,
                resetCount: resetCount,
                comparisonBenchmarkIds: state.comparisonBenchmarkIds.slice(),
                cutoffMs: resolved.cutoffMs
            };
        }

        var api = {
            getState: getState,
            getResolved: function () { return resolved; },
            getComparisonData: function () { return resolved.rows; },
            getLatestComparisonData: function () { return latestResolved.rows; },
            getTopRankedModelIds: function (limit) {
                return topRankedModelIds(latestResolved.rows, limit);
            },
            getAvailableData: function () { return resolved.availableRows; },
            getEligibleModels: function () {
                return resolved.rows.map(function (row) {
                    return {id: row.model_id, name: row.model, completeness: row.completeness};
                });
            },
            getRow: function (modelId) {
                var wanted = String(modelId);
                for (var i = 0; i < resolved.rows.length; i++) {
                    if (String(resolved.rows[i].model_id) === wanted) return resolved.rows[i];
                }
                return null;
            },
            getLatestRow: function (modelId) {
                var wanted = String(modelId);
                for (var i = 0; i < latestResolved.rows.length; i++) {
                    if (String(latestResolved.rows[i].model_id) === wanted) return latestResolved.rows[i];
                }
                return null;
            },
            isBenchmarkActive: function (benchmarkId) {
                return !!resolved.activeBenchmarkIds[benchmarkId];
            },
            getBenchmarkTypeId: function (benchmarkId) {
                var benchmark = resolved.benchmarkById[benchmarkId];
                return benchmark ? benchmark.type_id : null;
            },
            getBenchmarkIdByTypeId: function (typeId) {
                var benchmarkIds = Object.keys(resolved.benchmarkById);
                for (var i = 0; i < benchmarkIds.length; i++) {
                    var benchmark = resolved.benchmarkById[benchmarkIds[i]];
                    if (benchmark.type_id === typeId) return benchmark.id;
                }
                return null;
            },
            isLeafBenchmark: function (benchmarkId) {
                var benchmark = resolved.benchmarkById[benchmarkId];
                return !!(benchmark && benchmark.is_leaf);
            },
            getActiveVersion: function (benchmarkId) {
                var version = resolved.activeVersionById[benchmarkId];
                return version ? version.version : null;
            },
            setMetadataFilters: function (filters) {
                state.metadataFilters = {};
                Object.keys(filters || {}).forEach(function (field) {
                    var values = [].concat(filters[field] || []).map(String).filter(Boolean);
                    if (metadataFieldNames().indexOf(field) >= 0 && values.length) {
                        state.metadataFilters[field] = values;
                    }
                });
                notify();
            },
            setAsOfDate: function (dateValue) {
                var next = clampDate(String(dateValue || '').slice(0, 10), minimumDate, maximumDate);
                if (next === state.asOfDate) return;
                state.asOfDate = next;
                notify();
            },
            setMinimumCompleteness: function (value) {
                var next = Math.max(0, Math.min(100, Number(value) || 0));
                if (next === state.minimumCompleteness) return;
                state.minimumCompleteness = next;
                notify();
            },
            setComparisonBenchmarks: function (firstBenchmarkId, secondBenchmarkId) {
                var requested = Array.isArray(firstBenchmarkId)
                    ? firstBenchmarkId
                    : [firstBenchmarkId, secondBenchmarkId];
                var next = uniqueBenchmarkIds(requested);
                var unchanged = next.length === state.comparisonBenchmarkIds.length && next.every(function (benchmarkId, index) {
                    return benchmarkId === state.comparisonBenchmarkIds[index];
                });
                if (unchanged) return;
                state.comparisonBenchmarkIds = next;
                notify();
            },
            setModelFilter: function (filter) {
                var next = normalizeModelFilter(filter);
                var current = state.modelFilter;
                if (next.mode === current.mode && next.ids.join('.') === current.ids.join('.')) return;
                state.modelFilter = next;
                notify();
            },
            reset: function () {
                state.metadataFilters = {};
                state.modelFilter = normalizeModelFilter(null);
                resetCount += 1;
                state.asOfDate = maximumDate;
                state.minimumCompleteness = 0;
                notify();
            },
            subscribe: function (subscriber) {
                subscribers.push(subscriber);
                subscriber(resolved, getState());
                return function () {
                    subscribers = subscribers.filter(function (item) { return item !== subscriber; });
                };
            },
            setUrlParam: function (key, value) {
                var current = new browserRoot.URL(browserRoot.location.href);
                if (value === null || value === undefined || value === '') current.searchParams.delete(key);
                else current.searchParams.set(key, String(value));
                browserRoot.history.replaceState({}, '', current.pathname + current.search + current.hash);
            },
            getUrlParam: function (key) { return params.get(key); },
            minimumDate: minimumDate,
            maximumDate: maximumDate
        };

        browserRoot.comparison_data = resolved.rows;
        updateUrl();
        return api;
    }

    function renderHistogram(container, rows) {
        if (!container) return;
        var bins = [
            {label: '0-24%', min: 0, max: 25},
            {label: '25-49%', min: 25, max: 50},
            {label: '50-74%', min: 50, max: 75},
            {label: '75-99%', min: 75, max: 100},
            {label: '100%', min: 100, max: 101}
        ];
        var counts = bins.map(function (bin) {
            return rows.filter(function (row) {
                return row.completeness >= bin.min && row.completeness < bin.max;
            }).length;
        });
        var maximum = Math.max.apply(null, counts.concat([1]));
        container.innerHTML = bins.map(function (bin, index) {
            var width = Math.round((counts[index] / maximum) * 100);
            return '<div class="compare-completeness-bin">' +
                '<span class="compare-completeness-label">' + bin.label + '</span>' +
                '<span class="compare-completeness-track"><span style="width:' + width + '%"></span></span>' +
                '<span class="compare-completeness-count">' + counts[index] + '</span>' +
                '</div>';
        }).join('');
    }

    function initializeDashboardUi(browserRoot) {
        var dashboard = browserRoot.CompareDashboard;
        var document = browserRoot.document;
        if (!dashboard || !document.getElementById('compare-dashboard')) return;

        var waybackRange = document.getElementById('compare-wayback-range');
        var waybackValue = document.getElementById('compare-wayback-value');
        var waybackMinLabel = document.getElementById('compare-wayback-min-label');
        var completenessRange = document.getElementById('compare-completeness-range');
        var completenessNumber = document.getElementById('compare-completeness-number');
        var resetButton = document.getElementById('compare-dashboard-reset');

        var minimumDay = dateToUtcDay(dashboard.minimumDate);
        var maximumDay = dateToUtcDay(dashboard.maximumDate);
        function renderWaybackValue(day) {
            var date = utcDayToDate(day);
            if (waybackValue) waybackValue.textContent = date;
            if (waybackRange) waybackRange.setAttribute('aria-valuetext', date);
            return date;
        }
        var waybackTimer = null;
        if (waybackRange && minimumDay !== null && maximumDay !== null) {
            waybackRange.min = String(minimumDay);
            waybackRange.max = String(maximumDay);
            waybackRange.step = '1';
            waybackRange.addEventListener('input', function () {
                renderWaybackValue(waybackRange.value);
                clearTimeout(waybackTimer);
                waybackTimer = setTimeout(function () {
                    dashboard.setAsOfDate(utcDayToDate(waybackRange.value));
                }, 120);
            });
            waybackRange.addEventListener('change', function () {
                clearTimeout(waybackTimer);
                dashboard.setAsOfDate(renderWaybackValue(waybackRange.value));
            });
        }
        if (waybackMinLabel) waybackMinLabel.textContent = dashboard.minimumDate;
        var completenessTimer = null;
        if (completenessRange) completenessRange.addEventListener('input', function () {
            if (completenessNumber) completenessNumber.value = completenessRange.value;
            clearTimeout(completenessTimer);
            completenessTimer = setTimeout(function () {
                dashboard.setMinimumCompleteness(completenessRange.value);
            }, 120);
        });
        if (completenessRange) completenessRange.addEventListener('change', function () {
            clearTimeout(completenessTimer);
            dashboard.setMinimumCompleteness(completenessRange.value);
        });
        if (completenessNumber) completenessNumber.addEventListener('change', function () {
            clearTimeout(completenessTimer);
            dashboard.setMinimumCompleteness(completenessNumber.value);
        });
        if (resetButton) resetButton.addEventListener('click', function () { dashboard.reset(); });

        dashboard.subscribe(function (resolved, state) {
            if (waybackRange) waybackRange.value = String(dateToUtcDay(state.asOfDate));
            renderWaybackValue(dateToUtcDay(state.asOfDate));
            if (completenessRange) completenessRange.value = state.minimumCompleteness;
            if (completenessNumber) completenessNumber.value = state.minimumCompleteness;
            var modelCount = document.getElementById('compare-kpi-models');
            var benchmarkCount = document.getElementById('compare-kpi-benchmarks');
            var dateValue = document.getElementById('compare-kpi-date');
            var medianValue = document.getElementById('compare-kpi-median');
            if (modelCount) modelCount.textContent = String(resolved.rows.length);
            if (benchmarkCount) benchmarkCount.textContent = String(resolved.completenessBenchmarkCount);
            if (dateValue) dateValue.textContent = state.asOfDate;
            if (medianValue) {
                medianValue.textContent = resolved.medianCompleteness === null
                    ? 'Not available'
                    : resolved.medianCompleteness.toFixed(1) + '%';
            }

            renderHistogram(
                document.getElementById('compare-completeness-histogram'),
                resolved.metadataRows
            );

            var empty = document.getElementById('compare-dashboard-empty');
            if (empty) empty.style.display = resolved.rows.length ? 'none' : '';
        });
    }

    return {
        metadataFields: METADATA_FIELDS,
        metadataFieldNames: metadataFieldNames,
        populateColorSelects: populateColorSelects,
        metadataValue: metadataValue,
        metadataFilterValue: metadataFilterValue,
        trainingDataSignature: trainingDataSignature,
        trainingDataCategories: trainingDataCategories,
        activeVersionAt: activeVersionAt,
        completenessLeavesForSelection: completenessLeavesForSelection,
        dateToUtcDay: dateToUtcDay,
        defaultComparisonBenchmarkTypes: defaultComparisonBenchmarkTypes,
        endOfUtcDay: endOfUtcDay,
        filterRowsByCompleteness: filterRowsByCompleteness,
        filterRowsByModels: filterRowsByModels,
        normalizeModelFilter: normalizeModelFilter,
        encodeModelFilter: encodeModelFilter,
        decodeModelFilter: decodeModelFilter,
        modelUrlMaxChars: MODEL_URL_MAX_CHARS,
        topRankedModelIds: topRankedModelIds,
        numericScore: numericScore,
        parseTimestamp: parseTimestamp,
        resolveCohort: resolveCohort,
        resolveCohortSteps: resolveCohortSteps,
        createDashboard: createDashboard,
        createVisibilityGate: createVisibilityGate,
        initialComparisonBenchmarkIds: initialComparisonBenchmarkIds,
        initializeDashboardUi: initializeDashboardUi,
        utcDayToDate: utcDayToDate
    };
}));
