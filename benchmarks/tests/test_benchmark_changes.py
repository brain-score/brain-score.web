"""Recorded reasons for benchmark version changes (``benchmark_changes.yaml``): loader,
lookup, and the server-side display paths (version tag, trend markers)."""
import copy
import os
import tempfile
from datetime import date, datetime, timezone as dt_timezone
from unittest import mock

import yaml
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase

from benchmarks import benchmark_changes as bc
from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, User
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


# Month of the model's first score on each recorded new version, as _first_version_months gives it.
FIRST = {('Example2015.IT-pls', 4): '2026-01', ('Example2026.V1-tau-ridgecv', 2): '2026-12'}


class TrendMarkerTests(SimpleTestCase):
    dates = ['2025-12-31', '2026-01-31', '2026-02-28', '2026-12-19']
    ys = [0.30, 0.32, 0.33, 0.35]
    edges = {'2025-11|2025-12': ['Example2015.IT-pls'], '2026-11|2026-12': ['Example2026.V1-tau-ridgecv']}

    def plot(self):
        plot = model_trends._build_trend_plot_json(self.dates, list(self.ys), 'score', self.dates[0], self.dates[-1])
        plot['trendMeta'] = {'defaultLines': ['Overall.'], 'points': [{'lines': ['p']} for _ in self.dates]}
        return plot

    def groups(self, edges=None, first=FIRST, changes=CHANGES, dates=None, ys=None):
        first = {(1,) + key: month for key, month in first.items()}  # as model 1
        return model_trends._version_change_groups(
            dates or self.dates, ys or self.ys, self.edges if edges is None else edges, (changes, first), 1)

    def overlay(self, plot, groups):
        return model_trends._apply_version_change_overlay(plot, self.dates, [(self.ys, groups, None)])

    def test_groups_by_the_month_of_the_first_new_version_score(self):
        self.assertEqual(self.groups(), {1: [(CHANGES[1], ['Example2015.IT-pls'], '2026-01')],
                                         3: [(CHANGES[0], ['Example2026.V1-tau-ridgecv'], '2026-12')]})
        # A later first score moves the mark to that month; no new-version score, no mark.
        later = {**FIRST, ('Example2015.IT-pls', 4): '2026-02'}
        self.assertEqual(sorted(self.groups(first=later)), [2, 3])
        self.assertEqual(self.groups(first={}), {})

    def test_leaf_added_later_marks_no_earlier_month_and_lists_only_matched_leaves(self):
        # Example2015.IT-pls enters the aggregate in 2026-03; Example2015.V4-pls (also named by
        # the glob) only in 2026-12. A first score in January must not mark January.
        edges = {'2026-02|2026-03': ['Example2015.IT-pls'], '2026-11|2026-12': ['Example2015.V4-pls']}
        self.assertEqual(self.groups(edges=edges), {})
        late = bc.parse_changes([_entry(date=date(2026, 12, 19), benchmarks=['Example2015.*-pls'], version=5)])
        first = {('Example2015.IT-pls', 5): '2026-12', ('Example2015.V4-pls', 5): '2026-12'}
        self.assertEqual(self.groups(edges=edges, first=first, changes=late),
                         {3: [(late[0], ['Example2015.IT-pls', 'Example2015.V4-pls'], '2026-12')]})

    def test_several_changes_in_one_month_give_one_marker(self):
        other = bc.parse_changes([_entry(date=date(2026, 1, 20), benchmarks=['Example2026.V1-tau-ridgecv'],
                                         version=3, summary='Second change.')])
        first = {**FIRST, ('Example2026.V1-tau-ridgecv', 3): '2026-01'}
        edges = {'2025-11|2025-12': ['Example2015.IT-pls', 'Example2026.V1-tau-ridgecv']}
        groups = self.groups(edges=edges, first=first, changes=CHANGES + other)
        self.assertEqual([c['summary'] for c, _, _ in groups[1]], ['Normalization corrected.', 'Second change.'])
        plot = self.overlay(self.plot(), groups)
        self.assertEqual(plot['data'][-1]['x'], ['2026-01-31', '2026-12-19'])
        self.assertEqual(len(plot['trendMeta']['points'][1]['versionChanges']), 2)

    def test_change_outside_the_aggregate_or_the_range_has_no_marker(self):
        self.assertEqual(self.groups(edges={}), {})
        self.assertEqual(self.groups(dates=self.dates[:1], ys=self.ys[:1]), {})

    def test_overlay_adds_markers_without_changing_values(self):
        plot = self.plot()
        line = dict(plot['data'][0])
        self.overlay(plot, self.groups())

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
             'benchmarks': ['Example2015.IT-pls'], 'month': '2026-01'}])
        self.assertEqual(points[3]['versionChanges'], [
            {'date': '2026-12-19', 'version': 2, 'summary': 'The score is now divided by the noise ceiling.',
             'link': '/blog/example/', 'benchmarks': ['Example2026.V1-tau-ridgecv'], 'month': '2026-12'}])
        # The month lines themselves stay as they were; other months get no changes.
        self.assertEqual([p['lines'] for p in points], [['p']] * 4)
        self.assertNotIn('versionChanges', points[0])
        self.assertEqual(plot['trendMeta']['defaultLines'], ['Overall.'])
        self.assertEqual(plot['trendMeta']['versionChangeHint'],
                         'Diamond markers: benchmark version changes. Hover or click a marker to see the reason.')
        self.assertNotIn('versionChanges', plot)

    def test_overlay_only_adds_keys_and_the_marker_trace(self):
        plot, base = self.plot(), self.plot()
        self.overlay(plot, self.groups())
        self.assertEqual(_without_version_additions(plot), base)

    def test_marker_hover_text_escapes_markup(self):
        plot = self.plot()
        change = dict(CHANGES[1], summary='Score <b>fixed</b> & <a href="x">checked</a>.')
        self.overlay(plot, self.groups(changes=[change]))
        text = plot['data'][-1]['text'][0]
        self.assertIn('Score &lt;b&gt;fixed&lt;/b&gt; &amp; &lt;a href="x"&gt;checked&lt;/a&gt;.', text)
        self.assertNotIn('<b>', text)
        # The panel entry keeps the plain text: the browser puts it in a text node.
        self.assertEqual(plot['trendMeta']['points'][1]['versionChanges'][0]['summary'], change['summary'])

    def test_unsafe_link_is_not_passed_to_the_panel(self):
        change = dict(CHANGES[0], link='//example.invalid/a')
        entry = model_trends._version_change_entry(change, ['Example2026.V1-tau-ridgecv'], '2026-12')
        self.assertEqual(entry['link'], '')

    def test_overlay_without_changes_leaves_the_plot_alone(self):
        plot = self.plot()
        self.overlay(plot, {})
        self.assertEqual(len(plot['data']), 1)
        self.assertEqual(plot, self.plot())


def _without_version_additions(plot):
    """A copy of a trend plot without what the version-change overlay may add: the marker
    traces, ``versionChanges`` on points and ``versionChangeHint``."""
    plot = copy.deepcopy(plot)
    plot['data'] = [t for t in plot['data'] if t.get('name') != 'benchmark version change']
    meta = plot.get('trendMeta') or {}
    meta.pop('versionChangeHint', None)
    for point in meta.get('points', []):
        point.pop('versionChanges', None)
    return plot


def _utc(year, month, day):
    return datetime(year, month, day, 12, tzinfo=dt_timezone.utc)


class ComparisonTrendMarkerTests(TestCase):
    """The compare page trend (``compare.trend_pair``): each model's line gets diamonds at the
    months of that model's first score on a recorded new version."""
    dates = TrendMarkerTests.dates
    edges = TrendMarkerTests.edges
    series_a = [None, 0.32, 0.33, 0.35]
    series_b = [0.20, 0.21, 0.22, None]

    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create(email='trend-markers@example.com')
        instances = {}
        for identifier, versions in (('Example2015.IT-pls', (3, 4)), ('Example2026.V1-tau-ridgecv', (1, 2))):
            benchmark_type = BenchmarkType.objects.create(identifier=identifier, domain='vision', owner=owner)
            for version in versions:
                instances[identifier, version] = BenchmarkInstance.objects.create(
                    benchmark_type=benchmark_type, version=version)
        cls.models = {name: Model.objects.create(name=name, owner=owner, domain='vision', public=name != 'model-c')
                      for name in ('model-a', 'model-b', 'model-c')}

        def score(name, identifier, version, when, value=0.3):
            row = Score.objects.create(benchmark=instances[identifier, version], model=cls.models[name],
                                       score_raw=value, score_ceiled=value, start_timestamp=when)
            Score.objects.filter(pk=row.pk).update(end_timestamp=when)  # end_timestamp is auto_now_add

        score('model-a', 'Example2015.IT-pls', 3, _utc(2025, 3, 1))
        score('model-a', 'Example2015.IT-pls', 4, _utc(2026, 2, 10))  # A: first v4 score in February
        score('model-a', 'Example2026.V1-tau-ridgecv', 2, _utc(2026, 12, 19), value=0.0)  # a zero is a score
        score('model-b', 'Example2015.IT-pls', 4, _utc(2026, 12, 19))
        score('model-b', 'Example2015.IT-pls', 4, _utc(2026, 1, 20))  # B: first v4 score in January
        score('model-b', 'Example2015.IT-pls', 4, _utc(2025, 12, 20), value=None)  # no score: not earlier
        score('model-c', 'Example2015.IT-pls', 3, _utc(2025, 3, 1))  # C: no new-version score
        score('model-c', 'Example2015.IT-pls', 4, _utc(2026, 2, 10), value=None)  # only a row without a score

    def build(self, changes, other='model-b'):
        mid_a, mid_b = self.models['model-a'].id, self.models[other].id

        def pair(mid_a, mid_b, domain, kind):
            return self.dates, list(self.series_a), list(self.series_b), 'model-a', other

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
            return model_trends.load_and_build_comparison_trend(mid_a, mid_b, 'vision')

    def test_first_version_months_in_one_query_per_request(self):
        ids = [m.id for m in self.models.values()]
        memo = {}
        with self.assertNumQueries(1), \
                mock.patch('benchmarks.benchmark_changes.load_benchmark_changes', return_value=CHANGES):
            _, first = model_trends._version_markers(ids, self.edges, memo)
            self.assertIs(model_trends._version_markers(ids, self.edges, memo)[1], first)  # rank plot
        a, b = self.models['model-a'].id, self.models['model-b'].id
        self.assertEqual(first, {(a, 'Example2015.IT-pls', 4): '2026-02', (a, 'Example2026.V1-tau-ridgecv', 2): '2026-12',
                                 (b, 'Example2015.IT-pls', 4): '2026-01'})

    def test_each_model_gets_its_own_markers_and_panel_entries(self):
        with mock.patch.object(model_trends, '_first_version_months',
                               wraps=model_trends._first_version_months) as query:
            marked = self.build(CHANGES)
        self.assertEqual(query.call_count, 1)  # shared by the score and rank plots
        plain = self.build([])
        for kind in ('score', 'rank'):
            plot, base = marked[kind], plain[kind]
            self.assertEqual(plot['data'][:-2], base['data'])
            self.assertEqual(plot['layout'], base['layout'])
            marker_a, marker_b = plot['data'][-2:]
            # A: February (its first v4 IT score) and December; B: January.
            self.assertEqual((marker_a['x'], marker_a['y']), (['2026-02-28', '2026-12-19'], [0.33, 0.35]))
            self.assertEqual((marker_b['x'], marker_b['y']), (['2026-01-31'], [0.21]))
            self.assertIn('model-b: Benchmark version change (2026-01-15, version 4)', marker_b['text'][0])
            points = plot['trendMeta']['points']
            self.assertEqual(points[1]['versionChanges'], [
                {'date': '2026-01-15', 'version': 4, 'summary': 'Normalization corrected.', 'link': '',
                 'benchmarks': ['Example2015.IT-pls'], 'month': '2026-01', 'model': 'model-b'}])
            self.assertEqual([(e['model'], e['month']) for e in points[2]['versionChanges']], [('model-a', '2026-02')])
            self.assertEqual([(e['model'], e['version']) for e in points[3]['versionChanges']], [('model-a', 2)])
            self.assertNotIn('versionChanges', points[0])
            self.assertEqual(plot['trendMeta']['defaultLines'], ['Overall.'])
            self.assertEqual(plot['trendMeta']['versionChangeHint'], model_trends.VERSION_CHANGE_SUMMARY_LINE)
            self.assertNotIn('versionChangeHint', base['trendMeta'])
        # Existing keys and values of the whole response equal the response without a record.
        self.assertEqual({k: _without_version_additions(v) for k, v in marked.items()}, plain)

    def test_private_pair_is_refused_before_the_marker_query(self):
        from django.http import Http404
        from django.test import RequestFactory
        from benchmarks.views.compare import trend_pair
        ids = self.models['model-a'].id, self.models['model-c'].id
        request = RequestFactory().get('/vision/compare/trend_pair/', {'mid_a': ids[0], 'mid_b': ids[1]})
        with mock.patch('benchmarks.views.model_trends._first_version_months') as query:
            with self.assertRaises(Http404):
                trend_pair(request, domain='vision')
        query.assert_not_called()

    def test_model_without_a_new_version_score_gets_no_marker(self):
        plot = self.build(CHANGES, other='model-c')['score']
        markers = [t for t in plot['data'] if t.get('name') == 'benchmark version change']
        self.assertEqual(len(markers), 1)  # model A only
        self.assertTrue(all(e['model'] == 'model-a'
                            for p in plot['trendMeta']['points'] for e in p.get('versionChanges', [])))
