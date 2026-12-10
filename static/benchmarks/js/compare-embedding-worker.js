'use strict';

function randomSource(seed) {
    return function () {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        return seed / 4294967296;
    };
}

// Cyclic Jacobi diagonalization gives the ranked PCA variances even when
// shuffled columns produce nearly tied eigenvalues.
function varianceSpectrum(matrix) {
    var width = matrix[0].length;
    var covariance = Array.from({length: width}, function () { return new Float64Array(width); });
    matrix.forEach(function (row) {
        for (var i = 0; i < width; i++) {
            for (var j = 0; j <= i; j++) covariance[i][j] += row[i] * row[j];
        }
    });
    var total = 0;
    covariance.forEach(function (row, i) {
        total += row[i];
        for (var j = 0; j < i; j++) covariance[j][i] = row[j];
    });
    var tolerance = total * 1e-12 / width;
    for (var sweep = 0; sweep < 50; sweep++) {
        var converged = true;
        for (var a = 0; a < width; a++) {
            for (var b = a + 1; b < width; b++) {
                var cross = covariance[a][b];
                if (Math.abs(cross) <= tolerance) continue;
                converged = false;
                var angle = 0.5 * Math.atan(2 * cross / (covariance[b][b] - covariance[a][a]));
                var c = Math.cos(angle), s = Math.sin(angle);
                covariance[a][a] -= (s / c) * cross;
                covariance[b][b] += (s / c) * cross;
                covariance[a][b] = covariance[b][a] = 0;
                for (var k = 0; k < width; k++) {
                    if (k === a || k === b) continue;
                    var left = covariance[k][a], right = covariance[k][b];
                    covariance[k][a] = covariance[a][k] = c * left - s * right;
                    covariance[k][b] = covariance[b][k] = s * left + c * right;
                }
            }
        }
        if (converged) return covariance.map(function (row, i) { return row[i] / total; })
            .sort(function (a, b) { return b - a; });
    }
    throw new Error('The permutation PCA did not converge.');
}

function permutationTest(matrix, observed, count, repeats) {
    var random = randomSource(314159);
    var spectrum = varianceSpectrum(matrix).slice(0, count);
    var nullValues = spectrum.map(function () { return []; });
    var columns = Array.from(matrix[0].keys(), function (column) {
        return Array.from(matrix.keys()).filter(function (row) { return observed[row][column]; });
    });
    var shuffled = matrix.map(function (row) { return row.slice(); });
    for (var run = 0; run < repeats; run++) {
        columns.forEach(function (rows, column) {
            for (var i = rows.length - 1; i > 0; i--) {
                var j = Math.floor(random() * (i + 1));
                var a = shuffled[rows[i]], b = shuffled[rows[j]];
                var value = a[column];
                a[column] = b[column];
                b[column] = value;
            }
        });
        var eigenvalues = varianceSpectrum(shuffled);
        nullValues.forEach(function (values, axis) { values.push(eigenvalues[axis]); });
    }
    return spectrum.map(function (value, i) {
        var values = nullValues[i].sort(function (a, b) { return a - b; });
        return {observed: value, null95: values[Math.ceil(repeats * 0.95) - 1],
            p: (1 + values.filter(function (sample) { return sample >= value - 1e-12; }).length) / (repeats + 1)};
    });
}

if (typeof module === 'object' && module.exports) {
    module.exports = {permutationTest: permutationTest, varianceSpectrum: varianceSpectrum};
} else {
    self.onmessage = function (event) {
        var input = event.data;
        try {
            self.postMessage({permutation: permutationTest(input.matrix, input.observed, input.count, 99)});
        } catch (error) {
            self.postMessage({error: error.message});
        }
    };
}
