// Vertical violin plot of the model scores in the side column of the benchmark page
// (Layout rounds 2 and 5).
// Data comes from the json_script element that the view fills; Plotly is the
// library that the model and compare pages already load (cdn.plot.ly 3.3.0).
(function () {
    'use strict';

    var GREEN = '#45C676';  // $brainscore_green
    var GRAY = '#7a869c';   // $mc-label

    // Plotly reads a few HTML tags in text; model names are text, so escape them.
    function escapeText(text) {
        return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function clamp(value) {
        return Math.min(1, Math.max(0, value));
    }

    var HEIGHT = 380;        // side column box (Layout round 5); the CSS reserves the same height
    var PHONE_HEIGHT = 340;

    // Plotly figure for one distribution: a vertical violin, the score on the y axis from 0
    // (bottom) to 1. Values outside 0 to 1 are drawn at the edge; the caption says how many.
    function buildFigure(data, options) {
        var phone = Boolean(options && options.phone);
        var values = data.values.map(clamp);
        var names = (data.names || []).map(escapeText);
        var trace = {
            type: 'violin',
            orientation: 'v',
            y: values,
            x0: 'scores',
            name: '',
            text: names,
            customdata: data.values,
            hovertemplate: '%{text}: %{customdata:.3f}<extra></extra>',
            hoveron: 'points',
            points: 'all',
            pointpos: 0,
            jitter: 0.7,
            marker: {size: 3, color: 'rgba(0, 27, 54, 0.4)', line: {width: 0}},
            line: {color: GREEN, width: 1.5},
            fillcolor: 'rgba(69, 198, 118, 0.25)',
            box: {visible: true, width: 0.14, fillcolor: 'white', line: {color: GRAY, width: 1}},
            meanline: {visible: false},
            spanmode: 'hard',
            scalemode: 'width',
            showlegend: false,
        };
        var label = {size: 11, color: GRAY};
        var shapes = [];
        var annotations = [{
            x: 0, xref: 'paper', y: clamp(data.median), xanchor: 'left', yanchor: 'bottom', showarrow: false,
            text: 'median ' + data.median.toFixed(2), font: label, bgcolor: 'rgba(255, 255, 255, 0.85)',
        }];
        if (data.ceiling !== null && data.ceiling !== undefined) {
            shapes.push({
                type: 'line', y0: data.ceiling, y1: data.ceiling, x0: 0, x1: 1, xref: 'paper',
                line: {color: GRAY, width: 2, dash: 'dot'},
            });
            annotations.push({
                x: 1, xref: 'paper', y: data.ceiling, xanchor: 'right', yanchor: 'bottom', showarrow: false,
                text: 'ceiling', font: label,
            });
        }
        var layout = {
            height: phone ? PHONE_HEIGHT : HEIGHT,
            margin: {l: 48, r: 8, t: 20, b: 16},
            yaxis: {
                range: [0, 1], fixedrange: true, zeroline: false, tickformat: '.1f', tick0: 0, dtick: 0.2,
                title: {text: data.is_engineering ? 'score' : 'ceiled score', font: {size: 12}},
            },
            xaxis: {visible: false, fixedrange: true},
            shapes: shapes,
            annotations: annotations,
            hovermode: 'closest',
            paper_bgcolor: 'rgba(0,0,0,0)',
            plot_bgcolor: 'rgba(0,0,0,0)',
        };
        var config = {displayModeBar: false, responsive: true};
        return {data: [trace], layout: layout, config: config};
    }

    function draw() {
        var host = document.getElementById('benchmark-score-violin');
        var source = document.getElementById('benchmark-score-distribution');
        if (!host || !source || !window.Plotly) return;
        var data = JSON.parse(source.textContent);
        if (!data || !data.values || data.values.length < 2) return;
        var figure = buildFigure(data, {phone: window.matchMedia('(max-width: 768px)').matches});
        window.Plotly.newPlot(host, figure.data, figure.layout, figure.config);
        // The width follows the box: lay out again when the window changes size.
        var pending = null;
        window.addEventListener('resize', function () {
            if (pending) window.clearTimeout(pending);
            pending = window.setTimeout(function () {
                pending = null;
                if (window.Plotly.Plots && window.Plotly.Plots.resize) window.Plotly.Plots.resize(host);
            }, 150);
        });
    }

    window.BenchmarkViolin = {buildFigure: buildFigure, clamp: clamp, escapeText: escapeText};
    if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('DOMContentLoaded', draw);
    }
})();
