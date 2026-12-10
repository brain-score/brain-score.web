// One set of sample-size thresholds and messages for every analysis on the
// Compare Benchmarks tab. Below `hard` an analysis computes nothing and shows
// a plain message in place of its plot. From `hard` up to `soft` it computes
// and shows a visible caution.
(function (root, factory) {
    'use strict';
    var core = factory();
    if (typeof module === 'object' && module.exports) module.exports = core;
    root.CompareSampleSize = core;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    var THRESHOLDS = {
        // Pearson, Spearman, regression line and p-value of two benchmarks.
        // Two points always give r = +-1 and the t test has no degree of freedom.
        correlation: {hard: 3, soft: 10, unit: 'models with scores on both benchmarks'},
        // A cell of the correlation matrix. The matrix already leaves a cell
        // empty below 8 paired models; under 20 the r of a cell is wide.
        matrix: {hard: 8, soft: 20, unit: 'models with scores on both benchmarks'},
        // PCA and its permutation test. Two components need n - 1 >= 2.
        pca: {hard: 3, soft: 20, unit: 'models with enough recorded scores'}
    };

    function plural(count, word) {
        return count + ' ' + word + (count === 1 ? '' : 's');
    }

    // count: the models that the analysis can use (paired, kept).
    // selected: the models in the cohort after all filters (optional).
    function check(analysis, count, selected, extraCaution) {
        var threshold = THRESHOLDS[analysis];
        if (!threshold) throw new Error('Unknown analysis: ' + analysis);
        var n = Math.max(0, Number(count) || 0);
        var hasSelected = selected !== undefined && selected !== null;
        var m = hasSelected ? Math.max(0, Number(selected) || 0) : n;
        var detail = hasSelected && m !== n ? ' (' + n + ' ' + threshold.unit + ')' : '';
        if (n < threshold.hard) {
            return {
                status: 'block', count: n, hard: threshold.hard, soft: threshold.soft,
                message: 'Needs at least ' + plural(threshold.hard, 'model') + '; ' +
                    m + ' selected' + detail + '.'
            };
        }
        if (n < threshold.soft) {
            return {
                status: 'caution', count: n, hard: threshold.hard, soft: threshold.soft,
                message: 'Caution: computed from ' + plural(n, 'model') + ' only' +
                    '. Results from fewer than ' + threshold.soft + ' models are unstable.' +
                    (extraCaution ? ' ' + extraCaution : '')
            };
        }
        if (extraCaution) {
            return {status: 'caution', count: n, hard: threshold.hard, soft: threshold.soft,
                message: 'Caution: ' + extraCaution};
        }
        return {status: 'ok', count: n, hard: threshold.hard, soft: threshold.soft, message: ''};
    }

    // Shows the message of `result` next to `plot`: in its place when blocked,
    // above it as a caution otherwise. Returns true when the plot must not compute.
    function apply(document, plot, result) {
        if (!document || !plot || !plot.parentNode) return result.status === 'block';
        var id = plot.id + '-sample-size';
        var notice = document.getElementById(id);
        if (!notice) {
            notice = document.createElement('div');
            notice.id = id;
            notice.setAttribute('role', 'status');
            plot.parentNode.insertBefore(notice, plot);
        }
        notice.className = 'notification is-light compare-sample-size' +
            (result.status === 'caution' ? ' is-warning' : '');
        notice.textContent = result.message;
        notice.style.display = result.status === 'ok' ? 'none' : '';
        plot.style.display = result.status === 'block' ? 'none' : '';
        return result.status === 'block';
    }

    return {thresholds: THRESHOLDS, check: check, apply: apply};
}));
