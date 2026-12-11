function initializeBenchmarkComparison() {
    // adapted from http://bl.ocks.org/peterssonjonas/4a0e7cb8d23231243e0e

    const container_selector = "div#comparison-scatter";
    const xlabel_selector = '#xlabel';
    const ylabel_selector = '#ylabel';

    // make sure we have a container to work with, otherwise abort
    if ($(container_selector).length < 1) {
        return;
    }

    let idKey = "model",
        xKey = null,
        yKey = null;
    const scatterElement = document.querySelector(container_selector);
    const scatterPanel = document.getElementById('benchmark-scatter-panel');
    let previousColorBy = null;
    let exportInProgress = false;
    const scatterRenderer = window.CompareCorrelationCore.createScatterRenderer(window.Plotly, scatterElement);
    // Set below: cohort changes redraw the scatter only while its panel is in or near view.
    let scatterGate = null;

    function reportPlotError(error) {
        console.error('Comparison plot failed:', error);
        $('#scatter-export-status').text('Plot update failed. ' + (error.message || 'See the browser Console for details.'));
    }

    function scatterIsExpanded() {
        return !!(scatterPanel && scatterPanel.classList.contains('is-expanded-plot'));
    }

    function currentScatterHeight() {
        const expandCore = window.CompareAnalysisExpandCore;
        if (scatterIsExpanded() && expandCore) {
            return expandCore.expandedPlotHeight(window.innerHeight);
        }
        return window.CompareCorrelationCore.responsiveScatterHeight(
            $(container_selector).width()
        );
    }

    // Collapsed, the legend band adds to the figure height so the plot area
    // keeps its shape. Expanded, the figure must still fit the viewport.
    let collapsedScatterBaseHeight = null;

    function scatterLegendBand() {
        return $('#scatter-color-by').val() !== 'none' ? window.CompareCorrelationCore.scatterLegendBand : 0;
    }

    function currentScatterFigureHeight() {
        if (scatterIsExpanded()) return currentScatterHeight();
        collapsedScatterBaseHeight = currentScatterHeight();
        return collapsedScatterBaseHeight + scatterLegendBand();
    }

    // While expanded, keep the remembered collapsed height in step with the
    // legend, so a "Color by" change does not leave a stale height on collapse.
    function rememberCollapsedScatterSize(height) {
        const expandCore = window.CompareAnalysisExpandCore;
        if (!expandCore || !scatterElement) return;
        if (scatterIsExpanded()) {
            if (collapsedScatterBaseHeight === null) return;
            height = collapsedScatterBaseHeight + scatterLegendBand();
        }
        expandCore.rememberCollapsedPlotSize(scatterElement, {
            height: height,
            width: null,
            autosize: true
        });
    }

    function currentComparisonData() {
        if (window.CompareDashboard) return window.CompareDashboard.getComparisonData();
        return comparison_data;
    }

    function validScore(value) {
        if (window.CompareCorrelationCore) {
            return window.CompareCorrelationCore.validMatrixScore(value) !== null;
        }
        return value !== null && value !== undefined && value !== '' &&
            Number.isFinite(Number(value));
    }

    function getDeduplicatedValues() {
        // Filter data to guard against empty "" or "X" scores turning into NaNs
        const filtered_data = currentComparisonData().filter(row =>
            row[xKey.replace('-score', '-is_complete')] == 1 && validScore(row[xKey]) &&
            row[yKey.replace('-score', '-is_complete')] == 1 && validScore(row[yKey]));

        // Calculate the correlation
        const xValues = filtered_data.map(d => +d[xKey]);
        const yValues = filtered_data.map(d => +d[yKey]);
        return [filtered_data, xValues, yValues];
    }

    // Calculate Pearson correlation coefficient, R^2, and p-value
    function calculateCorrelation(xArr, yArr) {
        const n = xArr.length;
        if (n < 2) return {correlation: null, rSquared: null, pValue: null};
        const sharedResult = window.CompareCorrelationCore
            ? window.CompareCorrelationCore.pearsonCorrelation(xArr, yArr, 2)
            : null;
        const meanX = xArr.reduce((sum, value) => sum + value, 0) / n;
        const meanY = yArr.reduce((sum, value) => sum + value, 0) / n;
        const numerator = xArr.reduce((sum, value, index) =>
            sum + (value - meanX) * (yArr[index] - meanY), 0);
        const denominator = Math.sqrt(
            xArr.reduce((sum, value) => sum + Math.pow(value - meanX, 2), 0) *
            yArr.reduce((sum, value) => sum + Math.pow(value - meanY, 2), 0)
        );
        const fallbackCorrelation = denominator === 0 ? null : numerator / denominator;
        const correlation = sharedResult ? sharedResult.r : fallbackCorrelation;
        if (correlation === null) return {correlation: null, rSquared: null, pValue: null};
        const rSquared = correlation * correlation;  // Calculate R^2

        let pValue = null;
        if (n > 2 && rSquared < 1) {
            const tStatistic = correlation * Math.sqrt((n - 2) / (1 - rSquared));
            // The lower tail keeps precision; 1 - cdf rounds small p-values to 0.
            pValue = 2 * jStat.studentt.cdf(-Math.abs(tStatistic), n - 2);
        }

        return {correlation, rSquared, pValue};  // Return correlation, R^2, and p-value
    }

    function rankArray(values) {
        const indexed = values.map((value, index) => ({value, index}))
            .sort((a, b) => a.value - b.value);
        const ranks = new Array(values.length);
        let i = 0;
        while (i < indexed.length) {
            let j = i + 1;
            while (j < indexed.length && indexed[j].value === indexed[i].value) j++;
            const averageRank = (i + j + 1) / 2;
            for (let k = i; k < j; k++) ranks[indexed[k].index] = averageRank;
            i = j;
        }
        return ranks;
    }


    // Calculate Linear Regression Slope and Intercept
    function calculateLinearRegression(xArr, yArr) {
        const n = xArr.length;
        const sumX = xArr.reduce((a, b) => a + b, 0);
        const sumY = yArr.reduce((a, b) => a + b, 0);
        const sumXY = xArr.map((xi, i) => xi * yArr[i]).reduce((a, b) => a + b, 0);
        const sumX2 = xArr.map(xi => xi * xi).reduce((a, b) => a + b, 0);
        const denominator = n * sumX2 - sumX * sumX;
        // Same variance test as the correlation: no slope for constant x.
        const varies = window.CompareCorrelationCore
            ? window.CompareCorrelationCore.scoresVary(xArr) : denominator !== 0;
        const slope = varies ? (n * sumXY - sumX * sumY) / denominator : 0;
        const intercept = (sumY - slope * sumX) / n;
        return {slope, intercept};
    }

    function setEmpty(isEmpty) {
        $('#benchmark-compare-empty').toggle(isEmpty);
        $('.compare-scatter-search').toggle(!isEmpty);
        $(container_selector).toggle(!isEmpty);
        if (isEmpty) $('#scatter-architecture-coverage').text('');
        if (isEmpty) $('#scatter-model-search-status').text('No paired models available to search.');

    }

    function updatePlot() {
        if (scatterGate) scatterGate.markDone();
        xKey = $(xlabel_selector).prop('value') + "-score";
        yKey = $(ylabel_selector).prop('value') + "-score";

        const xName = $(xlabel_selector).find('option:selected').text();
        const yName = $(ylabel_selector).find('option:selected').text();

        const [filtered_data, xValues, yValues] = getDeduplicatedValues();
        const sampleSize = window.CompareSampleSize;
        let guard = sampleSize.check('correlation', filtered_data.length, currentComparisonData().length);
        if (guard.status === 'block') {
            sampleSize.apply(document, scatterElement, {status: 'ok'});
            $('#benchmark-compare-empty').text(guard.message);
            setEmpty(true);
            return scatterRenderer.render(null).catch(reportPlotError);
        }
        setEmpty(false);
        const {correlation, rSquared, pValue} = calculateCorrelation(xValues, yValues);
        const spearman = calculateCorrelation(rankArray(xValues), rankArray(yValues));
        if (correlation === null) {
            // Identical scores on one benchmark: no correlation and no regression line.
            guard = sampleSize.check('correlation', filtered_data.length, null,
                'Scores do not vary on one of the benchmarks, so correlation and regression are undefined.');
        }
        sampleSize.apply(document, scatterElement, guard);

        const regression = correlation === null ? null : calculateLinearRegression(xValues, yValues);
        var pValueStr = pValue === null || !Number.isFinite(pValue) ? 'p-value: N/A' : (pValue >= 0.01
            ? `p-value: ${pValue.toFixed(2)}`
            : pValue < 1e-300 ? 'p-value: < 1e-300'
            : `p-value: ${pValue.toExponential(1).replace(/^(\d)\.?\d*e/, '$1e')}`);
        var statsText = "Pearson R: " + (correlation === null ? 'N/A' : correlation.toFixed(2))
            + "    Spearman rho: " + (spearman.correlation === null ? 'N/A' : spearman.correlation.toFixed(2))
            + "    R\u00B2: " + (rSquared === null ? 'N/A' : rSquared.toFixed(2))
            + "    " + pValueStr
            + "    n=" + filtered_data.length + " paired models";
        if (!window.Plotly || !window.CompareCorrelationCore) return;
        const colorBy = $('#scatter-color-by').val();
        const legendVisibility = {};
        if (previousColorBy === colorBy) {
            (scatterElement.data || []).forEach(function (trace) {
                if (trace.showlegend && trace.legendgroup) legendVisibility[trace.legendgroup] = trace.visible === 'legendonly' ? 'legendonly' : true;
            });
        }
        previousColorBy = colorBy;
        const colorByArchitecture = colorBy === 'architecture';
        const metadataField = colorByArchitecture ? 'architecture_family' : colorBy;
        const knownCount = filtered_data.filter(row => window.CompareDashboardCore.metadataValue(row, metadataField) !== 'Unknown').length;
        $('#scatter-architecture-coverage').text(colorBy !== 'none'
            ? `${knownCount} of ${filtered_data.length} paired models have documented metadata. Gray = unknown.${colorBy === 'training_data' ? ' Dataset families share a hue; darker shades indicate more added datasets or training modifications.' : ''} Colors use current metadata, including for historical dates.`
            : '');
        const plot = window.CompareCorrelationCore.buildPlotlyBenchmarkScatter(
            filtered_data.map(function (row) {
                return {model: row[idKey], model_id: row.model_id, architecture_family: row.architecture_family,
                    architecture_source: row.architecture_source, metadata_category: window.CompareDashboardCore.metadataValue(row, metadataField), x: Number(row[xKey]), y: Number(row[yKey])};
            }),
            {
                legendVisibility: legendVisibility,
                modelSearch: $('#scatter-model-search').val(),
                colorByArchitecture: colorByArchitecture,
                colorByMetadata: colorBy !== 'none' && !colorByArchitecture,
                metadataField: metadataField,
                metadataLabel: $('#scatter-color-by option:selected').text(),
                xLabel: xName,
                yLabel: yName,
                statsText: statsText,
                regression: regression,
                logoSource: window.logo_url || '/static/benchmarks/img/logo-plot.png',
                height: currentScatterFigureHeight()
            }
        );
        // Both PNG controls use the same awaited export and error handling.
        plot.config.modeBarButtonsToRemove.push('toImage');
        plot.config.modeBarButtonsToAdd = [{
            name: 'Download plot as PNG', icon: window.Plotly.Icons.camera,
            click: function () { downloadScatter('png'); }
        }];
        $('#scatter-model-search-status').text($('#scatter-model-search').val().trim()
            ? `${plot.searchMatchCount} matching model${plot.searchMatchCount === 1 ? '' : 's'} in the current plot. Matches have a square outline.` : '');
        return scatterRenderer.render(plot).then(function (isCurrent) {
            if (isCurrent) {
                rememberCollapsedScatterSize(plot.layout.height);
                if (!exportInProgress) $('#scatter-export-status').text('');
            }
        }).catch(reportPlotError);
    }

    if (window.CompareDashboardCore && window.CompareDashboardCore.createVisibilityGate) {
        scatterGate = window.CompareDashboardCore.createVisibilityGate(
            scatterPanel || scatterElement, updatePlot, window
        );
    }

    function syncComparisonBenchmarks() {
        if (!window.CompareDashboard) return;
        window.CompareDashboard.setComparisonBenchmarks(
            $(xlabel_selector).val(),
            $(ylabel_selector).val()
        );
    }

    $(xlabel_selector + ', ' + ylabel_selector)
        .on("change", function () {
            if (window.CompareDashboard) {
                window.CompareDashboard.setUrlParam(
                    'benchmark_x',
                    window.CompareDashboard.getBenchmarkTypeId($(xlabel_selector).val())
                );
                window.CompareDashboard.setUrlParam(
                    'benchmark_y',
                    window.CompareDashboard.getBenchmarkTypeId($(ylabel_selector).val())
                );
                syncComparisonBenchmarks();
            }
            updatePlot();
        });

    if (window.CompareDashboard) {
        const defaultBenchmarkTypes = window.CompareDashboardCore
            ? window.CompareDashboardCore.defaultComparisonBenchmarkTypes(
                window.compare_dashboard_data && window.compare_dashboard_data.domain
            )
            : [];
        const requestedX = window.CompareDashboard.getUrlParam('benchmark_x') ||
            defaultBenchmarkTypes[0];
        const requestedY = window.CompareDashboard.getUrlParam('benchmark_y') ||
            defaultBenchmarkTypes[1];
        const requestedXId = $(xlabel_selector + ' option[value="' + requestedX + '"]').length
            ? requestedX
            : window.CompareDashboard.getBenchmarkIdByTypeId(requestedX);
        const requestedYId = $(ylabel_selector + ' option[value="' + requestedY + '"]').length
            ? requestedY
            : window.CompareDashboard.getBenchmarkIdByTypeId(requestedY);
        if (requestedXId) {
            $(xlabel_selector).val(requestedXId);
        }
        if (requestedYId) {
            $(ylabel_selector).val(requestedYId);
        }
        syncComparisonBenchmarks();
    }

    // With the dashboard, subscribe() below draws the plot; draw here only without it.
    if (!window.CompareDashboard) updatePlot();

    let _cmpResizeTimer = null;
    let _cmpResizeGeneration = 0;
    $(window).on('resize', function () {
        clearTimeout(_cmpResizeTimer);
        _cmpResizeTimer = setTimeout(function () {
            if (!window.Plotly || !scatterElement || !scatterElement.layout) return;
            const generation = ++_cmpResizeGeneration;
            const height = currentScatterFigureHeight();
            Promise.resolve(window.Plotly.relayout(scatterElement, {
                height: height,
                width: null,
                autosize: true
            })).then(function () {
                if (generation !== _cmpResizeGeneration) return;
                rememberCollapsedScatterSize(height);
                if (window.Plotly.Plots && window.Plotly.Plots.resize) {
                    window.Plotly.Plots.resize(scatterElement);
                }
            });
        }, 200);
    });

    // typing functionality in select dropdowns
    $('#xlabel').select2({
        placeholder: "Select or type",
        tags: true,
        allowClear: true
    });
    $('#ylabel').select2({
        placeholder: "Select or type",
        tags: true,
        allowClear: true
    });

    function refreshBenchmarkOptions() {
        if (!window.CompareDashboard) return;
        [xlabel_selector, ylabel_selector].forEach(function (selector) {
            const select = $(selector);
            select.find('option').each(function () {
                const option = $(this);
                if (!option.data('base-label')) option.data('base-label', option.text());
                const active = window.CompareDashboard.isBenchmarkActive(this.value);
                option.prop('disabled', !active);
                option.text(option.data('base-label'));
            });
            if (!window.CompareDashboard.isBenchmarkActive(select.val())) {
                const fallback = select.find('option:not(:disabled)').first().val();
                select.val(fallback || '').trigger('change.select2');
            }
            select.trigger('change.select2');
        });
        syncComparisonBenchmarks();
        if (scatterGate) scatterGate.request();
        else updatePlot();
    }

    if (window.CompareDashboard) {
        window.CompareDashboard.subscribe(refreshBenchmarkOptions);
    }

    $('#scatter-color-by').on('change', updatePlot);
    $('#scatter-model-search').on('input', updatePlot);

    // download functionality

    function getFileName(extension) {
        let xlabel = $(xlabel_selector).find('option:selected').text();
        let ylabel = $(ylabel_selector).find('option:selected').text();
        return xlabel + "_VS_" + ylabel + extension
    }

    async function downloadScatter(format) {
        if (!window.Plotly || !scatterElement || exportInProgress) return;
        exportInProgress = true;
        $('#downloadPNGButton, #downloadSVGButton').prop('disabled', true);
        $('#scatter-export-status').text('Preparing ' + format.toUpperCase() + '…');
        try {
            // Re-read the input and wait for the newest query before snapshotting.
            await updatePlot();
            await scatterRenderer.whenIdle();
            if (!scatterElement.data || !scatterElement.data.length) throw new Error('No plotted models to export.');
            await scatterRenderer.withPlot(function () {
                return window.Plotly.downloadImage(scatterElement, {
                    format: format, filename: getFileName(''), scale: format === 'png' ? 2 : 1
                });
            });
            $('#scatter-export-status').text('');
        } catch (error) {
            console.error('Comparison ' + format.toUpperCase() + ' export failed:', error);
            $('#scatter-export-status').text('Could not download ' + format.toUpperCase() + '. ' +
                (error.message || 'The browser could not render the snapshot. See the Console for details.'));
        } finally {
            exportInProgress = false;
            $('#downloadPNGButton, #downloadSVGButton').prop('disabled', false);
        }
    }

    $('#downloadPNGButton').click(function () { downloadScatter('png'); });
    $('#downloadSVGButton').click(function () { downloadScatter('svg'); });

    function makeCSV() {
        // only data for selected benchmarks
        const [filtered_data] = getDeduplicatedValues();
        const metadataFields = window.CompareDashboardCore.metadataFieldNames()
            .flatMap(field => field === 'architecture_family' ? [field, 'architecture_source'] : [field]);
        const fields = ['model', xKey, yKey, 'model_id', ...metadataFields];
        const headers = [
            'model',
            $(xlabel_selector).find('option:selected').text(),
            $(ylabel_selector).find('option:selected').text(),
            'model_id', ...metadataFields
        ];
        const rows = filtered_data.map(row => fields.map(field => '"' + String(row[field] == null ? '' : row[field]).replace(/"/g, '""') + '"').join(','));
        return [headers.join(','), ...rows].join('\n');
    }

    $("#downloadCSVButton").click(function () {
        // makeCSV reads the benchmark keys that the last draw set.
        if (scatterGate) scatterGate.flush();
        const csvData = makeCSV();
        // Create a Blob from the CSV string
        const blob = new Blob([csvData], {type: 'text/csv;charset=utf-8;'});
        const url = URL.createObjectURL(blob);

        // Create a temporary anchor element
        const a = document.createElement('a');
        a.href = url;
        a.download = getFileName(".csv"); // Set the download attribute with a filename

        // Append anchor to body
        document.body.appendChild(a);

        // Trigger download
        a.click();

        // Remove anchor from body
        document.body.removeChild(a);
    });

    function syncComparisonExampleSelection() {
        const selectedX = $(xlabel_selector).val();
        const selectedY = $(ylabel_selector).val();
        $('.comparison_selector').each(function () {
            const item = $(this);
            const isActive = item.attr('data-benchmark-x') === selectedX &&
                item.attr('data-benchmark-y') === selectedY;
            item.toggleClass('is-active', isActive);
            item.find('.benchmark-scatter-example-button').attr('aria-expanded', isActive);
            item.find('.benchmark-scatter-example-detail').toggle(isActive);
        });
    }

    // Example selections for correlations in literature.
    $('.benchmark-scatter-example-button').click(function () {
        const item = $(this).closest('.comparison_selector');
        const x = item.attr('data-benchmark-x');
        const y = item.attr('data-benchmark-y');
        $("#xlabel").val(x).trigger('change');
        $("#ylabel").val(y).trigger('change');
    });
    $(xlabel_selector + ', ' + ylabel_selector).on('change', syncComparisonExampleSelection);
    syncComparisonExampleSelection();
}

$(document).ready(function () {
    if (window.CompareDashboard) initializeBenchmarkComparison();
    else document.addEventListener('compare-dashboard:ready', initializeBenchmarkComparison, {once: true});
});
