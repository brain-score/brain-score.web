"""Explore page: dataset tiles of the shown benchmarks (explore design, round 4).

Safe on a disposable PostgreSQL only (``web.metadata_test_settings``): the view tests
write types, instances and records with the ORM inside the test transaction. Every
identifier starts with ``Ex`` so that nothing reads rows of other tests.
"""
import ast
import re
import inspect
from unittest import skipIf
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from benchmarks.benchmark_metadata import families as families_module
from benchmarks.benchmark_metadata.families import DATASET_KEY, _range, dataset_slug
from benchmarks.benchmark_metadata.families import (build_families, dataset_fact, fact_text, family_key, layout,
                                                    page_counts, public_chip, short_method, short_metric)
from benchmarks.benchmark_metadata.paths import PATH_SETS
from benchmarks.models import BenchmarkInstance, BenchmarkMetadataRecord, BenchmarkType, User
from benchmarks.tests.test_benchmark_card import core_blocked, stored_field
from benchmarks.views import explore as explore_view

PARENTS = {
    'average_vision': None, 'neural_vision': 'average_vision', 'behavior_vision': 'average_vision',
    'engineering_vision': None, 'V1': 'neural_vision', 'IT': 'neural_vision',
    'ExNet-C-top1': 'engineering_vision', 'ExNet-C-blur-top1': 'ExNet-C-top1',
    'ExNet-C-noise-top1': 'ExNet-C-top1', 'ExNet-top1': 'engineering_vision',
    'Ex2021-top1': 'engineering_vision', 'Ex2021colour-top1': 'Ex2021-top1',
    'ExNoRecord2020.IT-pls': 'IT',
}


def bench(identifier, number, version=1, ceiling=0.5):
    return {'id': number, 'identifier': identifier, 'version': version, 'ceiling': ceiling}


def rec(dataset, template='neural', **values):
    base = {'dataset': dataset, 'template': template, 'has_card': True, 'summary': 'Same summary',
            'data_public': 'yes', 'species': 'human', 'brain_region': None, 'stimulus_count': None,
            'metric': None, 'modality': None, 'subjects': None, 'paradigm': None, 'citation': None,
            'degrees': None, 'sites': None, 'sites_unit': None}
    base.update(values)
    return base


def tiles(benchmarks, records, parents=PARENTS):
    return {f['title']: f for f in build_families('vision', benchmarks, records, parents)}


def names(group):
    return [cell['name'] for cell in group['cells']]


class DatasetRuleTests(SimpleTestCase):
    def test_family_key_joins_only_the_bases_of_the_table(self):
        self.assertEqual(family_key('NSD (surface)'), ('NSD', 'surface'))
        self.assertEqual(family_key('Marques2020 (Ringach2002)'), ('Marques2020', 'Ringach2002'))
        self.assertEqual(family_key('Gifford2022 (THINGS-EEG2)'), ('Gifford2022 (THINGS-EEG2)', None))
        self.assertEqual(family_key('Coggan2024 fMRI'), ('Coggan2024 fMRI', None))
        self.assertEqual(family_key('NSD surface'), ('NSD surface', None))

    def test_merged_dataset_has_groups_and_a_group_chip(self):
        benchmarks = [bench('Marques2020_Ringach2002-or_bandwidth', 1), bench('Marques2020_Ringach2002-peak', 2),
                      bench('Marques2020_Schiller1976-sf_bandwidth', 3)]
        records = {'marques2020_ringach2002-or_bandwidth': rec('Marques2020 (Ringach2002)'),
                   'marques2020_ringach2002-peak': rec('Marques2020 (Ringach2002)', has_card=False),
                   'marques2020_schiller1976-sf_bandwidth': rec('Marques2020 (Schiller1976)', has_card=False)}
        family = tiles(benchmarks, records)['Marques2020']
        self.assertEqual(family['n'], 3)
        self.assertEqual([g['heading'] for g in family['groups']],
                         ['Source dataset: Ringach2002 · 2', 'Source dataset: Schiller1976 · 1'])
        self.assertIn('2 source datasets', [c['text'] for c in family['chips']])
        self.assertEqual(family['note'], '2 of 3 benchmarks have no card yet.')
        self.assertEqual(names(family['groups'][0]), ['or_bandwidth', 'peak'])
        self.assertEqual(family['groups'][1]['cells'][0]['meta'], 'version 1 · no card')

    def test_one_shown_group_has_no_heading_and_no_chip(self):
        benchmarks = [bench(f'Allen2022_fmri_surface.{r}-{m}', i) for i, (r, m) in enumerate(
            (r, m) for m in ('ridge', 'rdm') for r in ('IT', 'V1', 'V2', 'V4'))]
        records = {b['identifier'].lower(): rec('NSD (surface)', brain_region=b['identifier'].split('.')[1]
                                                .split('-')[0].lower(), sites=1000 + b['id'], sites_unit='vertices')
                   for b in benchmarks}
        family = tiles(benchmarks, records)['NSD']
        self.assertEqual(family['aka'], 'Allen2022')
        self.assertEqual(family['ident'], 'Allen2022_fmri_surface.…')
        self.assertNotIn('preparations', ' '.join(c['text'] for c in family['chips']))
        group = family['groups'][0]
        self.assertIsNone(group['heading'])
        self.assertEqual(group['cols'], ['ridge', 'rdm'])
        self.assertEqual([row['name'] for row in group['rows']], ['V1', 'V2', 'V4', 'IT'])
        self.assertEqual(group['rows'][0]['cells'][0]['meta'], 'version 1 · 1,001 vertices')
        self.assertIn(('Recording sites', '1,000–1,007'), family['facts'])

    def test_engineering_fallback_tiles_are_last_and_have_no_metadata(self):
        benchmarks = [bench('ExNet-C-blur-top1', 1), bench('ExNet-C-noise-top1', 2), bench('ExNet-top1', 3),
                      bench('Ex2021colour-top1', 4), bench('Ex2021-error', 5)]
        records = {'ex2021-error': rec('Ex2021', 'behavioral')}
        out = build_families('vision', benchmarks, records, PARENTS)
        self.assertEqual([(f['title'], f['kind']) for f in out], [
            ('Ex2021', 'behavioral'), ('Ex2021 (top-1)', 'engineering'),
            ('ExNet', 'engineering'), ('ExNet-C', 'engineering')])
        net_c = out[-1]
        self.assertFalse(net_c['curated'])
        self.assertEqual((net_c['chips'], net_c['note']), ([], 'No curated metadata.'))
        self.assertEqual(names(net_c['groups'][0]), ['blur', 'noise'])
        self.assertEqual(net_c['groups'][0]['cells'][0]['meta'], 'version 1')  # no "no card" on a fallback
        self.assertEqual(out[2]['button'], 'Details')
        self.assertEqual(page_counts(out)['kinds'], {'neural': 0, 'behavioral': 1, 'engineering': 3, 'other': 0})
        self.assertEqual([p['kind'] for p in page_counts(out)['pills']], ['behavioral', 'engineering'])

    def test_benchmark_with_no_record_outside_engineering(self):
        out = tiles([bench('ExNoRecord2020.IT-pls', 1), bench('ExLoose-x', 2)], {})
        self.assertEqual(out['ExNoRecord2020']['kind'], 'neural')
        self.assertEqual(out['ExLoose-x']['kind'], 'other')
        self.assertEqual(page_counts(list(out.values()))['pills'][-1]['label'], 'Other')

    def test_domain_with_no_records_has_only_fallback_tiles(self):
        out = build_families('vision', [bench('ExNet-top1', 1), bench('ExNet-C-blur-top1', 2)], {}, PARENTS)
        self.assertTrue(all(not f['curated'] and f['kind'] == 'engineering' for f in out))
        self.assertEqual([f['title'] for f in out], ['ExNet', 'ExNet-C'])

    def test_public_chip_is_the_only_place_of_the_rule(self):
        self.assertEqual(public_chip(['yes', 'yes']), ('Public data', ''))
        self.assertEqual(public_chip(['no']), ('Private data', 'is-private'))
        self.assertEqual(public_chip(['partial']), ('Partly public', 'is-partial'))
        self.assertEqual(public_chip(['yes', 'no', 'yes']), ('2 public · 1 private', 'is-partial'))
        self.assertIsNone(public_chip([None]))

    def test_mixed_public_dataset_marks_private_cells(self):
        benchmarks = [bench('Ex2015.V4-pls', 1), bench('Ex2015public.V4-reverse_pls', 2)]
        records = {'ex2015.v4-pls': rec('Ex2015', data_public='no', brain_region='v4'),
                   'ex2015public.v4-reverse_pls': rec('Ex2015', brain_region='v4')}
        family = tiles(benchmarks, records)['Ex2015']
        self.assertEqual([c['private'] for c in family['groups'][0]['cells']], [True, False])

    def test_short_words(self):
        self.assertEqual(short_method('fMRI BOLD, EPI (3 T)'), 'fMRI')
        self.assertEqual(short_method('Subdural ECoG grids, high-gamma'), 'ECoG')
        self.assertEqual(short_method('Extracellular electrophysiology'), 'Ephys')
        self.assertEqual(short_method('Utah arrays'), 'Utah array')
        self.assertEqual(short_method('Two-photon imaging'), 'Two-photon imaging')
        self.assertEqual(short_metric('Ridge (GCV α), Pearson r, ceiled'), 'Ridge')
        self.assertEqual(short_metric('Ridge α=1, Pearson r, r²/ceiling'), 'Ridge')
        self.assertEqual(short_metric('PLS 25 components, Pearson r'), 'PLS')
        self.assertEqual(short_metric('Unbiased linear CKA, x'), 'CKA')
        self.assertIsNone(short_metric(None))

    def test_long_names_are_kept_whole(self):
        long_name = 'Ex' + 'VeryLongDatasetName' * 10
        family = tiles([bench('ExLong2026-a', 1)], {'exlong2026-a': rec(long_name)})[long_name]
        self.assertEqual(family['title'], long_name)
        self.assertTrue(family['slug'].startswith('ds-ex'))


class DatasetFactRuleTests(SimpleTestCase):
    """One rule for every dataset-level fact and chip (``families.dataset_fact``)."""
    BENCHMARKS = [bench('Ex2019.IT-a', 1), bench('Ex2019.V1-a', 2), bench('Ex2019.V4-a', 3)]

    def family(self, *values):
        records = {b['identifier'].lower(): rec('Ex2019', **v) for b, v in zip(self.BENCHMARKS, values)}
        return tiles(self.BENCHMARKS, records)['Ex2019']

    def chips(self, family):
        return [c['text'] for c in family['chips']]

    def test_the_rule_on_plain_values(self):
        self.assertEqual(fact_text(dataset_fact([4, 4, 4], _range)), '4')
        self.assertEqual(fact_text(dataset_fact([4, 10, 6], _range)), '4–10')
        self.assertEqual(fact_text(dataset_fact(['a', 'b', 'a'], lambda s: sorted(set(s))), ', '), 'a, b')
        self.assertEqual(fact_text(dataset_fact([4, None, ''], _range)), '4 (1 of 3 benchmarks)')
        self.assertEqual(fact_text(dataset_fact([4, None, 4], _range), short=True), '4 (2 of 3)')
        self.assertIsNone(dataset_fact([None, '', None], _range))
        self.assertIsNone(fact_text(None))

    def test_all_state_and_agree_gives_the_single_value(self):
        same = dict(subjects=4, stimulus_count=100, degrees=8, sites=50, metric='PLS', modality='Utah array',
                    brain_region='it', citation='A 2019', summary='One', data_public='yes', species='macaque')
        family = self.family(same, same, same)
        for chip in ('Macaque', 'IT', 'Utah array', 'PLS', '4 subjects', 'Public data'):
            self.assertIn(chip, self.chips(family))
        self.assertEqual(dict(family['facts']), {
            'Subjects': '4 subjects', 'Stimuli': '100 stimuli', 'Visual degrees': '8°', 'Recording sites': '50',
            'Metrics': 'PLS', 'Citation': 'A 2019'})
        self.assertEqual((family['summary'], family['citation']), ('One', 'A 2019'))

    def test_citation_link_only_for_one_citation_and_one_doi(self):
        one = dict(citation='A 2019', doi='10.1000/x')
        self.assertEqual(self.family(one, one)['citation_url'], 'https://doi.org/10.1000/x')
        self.assertIsNone(self.family(one, dict(one, doi='10.1000/y'))['citation_url'])
        self.assertIsNone(self.family(one, dict(one, citation='B 2020'))['citation_url'])
        self.assertIsNone(self.family(dict(one, doi='javascript:alert(1)'))['citation_url'])

    def test_all_state_and_differ_gives_the_range_or_the_list(self):
        family = self.family(
            dict(subjects=4, degrees=5, sites=10, metric='PLS', brain_region='it', data_public='no', species='human',
                 citation='A 2019', summary='One'),
            dict(subjects=10, degrees=8, sites=30, metric='RSA', brain_region='v1', data_public='yes',
                 species='macaque', citation='B 2020', summary='Two'),
            dict(subjects=6, degrees=8, sites=20, metric='PLS', brain_region='v4', data_public='yes',
                 species='human', citation='A 2019', summary='One'))
        for chip in ('Human · Macaque', 'V1 · V4 · IT', 'PLS · RSA', '4–10 subjects', '2 public · 1 private'):
            self.assertIn(chip, self.chips(family))
        facts = dict(family['facts'])
        self.assertEqual((facts['Visual degrees'], facts['Recording sites']), ('5–8°', '10–30'))
        self.assertEqual((facts['Metrics'], facts['Citation']), ('PLS, RSA', 'A 2019; B 2020'))
        self.assertEqual(family['citation'], 'A 2019 +1')
        self.assertIsNone(family['summary'])  # prose has no list: it shows only when all agree

    def test_some_state_gives_the_qualifier(self):
        family = self.family(
            dict(subjects=4, degrees=4, sites=10, metric='PLS', brain_region='v1', citation='A 2019', summary='One'),
            dict(data_public=None, species=None), dict(data_public=None, species=None))
        for chip in ('Human (1 of 3)', 'V1 (1 of 3)', 'PLS (1 of 3)', '4 subjects (1 of 3)', 'Public data (1 of 3)'):
            self.assertIn(chip, self.chips(family))
        chip = next(c for c in family['chips'] if c['text'] == 'V1 (1 of 3)')
        self.assertEqual(chip['title'], 'Brain region (stated by 1 of 3 benchmarks)')
        self.assertEqual(dict(family['facts']), {
            'Subjects': '4 subjects (1 of 3 benchmarks)', 'Visual degrees': '4° (1 of 3 benchmarks)',
            'Recording sites': '10 (1 of 3 benchmarks)', 'Metrics': 'PLS (1 of 3 benchmarks)',
            'Citation': 'A 2019 (1 of 3 benchmarks)'})
        self.assertEqual((family['citation'], family['citation_note']), ('A 2019', '(1 of 3)'))
        self.assertIsNone(family['summary'])

    def test_none_state_leaves_the_fact_out(self):
        empty = dict(data_public=None, species=None, summary=None)
        family = self.family(empty, empty, empty)
        self.assertEqual((family['chips'], family['facts']), ([], []))
        self.assertEqual((family['summary'], family['citation']), (None, ''))
        self.assertTrue(family['curated'])

    def test_behavioral_task_follows_the_rule(self):
        benchmarks = [bench('Ex2022-a', 1), bench('Ex2022-b', 2)]
        records = {'ex2022-a': rec('Ex2022', 'behavioral', paradigm='2-AFC', stimulus_count=10),
                   'ex2022-b': rec('Ex2022', 'behavioral', paradigm='4-AFC')}
        chips = [c['text'] for c in tiles(benchmarks, records)['Ex2022']['chips']]
        self.assertIn('2-AFC · 4-AFC', chips)
        self.assertIn('10 stimuli (1 of 2)', chips)


class LayoutTests(SimpleTestCase):
    @staticmethod
    def cells(*identifiers, region=None):
        return [{'identifier': i, 'region': region(i) if region else None} for i in identifiers]

    def test_condition_by_metric_matrix(self):
        ids = [f'Ex2026{c}-{m}' for m in ('error_consistency', 'accuracy_distance') for c in ('Ori', 'Fil', 'Lin')]
        result = layout(self.cells(*ids))
        self.assertEqual(result['cols'], ['error_consistency', 'accuracy_distance'])
        self.assertEqual([r['name'] for r in result['rows']], ['Ori', 'Fil', 'Lin'])

    def test_language_matrix_and_list(self):
        result = layout(self.cells('Ex2018.243sentences-ridge', 'Ex2018.384sentences-ridge',
                                   'Ex2018.243sentences-linear-shuffle', 'Ex2018.384sentences-linear-shuffle'))
        self.assertEqual(result['cols'], ['ridge', 'linear-shuffle'])
        self.assertEqual([r['name'] for r in result['rows']], ['243sentences', '384sentences'])
        self.assertEqual(names(layout(self.cells('Ex2014-ridge', 'Ex2014-linear-shuffle'))),
                         ['ridge', 'linear-shuffle'])

    def test_one_part_varies_gives_a_list(self):
        self.assertEqual(names(layout(self.cells('Ex2021colour-error_consistency', 'Ex2021edge-error_consistency'))),
                         ['colour', 'edge'])
        regions = layout(self.cells('Ex2025.IT-ridgecv', 'Ex2025.V1-ridgecv',
                                    region=lambda i: i.split('.')[1].split('-')[0].lower()))
        self.assertEqual(names(regions), ['V1', 'IT'])
        self.assertEqual(names(layout(self.cells('Ex2019.anteriorVTC-rdm'))), ['rdm'])
        self.assertEqual(names(layout(self.cells('ExNoDash2019'))), ['ExNoDash2019'])


class NoCoreImportTests(SimpleTestCase):
    def test_modules_of_the_page_do_not_import_core(self):
        for module in (families_module, explore_view):
            tree = ast.parse(inspect.getsource(module))
            imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
            imported += [node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
            self.assertFalse([name for name in imported if name.startswith('brainscore_core')], module.__name__)

    def test_field_values_are_card_paths(self):
        paths = set(PATH_SETS['neural']) | set(PATH_SETS['behavioral'])
        self.assertLessEqual(set(explore_view.FIELD_VALUES.values()), paths)


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run with web.metadata_test_settings on a disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class ExplorePageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create(email='explore-test@example.invalid')
        cls.types = {}
        for identifier, parent in PARENTS.items():
            if identifier.startswith('ExNoRecord'):
                continue
            cls.types[identifier] = BenchmarkType.objects.create(
                identifier=identifier, owner=cls.owner, visible=True,
                parent=cls.types.get(parent) if parent else None)
        cls.instances = {}
        for identifier in ('ExNet-top1', 'ExNet-C-blur-top1'):
            cls.instances[identifier] = BenchmarkInstance.objects.create(
                benchmark_type=cls.types[identifier], version=1, ceiling=None)
        cls.live('ExShown2020.V1-pls', 'ExShown2020', versions=(1, 3), region='v1',
                 summary='Shown <script>alert(1)</script> & co', citation='Ex et al. <b>2020</b>')
        cls.live('ExShown2020.IT-pls', 'ExShown2020', region='it',
                 summary='Shown <script>alert(1)</script> & co', citation='Ex et al. <b>2020</b>')
        # Not shown: a hidden type, and a record with no type row.
        hidden = BenchmarkType.objects.create(identifier='ExHidden2021-x', owner=cls.owner, visible=False)
        BenchmarkInstance.objects.create(benchmark_type=hidden, version=1, ceiling=0.3)
        cls.record('ExHidden2021-x', 'ExHiddenDataset')
        cls.record('ExNoType2022-x', 'ExNoTypeDataset')
        cls.record('ExShown2020.V2-pls', 'ExShown2020 (volume)')  # same base, no type row
        # Language: one record of its own.
        language_type = BenchmarkType.objects.create(identifier='ExLang2018-ridge', domain='language',
                                                     owner=cls.owner, visible=True)
        cls.instances['ExLang2018-ridge'] = BenchmarkInstance.objects.create(
            benchmark_type=language_type, version=1, ceiling=0.25)
        cls.record('ExLang2018-ridge', 'ExLang2018', domain='language', region='language_network',
                   modality='fMRI BOLD, EPI (3 T)')

    @classmethod
    def live(cls, identifier, dataset, versions=(1,), region=None, **values):
        kind = BenchmarkType.objects.create(identifier=identifier, owner=cls.owner, visible=True,
                                            parent=cls.types['V1'])
        for version in versions:
            cls.instances[identifier] = BenchmarkInstance.objects.create(benchmark_type=kind, version=version,
                                                                         ceiling=0.81234)
        cls.record(identifier, dataset, region=region, **values)

    @classmethod
    def record(cls, identifier, dataset, domain='vision', region=None, summary='', citation=None,
               modality='Extracellular electrophysiology'):
        fields = {'/recording/modality': stored_field(modality),
                  '/common/metric_type': stored_field('PLS, Pearson r'),
                  '/subjects/number_of_subjects': stored_field(2),
                  '/stimulus_presentation/visual_degrees': stored_field(None, missing='not_stated')}
        if citation:
            fields['/common/citation'] = stored_field(citation)
        BenchmarkMetadataRecord.objects.create(
            domain=domain, identifier=identifier, template='neural', dataset=dataset, has_card=True,
            summary=summary, data_public='yes', species='macaque' if domain == 'vision' else 'human',
            brain_region=region, tasks=[], fields=fields)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def get(self, domain='vision'):
        response = self.client.get(f'/{domain}/explore/')
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_shown_set_is_the_set_of_today(self):
        html = self.get()
        self.assertIn('3 datasets · 4 benchmarks', html)
        for absent in ('ExHidden', 'ExNoType', 'volume', 'ExShown2020.V2-pls', 'ExLang2018'):
            self.assertNotIn(absent, html)
        self.assertIn(f"/benchmark/vision/{self.instances['ExShown2020.V1-pls'].id}", html)  # latest version
        self.assertIn('version 3', html)
        self.assertIn('<small>ceiling</small> 0.812', html)
        self.assertIn('<small>ceiling not stated</small>', html)

    def test_tiles_chips_and_panel(self):
        html = self.get()
        self.assertIn('id="ds-exshown2020"', html)
        self.assertIn('aria-controls="ds-exshown2020"', html)
        for chip in ('Macaque', 'V1 · IT', 'Ephys', 'PLS', '2 subjects', 'Public data'):
            self.assertIn(f'>{chip}</span>', html)
        self.assertIn('No curated metadata</span>', html)
        self.assertNotIn('confidence', html.lower())
        self.assertNotIn('verified', html.lower())
        self.assertIn('data-kind="engineering"', html)

    def test_panel_has_the_dataset_column_and_asks_samples_lazily(self):
        html = self.get()
        self.assertIn('<aside class="explore-panel-side" aria-label="ExShown2020 dataset">', html)
        self.assertIn('data-explore-samples="/vision/explore/samples/ds-exshown2020/" hidden', html)
        self.assertIn('<div class="explore-sample-grid"></div>', html)  # no sample lookup at page load
        self.assertNotIn('{#', html)

    def samples(self, key, fake, query=''):
        with patch.object(explore_view, 'sample_stimuli', fake):
            return self.client.get(f'/vision/explore/samples/{key}/{query}')

    @staticmethod
    def fake_samples(calls, with_samples=()):
        def fake(key, count=10):
            calls.append((key, count))
            return [f'/static/{key}/{n}.png' for n in range(count)] if key in with_samples else []
        return fake

    def test_samples_view_resolves_the_live_benchmarks_of_the_dataset(self):
        calls = []
        fake = self.fake_samples(calls, with_samples={'ExShown2020.V1-pls_v3'})
        response = self.samples('ds-exshown2020', fake, query='?b=ExHidden2021-x_v1')
        self.assertEqual(response.json()['urls'], [f'/static/ExShown2020.V1-pls_v3/{n}.png' for n in range(8)])
        # the shown benchmarks of the dataset only, latest version; never the client's ?b=
        self.assertEqual(calls, [('ExShown2020.IT-pls_v1', 1), ('ExShown2020.V1-pls_v3', 1),
                                 ('ExShown2020.V1-pls_v3', 8)])

    def test_samples_view_caches_per_dataset_not_per_query_string(self):
        calls = []
        fake = self.fake_samples(calls)
        self.assertEqual(self.samples('ds-exshown2020', fake).json(), {'urls': []})
        first = len(calls)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.samples('ds-exshown2020', fake, query='?x=1').json(), {'urls': []})
            self.assertEqual(self.samples('ds-exnet', fake, query='?y=2').json(), {'urls': []})
        self.assertEqual(len(queries), 0)  # the dataset map is cached with the first request
        self.assertEqual(len(calls), first + 1)  # ds-exnet: one check; ds-exshown2020 from the cache

    def test_samples_view_refuses_unknown_and_hidden_datasets(self):
        calls = []
        fake = self.fake_samples(calls)
        for key in ('ds-nothing', 'ds-exhiddendataset', 'ds-exnotypedataset', 'ExShown2020', 'ds-' + 'a' * 81,
                    'ds-EXSHOWN2020', 'ds-ex_shown'):
            self.assertEqual(self.samples(key, fake).status_code, 404, key)
        self.assertEqual(calls, [])

    def test_samples_view_takes_every_slug_the_page_makes(self):
        long_title = 'Ex_Long ' + 'very long dataset name ' * 10
        slugs = [dataset_slug(title, 3, set()) for title in ('Ex_Under2020', long_title)]
        slugs.append(dataset_slug(long_title, 12345, {slugs[1]}))  # a second dataset with the same cut
        self.assertEqual(slugs[0], 'ds-ex_under2020')
        for slug in slugs:
            self.assertTrue(DATASET_KEY.fullmatch(slug), slug)
            calls = []
            with patch.object(explore_view, '_sample_keys', lambda domain, slug=slug: {slug: ['ExU_v1']}):
                response = self.samples(slug, self.fake_samples(calls, with_samples={'ExU_v1'}))
            self.assertEqual(response.status_code, 200, slug)
            self.assertEqual(len(response.json()['urls']), 8)

    def test_samples_view_caps_the_file_checks(self):
        calls = []
        with patch.object(explore_view, '_sample_keys', lambda domain: {'ds-big': [f'Big{n}_v1' for n in range(100)]}):
            self.assertEqual(self.samples('ds-big', self.fake_samples(calls)).json(), {'urls': []})
        self.assertEqual(len(calls), explore_view.SAMPLE_CANDIDATES)

    def test_record_text_is_escaped(self):
        html = self.get()
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('Shown &lt;script&gt;alert(1)&lt;/script&gt; &amp; co', html)
        self.assertIn('Ex et al. &lt;b&gt;2020&lt;/b&gt;', html)
        self.assertNotIn('<b>2020</b>', html)
        self.assertIn('data-search="exshown2020', html)

    def test_model_lists_are_sorted_columns_with_letters(self):
        """Case-insensitive natural order, letter headings on the full set, links as before."""
        from benchmarks.models import Model
        for name in ('resnet-101', 'Resnet-18', 'alexnet', '2stream', 'VGG_16'):
            Model.objects.create(name=name, owner=self.owner, public=True, domain='vision')
        Model.objects.create(name='zeta_ref', owner=self.owner, public=True, domain='vision', group='reference')
        Model.objects.create(name='hidden', owner=self.owner, public=False, domain='vision')
        html = self.get()
        names = re.findall(r'<a class="explore-model" href="/model/vision/\d+">([^<]*)</a>', html)
        self.assertEqual(names, ['zeta_ref', '2stream', 'alexnet', 'Resnet-18', 'resnet-101', 'VGG_16'])
        self.assertEqual(re.findall(r'<h4 class="explore-model-letter">([^<]*)</h4>', html), ['0–9', 'A', 'R', 'V'])
        self.assertIn('Reference Models (1)', html)
        model = Model.objects.get(name='alexnet')
        self.assertIn(f'<a class="explore-model" href="/model/vision/{model.id}">alexnet</a>', html)
        self.assertNotIn('model-tag', html)

    def test_model_order_is_natural_and_case_insensitive(self):
        names = ['b10', 'B2', 'a', 'b1']
        self.assertEqual(sorted(names, key=explore_view.model_order), ['a', 'b1', 'B2', 'b10'])

    def test_model_order_takes_a_name_with_a_superscript_digit(self):
        # '²' passes str.isdigit but int('²') raises: only decimal runs become numbers
        names = ['resnet1²', 'resnet10', 'resnet2']
        self.assertEqual(sorted(names, key=explore_view.model_order), ['resnet1²', 'resnet2', 'resnet10'])

    def test_stacked_layout_structure(self):
        """One column: benchmarks, then models, in one wrapper; headings keep their levels."""
        html = self.get()
        layout = html.index('<div class="explore-layout">')
        benchmarks = html.index('<section class="explore-benchmarks"')
        models = html.index('<section class="explore-models"')
        self.assertTrue(layout < benchmarks < models)
        self.assertNotIn('explore-models-list', html)
        for heading in ('<h2 class="title is-4" id="explore-benchmarks-title">Benchmarks</h2>',
                        'public Models</h2>', '<h3 class="title is-5">Full set of models</h3>'):
            self.assertIn(heading, html)

    def test_language_domain(self):
        html = self.get('language')
        self.assertIn('1 dataset · 1 benchmark', html)
        self.assertIn('>Language network</span>', html)
        self.assertIn('>Human</span>', html)
        self.assertIn('>fMRI</span>', html)
        self.assertNotIn('ExShown2020', html)

    def test_query_count_is_constant(self):
        with CaptureQueriesContext(connection) as small:
            self.get()
        cache.clear()
        for number in range(6):
            self.live(f'ExMore{2000 + number}.V1-pls', f'ExMore{2000 + number}', region='v1')
        with CaptureQueriesContext(connection) as large:
            html = self.get()
        self.assertIn('9 datasets · 10 benchmarks', html)
        self.assertEqual(len(small), len(large))
        self.assertEqual(len(large), 6)  # 3 model queries as before, benchmarks, records, type tree

    def test_anonymous_page_is_cached(self):
        self.get()
        with CaptureQueriesContext(connection) as again:
            self.get()
        self.assertEqual(len(again), 0)

    def test_page_renders_with_core_blocked(self):
        with core_blocked():
            with self.assertRaises(ImportError):
                __import__('brainscore_core.metadata')
            html = self.get()
        self.assertIn('ds-exshown2020', html)
