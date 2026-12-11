(function (root, factory) {
    'use strict';
    var core = factory();
    if (typeof module === 'object' && module.exports) module.exports = core;
    root.CompareEmbeddingCore = core;
    function initialize() {
        var panel = root.document && root.document.getElementById('compare-embedding-panel');
        if (!panel || panel.dataset.initialized || !root.CompareDashboard || !root.CompareCorrelationCore || !root.Plotly) return;
        panel.dataset.initialized = 'true';
        var plotElement = root.document.getElementById('compare-embedding-plot');
        var summary = root.document.getElementById('compare-embedding-summary');
        var color = root.document.getElementById('compare-embedding-color');
        var result, plotTraces;
        var renderer = root.CompareCorrelationCore.createScatterRenderer(root.Plotly, plotElement);
        var info = root.document.getElementById('compare-pca-info');
        var infoPlot = root.document.getElementById('compare-embedding-3d');
        var infoStatus = root.document.getElementById('compare-embedding-3d-status');
        var infoRenderer = null;  // made with the 3D Plotly bundle when the dialog first draws
        var plotly3D = null;
        // The Plotly instance for the 3D plot. When the dialog names a 3D bundle, load it once in a
        // script element and keep it apart: window.Plotly stays the page's bundle for the 2D plots.
        function load3DPlotly() {
            var src = info.dataset.plot3dSrc;
            if (!src) return Promise.resolve(root.Plotly);
            if (!plotly3D) {
                plotly3D = new Promise(function (resolve, reject) {
                    var pagePlotly = root.Plotly;
                    var script = root.document.createElement('script');
                    script.src = src;
                    script.integrity = info.dataset.plot3dIntegrity || '';
                    script.crossOrigin = 'anonymous';
                    script.onload = function () {
                        var loaded = root.Plotly;
                        root.Plotly = pagePlotly;
                        if (loaded && loaded !== pagePlotly) resolve(loaded);
                        else reject(new Error('The 3D plot library did not load.'));
                    };
                    script.onerror = function () {
                        root.Plotly = pagePlotly;
                        script.remove();
                        reject(new Error('Could not load the 3D plot library.'));
                    };
                    root.document.head.appendChild(script);
                }).catch(function (error) {
                    plotly3D = null;  // the next open of the dialog tries again
                    throw error;
                });
            }
            return plotly3D;
        }
        var subset = root.document.getElementById('compare-embedding-subset');
        var analysis = root.document.getElementById('compare-embedding-analysis');
        var analysisStatus = root.document.getElementById('compare-embedding-analysis-status');
        var worker, permutationComplete;
        // The projection runs in a worker when the browser has one (core.createProjector).
        var projector = core.createProjector({
            Worker: root.Worker,
            workerUrl: panel.dataset.projectWorkerUrl,
            coreUrl: panel.dataset.coreUrl && root.URL ? new root.URL(panel.dataset.coreUrl, root.location.href).href : null,
            setTimeout: root.setTimeout.bind(root), clearTimeout: root.clearTimeout.bind(root),
            log: function (message, detail) { root.console.error(message, detail); }
        });
        var projectionReady = null, resolveProjectionReady = null;
        function markProjectionPending() {
            if (!projectionReady) projectionReady = new Promise(function (resolve) { resolveProjectionReady = resolve; });
            summary.textContent = 'Preparing PCA…';
            plotElement.setAttribute('aria-busy', 'true');
        }
        function markProjectionReady() {
            plotElement.removeAttribute('aria-busy');
            if (resolveProjectionReady) resolveProjectionReady();
            projectionReady = resolveProjectionReady = null;
        }
        // The logo of the benchmark scatter; below the data, since PCA points can reach its corner.
        var logoSource = root.logo_url || '/static/benchmarks/img/logo-plot.png';
        function reportError(error) {
            summary.textContent = 'Could not render benchmark space. ' + (error.message || 'See the browser Console for details.');
            root.console.error('PCA plot failed:', error);
        }
        function scatter(points, xLabel, yLabel, height, statsText) {
            var field = color.value === 'architecture' ? 'architecture_family' : color.value;
            var plot = root.CompareCorrelationCore.buildPlotlyBenchmarkScatter(points.map(function (point) {
                return Object.assign({}, point, {metadata_category: root.CompareDashboardCore.metadataValue(point, field)});
            }), {
                xLabel: xLabel, yLabel: yLabel, height: height,
                colorByArchitecture: color.value === 'architecture',
                colorByMetadata: color.value !== 'architecture' && color.value !== 'none',
                metadataField: field, metadataLabel: color.options[color.selectedIndex].text,
                statsText: statsText, logoSource: logoSource, logoLayer: 'below'
            });
            plot.data = plot.data.slice(1);
            return plot;
        }
        var collapsedBaseHeight = null;
        function style() {
            if (!result || result.error) return;
            // Same rule as the benchmark scatter: collapsed, the legend band adds to the figure height.
            var expanded = panel.classList.contains('is-expanded-plot') && root.CompareAnalysisExpandCore;
            var legendBand = color.value !== 'none' ? root.CompareCorrelationCore.scatterLegendBand : 0;
            if (!expanded) collapsedBaseHeight = root.CompareCorrelationCore.responsiveScatterHeight(plotElement.clientWidth);
            var height = expanded
                ? root.CompareAnalysisExpandCore.expandedPlotHeight(root.innerHeight)
                : collapsedBaseHeight + legendBand;
            function label(axis) {
                return 'PC' + (axis + 1) + ' (' + (result.explainedVariance[axis] * 100).toFixed(1) + '%)';
            }
            var plot = scatter(result.points, label(0), label(1), height,
                'PCA · ' + result.points.length + ' models · ' + result.benchmarks.length + ' benchmarks');
            plotTraces = plot.data;
            renderInfo();
            plot.config.modeBarButtons = [
                ['toImage', {
                    name: 'PCA info',
                    icon: {width: 24, height: 24, path: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm0 4a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3zm-1.2 5h2.4v7h-2.4z'},
                    click: function () {
                        info.showModal();
                        renderInfo();
                    }
                }],
                ['zoom2d', 'pan2d'],
                ['zoomIn2d', 'zoomOut2d', 'autoScale2d', 'resetScale2d']
            ];
            plot.config.toImageButtonOptions.filename = 'brain-score-pca';
            return renderer.render(plot).then(function (isCurrent) {
                if (isCurrent && root.CompareAnalysisExpandCore && (!expanded || collapsedBaseHeight !== null)) {
                    root.CompareAnalysisExpandCore.rememberCollapsedPlotSize(plotElement, {
                        height: expanded ? collapsedBaseHeight + legendBand : plot.layout.height, autosize: true});
                }
            }).catch(reportError);
        }
        // Render only after the dialog is visible so Plotly can measure its container.
        function renderInfo() {
            if (!info.open) return;
            if (projectionReady) {
                infoStatus.textContent = 'Preparing PCA…';  // style() draws it when the projection is ready
                return;
            }
            var supports3D = result && !result.error && result.components.length >= 3;
            var status = supports3D ? 'Drag to rotate or scroll to zoom.' :
                (result && (result.error || result.componentWarning)) || 'PC3 requires three independent dimensions.';
            var plot = supports3D ? core.buildHigherPlot(result, plotTraces, 3,
                root.CompareCorrelationCore.scatterLogoImages(logoSource, 'below')) : null;
            if (!plot && !infoRenderer) {
                infoStatus.textContent = status;
                return;
            }
            infoStatus.textContent = infoRenderer ? status : 'Loading the 3D view…';
            var loading = true;
            load3DPlotly().then(function (plotly) {
                loading = false;
                if (!infoRenderer) infoRenderer = root.CompareCorrelationCore.createScatterRenderer(plotly, infoPlot);
                if (!info.open) return;  // closed during the load; the next open draws
                infoStatus.textContent = status;
                return infoRenderer.render(plot).then(function (isCurrent) {
                    // A Plotly bundle without scatter3d draws the traces as 2D scatter; say so.
                    if (isCurrent && plot && !(infoPlot._fullLayout && infoPlot._fullLayout.scene)) {
                        throw new Error('The loaded Plotly bundle has no 3D traces.');
                    }
                });
            }).catch(function (error) {
                infoStatus.textContent = loading
                    ? 'Could not load the 3D view. Check the network connection, then open the dialog again.'
                    : 'Could not render the 3D plot.';
                root.console.error('3D PCA plot failed:', error);
            });
        }
        function runDiagnostics() {
            if (projectionReady || !result || result.error || worker || permutationComplete) return;
            analysisStatus.textContent = 'Running 99 PCA permutations…';
            try {
                worker = new root.Worker(analysis.dataset.workerUrl);
                var activeWorker = worker;
                worker.onmessage = function (event) {
                    if (worker !== activeWorker) return;
                    var data = event.data;
                    worker.terminate();
                    worker = null;
                    analysisStatus.textContent = data.error || '99 shuffles completed. Each p-value is one-sided and unadjusted.';
                    if (data.permutation) {
                        permutationComplete = true;
                        var body = root.document.getElementById('compare-embedding-null').tBodies[0];
                        data.permutation.forEach(function (axis, i) {
                            var row = body.insertRow();
                            ['PC' + (i + 1), (axis.observed * 100).toFixed(1) + '%',
                                (axis.null95 * 100).toFixed(1) + '%', axis.p.toFixed(2)].forEach(function (value) {
                                row.insertCell().textContent = value;
                            });
                        });
                        body.parentElement.hidden = false;
                    }
                };
                worker.onerror = function () {
                    if (worker !== activeWorker) return;
                    worker.terminate();
                    worker = null;
                    analysisStatus.textContent = 'Could not run benchmark space diagnostics.';
                };
                worker.postMessage({matrix: result.matrix, observed: result.observed,
                    count: result.components.length});
            } catch (error) {
                if (worker) worker.terminate();
                worker = null;
                analysisStatus.textContent = error.message;
            }
        }
        function render() {
            // A new cohort or benchmark subset makes the previous permutation result stale.
            var resolved = root.CompareDashboard.getResolved();
            if (worker) worker.terminate();
            worker = null;
            permutationComplete = false;
            var nullTable = root.document.getElementById('compare-embedding-null');
            nullTable.hidden = true;
            nullTable.tBodies[0].textContent = '';
            analysisStatus.textContent = '';
            var benchmarks = core.selectBenchmarks(root.compare_dashboard_data.benchmarks, resolved.activeBenchmarkIds, subset.value);
            var sampleSize = root.CompareSampleSize;
            var guard = sampleSize.check('pca', resolved.rows.length, resolved.rows.length);
            if (guard.status === 'block') {
                projector.cancel();  // a running projection is stale now
                markProjectionReady();
                return finishRender(resolved, benchmarks, {error: guard.message});
            }
            markProjectionPending();
            projector.start(resolved.rows, benchmarks, function (projection) {
                markProjectionReady();
                finishRender(resolved, benchmarks, projection);
            });
        }
        function finishRender(resolved, benchmarks, projection) {
            var sampleSize = root.CompareSampleSize;
            var guard;
            result = projection;
            if (!result.error) {
                guard = sampleSize.check('pca', result.points.length, resolved.rows.length,
                    result.points.length <= result.benchmarks.length
                        ? 'There are not more models than benchmarks, so the explained variance is inflated.' : '');
            }
            // A PCA error already replaces the plot with its own message.
            sampleSize.apply(root.document, plotElement, result.error ? {status: 'ok'} : guard);
            if (result.error) {
                root.document.getElementById('compare-embedding-loadings').textContent = '';
                summary.textContent = result.error;
                renderInfo();
                analysisStatus.textContent = result.error;
                renderer.render(null).catch(reportError);
                return;
            }
            summary.textContent = result.points.length + ' of ' + resolved.rows.length + ' models · ' +
                result.benchmarks.length + ' of ' + benchmarks.length + ' benchmarks · ' +
                (result.imputedFraction * 100).toFixed(1) + '% of retained scores imputed';
            var loadings = root.document.getElementById('compare-embedding-loadings');
            loadings.textContent = '';
            var table = root.document.createElement('table');
            table.className = 'table is-fullwidth is-narrow';
            var head = table.createTHead().insertRow();
            ['Component', 'Benchmark', 'Loading'].forEach(function (label) {
                var cell = root.document.createElement('th');
                cell.scope = 'col'; cell.textContent = label; head.appendChild(cell);
            });
            var body = table.createTBody();
            result.components.forEach(function (component, axis) {
                component.map(function (weight, i) {
                    return {name: result.benchmarks[i].label || result.benchmarks[i].short_name || result.benchmarks[i].identifier || result.benchmarks[i].id, weight: weight};
                }).sort(function (a, b) { return Math.abs(b.weight) - Math.abs(a.weight); }).slice(0, 5)
                    .forEach(function (entry) {
                        var row = body.insertRow();
                        ['PC' + (axis + 1), entry.name, entry.weight.toFixed(3)].forEach(function (value) {
                            row.insertCell().textContent = value;
                        });
                        var bar = root.document.createElement('meter');
                        bar.min = 0; bar.max = 1; bar.value = Math.abs(entry.weight);
                        bar.setAttribute('aria-label', 'Absolute loading');
                        row.cells[2].append(' ', bar);
                    });
            });
            loadings.appendChild(table);
            style();
            if (analysis.open) runDiagnostics();
        }
        var exporting = false;
        var exportStatus = root.document.getElementById('compare-embedding-export-status');
        async function download(format) {
            if (!exporting && projectionReady) {
                exporting = true;
                exportStatus.textContent = 'Preparing ' + format.toUpperCase() + '…';
                try { while (projectionReady) await projectionReady; } finally { exporting = false; }
            }
            if (exporting || !result || result.error) {
                if (!exporting) exportStatus.textContent = 'No PCA projection available to export.';
                return;
            }
            exporting = true;
            exportStatus.textContent = 'Preparing ' + format.toUpperCase() + '…';
            try {
                await renderer.whenIdle();
                if (format === 'csv') {
                    var url = root.URL.createObjectURL(new Blob([core.projectionToCsv(result)], {type: 'text/csv;charset=utf-8;'}));
                    var link = root.document.createElement('a');
                    link.href = url; link.download = 'brain-score-pca.csv';
                    root.document.body.appendChild(link); link.click(); link.remove();
                    root.setTimeout(function () { root.URL.revokeObjectURL(url); }, 1000);
                } else {
                    await renderer.withPlot(function () {
                        return root.Plotly.downloadImage(plotElement, {format: format, filename: 'brain-score-pca', scale: format === 'png' ? 2 : 1});
                    });
                }
                exportStatus.textContent = '';
            } catch (error) {
                root.console.error('PCA export failed:', error);
                exportStatus.textContent = 'Could not download ' + format.toUpperCase() + '. ' + (error.message || 'See the browser Console for details.');
            } finally { exporting = false; }
        }
        ['png', 'svg', 'csv'].forEach(function (format) {
            root.document.getElementById('compare-embedding-' + format).addEventListener('click', function () { download(format); });
        });
        color.addEventListener('change', style);
        subset.addEventListener('change', render);
        info.addEventListener('close', function () {
            if (!info.open && infoRenderer) infoRenderer.render(null).catch(function (error) {
                root.console.error('Could not clear 3D PCA plot:', error);
            });
        });
        analysis.addEventListener('toggle', function () {
            if (analysis.open) runDiagnostics();
        });
        // Match the always-open analysis cards, deferring computation until visible.
        var visible = !root.IntersectionObserver;
        var dirty = true;
        if (root.IntersectionObserver) {
            var observer = new root.IntersectionObserver(function (entries) {
                visible = entries[0].isIntersecting;
                if (visible && dirty) { dirty = false; render(); }
            });
            observer.observe(panel);
        }
        root.CompareDashboard.subscribe(function () {
            dirty = true;
            if (visible) { dirty = false; render(); }
        });
    }
    if (root.document) {
        root.document.addEventListener('compare-dashboard:ready', initialize);
        initialize();
    }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function score(value) {
        if (value === null || value === undefined || String(value).trim() === '') return null;
        var number = Number(value);
        return Number.isFinite(number) ? number : null;
    }
    // Plain loops: the same additions in the same order as a reduce, without a closure per element.
    function dot(a, b) {
        var sum = 0;
        for (var i = 0; i < a.length; i++) sum = sum + a[i] * b[i];
        return sum;
    }
    function selectBenchmarks(benchmarks, activeIds, subset) {
        var byId = new Map(benchmarks.map(function (benchmark) { return [benchmark.id, benchmark]; }));
        var neuralMarkers = new Set(['neural', 'neural_vision', 'neural_language', 'v1', 'v2', 'v4', 'it']);
        var behavioralMarkers = new Set(['behavior', 'behavior_vision', 'behavior_language', 'behavioral']);
        function matchesSubset(benchmark) {
            var id = benchmark.id;
            var visited = new Set();
            while (id && !visited.has(id)) {
                visited.add(id);
                var node = byId.get(id);
                var markers = [id, node && node.type_id, node && node.display_domain];
                for (var i = 0; i < markers.length; i++) {
                    if (!markers[i]) continue;
                    var marker = markers[i].toLowerCase().replace(/_v\d+$/, '');
                    if (neuralMarkers.has(marker)) return subset === 'Neural';
                    if (behavioralMarkers.has(marker)) return subset === 'Behavioral';
                }
                id = node && node.parent_id;
            }
            return false;
        }
        return benchmarks.filter(function (benchmark) {
            return benchmark.is_leaf && !benchmark.is_engineering && activeIds[benchmark.id] &&
                (subset === 'all' || matchesSubset(benchmark));
        });
    }
    function project(rows, benchmarks, minimumCoverage, componentCount) {
        minimumCoverage = minimumCoverage === undefined ? 0.8 : Math.max(0, Math.min(1, minimumCoverage));
        function valuesFor(benchmark, candidates) {
            return candidates.map(function (row) { return score(row[benchmark.id + '-score']); }).filter(function (value) { return value !== null; });
        }
        function usable(benchmark, candidates) {
            var values = valuesFor(benchmark, candidates);
            return values.length >= 3 && Math.max.apply(null, values) - Math.min.apply(null, values) > 1e-12;
        }
        var usableBenchmarks = benchmarks.filter(function (benchmark) { return usable(benchmark, rows); });
        if (usableBenchmarks.length < 2) return {error: 'PCA needs at least two nonconstant benchmarks with three recorded scores each.'};
        var kept = rows.filter(function (row) {
            var observed = usableBenchmarks.filter(function (benchmark) { return score(row[benchmark.id + '-score']) !== null; }).length;
            return observed >= 2 && observed / usableBenchmarks.length >= minimumCoverage;
        });
        if (kept.length < 3) return {error: 'PCA needs at least three eligible models with enough recorded scores. Try widening the cohort or benchmark subset.'};
        usableBenchmarks = usableBenchmarks.filter(function (benchmark) { return usable(benchmark, kept); });
        if (usableBenchmarks.length < 2) return {error: 'Too little benchmark variation remains after filtering models.'};
        var means = [], scales = [];
        usableBenchmarks.forEach(function (benchmark) {
            var values = valuesFor(benchmark, kept);
            var mean = values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
            // Include imputed mean entries in variance so each final column has unit variance.
            var variance = values.reduce(function (sum, value) { return sum + Math.pow(value - mean, 2); }, 0) / (kept.length - 1);
            means.push(mean);
            scales.push(Math.sqrt(variance));
        });
        var missing = 0;
        var observed = kept.map(function (row) {
            return usableBenchmarks.map(function (benchmark) { return score(row[benchmark.id + '-score']) !== null; });
        });
        var matrix = kept.map(function (row) {
            return usableBenchmarks.map(function (benchmark, i) {
                var value = score(row[benchmark.id + '-score']);
                if (value === null) { missing++; return 0; }
                return (value - means[i]) / scales[i];
            });
        });
        var width = usableBenchmarks.length;
        function multiply(vector) {
            var output = Array(width).fill(0);
            for (var r = 0; r < matrix.length; r++) {
                var row = matrix[r];
                var projection = dot(row, vector);
                for (var i = 0; i < row.length; i++) output[i] += row[i] * projection / (kept.length - 1);
            }
            return output;
        }
        var components = [], eigenvalues = [];
        var requested = Math.max(2, Math.min(6, Math.floor(Number(componentCount) || 2)));
        var count = Math.min(requested, width, kept.length - 1);
        var componentWarning = '';
        for (var axis = 0; axis < count; axis++) {
            var best = null;
            // Try a few fixed starting vectors in case one misses the strongest direction.
            for (var seed = 1; seed <= 4; seed++) {
                var vector = Array.from({length: width}, function (_, i) {
                    return seed === 4 ? (i === axis ? 1 : 0) : Math.sin((i + 1) * (seed + 0.37 + axis * 0.17));
                });
                var residual = Infinity;
                for (var iteration = 0; iteration < 400; iteration++) {
                    var next = multiply(vector);
                    // Remove directions already captured by earlier components.
                    components.forEach(function (prior) {
                        var overlap = dot(next, prior);
                        next = next.map(function (value, i) { return value - overlap * prior[i]; });
                    });
                    var norm = Math.sqrt(dot(next, next));
                    if (norm < 1e-12) break;
                    vector = next.map(function (value) { return value / norm; });
                    var applied = multiply(vector);
                    var eigenvalue = dot(vector, applied);
                    residual = Math.sqrt(applied.reduce(function (sum, value, i) { return sum + Math.pow(value - eigenvalue * vector[i], 2); }, 0));
                    if (residual < 1e-8 * Math.max(1, eigenvalue)) break;
                }
                if (!Number.isFinite(residual)) continue;
                var value = dot(vector, multiply(vector));
                if (!best || value > best.value) best = {vector: vector, value: value, residual: residual};
            }
            if (!best || best.value < 1e-10 || !Number.isFinite(best.residual)) {
                if (axis < 2) return {error: 'The retained score matrix has fewer than two independent dimensions.'};
                componentWarning = 'Only ' + axis + ' independent components are available.';
                break;
            }
            if (best.residual > 1e-5 * Math.max(1, best.value)) {
                if (axis < 2) return {error: 'PCA did not converge reliably for this cohort. Adjust the cohort or benchmark subset.'};
                componentWarning = 'Higher components did not converge reliably; showing the first ' + axis + '.';
                break;
            }
            // Fix the sign so the same fit does not randomly mirror the plot.
            var largest = best.vector.reduce(function (index, value, i, array) { return Math.abs(value) > Math.abs(array[index]) ? i : index; }, 0);
            if (best.vector[largest] < 0) best.vector = best.vector.map(function (value) { return -value; });
            components.push(best.vector);
            eigenvalues.push(best.value);
        }
        return {
            points: kept.map(function (row, i) {
                var coordinates = components.map(function (component) { return dot(matrix[i], component); });
                return Object.assign({}, row, {x: coordinates[0], y: coordinates[1], coordinates: coordinates});
            }),
            matrix: matrix, observed: observed, componentWarning: componentWarning,
            benchmarks: usableBenchmarks, components: components,
            explainedVariance: eigenvalues.map(function (value) { return value / width; }),
            excludedModels: rows.length - kept.length,
            imputedFraction: missing / (kept.length * width), means: means, scales: scales
        };
    }
    function buildHigherPlot(result, baseTraces, count, images) {
        if (count !== 3 || count > result.components.length) throw new Error('Requested components are unavailable.');
        var byId = new Map(result.points.map(function (point) { return [String(point.model_id), point]; }));
        function label(i) { return 'PC' + (i + 1) + ' (' + (result.explainedVariance[i] * 100).toFixed(1) + '%)'; }
        var traces = baseTraces.filter(function (trace) { return trace.mode === 'markers'; }).map(function (trace) {
            var points = trace.ids.map(function (id) { return byId.get(id); });
            var output = {
                type: 'scatter3d', name: trace.name || 'Models',
                uid: trace.uid + '-pc' + count, legendgroup: trace.legendgroup,
                showlegend: trace.showlegend, ids: trace.ids,
                marker: {color: trace.marker.color, size: 5, opacity: 0.85, line: {color: '#ffffff', width: 0.5}},
                text: points.map(function (point) { return point.model; })
            };
            output.mode = 'markers';
            output.x = points.map(function (point) { return point.coordinates[0]; });
            output.y = points.map(function (point) { return point.coordinates[1]; });
            output.z = points.map(function (point) { return point.coordinates[2]; });
            output.hovertemplate = '<b>%{text}</b><br>PC1: %{x:.3f}<br>PC2: %{y:.3f}<br>PC3: %{z:.3f}<extra></extra>';
            return output;
        });
        var layout = {
            autosize: true, height: 440,
            margin: {l: 45, r: 15, t: 25, b: 100}, paper_bgcolor: '#fff', plot_bgcolor: '#fff',
            font: {family: 'Open Sans, Arial, sans-serif', size: 10, color: '#26342d'},
            showlegend: traces.some(function (trace) { return trace.showlegend; }),
            images: images || [],
            legend: {orientation: 'h', x: 0, y: -0.18, itemclick: 'toggle', itemdoubleclick: 'toggleothers', groupclick: 'togglegroup'}
        };
        function axis(title) {
            return {title: {text: title, font: {size: 12}}, nticks: 4,
                tickfont: {size: 10}, showbackground: true, backgroundcolor: '#f7faf8',
                gridcolor: '#dce5df', zerolinecolor: '#a8b6af', showspikes: false};
        }
        layout.scene = {
            xaxis: axis(label(0)), yaxis: axis(label(1)), zaxis: axis(label(2)),
            aspectmode: 'cube', dragmode: 'orbit',
            camera: {eye: {x: 1.5, y: 1.5, z: 1.0}, projection: {type: 'orthographic'}}
        };
        layout.uirevision = result.points.map(function (point) { return point.model_id; }).join('-') + ':' + result.explainedVariance.join('-');
        return {data: traces, layout: layout, config: {
            responsive: true, displaylogo: false,
            modeBarButtonsToRemove: ['pan3d', 'zoom3d', 'resetCameraLastSave3d', 'hoverClosest3d'],
            toImageButtonOptions: {format: 'png', filename: 'brain-score-pca-pc1-' + count, scale: 2}
        }};
    }

    function projectionToCsv(result) {
        var extra = Array.from({length: Math.max(0, (result.components || []).length - 2)}, function (_, i) { return 'PC' + (i + 3); });
        var dashboard = typeof module === 'object' && module.exports
            ? require('./compare-dashboard.js') : globalThis.CompareDashboardCore;
        var fields = ['model_id', 'model', 'x', 'y'].concat(extra, dashboard.metadataFieldNames());
        var rows = [fields.map(function (field) { return field === 'x' ? 'PC1' : field === 'y' ? 'PC2' : field; })];
        result.points.forEach(function (point) {
            rows.push(fields.map(function (field) {
                return /^PC\d+$/.test(field) ? point.coordinates[Number(field.slice(2)) - 1] : point[field];
            }));
        });
        return rows.map(function (row) {
            return row.map(function (value) { return '"' + String(value == null ? '' : value).replace(/"/g, '""') + '"'; }).join(',');
        }).join('\n');
    }
    // Runs project(rows, benchmarks, 0, 3) in a worker and calls done with its result, only for
    // the newest request: a newer request stops a busy worker, and a result of an older request
    // is never passed on. Without a worker, after a worker error, or when the worker gives no
    // answer within timeoutMs, the projection runs on the page as before (and stays there).
    function createProjector(options) {
        var WorkerClass = options.Worker;
        var timeoutMs = options.timeoutMs || 30000;
        var log = options.log || function () {};
        var worker = null, busy = false, failed = false, request = 0, timer = null;
        function stop() {
            if (timer !== null) options.clearTimeout(timer);
            timer = null;
            if (worker) worker.terminate();
            worker = null;
            busy = false;
        }
        function start(rows, benchmarks, done) {
            var id = ++request;
            function onPage() {
                if (id === request) done(project(rows, benchmarks, 0, 3));
            }
            function fail(reason) {
                log('PCA worker failed; computing on the page:', reason);
                failed = true;
                stop();
                onPage();
            }
            if (failed || !WorkerClass || !options.workerUrl || !options.coreUrl) return onPage();
            try {
                if (busy) stop();
                if (!worker) worker = new WorkerClass(options.workerUrl);
                var active = worker;
                if (timer !== null) options.clearTimeout(timer);
                timer = options.setTimeout(function () {
                    timer = null;
                    if (active === worker && id === request) fail('no answer in ' + timeoutMs + ' ms');
                }, timeoutMs);
                active.onmessage = function (event) {
                    if (active !== worker || !event.data || event.data.id !== id) return;
                    if (timer !== null) options.clearTimeout(timer);
                    timer = null;
                    busy = false;
                    if (event.data.failure) return fail(event.data.failure);
                    if (id === request) done(restoreProjection(event.data, rows, benchmarks));
                };
                active.onerror = function (event) {
                    if (event && event.preventDefault) event.preventDefault();
                    if (active === worker) fail(event && event.message);
                };
                busy = true;
                active.postMessage(Object.assign({id: id, coreUrl: options.coreUrl}, projectionInput(rows, benchmarks, 0, 3)));
            } catch (error) {
                fail(error);
            }
        }
        return {start: start, cancel: function () { request++; stop(); }};
    }
    // The worker message of a projection: per row only the scores of the given benchmarks, and the
    // row's position; per benchmark only its id. project() reads nothing else.
    function projectionInput(rows, benchmarks, minimumCoverage, componentCount) {
        var keys = benchmarks.map(function (benchmark) { return benchmark.id + '-score'; });
        return {
            rows: rows.map(function (row, index) {
                var copy = {__row: index};
                keys.forEach(function (key) { if (key in row) copy[key] = row[key]; });
                return copy;
            }),
            benchmarks: benchmarks.map(function (benchmark, index) { return {id: benchmark.id, __benchmark: index}; }),
            minimumCoverage: minimumCoverage, componentCount: componentCount
        };
    }
    // In the worker: project() on the message, with points and benchmarks as positions.
    function projectionMessage(input) {
        var output = project(input.rows, input.benchmarks, input.minimumCoverage, input.componentCount);
        if (output.error) return {result: output};
        return {result: Object.assign({}, output, {
            points: output.points.map(function (point) {
                return {row: point.__row, x: point.x, y: point.y, coordinates: point.coordinates};
            }),
            benchmarks: output.benchmarks.map(function (benchmark) { return benchmark.__benchmark; })
        })};
    }
    // On the page: the same object as project(rows, benchmarks, ...) from the worker's message.
    function restoreProjection(message, rows, benchmarks) {
        var output = message.result;
        if (output.error) return output;
        return Object.assign({}, output, {
            points: output.points.map(function (point) {
                return Object.assign({}, rows[point.row], {x: point.x, y: point.y, coordinates: point.coordinates});
            }),
            benchmarks: output.benchmarks.map(function (index) { return benchmarks[index]; })
        });
    }
    return {project: project, selectBenchmarks: selectBenchmarks, projectionToCsv: projectionToCsv, buildHigherPlot: buildHigherPlot,
        projectionInput: projectionInput, projectionMessage: projectionMessage, restoreProjection: restoreProjection,
        createProjector: createProjector};
}));
