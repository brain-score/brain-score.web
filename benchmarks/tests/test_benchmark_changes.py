"""Recorded reasons for benchmark version changes (``benchmark_changes.yaml``): loader,
lookup, and the server-side display paths (version tag, trend markers)."""
import copy
import os
import tempfile
from datetime import date
from unittest import mock

import yaml
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from benchmarks import benchmark_changes as bc
from benchmarks.views import model_trends


def _entry(**overrides):
    entry = {'date': date(2026, 12, 19), 'benchmarks': ['Example2026.V1-tau-ridgecv'], 'version': 2,
             'summary': 'The score is now divided by the noise ceiling.', 'link': '/blog/example/'}
    entry.update(overrides)
    return entry


CHANGES = bc.parse_changes([
    _entry(),
    _entry(date=date(2026, 1, 15), benchmarks=['Example2015.*-pls'], version=4,
           summary='Normalization corrected.', link=''),
])


class ParseChangesTests(SimpleTestCase):
    def test_valid_entries_are_sorted_newest_first(self):
        self.assertEqual([c['date'] for c in CHANGES], [date(2026, 12, 19), date(2026, 1, 15)])
        self.assertEqual(CHANGES[0]['benchmarks'], ['Example2026.V1-tau-ridgecv'])
        self.assertEqual(CHANGES[1]['link'], '')

    def test_empty_file_gives_no_changes(self):
        self.assertEqual(bc.parse_changes(None), [])

    def test_invalid_entries_are_refused(self):
        cases = {
            'missing summary': [_entry(summary='')],
            'missing benchmarks': [_entry(benchmarks=[])],
            'date as text': [_entry(date='19.12.2026')],
            'version zero': [_entry(version=0)],
            'version as text': [_entry(version='2')],
            'version as bool': [_entry(version=True)],
            'benchmark not text': [_entry(benchmarks=[3])],
            'version suffix in name': [_entry(benchmarks=['Example2026.V1-tau-ridgecv_v2'])],
            'unknown field': [_entry(slug='new')],
            'two-line summary': [_entry(summary='one\ntwo')],
            'unsafe link': [_entry(link='javascript:alert(1)')],
            'network path': [_entry(link='//example.invalid/a')],
            'backslash path': [_entry(link='/\\example.invalid/a')],
            'http link': [_entry(link='http://example.org/a')],
            'https without host': [_entry(link='https:///a')],
            'control character': [_entry(link='/blog/a\x00b')],
            'non-text field name': [{**_entry(), 7: 'x'}],
            'same benchmark version twice': [_entry(), _entry(date=date(2026, 12, 20))],
            'not a list': {'date': date(2026, 1, 1)},
            'entry not a mapping': ['text'],
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaises(bc.BenchmarkChangesError):
                bc.parse_changes(raw)


class RepositoryFileTests(SimpleTestCase):
    """The committed file must load; a broken file would silently show no reasons."""

    def test_committed_file_is_valid(self):
        with open(bc.CHANGES_FILE, encoding='utf-8') as f:
            changes = bc.parse_changes(yaml.safe_load(f))
        self.assertEqual(len(changes), 8)
        named = [p for c in changes for p in c['benchmarks']]
        self.assertFalse([p for p in named if p.startswith('Coggan2024')])
        self.assertEqual(len(named), len(set(named)))
        self.assertTrue(all(c['link'] == '/blog/noise_ceiling_corrections/' for c in changes))

    def test_committed_file_answers_the_known_versions(self):
        changes = bc.load_benchmark_changes()
        self.assertEqual(bc.find_change('MajajHong2015.IT-pls_v4', changes=changes)['date'], date(2026, 1, 15))
        self.assertEqual(bc.find_change('Gifford2022.IT-ridgecv', 3, changes=changes)['date'], date(2026, 2, 23))
        self.assertEqual(bc.find_change('Zerbe2026_fmri.V4-ood-ridgecv_v2', changes=changes)['date'],
                         date(2026, 12, 19))
        self.assertEqual(bc.find_change('Zerbe2026_fmri_persubject.IT-tau-ridgecv_v2', changes=changes)['date'],
                         date(2026, 12, 19))
        december = [p for c in changes if c['date'] == date(2026, 12, 19) for p in c['benchmarks']]
        self.assertEqual(len(december), 17)
        self.assertIsNone(bc.find_change('Zerbe2026_fmri.V4-ood-ridgecv_v1', changes=changes))
        self.assertIsNone(bc.find_change('Zerbe2026_fmri.V4-cka_v2', changes=changes))
        self.assertIsNone(bc.find_change('Coggan2024_fMRI.V1-rdm_v2', changes=changes))


class LinkTests(SimpleTestCase):
    def test_safe_links(self):
        for link in ('/blog/noise_ceiling_corrections/', '/vision/leaderboard/?new=x#top',
                     'https://doi.org/10.1371/journal.pcbi.1014999', 'https://github.com/brain-score/vision/pull/2766'):
            with self.subTest(link):
                self.assertTrue(bc.is_safe_link(link))

    def test_unsafe_links(self):
        for link in ('//example.invalid/a', '/\\example.invalid/a', '/a\\b', '/a b', '/a\tb', '/a\nb',
                     '/a\x01', '/a\x7f', 'https://', 'https:///a', 'http://example.org', 'HTTPS://example.org',
                     'https://user:pw@example.org/', 'https://example.org/a b', 'https:\\\\example.org',
                     'javascript:alert(1)', 'blog/a', '', None):
            with self.subTest(link):
                self.assertFalse(bc.is_safe_link(link))


class LoaderTests(SimpleTestCase):
    def write(self, path, data, stamp):
        mode = 'wb' if isinstance(data, bytes) else 'w'
        with open(path, mode, **({} if mode == 'wb' else {'encoding': 'utf-8'})) as f:
            f.write(data)
        os.utime(path, ns=(1, stamp))

    def test_any_load_error_gives_an_empty_list_and_a_valid_file_loads_again(self):
        valid = yaml.safe_dump([_entry()])
        broken = {
            'impossible date': '- date: 2026-02-30\n  benchmarks: [A.IT-pls]\n  version: 2\n  summary: s\n',
            'non-text key': valid.rstrip('\n') + '\n  7: extra\n',
            'invalid utf-8': b'- date: 2026-12-19\n  summary: \xff\xfe\n',
            'yaml syntax': '- date: [unclosed\n',
            'validation': '- date: 2026-12-19\n  version: two\n',
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'benchmark_changes.yaml')
            stamp = 1_000_000_000_000_000_000
            for name, data in broken.items():
                with self.subTest(name):
                    stamp += 1_000_000_000
                    self.write(path, valid, stamp)
                    self.assertEqual(len(bc.load_benchmark_changes(path)), 1)
                    stamp += 1_000_000_000
                    self.write(path, data, stamp)
                    with self.assertLogs('benchmarks.benchmark_changes', level='ERROR'):
                        self.assertEqual(bc.load_benchmark_changes(path), [])
                    stamp += 1_000_000_000
                    self.write(path, valid, stamp)
                    self.assertEqual(len(bc.load_benchmark_changes(path)), 1)

    def test_an_unexpected_error_is_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'benchmark_changes.yaml')
            self.write(path, yaml.safe_dump([_entry()]), 5_000_000_000_000_000_000)
            with mock.patch.object(bc, 'parse_changes', side_effect=RuntimeError('boom')), \
                    self.assertLogs('benchmarks.benchmark_changes', level='ERROR'):
                self.assertEqual(bc.load_benchmark_changes(path), [])
            self.write(path, yaml.safe_dump([_entry()]), 6_000_000_000_000_000_000)
            self.assertEqual(len(bc.load_benchmark_changes(path)), 1)

    def test_reloads_after_the_file_changes_and_survives_a_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'benchmark_changes.yaml')
            with open(path, 'w', encoding='utf-8') as f:
                yaml.safe_dump([_entry()], f)
            self.assertEqual(len(bc.load_benchmark_changes(path)), 1)
            self.assertIs(bc.load_benchmark_changes(path), bc.load_benchmark_changes(path))  # cached

            with open(path, 'w', encoding='utf-8') as f:
                yaml.safe_dump([_entry(), _entry(benchmarks=['Other2026.IT-pls'])], f)
            os.utime(path, ns=(1, 2_000_000_000_000_000_000))
            self.assertEqual(len(bc.load_benchmark_changes(path)), 2)

            with open(path, 'w', encoding='utf-8') as f:
                f.write('- date: 2026-12-19\n  version: two\n')
            os.utime(path, ns=(1, 3_000_000_000_000_000_000))
            with self.assertLogs('benchmarks.benchmark_changes', level='ERROR'):
                self.assertEqual(bc.load_benchmark_changes(path), [])

    def test_missing_file_gives_no_changes(self):
        self.assertEqual(bc.load_benchmark_changes('/nonexistent/benchmark_changes.yaml'), [])


class LookupTests(SimpleTestCase):
    def test_split_identifier(self):
        self.assertEqual(bc.split_identifier('Example2015.IT-pls_v4'), ('Example2015.IT-pls', 4))
        self.assertEqual(bc.split_identifier('Example2026_fmri.V1-ridgecv'), ('Example2026_fmri.V1-ridgecv', None))
        self.assertEqual(bc.split_identifier(''), ('', None))

    def test_find_change_by_suffix_or_explicit_version(self):
        self.assertEqual(bc.find_change('Example2026.V1-tau-ridgecv_v2', changes=CHANGES), CHANGES[0])
        self.assertEqual(bc.find_change('Example2026.V1-tau-ridgecv', 2, changes=CHANGES), CHANGES[0])
        self.assertEqual(bc.find_change('Example2026.V1-tau-ridgecv_v9', '2', changes=CHANGES), CHANGES[0])
        self.assertIsNone(bc.find_change('Example2026.V1-tau-ridgecv', 1, changes=CHANGES))
        self.assertIsNone(bc.find_change('Example2026.V1-tau-ridgecv', None, changes=CHANGES))
        self.assertIsNone(bc.find_change('Example2026.V1-tau-ridgecv', 'x', changes=CHANGES))

    def test_glob_patterns_match_the_version_free_name(self):
        self.assertEqual(bc.find_change('Example2015.V4-pls_v4', changes=CHANGES), CHANGES[1])
        self.assertIsNone(bc.find_change('Example2015public.V4-pls_v4', changes=CHANGES))

    def test_changes_for_benchmark_newest_version_first(self):
        changes = bc.parse_changes([_entry(version=2), _entry(version=3, date=date(2026, 12, 30))])
        self.assertEqual([c['version'] for c in bc.changes_for_benchmark('Example2026.V1-tau-ridgecv_v3', changes)],
                         [3, 2])
        self.assertEqual(bc.changes_for_benchmark('Unrelated.IT-pls', changes), [])

    def test_changes_for_client_lists_only_shown_fields(self):
        fields = ['Example2026.V1-tau-ridgecv_v2', 'Example2015.IT-pls_v4', 'Unrelated.IT-pls_v1']
        out = bc.changes_for_client(fields, CHANGES)
        self.assertEqual(out, [
            {'date': '2026-12-19', 'version': 2, 'summary': CHANGES[0]['summary'], 'link': '/blog/example/',
             'fields': ['Example2026.V1-tau-ridgecv_v2']},
            {'date': '2026-01-15', 'version': 4, 'summary': 'Normalization corrected.', 'link': '',
             'fields': ['Example2015.IT-pls_v4']},
        ])
        self.assertEqual(bc.changes_for_client(['Unrelated.IT-pls_v1'], CHANGES), [])

    def test_tooltip(self):
        self.assertEqual(bc.change_tooltip(CHANGES[0]),
                         'Version 2 (2026-12-19): The score is now divided by the noise ceiling.')


@mock.patch.object(bc, 'load_benchmark_changes', return_value=CHANGES)
class VersionTagTests(SimpleTestCase):
    def render(self, **context):
        return render_to_string('benchmarks/benchmark_version.html', context)

    def test_recorded_version_links_to_details_with_tooltip(self, _load):
        html = self.render(version=2, identifier='Example2026.V1-tau-ridgecv_v2')
        self.assertIn('<a href="/blog/example/"', html)
        self.assertIn('title="Version 2 (2026-12-19): The score is now divided by the noise ceiling."', html)
        self.assertIn('aria-label="Benchmark version 2.', html)
        self.assertIn('>v2</a>', html)

    def test_recorded_version_without_link_is_focusable(self, _load):
        html = self.render(version=4, identifier='Example2015.IT-pls_v4')
        self.assertIn('tabindex="0"', html)
        self.assertIn('title="Version 4 (2026-01-15): Normalization corrected."', html)
        self.assertNotIn('<a ', html)

    def test_version_without_record_and_without_identifier_is_unchanged(self, _load):
        for context in ({'version': 1, 'identifier': 'Example2026.V1-tau-ridgecv_v1'}, {'version': 3}):
            with self.subTest(context):
                html = self.render(**context)
                self.assertIn('<span title="benchmark version" class="tag benchmark-version">v', html)
                self.assertNotIn('benchmark-version--changed', html)
        self.assertEqual(self.render(version=None).strip(), '')


class TrendMarkerTests(SimpleTestCase):
    dates = ['2025-12-31', '2026-01-31', '2026-02-28', '2026-12-19']
    ys = [0.30, 0.32, 0.33, 0.35]
    edges = {'2025-11|2025-12': ['Example2015.IT-pls'], '2026-11|2026-12': ['Example2026.V1-tau-ridgecv']}

    def plot(self):
        plot = model_trends._build_trend_plot_json(self.dates, list(self.ys), 'score', self.dates[0], self.dates[-1])
        plot['trendMeta'] = {'defaultLines': ['Overall.'], 'points': [{'lines': ['p']} for _ in self.dates]}
        return plot

    def test_groups_by_plotted_month_and_aggregate_leaves(self):
        groups = model_trends._version_change_groups(self.dates, self.ys, self.edges, CHANGES)
        self.assertEqual(groups, {1: [(CHANGES[1], ['Example2015.IT-pls'])],
                                  3: [(CHANGES[0], ['Example2026.V1-tau-ridgecv'])]})

    def test_leaf_added_later_marks_no_earlier_month_and_lists_only_matched_leaves(self):
        # Example2015.IT-pls enters the aggregate in 2026-03; Example2015.V4-pls (also named by
        # the glob) only in 2026-12. The January change must not mark January.
        edges = {'2026-02|2026-03': ['Example2015.IT-pls'], '2026-11|2026-12': ['Example2015.V4-pls']}
        self.assertEqual(model_trends._version_change_groups(self.dates, self.ys, edges, CHANGES), {})
        late = bc.parse_changes([_entry(date=date(2026, 12, 19), benchmarks=['Example2015.*-pls'], version=5)])
        self.assertEqual(model_trends._version_change_groups(self.dates, self.ys, edges, late),
                         {3: [(late[0], ['Example2015.IT-pls', 'Example2015.V4-pls'])]})
        march = bc.parse_changes([_entry(date=date(2026, 2, 10), benchmarks=['Example2015.*-pls'], version=5)])
        self.assertEqual(model_trends._version_change_groups(self.dates, self.ys, edges, march), {})

    def test_change_outside_the_aggregate_or_the_range_has_no_marker(self):
        self.assertEqual(model_trends._version_change_groups(self.dates, self.ys, {}, CHANGES), {})
        self.assertEqual(model_trends._version_change_groups(self.dates[:1], self.ys[:1], self.edges, CHANGES), {})

    def test_overlay_adds_markers_without_changing_values(self):
        plot = self.plot()
        line = dict(plot['data'][0])
        groups = model_trends._version_change_groups(self.dates, self.ys, self.edges, CHANGES)
        model_trends._apply_version_change_overlay(plot, self.dates, self.ys, groups)

        self.assertEqual(plot['data'][0], line)
        marker = plot['data'][1]
        self.assertEqual(marker['mode'], 'markers')
        self.assertEqual(marker['x'], ['2026-01-31', '2026-12-19'])
        self.assertEqual(marker['y'], [0.32, 0.35])
        self.assertEqual(marker['customdata'], [[1], [3]])
        self.assertIn('Normalization corrected.', marker['text'][0])
        points = plot['trendMeta']['points']
        self.assertEqual(points[1]['versionChanges'], [
            {'date': '2026-01-15', 'version': 4, 'summary': 'Normalization corrected.', 'link': '',
             'benchmarks': ['Example2015.IT-pls']}])
        self.assertEqual(points[3]['versionChanges'], [
            {'date': '2026-12-19', 'version': 2, 'summary': 'The score is now divided by the noise ceiling.',
             'link': '/blog/example/', 'benchmarks': ['Example2026.V1-tau-ridgecv']}])
        # The month lines themselves stay as they were; other months get no changes.
        self.assertEqual([p['lines'] for p in points], [['p']] * 4)
        self.assertNotIn('versionChanges', points[0])
        self.assertEqual(plot['trendMeta']['defaultLines'], ['Overall.'])
        self.assertEqual(plot['trendMeta']['versionChangeHint'],
                         'Diamond markers: benchmark version changes. Hover or click a marker to see the reason.')
        self.assertNotIn('versionChanges', plot)

    def test_overlay_only_adds_keys_and_the_marker_trace(self):
        plot, base = self.plot(), self.plot()
        groups = model_trends._version_change_groups(self.dates, self.ys, self.edges, CHANGES)
        model_trends._apply_version_change_overlay(plot, self.dates, self.ys, groups)
        self.assertEqual(_without_version_additions(plot), base)

    def test_marker_hover_text_escapes_markup(self):
        plot = self.plot()
        change = dict(CHANGES[1], summary='Score <b>fixed</b> & <a href="x">checked</a>.')
        groups = model_trends._version_change_groups(self.dates, self.ys, self.edges, [change])
        model_trends._apply_version_change_overlay(plot, self.dates, self.ys, groups)
        text = plot['data'][-1]['text'][0]
        self.assertIn('Score &lt;b&gt;fixed&lt;/b&gt; &amp; &lt;a href="x"&gt;checked&lt;/a&gt;.', text)
        self.assertNotIn('<b>', text)
        # The panel entry keeps the plain text: the browser puts it in a text node.
        self.assertEqual(plot['trendMeta']['points'][1]['versionChanges'][0]['summary'], change['summary'])

    def test_unsafe_link_is_not_passed_to_the_panel(self):
        change = dict(CHANGES[0], link='//example.invalid/a')
        entry = model_trends._version_change_entry(change, ['Example2026.V1-tau-ridgecv'])
        self.assertEqual(entry['link'], '')

    def test_overlay_without_changes_leaves_the_plot_alone(self):
        plot = self.plot()
        model_trends._apply_version_change_overlay(plot, self.dates, self.ys, {})
        self.assertEqual(len(plot['data']), 1)
        self.assertEqual(plot, self.plot())


def _without_version_additions(plot):
    """A copy of a trend plot without what the version-change overlay may add: the marker
    trace, ``versionChanges`` on points and ``versionChangeHint``."""
    plot = copy.deepcopy(plot)
    plot['data'] = [t for t in plot['data'] if t.get('name') != 'benchmark version change']
    meta = plot.get('trendMeta') or {}
    meta.pop('versionChangeHint', None)
    for point in meta.get('points', []):
        point.pop('versionChanges', None)
    return plot


class ComparisonTrendMarkerTests(SimpleTestCase):
    """The compare page trend (``compare.trend_pair``) gets the same markers and panel data."""
    dates = TrendMarkerTests.dates
    edges = TrendMarkerTests.edges
    series_a = [None, 0.32, 0.33, 0.35]
    series_b = [0.20, 0.21, 0.22, None]

    def build(self, changes):
        def pair(mid_a, mid_b, domain, kind):
            return self.dates, list(self.series_a), list(self.series_b), 'model-a', 'model-b'

        def meta(dates, kind, *args, **kwargs):
            return {'kind': kind, 'defaultLines': ['Overall.'], 'points': [{'lines': [d]} for d in dates]}

        mt = 'benchmarks.views.model_trends.'
        with mock.patch(mt + '_load_focal_coverage_deltas', return_value={}), \
                mock.patch(mt + '_load_month_benchmark_edges', return_value=self.edges), \
                mock.patch(mt + '_load_new_models_by_month', return_value={}), \
                mock.patch(mt + '_load_comparison_rank_df', return_value=None), \
                mock.patch(mt + '_load_focal_scored_new_leaves', return_value={}), \
                mock.patch(mt + '_load_scored_new_leaf_values', return_value={}), \
                mock.patch(mt + '_aligned_pair_series', side_effect=pair), \
                mock.patch(mt + '_build_comparison_trend_meta', side_effect=meta), \
                mock.patch('benchmarks.benchmark_changes.load_benchmark_changes', return_value=changes):
            return model_trends.load_and_build_comparison_trend(1, 2, 'vision')

    def test_markers_and_panel_entries_on_score_and_rank(self):
        marked, plain = self.build(CHANGES), self.build([])
        for kind in ('score', 'rank'):
            plot, base = marked[kind], plain[kind]
            # The plotted model lines and the layout are unchanged; one marker trace is added.
            self.assertEqual(plot['data'][:-1], base['data'])
            self.assertEqual(plot['layout'], base['layout'])
            marker = plot['data'][-1]
            self.assertEqual(marker['marker']['symbol'], 'diamond')
            self.assertEqual(marker['x'], ['2026-01-31', '2026-12-19'])
            # On model A where it has a value, else on model B.
            self.assertEqual(marker['y'], [0.32, 0.35])
            points = plot['trendMeta']['points']
            self.assertEqual(points[1]['versionChanges'], [
                {'date': '2026-01-15', 'version': 4, 'summary': 'Normalization corrected.', 'link': '',
                 'benchmarks': ['Example2015.IT-pls']}])
            self.assertEqual(points[3]['versionChanges'][0]['benchmarks'], ['Example2026.V1-tau-ridgecv'])
            self.assertNotIn('versionChanges', points[0])
            self.assertEqual(plot['trendMeta']['defaultLines'], ['Overall.'])
            self.assertEqual(plot['trendMeta']['versionChangeHint'], model_trends.VERSION_CHANGE_SUMMARY_LINE)
            self.assertNotIn('versionChangeHint', base['trendMeta'])
        # Existing keys and values of the whole response equal the response without a record.
        self.assertEqual({k: _without_version_additions(v) for k, v in marked.items()}, plain)
