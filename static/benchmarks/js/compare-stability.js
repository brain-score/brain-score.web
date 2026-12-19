(function (root, factory) {
    'use strict';

    var dashboardCore = root.CompareDashboardCore;
    var correlationCore = root.CompareCorrelationCore;
    var sampleSize = root.CompareSampleSize;
    if (typeof module === 'object' && module.exports) {
        dashboardCore = require('./compare-dashboard.js');
        correlationCore = require('./compare-correlation.js');
        sampleSize = require('./compare-sample-size.js');
    }
    var core = factory(dashboardCore, function () {
        return correlationCore || root.CompareCorrelationCore;
    }, function () {
        return sampleSize || root.CompareSampleSize;
    });
    if (typeof module === 'object' && module.exports) module.exports = core;
    root.CompareStabilityCore = core;
    var initialized = false;

    function initialize() {
        if (initialized || !root.document || !root.CompareDashboard || !root.compare_dashboard_data) return;
        if (!root.document.getElementById('benchmark-correlation-stability-panel')) return;
        initialized = true;
        root.CompareStability = core.createStabilityPlot(
            root.compare_dashboard_data,
            root.CompareDashboard,
            root.document
        );
    }

    if (root.document) {
        root.document.addEventListener('compare-dashboard:ready', initialize);
        if (root.document.readyState === 'loading') {
            root.document.addEventListener('DOMContentLoaded', initialize);
        } else {
            initialize();
        }
    }
}(typeof globalThis !== 'undefined' ? globalThis : this, function (dashboardCore, getCorrelationCore, getSampleSize) {
    'use strict';

    function stabilitySnapshotDates(minimumDate, maximumDate) {
        var minimum = new Date(String(minimumDate).slice(0, 10) + 'T00:00:00.000Z');
        var maximum = new Date(String(maximumDate).slice(0, 10) + 'T00:00:00.000Z');
        if (!Number.isFinite(minimum.getTime()) || !Number.isFinite(maximum.getTime()) || minimum > maximum) {
            return [];
        }
        var dates = [];
        var recentStart = new Date(Date.UTC(
            maximum.getUTCFullYear(),
            maximum.getUTCMonth() - 11,
            1
        ));
        var cursor = new Date(Date.UTC(minimum.getUTCFullYear(), minimum.getUTCMonth() + 1, 0));
        while (cursor <= maximum) {
            var isRecent = cursor >= recentStart;
            var isQuarterEnd = [2, 5, 8, 11].indexOf(cursor.getUTCMonth()) !== -1;
            if (isRecent || isQuarterEnd) dates.push(cursor.toISOString().slice(0, 10));
            cursor = new Date(Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 2, 0));
        }
        var maximumValue = maximum.toISOString().slice(0, 10);
        if (!dates.length || dates[dates.length - 1] !== maximumValue) dates.push(maximumValue);
        return dates;
    }

    function pairedCorrelation(rows, firstBenchmarkId, secondBenchmarkId) {
        var correlationCore = getCorrelationCore();
        if (!correlationCore) return {r: null, n: 0};
        var left = [];
        var right = [];
        (rows || []).forEach(function (row) {
            var first = correlationCore.validMatrixScore(row[firstBenchmarkId + '-score']);
            var second = correlationCore.validMatrixScore(row[secondBenchmarkId + '-score']);
            if (first === null || second === null) return;
            if (row[firstBenchmarkId + '-is_complete'] != 1 || row[secondBenchmarkId + '-is_complete'] != 1) return;
            left.push(first);
            right.push(second);
        });
        // Same hard minimum as the scatter: two paired models always give r = +-1.
        return correlationCore.pearsonCorrelation(left, right, getSampleSize().thresholds.correlation.hard);
    }

    function buildStabilitySeries(payload, options) {
        options = options || {};
        var dates = options.dates || stabilitySnapshotDates(
            payload.datetime_range.min || new Date(Number(payload.datetime_range.min_unix) * 1000).toISOString(),
            payload.datetime_range.max || new Date(Number(payload.datetime_range.max_unix) * 1000).toISOString()
        );
        return dates.map(function (date) {
            return stabilityPoint(payload, options, date);
        });
    }

    function stabilityPoint(payload, options, date) {
        var resolved = dashboardCore.resolveCohort(payload, stabilityState(options, date));
        return stabilityPointFrom(resolved, options, date);
    }

    function stabilityState(options, date) {
        return {
            asOfDate: date,
            metadataFilters: options.metadataFilters || {},
            modelFilter: options.modelFilter,
            minimumCompleteness: options.minimumCompleteness || 0,
            comparisonBenchmarkIds: [options.firstBenchmarkId, options.secondBenchmarkId]
        };
    }

    function stabilityPointFrom(resolved, options, date) {
        var correlation = pairedCorrelation(
            resolved.rows,
            options.firstBenchmarkId,
            options.secondBenchmarkId
        );
        return {date: date, r: correlation.r, n: correlation.n};
    }

    // The most time that one task of the incremental series spends: below the 50 ms of a long
    // task also on a slow CPU, since a step (one block of models) is a few milliseconds.
    var SLICE_MS = 20;

    // A compare-dashboard.js without resolveCohortSteps: the whole cohort as one step.
    function wholeCohort(payload, state) {
        var done = false;
        return {next: function () {
            if (done) throw new Error('The cohort is already resolved.');
            done = true;
            return {done: true, value: dashboardCore.resolveCohort(payload, state)};
        }};
    }

    function nowMs() {
        return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    }

    function buildStabilitySeriesIncrementally(payload, options, schedule, isCancelled) {
        options = options || {};
        var dates = options.dates || stabilitySnapshotDates(
            payload.datetime_range.min || new Date(Number(payload.datetime_range.min_unix) * 1000).toISOString(),
            payload.datetime_range.max || new Date(Number(payload.datetime_range.max_unix) * 1000).toISOString()
        );
        schedule = schedule || function (callback) { setTimeout(callback, 0); };
        isCancelled = isCancelled || function () { return false; };
        return new Promise(function (resolve, reject) {
            var series = [];
            var index = 0;
            var steps = null;

            // One task: steps of resolveCohortSteps (the same code as resolveCohort) until the
            // slice or the idle period ends; a snapshot can continue in the next task.
            function next(deadline) {
                var started = nowMs();
                var idle = deadline && typeof deadline.timeRemaining === 'function' && !deadline.didTimeout;
                function hasTime() {
                    var left = SLICE_MS - (nowMs() - started);
                    return idle ? Math.min(left, deadline.timeRemaining()) > 1 : left > 0;
                }
                do {
                    if (isCancelled()) {
                        resolve(null);
                        return;
                    }
                    try {
                        if (!steps) steps = dashboardCore.resolveCohortSteps
                            ? dashboardCore.resolveCohortSteps(payload, stabilityState(options, dates[index]))
                            : wholeCohort(payload, stabilityState(options, dates[index]));
                        var step = steps.next();
                        if (step.done) {
                            series.push(stabilityPointFrom(step.value, options, dates[index]));
                            steps = null;
                            index += 1;
                        }
                    } catch (error) {
                        reject(error);
                        return;
                    }
                    if (index >= dates.length) {
                        resolve(series);
                        return;
                    }
                } while (hasTime());
                schedule(next);
            }

            if (!dates.length) resolve(series);
            else schedule(next);
        });
    }

    function escapeCsv(value) {
        var text = String(value === null || value === undefined ? '' : value);
        return /[",\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    }

    function stabilityToCsv(series, options) {
        options = options || {};
        var rows = [[
            'date', 'pearson_r', 'paired_models', 'horizontal_benchmark',
            'vertical_benchmark', 'minimum_completedness_percent'
        ]];
        (series || []).forEach(function (point) {
            rows.push([
                point.date,
                point.r === null ? '' : point.r,
                point.n,
                options.firstLabel || '',
                options.secondLabel || '',
                options.minimumCompleteness || 0
            ]);
        });
        return rows.map(function (row) { return row.map(escapeCsv).join(','); }).join('\n');
    }

    function compactDateTicks(dates) {
        if (!dates.length) return [];
        var indexes = dates.length < 3
            ? dates.map(function (_date, index) { return index; })
            : [0, Math.floor((dates.length - 1) / 2), dates.length - 1];
        return indexes.filter(function (index, position) {
            return indexes.indexOf(index) === position;
        }).map(function (index) {
            return {
                value: dates[index],
                label: dates[index].slice(0, 7)
            };
        });
    }

    /** A site path with one leading slash, or an https URL; anything else gets no link. */
    function isSafeLink(link) {
        if (typeof link !== 'string' || !link) return false;
        if (/[\\\s\x00-\x1f\x7f]/.test(link)) return false;
        if (link.charAt(0) === '/') return link.charAt(1) !== '/';
        return /^https:\/\/[^\/?#@]+(?:[\/?#]|$)/.test(link);
    }

    function escapeHoverText(text) {
        return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    /**
     * Recorded version changes (benchmark_changes.yaml) of the two selected benchmarks and
     * the leaves under them, grouped by the date the new version became valid. Only dates
     * inside the plotted snapshot range are kept.
     */
    function versionChangeMarkers(payload, benchmarkIds, dates) {
        if (!dates || !dates.length) return [];
        var first = String(dates[0]).slice(0, 10);
        var last = String(dates[dates.length - 1]).slice(0, 10);
        var benchmarks = (payload && payload.benchmarks) || [];
        var byId = {};
        benchmarks.forEach(function (benchmark) { byId[benchmark.id] = benchmark; });
        var wanted = {};
        (benchmarkIds || []).forEach(function (id) { if (id) wanted[id] = true; });
        function selected(benchmark) {
            var seen = {};
            for (var current = benchmark; current && !seen[current.id]; current = byId[current.parent_id]) {
                if (wanted[current.id]) return true;
                seen[current.id] = true;
            }
            return false;
        }
        var groups = {};
        benchmarks.forEach(function (benchmark) {
            if (!benchmark.is_leaf || !selected(benchmark)) return;
            (benchmark.versions || []).forEach(function (version) {
                var change = version.change;
                if (!change) return;
                var date = String(version.valid_from || change.date || '').slice(0, 10);
                if (!date || date < first || date > last) return;
                (groups[date] = groups[date] || []).push({
                    benchmark: benchmark.label || benchmark.id,
                    version: version.version,
                    summary: change.summary,
                    link: isSafeLink(change.link) ? change.link : ''
                });
            });
        });
        return Object.keys(groups).sort().map(function (date) {
            return {date: date, changes: groups[date]};
        });
    }

    function versionMarkerText(marker) {
        return marker.changes.map(function (change) {
            return 'Benchmark version change: ' + change.benchmark + ', version ' + change.version +
                ' (' + marker.date + '): ' + change.summary;
        }).join('\n');
    }

    /**
     * The info button and popup of the panel: the recorded version changes of the markers
     * (date, version, reason, benchmark, Details link). No marker: no button. Text nodes and
     * safe links only.
     */
    function renderVersionPopup(document, button, popup, markers) {
        if (!button || !popup) return;
        while (popup.firstChild) popup.removeChild(popup.firstChild);
        var has = !!(markers && markers.length);
        button.hidden = !has;
        if (!has) {
            popup.hidden = true;
            button.setAttribute('aria-expanded', 'false');
            return;
        }
        var head = document.createElement('strong');
        head.textContent = 'Benchmark version changes in this chart';
        popup.appendChild(head);
        var list = document.createElement('ul');
        markers.forEach(function (marker) {
            marker.changes.forEach(function (change) {
                var item = document.createElement('li');
                item.appendChild(document.createTextNode(
                    marker.date + ', ' + change.benchmark + ', version ' + change.version + ': ' + change.summary));
                if (change.link) {
                    var link = document.createElement('a');
                    link.href = change.link;
                    link.textContent = 'Details';
                    link.setAttribute('aria-label', 'Details on version ' + change.version + ' of ' + change.benchmark);
                    item.appendChild(document.createTextNode(' '));
                    item.appendChild(link);
                }
                list.appendChild(item);
            });
        });
        popup.appendChild(list);
    }

    /** Open and close the popup: the button toggles it, Escape closes it and focus returns to the button. */
    function wireVersionPopup(document, button, popup) {
        if (!button || !popup) return;
        function setOpen(open) {
            popup.hidden = !open;
            button.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (open) popup.focus();
        }
        button.addEventListener('click', function (event) {
            event.preventDefault();
            setOpen(popup.hidden);
        });
        function onKeydown(event) {
            if (event.key !== 'Escape' || popup.hidden) return;
            event.stopPropagation();  // the expanded panel also closes on Escape
            setOpen(false);
            button.focus();
        }
        button.addEventListener('keydown', onKeydown);
        popup.addEventListener('keydown', onKeydown);
    }

    function buildPlotlyStability(series, options) {
        options = options || {};
        var compact = !!options.compact;
        var dates = series.map(function (point) { return point.date; });
        var counts = series.map(function (point) { return point.n; });
        var correlations = series.map(function (point) { return point.r; });
        var compactTicks = compactDateTicks(dates);
        return {
            data: [
                {
                    x: dates,
                    y: counts,
                    type: 'bar',
                    name: 'Paired models',
                    yaxis: 'y2',
                    marker: {color: 'rgba(97, 112, 105, 0.18)'},
                    hovertemplate: '%{x}<br>Paired models: %{y}<extra></extra>'
                },
                {
                    x: dates,
                    y: correlations,
                    customdata: counts,
                    type: 'scatter',
                    mode: 'lines+markers',
                    name: 'Pearson r',
                    connectgaps: false,
                    line: {color: '#078930', width: 2},
                    marker: {color: '#078930', size: 6},
                    hovertemplate: '%{x}<br>Pearson r: %{y:.3f}<br>Paired models: %{customdata}<extra></extra>'
                }
            ].concat((options.versionMarkers || []).length ? [{
                x: options.versionMarkers.map(function (marker) { return marker.date; }),
                y: options.versionMarkers.map(function () { return 1; }),
                text: options.versionMarkers.map(function (marker) {
                    return escapeHoverText(versionMarkerText(marker)).replace(/\n/g, '<br>') +
                        '<br>The i button above the chart lists the reasons with links.';
                }),
                type: 'scatter',
                mode: 'markers',
                name: 'Benchmark version change',
                showlegend: false,
                marker: {symbol: 'diamond', size: 9, color: '#ffffff', line: {color: '#26342d', width: 1.5}},
                hovertemplate: '%{text}<extra></extra>'
            }] : []),
            layout: {
                height: compact ? 230 : (options.expandedHeight || 640),
                margin: compact ? {t: 8, r: 10, b: 30, l: 35} : {t: 45, r: 95, b: 65, l: 80},
                paper_bgcolor: '#ffffff',
                plot_bgcolor: '#ffffff',
                font: {family: "'Open Sans', Arial, sans-serif", color: '#26342d'},
                bargap: 0.08,
                hovermode: compact ? false : 'x unified',
                showlegend: !compact,
                legend: {orientation: 'h', x: 0, y: 1.08},
                xaxis: compact ? {
                    tickmode: 'array',
                    tickvals: compactTicks.map(function (tick) { return tick.value; }),
                    ticktext: compactTicks.map(function (tick) { return tick.label; }),
                    tickfont: {size: 9},
                    fixedrange: true,
                    gridcolor: '#edf1ee'
                } : {
                    title: 'Wayback date',
                    gridcolor: '#edf1ee'
                },
                yaxis: {
                    title: compact ? '' : {text: 'Pearson r', standoff: 10},
                    range: [-1.05, 1.05],
                    tickmode: compact ? 'array' : 'auto',
                    tickvals: compact ? [-1, 0, 1] : undefined,
                    tickfont: compact ? {size: 9} : undefined,
                    fixedrange: compact,
                    automargin: !compact,
                    zerolinecolor: '#cfd8d2',
                    gridcolor: '#edf1ee'
                },
                yaxis2: {
                    title: compact ? '' : {text: 'Paired models', standoff: 10},
                    overlaying: 'y',
                    side: 'right',
                    rangemode: 'tozero',
                    showgrid: false,
                    showticklabels: !compact,
                    automargin: !compact,
                    fixedrange: compact
                },
                shapes: options.currentDate ? [{
                    type: 'line',
                    x0: options.currentDate,
                    x1: options.currentDate,
                    y0: 0,
                    y1: 1,
                    xref: 'x',
                    yref: 'paper',
                    line: {color: '#26342d', width: 1, dash: 'dot'}
                }] : [],
                images: !compact && options.logoUrl ? [{
                    source: options.logoUrl,
                    xref: 'paper',
                    yref: 'paper',
                    x: 1,
                    y: 0,
                    sizex: 0.16,
                    sizey: 0.10,
                    xanchor: 'right',
                    yanchor: 'bottom',
                    layer: 'above'
                }] : []
            },
            config: {
                responsive: true,
                displaylogo: false,
                displayModeBar: !compact,
                staticPlot: compact,
                scrollZoom: !compact,
                modeBarButtonsToRemove: ['lasso2d', 'select2d'],
                toImageButtonOptions: {
                    format: 'svg',
                    filename: 'brain-score-benchmark-correlation-stability'
                }
            }
        };
    }

    function downloadText(document, contents, filename, mimeType) {
        var browserRoot = document.defaultView || {};
        var blob = new browserRoot.Blob([contents], {type: mimeType});
        var url = browserRoot.URL.createObjectURL(blob);
        var link = document.createElement('a');
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        browserRoot.URL.revokeObjectURL(url);
    }

    function createStabilityPlot(payload, dashboard, document) {
        var container = document.getElementById('benchmark-correlation-stability');
        var empty = document.getElementById('benchmark-correlation-stability-empty');
        var downloadSvg = document.getElementById('benchmark-stability-download-svg');
        var downloadCsv = document.getElementById('benchmark-stability-download-csv');
        var expandButton = document.getElementById('benchmark-stability-expand');
        var panel = document.getElementById('benchmark-correlation-stability-panel');
        var versionButton = document.getElementById('benchmark-stability-version-button');
        var versionPopup = document.getElementById('benchmark-stability-version-popup');
        wireVersionPopup(document, versionButton, versionPopup);
        var browserRoot = document.defaultView || {};
        var plotly = browserRoot.Plotly;
        var latestSeries = [];
        var latestOptions = {};
        var seriesKey = null;
        var buildingKey = null;
        var buildGeneration = 0;
        var currentBuild = Promise.resolve();  // settles when the newest build is drawn or replaced
        var latestState = null;
        var latestSelection = null;
        var expanded = false;
        var sampleSize = getSampleSize();

        function selection() {
            var first = document.getElementById('xlabel');
            var second = document.getElementById('ylabel');
            return {
                firstBenchmarkId: first ? first.value : null,
                secondBenchmarkId: second ? second.value : null,
                firstLabel: first && first.options[first.selectedIndex] ? first.options[first.selectedIndex].text : '',
                secondLabel: second && second.options[second.selectedIndex] ? second.options[second.selectedIndex].text : ''
            };
        }

        // The next slice of the series. A background task still lets input and drawing go first,
        // and unlike an idle callback it does not wait for the end of a frame; each slice keeps
        // to SLICE_MS. Without the Scheduler API: a message task, then the idle callback as before.
        var sliceChannel = null, sliceQueue = [];
        function schedule(callback) {
            var scheduler = browserRoot.scheduler;
            if (scheduler && typeof scheduler.postTask === 'function') {
                scheduler.postTask(function () { callback(); }, {priority: 'background'});
            } else if (typeof browserRoot.MessageChannel === 'function') {
                if (!sliceChannel) {
                    sliceChannel = new browserRoot.MessageChannel();
                    sliceChannel.port1.onmessage = function () { sliceQueue.shift()(); };
                }
                sliceQueue.push(callback);
                sliceChannel.port2.postMessage(null);
            } else if (typeof browserRoot.requestIdleCallback === 'function') {
                browserRoot.requestIdleCallback(callback, {timeout: 100});
            } else if (typeof browserRoot.setTimeout === 'function') {
                browserRoot.setTimeout(callback, 0);
            } else {
                setTimeout(callback, 0);
            }
        }

        function draw() {
            if (!latestState || !latestSelection || !plotly) return;
            latestOptions = {
                firstLabel: latestSelection.firstLabel,
                secondLabel: latestSelection.secondLabel,
                minimumCompleteness: latestState.minimumCompleteness,
                currentDate: latestState.asOfDate,
                logoUrl: browserRoot.logo_url,
                compact: !expanded,
                expandedHeight: Math.max(500, (browserRoot.innerHeight || 800) - 210),
                versionMarkers: versionChangeMarkers(payload, [
                    latestSelection.firstBenchmarkId, latestSelection.secondBenchmarkId
                ], latestSeries.map(function (point) { return point.date; }))
            };
            renderVersionPopup(document, versionButton, versionPopup, latestOptions.versionMarkers);
            var plotted = latestSeries.filter(function (point) { return point.r !== null; });
            var hasCorrelation = plotted.length > 0;
            var largest = Math.max.apply(null, [0].concat(latestSeries.map(function (point) { return point.n; })));
            var selectedCount = dashboard.getResolved ? dashboard.getResolved().rows.length : null;
            var guard = sampleSize.check('correlation', largest, selectedCount);
            if (hasCorrelation) {
                var smallest = Math.min.apply(null, plotted.map(function (point) { return point.n; }));
                guard = sampleSize.check('correlation', smallest);
                if (guard.status === 'caution') {
                    guard.message = 'Caution: some snapshots use only ' + smallest + ' paired models. ' +
                        'Correlations from fewer than ' + guard.soft + ' models are unstable.';
                }
            }
            // With no plotted snapshot the empty message explains it; no caution.
            if (!hasCorrelation && guard.status === 'caution') guard = {status: 'ok', message: ''};
            var blocked = sampleSize.apply(document, container, guard);
            if (empty) empty.style.display = hasCorrelation || blocked ? 'none' : '';
            container.style.display = hasCorrelation ? '' : 'none';
            if (!hasCorrelation) return;

            var plot = buildPlotlyStability(latestSeries, latestOptions);
            return plotly.react(container, plot.data, plot.layout, plot.config).then(function () {
                if (container.__stabilityClickBound || typeof container.on !== 'function') return;
                container.on('plotly_click', function (event) {
                    var point = event && event.points && event.points[0];
                    if (point && point.x) dashboard.setAsOfDate(String(point.x).slice(0, 10));
                });
                container.__stabilityClickBound = true;
            });
        }

        function render(_resolved, state) {
            var selected = selection();
            if (!selected.firstBenchmarkId || !selected.secondBenchmarkId || !plotly) return;
            latestState = state;
            latestSelection = selected;
            var nextKey = [
                selected.firstBenchmarkId,
                selected.secondBenchmarkId,
                state.minimumCompleteness,
                JSON.stringify(state.metadataFilters || {}),
                JSON.stringify(state.modelFilter || {})
            ].join('|');
            if (nextKey === seriesKey) {
                draw();
                return;
            }
            if (nextKey === buildingKey) return;

            buildingKey = nextKey;
            var generation = ++buildGeneration;
            if (downloadSvg) downloadSvg.disabled = true;
            if (downloadCsv) downloadCsv.disabled = true;
            currentBuild = buildStabilitySeriesIncrementally(payload, {
                firstBenchmarkId: selected.firstBenchmarkId,
                secondBenchmarkId: selected.secondBenchmarkId,
                minimumCompleteness: state.minimumCompleteness,
                metadataFilters: state.metadataFilters,
                modelFilter: state.modelFilter
            }, schedule, function () {
                return generation !== buildGeneration;
            }).then(function (series) {
                if (!series || generation !== buildGeneration) return;
                latestSeries = series;
                seriesKey = nextKey;
                buildingKey = null;
                if (downloadSvg) downloadSvg.disabled = false;
                if (downloadCsv) downloadCsv.disabled = false;
                return draw();
            }).catch(function (error) {
                if (generation !== buildGeneration) return;
                buildingKey = null;
                if (browserRoot.console && typeof browserRoot.console.error === 'function') {
                    browserRoot.console.error('Unable to build correlation stability timeline', error);
                }
            });
        }

        // Build the series only while the panel is in or near view; a change while
        // it is off screen builds once, for the newest state, when it comes back.
        var latestArgs = null;
        var gate = dashboardCore && dashboardCore.createVisibilityGate
            ? dashboardCore.createVisibilityGate(panel || container, function () {
                if (latestArgs) render(latestArgs[0], latestArgs[1]);
            }, browserRoot)
            : null;
        dashboard.subscribe(function (nextResolved, state) {
            latestArgs = [nextResolved, state];
            if (gate) gate.request();
            else render(nextResolved, state);
        });
        function setExpanded(nextExpanded) {
            expanded = nextExpanded;
            if (panel) panel.classList.toggle('is-expanded', expanded);
            if (document.body) document.body.classList.toggle('benchmark-stability-expanded', expanded);
            if (expandButton) {
                var expandAction = expanded ? 'Collapse' : 'Expand';
                var expandIcon = expandButton.querySelector('i');
                if (expandIcon) {
                    expandIcon.className = expanded
                        ? 'fa-solid fa-down-left-and-up-right-to-center'
                        : 'fa-solid fa-up-right-and-down-left-from-center';
                }
                expandButton.setAttribute('aria-pressed', expanded ? 'true' : 'false');
                expandButton.setAttribute('aria-label', expandAction);
                expandButton.title = expandAction;
            }
            // Rebuild when changing interaction modes so Plotly re-enables
            // hover immediately after leaving the compact static view.
            if (plotly && container) {
                plotly.purge(container);
                container.__stabilityClickBound = false;
            }
            if (gate) gate.markDone();
            if (dashboard.getState) render(null, dashboard.getState());
        }
        if (expandButton) expandButton.addEventListener('click', function () {
            setExpanded(!expanded);
        });
        document.addEventListener('keydown', function (event) {
            if (expanded && event.key === 'Escape') setExpanded(false);
        });
        // An export of a series that is due or still building: start the build if it is due,
        // wait for the newest build and its draw, then download with the same click.
        function whenSeriesReady() {
            if (gate) gate.flush();
            var build = currentBuild;
            return build.then(function () {
                return currentBuild !== build ? whenSeriesReady() : undefined;
            });
        }
        if (downloadSvg) downloadSvg.addEventListener('click', function () {
            whenSeriesReady().then(function () {
                if (!latestSeries.length || !plotly) return;
                return plotly.downloadImage(container, {
                    format: 'svg',
                    filename: 'brain-score-benchmark-correlation-stability'
                });
            });
        });
        if (downloadCsv) downloadCsv.addEventListener('click', function () {
            whenSeriesReady().then(function () {
                if (!latestSeries.length) return;
                downloadText(
                    document,
                    stabilityToCsv(latestSeries, latestOptions),
                    'brain-score-benchmark-correlation-stability.csv',
                    'text/csv;charset=utf-8'
                );
            });
        });

        return {
            getSeries: function () { return latestSeries.slice(); },
            isExpanded: function () { return expanded; }
        };
    }

    return {
        buildPlotlyStability: buildPlotlyStability,
        buildStabilitySeries: buildStabilitySeries,
        buildStabilitySeriesIncrementally: buildStabilitySeriesIncrementally,
        compactDateTicks: compactDateTicks,
        createStabilityPlot: createStabilityPlot,
        stabilitySnapshotDates: stabilitySnapshotDates,
        pairedCorrelation: pairedCorrelation,
        renderVersionPopup: renderVersionPopup,
        versionChangeMarkers: versionChangeMarkers,
        wireVersionPopup: wireVersionPopup,
        stabilityToCsv: stabilityToCsv
    };
}));
