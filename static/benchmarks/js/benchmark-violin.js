// Violin plot of the model scores on the benchmark page (Layout round 2).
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

    // Plotly figure for one distribution. Values outside 0 to 1 are drawn at the edge;
    // the caption on the page says how many there are.
    function buildFigure(data, options) {
        var phone = Boolean(options && options.phone);
        var values = data.values.map(clamp);
        var names = (data.names || []).map(escapeText);
        var trace = {
            type: 'violin',
            orientation: 'h',
            x: values,
            y0: 'scores',
            name: '',
            text: names,
            customdata: data.values,
            hovertemplate: '%{text}: %{customdata:.3f}<extra></extra>',
            hoveron: 'points',
            points: 'all',
            pointpos: 0,
            jitter: 0.6,
            marker: {size: phone ? 3 : 4, color: 'rgba(0, 27, 54, 0.45)', line: {width: 0}},
            line: {color: GREEN, width: 1.5},
            fillcolor: 'rgba(69, 198, 118, 0.25)',
            box: {visible: true, width: 0.12, fillcolor: 'white', line: {color: GRAY, width: 1}},
            meanline: {visible: false},
            spanmode: 'hard',
            scalemode: 'width',
            showlegend: false,
        };
        var shapes = [];
        var annotations = [{
            x: clamp(data.median), y: 1, yref: 'paper', yanchor: 'bottom', showarrow: false,
            text: 'median ' + data.median.toFixed(2), font: {size: 11, color: GRAY},
        }];
        if (data.ceiling !== null && data.ceiling !== undefined) {
            shapes.push({
                type: 'line', x0: data.ceiling, x1: data.ceiling, y0: 0, y1: 1, yref: 'paper',
                line: {color: GRAY, width: 2, dash: 'dot'},
            });
            annotations.push({
                x: data.ceiling, y: 1, yref: 'paper', xanchor: 'right', yanchor: 'bottom', showarrow: false,
                text: 'ceiling', font: {size: 11, color: GRAY},
            });
        }
        var layout = {
            height: phone ? 180 : 210,
            margin: {l: 12, r: 12, t: 24, b: 36},
            xaxis: {
                range: [0, 1], fixedrange: true, zeroline: false, tickformat: '.1f', dtick: phone ? 0.2 : 0.1,
                title: {text: data.is_engineering ? 'score' : 'ceiled score', font: {size: 12}},
            },
            yaxis: {visible: false, fixedrange: true},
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
    }

    window.BenchmarkViolin = {buildFigure: buildFigure, clamp: clamp, escapeText: escapeText};
    if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('DOMContentLoaded', draw);
    }
})();
