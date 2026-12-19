const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const { createDocument } = require('./fake-dom.js');

function loadHover() {
  const document = createDocument();
  const window = {};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../trend-hover.js'), 'utf8'),
    { window, document, Array, console });
  return { H: window.BrainScoreTrendHover, document };
}

const CHANGES = [
  { date: '2026-01-15', version: 4, summary: 'Normalization corrected <b>now</b>.', link: '/blog/noise_ceiling_corrections/',
    benchmarks: ['MajajHong2015.IT-pls'] },
  { date: '2026-01-15', version: 3, summary: 'Normalization corrected.', link: '//evil.example/x',
    benchmarks: ['FreemanZiemba2013.V1-pls', 'FreemanZiemba2013.V2-pls'] },
];

test('panel shows each change of the month with a real Details link', () => {
  const { H, document } = loadHover();
  const ul = document.createElement('ul');
  H.renderAttributionList(ul, ['Jan 2026: 0.34 -> 0.36', 'More detail.'], CHANGES);

  const items = ul.children;
  assert.equal(items[0].className, 'attr-head');
  assert.equal(items[2].className, 'attr-label');
  assert.equal(items[2].textContent, 'Benchmark version changes:');

  const first = items[3];
  assert.equal(first.className, 'attr-note attr-version-change');
  // Text node: markup in the reason stays text.
  assert.equal(first.childNodes[0].nodeType, 3);
  assert.equal(first.childNodes[0].data,
    '2026-01-15, version 4: Normalization corrected <b>now</b>. (MajajHong2015.IT-pls)');
  const link = first.childNodes[2];
  assert.equal(link.tagName, 'A');
  assert.equal(link.getAttribute('href'), '/blog/noise_ceiling_corrections/');
  assert.equal(link.textContent, 'Details');
  assert.equal(link.getAttribute('aria-label'), 'Details on the version 4 change of 2026-01-15');

  // An unsafe link gets no anchor; the names are only the matched ones.
  const second = items[4];
  assert.equal(second.childNodes.length, 1);
  assert.match(second.textContent, /\(FreemanZiemba2013\.V1-pls, FreemanZiemba2013\.V2-pls\)$/);

  // No changes add nothing (the keyboard suite checks the singular label).
  for (const changes of [undefined, []]) {
    H.renderAttributionList(ul, ['Head', 'Note.'], changes);
    assert.equal(ul.children.length, 2);
  }
});

test('isSafeLink accepts single-slash paths and https URLs only', () => {
  const { H } = loadHover();
  for (const ok of ['/blog/x/', 'https://doi.org/10.1/x']) assert.equal(H.isSafeLink(ok), true, ok);
  for (const bad of ['//evil/x', '/\\evil', '/a b', 'http://x.org', 'javascript:alert(1)', 'https:///x',
                     'https://u@x.org', '', null]) {
    assert.equal(H.isSafeLink(bad), false, String(bad));
  }
});
