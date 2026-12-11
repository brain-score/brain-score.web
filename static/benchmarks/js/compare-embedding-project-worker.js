'use strict';
// Runs the PCA projection of compare-embedding.js off the page's main thread.
// The page sends the script URL of compare-embedding.js, so both threads run the same code.
self.onmessage = function (event) {
    var input = event.data;
    try {
        if (!self.CompareEmbeddingCore) importScripts(input.coreUrl);
        var output = self.CompareEmbeddingCore.projectionMessage(input);
        output.id = input.id;
        self.postMessage(output);
    } catch (error) {
        self.postMessage({id: input.id, failure: error.message || String(error)});
    }
};
