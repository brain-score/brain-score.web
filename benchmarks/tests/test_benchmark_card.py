"""Job W2: benchmark card, leaderboard filter values, model page values and the
benchmark context view (infrastructure design web/metadata/benchmarks/design.md,
sections 5.4, 7 and 10.1).

Pages that only show metadata must work without ``brainscore_core``:
``CoreBlockedPageTests`` renders them with core blocked, and
``CoreDriftGuardTests`` keeps the website path tables equal to core.

Safe on the shared web_tests database: every row has an identifier of its own
(``W2Card...``), every assertion reads only those rows, and nothing commits
outside the test transaction. The test that refreshes the materialized view
skips there, as the other view tests do.
"""
import copy
import re
import sys
from contextlib import contextmanager
from unittest import skipIf, skipUnless

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from benchmarks.benchmark_metadata import card as card_module
from benchmarks.benchmark_metadata.filters import (REGION_ORDER, SPECIES_ORDER, filter_entry,
                                                   model_page_meta, options, public_data_value)
from benchmarks.benchmark_metadata import paths as website_paths
from benchmarks.benchmark_metadata.labels import (TOKEN_LABELS, display_label, is_proposal_source,
                                                  proposal_source_label)
from benchmarks.model_metadata.github import metadata_available
from benchmarks.models import (BenchmarkInstance, BenchmarkMetadataPublication, BenchmarkMetadataRecord,
                               BenchmarkType, FinalBenchmarkContext, Model, Score, User)
from benchmarks.views import benchmark as benchmark_view

PAPER = {'kind': 'paper', 'url': 'https://doi.org/10.1000/w2card',
         'citation': 'W2 Card et al. (2026). <b>A paper</b>.'}


def neural_entry(**changes):
    entry = {
        'common': {
            'dataset': 'W2Card2026',
            'benchmark_type': 'neural',
            'benchmark_version': 2,
            'summary': 'A neural test card',
            'overall_confidence': 'high',
            'data_public': 'partial',
            'data_public_description': 'Responses are public; stimuli are licensed.',
            'data_access': {'recorded_data': 'public', 'stimulus_set': 'restricted',
                            'brainscore_copy': 'private'},
            'stimulus_count': 2560,
        },
        'subjects': {
            'species': 'macaque',
            'task_during_recording': 'Passive fixation',
            'task_during_recording_tags': ['passive-viewing', 'fixation'],
        },
        'recording': {
            'modality': 'Utah array',
            'field_strength': 'N/A (electrophysiology)',
            'field_strength_description': 'No magnet is used in electrophysiology.',
            'brain_region': 'v1',
            'number_of_neurons_or_sites': 168,
            'number_of_neurons_or_sites_unit': 'units',
        },
        'response_processing': {
            'time_window': '70-170 ms',
            'time_window_brainscore': 'packaged single bin',
        },
        'stimulus_presentation': {
            'visual_degrees': None,
            'visual_degrees_description': '4-8 degrees <script>alert(1)</script>',
        },
        'sources': {'dataset_paper': PAPER},
        'assertions': [
            {'path': '/common', 'status': 'verified', 'sources': ['dataset_paper']},
            {'path': '/common/dataset', 'status': 'probable', 'sources': ['dataset_paper']},
            {'path': '/common/data_access', 'status': 'uncertain', 'sources': ['dataset_paper']},
            {'path': '/subjects', 'status': 'verified', 'sources': ['dataset_paper']},
            {'path': '/recording', 'status': 'verified', 'sources': ['dataset_paper']},
            {'path': '/recording/modality', 'status': 'probable', 'sources': ['dataset_paper'],
             'note': 'Dissent: 2/3 say Utah array.'},
            {'path': '/response_processing', 'status': 'verified', 'sources': ['dataset_paper']},
            {'path': '/stimulus_presentation', 'status': 'verified', 'sources': ['dataset_paper']},
        ],
    }
    for key, value in changes.items():
        entry[key] = value
    return entry


LONG_CITATION = 'docs.rst (w2card.example/docs.html); ' * 12  # ~430 characters, as the laion_fmri list


def sources_entry():
    """Many sources that repeat over the sections, as a real ``laion_fmri`` entry has."""
    entry = neural_entry()
    entry['common'] = {**entry['common'], 'dataset': 'W2CardSources2026'}
    entry['sources'] = {
        'dataset_paper': PAPER,
        'dataset_documentation': {'kind': 'other', 'citation': LONG_CITATION},
        'benchmark_code': {'kind': 'other', 'url': 'https://github.com/w2card/benchmark',
                           'citation': 'Benchmark plugin code'},
        'curation_workbook': {'kind': 'unreviewed', 'citation': 'W2 curation workbook'},
    }
    shared = ['dataset_paper', 'dataset_documentation', 'benchmark_code']
    entry['assertions'] = [
        {'path': '/common', 'status': 'verified', 'sources': shared},
        {'path': '/common/dataset', 'status': 'probable', 'sources': ['curation_workbook']},
        {'path': '/subjects', 'status': 'verified', 'sources': shared},
        {'path': '/recording', 'status': 'verified', 'sources': shared},
        {'path': '/recording/modality', 'status': 'probable', 'sources': ['dataset_paper'],
         'note': 'Dissent: 2/3 say Utah array.'},
        {'path': '/response_processing', 'status': 'verified', 'sources': ['benchmark_code']},
        {'path': '/stimulus_presentation', 'status': 'verified', 'sources': ['dataset_paper']},
    ]
    return entry


def behavioral_entry():
    return {
        'common': {'dataset': 'W2Card2026 behavior', 'benchmark_type': 'behavioral'},
        'subjects': {'species_of_subject': 'human'},
        'experimental_paradigm': {'paradigm': '2-AFC', 'paradigm_tags': ['match-to-sample'],
                                  'feedback': 'N/A (no trials)'},
        'assertions': [],
    }


def minimum_entry():
    return {
        'common': {'dataset': 'W2Card2026 minimum', 'benchmark_type': 'neural',
                   'data_public': 'yes',
                   'data_access': {'recorded_data': 'not_stated', 'stimulus_set': 'not_stated',
                                   'brainscore_copy': 'not_stated'},
                   'stimulus_count': 1152},
        'recording': {'brain_region': 'v1'},
    }


def write_records(domain, entries):
    """Records through core ``to_tables`` and the publisher writer."""
    from benchmarks.model_metadata.kinds import BENCHMARK
    from benchmarks.model_metadata.writer import write_tables
    document = {'schema_version': '2.0', 'domain': domain, 'benchmarks': copy.deepcopy(entries)}
    write_tables(BENCHMARK.to_tables(document), kind=BENCHMARK)


def publish(domain, identifier, document):
    """A publication row as the publisher stores it: the benchmark entry of metadata.yaml."""
    return BenchmarkMetadataPublication.objects.create(
        domain=domain, identifier=identifier, repository='brain-score/w2-card-test',
        path='benchmarks/w2/metadata.yaml', commit_sha='c' * 40, blob_sha='b' * 40,
        pull_request=12, document=document)


def instance(identifier, version=2, domain='vision', parent=None, owner=None):
    owner = owner or User.objects.get_or_create(email='w2-card-test@example.invalid')[0]
    kind = BenchmarkType.objects.create(identifier=identifier, domain=domain, owner=owner,
                                        visible=True, parent=parent)
    return BenchmarkInstance.objects.create(benchmark_type=kind, version=version, ceiling=0.8)


class LabelAndFilterValueTests(SimpleTestCase):
    def test_label_table_and_rule(self):
        self.assertEqual([display_label(t) for t in ('v1', 'v2', 'v4', 'it')], ['V1', 'V2', 'V4', 'IT'])
        self.assertEqual(display_label('language_network'), 'Language network')
        self.assertEqual(display_label('macaque'), 'Macaque')
        self.assertEqual(display_label('other'), 'Other')
        self.assertEqual(display_label('w2_new_region'), 'W2 new region')

    def test_region_options_are_stored_values_with_labels_in_vocabulary_order(self):
        self.assertEqual(options({'it', 'w2_area', 'v1', None, 'v4'}, REGION_ORDER), [
            {'value': 'v1', 'label': 'V1'}, {'value': 'v4', 'label': 'V4'},
            {'value': 'it', 'label': 'IT'}, {'value': 'w2_area', 'label': 'W2 area'}])
        self.assertEqual(options({'macaque', 'human'}, SPECIES_ORDER),
                         [{'value': 'human', 'label': 'Human'}, {'value': 'macaque', 'label': 'Macaque'}])

    def test_public_rule_follows_the_recorded_data(self):
        rows = [
            ('public', 'no', True), ('public', None, True),
            ('partial', 'yes', False), ('private', 'yes', False),
            ('not_stated', 'yes', True), ('not_stated', 'partial', False),
            ('not_stated', 'no', False), ('not_stated', None, False),
        ]
        for recorded, token, expected in rows:
            with self.subTest(recorded=recorded, token=token):
                self.assertIs(public_data_value({'recorded_data_access': recorded,
                                                 'data_public': token}), expected)
        # A minimum record with no /common/data_public field, and no record at all.
        self.assertIsNone(public_data_value({'recorded_data_access': None, 'data_public': None}))
        self.assertIsNone(public_data_value(None))

    def test_filter_entry_of_no_record_is_null_and_tasks_are_a_list(self):
        self.assertEqual(filter_entry(None), {
            'region': None, 'species': None, 'task': [], 'data_publicly_available': None,
            'num_stimuli': None, 'stimulus_access': None, 'brainscore_access': None})
        entry = filter_entry({'brain_region': 'v1', 'species': 'macaque', 'tasks': ['fixation'],
                              'recorded_data_access': 'not_stated', 'data_public': 'yes',
                              'stimulus_count': 1152, 'stimulus_access': 'not_stated',
                              'brainscore_access': 'private'})
        self.assertEqual(entry['region'], 'v1')
        self.assertEqual(entry['task'], ['fixation'])
        self.assertIs(entry['data_publicly_available'], True)
        self.assertEqual(entry['num_stimuli'], 1152)

    def test_model_page_values_and_region_label(self):
        meta = model_page_meta({'recording_sites': '168 units', 'brain_region': 'it',
                                'tasks': ['passive-viewing', 'fixation'], 'stimulus_count': 2560})
        self.assertEqual(meta, {'number_of_recording_sites': '168 units', 'recording_sites': 'IT',
                                'behavioral_task': 'passive-viewing, fixation',
                                'number_of_stimuli': 2560})
        self.assertIsNone(model_page_meta(None))
        self.assertIsNone(model_page_meta({'tasks': []}))

    def test_model_page_recording_sentence_four_cases(self):
        cases = [
            ({'number_of_recording_sites': '168 units', 'recording_sites': 'V1'},
             'recordings from 168 units in V1'),
            ({'recording_sites': 'V1'}, 'recordings in V1'),
            ({'number_of_recording_sites': '168 units'}, 'recordings from 168 units'),
            ({}, ''),
        ]
        for meta, expected in cases:
            with self.subTest(meta=meta):
                text = render_to_string('benchmarks/_benchmark_recording_sentence.html', {'meta': meta})
                self.assertEqual(text.strip(), expected)

    def test_only_https_links(self):
        self.assertEqual(card_module.safe_url('https://doi.org/x'), 'https://doi.org/x')
        for url in ('http://doi.org/x', 'javascript:alert(1)', None, ''):
            self.assertIsNone(card_module.safe_url(url))


class ProposalSourceLabelTests(SimpleTestCase):
    def test_only_the_editor_key_form_is_a_proposal_source(self):
        for name in ('proposal_c6d6c59cf51b354a_other', 'proposal_0123456789abcdef_paper',
                     'proposal_0123456789abcdef_huggingface_new',
                     'proposal_0123456789abcdef_other_new_new'):
            with self.subTest(name=name):
                self.assertTrue(is_proposal_source(name))
        for name in ('proposal', 'proposal_paper', 'proposal_document', 'proposal_c6d6c59cf51b354a',
                     'proposal_c6d6c59cf51b354_other', 'proposal_c6d6c59cf51b354ab_other',
                     'proposal_C6D6C59CF51B354A_other', 'proposal_c6d6c59cf51b354a_other_old',
                     'proposal_c6d6c59cf51b354a_other\n', 'xproposal_c6d6c59cf51b354a_other',
                     'dataset_paper', '', None):
            with self.subTest(name=name):
                self.assertFalse(is_proposal_source(name))

    def test_label_is_the_host_without_www_and_never_the_hash(self):
        self.assertEqual(proposal_source_label('https://www.mschrimpf.com/paper.pdf'), 'mschrimpf.com')
        self.assertEqual(proposal_source_label('https://huggingface.co/x/y'), 'huggingface.co')
        self.assertEqual(proposal_source_label('https://WWW.Example.org:8443/a'), 'example.org')
        for url in (None, '', 'not a url', 'https://', 'https://[bad/'):
            with self.subTest(url=url):
                self.assertEqual(proposal_source_label(url), 'Website proposal')

    def test_card_source_label_and_dot_text(self):
        proposal = {'name': 'proposal_c6d6c59cf51b354a_other', 'kind': 'other',
                    'url': 'https://www.mschrimpf.com/'}
        curated = {'name': 'proposal_document', 'kind': 'paper'}
        sources = card_module._card_sources(['/common/dataset'], {'/common/dataset': {
            'sources': [proposal, curated]}})
        self.assertEqual([(s['label'], s['proposal']) for s in sources],
                         [('Proposal document', False), ('mschrimpf.com', True)])
        self.assertEqual(card_module._source_names([proposal, curated]), 'mschrimpf.com; proposal document')


class LeaderboardTemplateTests(SimpleTestCase):
    def test_region_and_species_boxes_are_not_fixed_in_the_template(self):
        html = render_to_string('benchmarks/leaderboard/ag-grid-leaderboard-content.html',
                                {'domain': 'vision', 'show_species_filter': True})
        self.assertIn('id="regionFilter"', html)
        self.assertNotIn('class="region-checkbox"', html)
        self.assertNotIn('value="primate"', html)
        self.assertNotIn('class="species-checkbox"', html)


@skipUnless(metadata_available(), 'Install core with metadata support')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class BenchmarkCardPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        write_records('vision', {
            'W2CardNeural2026.V1-pls': neural_entry(),
            'W2CardSources2026.V1-pls': sources_entry(),
            'W2CardBehavior2026-i2n': behavioral_entry(),
            'W2CardMinimum2026-cv': minimum_entry(),
            'W2CardAlias2026public.V1-pls': neural_entry(score_identifier='W2CardAlias2026.V1.public-pls'),
            'W2CardNoVersion2026.V1-pls': neural_entry(common={
                **neural_entry()['common'], 'benchmark_version': None}),
        })
        publish('vision', 'W2CardNeural2026.V1-pls', {
            'common': {'dataset': 'W2Card2026', 'summary': 'A <script>x</script> summary'}})
        publish('vision', 'W2CardMinimum2026-cv', {'common': {'dataset': 'W2Card2026 minimum'}})

    def page(self, identifier, version=2):
        benchmark = instance(identifier, version)
        response = benchmark_view.view(RequestFactory().get('/'), id=benchmark.id, domain='vision')
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_card_version_equal_to_the_instance_has_no_notice(self):
        html = self.page('W2CardNeural2026.V1-pls', version=2)
        self.assertIn('data-benchmark-card', html)
        self.assertNotIn('data-version-notice', html)

    def test_card_version_different_from_the_instance_has_the_notice(self):
        html = self.page('W2CardNeural2026.V1-pls', version=3)
        self.assertIn('This card describes version 2. This page shows version 3.', html)

    def test_card_with_no_version_has_no_notice(self):
        html = self.page('W2CardNoVersion2026.V1-pls', version=7)
        self.assertIn('data-benchmark-card', html)
        self.assertNotIn('data-version-notice', html)

    def test_minimum_record_shows_the_no_card_text(self):
        html = self.page('W2CardMinimum2026-cv')
        self.assertIn('No curated metadata for this benchmark.', html)
        self.assertNotIn('data-benchmark-card>', html)
        self.assertIn('1152 stimuli.', html)  # meta description from the record

    def test_benchmark_with_no_record_shows_the_no_card_text(self):
        html = self.page('W2CardNothing2026-none')
        self.assertIn('No curated metadata for this benchmark.', html)
        self.assertNotIn('data-path=', html)

    def test_every_container_has_the_model_card_chrome(self):
        import re
        for identifier in ('W2CardNeural2026.V1-pls', 'W2CardMinimum2026-cv', 'W2CardNothing2026-none'):
            with self.subTest(identifier=identifier):
                html = self.page(identifier)
                boxes = re.findall(r'class="((?:[^"]* )?box(?: [^"]*)?)"', html)
                boxes = [classes for classes in boxes if 'banner' not in classes]
                self.assertGreaterEqual(len(boxes), 4)  # Ceiling, Data, Metric, usage, scores, bibtex
                for classes in boxes:
                    self.assertTrue({'model-card-section', 'model-sidebar-card'} & set(classes.split()), classes)
                side = html[html.index('class="frame-side"'):]
                self.assertIn('<p class="subtitle is-5 model-sidebar-title">\n                Ceiling', side)

    def test_short_summary_is_in_the_banner_and_not_in_the_card(self):
        html = self.page('W2CardNeural2026.V1-pls')
        banner = html[html.index('<h1 class="title">'):html.index('Find on GitHub')]
        self.assertIn('<p class="benchmark-banner-summary" data-banner-summary>A neural test card</p>', banner)
        self.assertEqual(html.count('A neural test card'), 1)
        card = html[html.index('data-benchmark-card'):html.index('data-key-facts')]
        # No dataset heading in the card; the eyebrow is its h2, the next heading is the h3.
        self.assertNotIn('mc-title', card)
        self.assertIn('<h2 class="mc-kicker bmc-card-heading">Curated metadata &middot; Neural benchmark</h2>', card)
        self.assertIn('<h3 class="title is-5 mc-panel-title bmc-glance-title">At-a-glance</h3>', card)
        # The dataset value still shows in At-a-glance.
        self.assertIn('W2Card2026', html[html.index('data-key-facts'):html.index('data-benchmark-details')])

    def test_banner_summary_escapes_and_is_absent_without_a_card(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        record.fields['/common/summary']['value'] = '<b>bold</b> & co'
        record.save(update_fields=['fields'])
        html = self.page('W2CardNeural2026.V1-pls')
        self.assertIn('data-banner-summary>&lt;b&gt;bold&lt;/b&gt; &amp; co</p>', html)
        for identifier in ('W2CardMinimum2026-cv', 'W2CardNothing2026-none'):
            with self.subTest(identifier=identifier):
                self.assertNotIn('data-banner-summary', self.page(identifier))

    def test_alias_record_shows_on_the_page_of_its_score_identifier(self):
        html = self.page('W2CardAlias2026.V1.public-pls')
        self.assertIn('data-benchmark-card', html)
        self.assertIn('A neural test card', html)

    def test_null_number_with_description_shows_the_description_and_not_not_stated(self):
        html = self.page('W2CardNeural2026.V1-pls')
        row = self.row(html, '/stimulus_presentation/visual_degrees')
        self.assertIn('data-missing="stated"', row)
        self.assertIn('4-8 degrees &lt;script&gt;alert(1)&lt;/script&gt;', row)
        self.assertNotIn('Not stated', row)
        self.assertNotIn('<script>alert(1)', html)

    def test_public_data_labels_have_the_badge_of_access_status(self):
        row = self.row(self.page('W2CardNeural2026.V1-pls'), '/common/data_public')
        self.assertIn('data-status="verified"', row)  # the data_public row itself
        self.assertIn('data-access-status="uncertain"', row)
        self.assertIn('<dt>Recorded data:</dt><dd>public</dd>', row)
        self.assertIn('<dt>Stimulus set:</dt><dd>restricted</dd>', row)
        self.assertIn('<dt>Brain-Score copy:</dt><dd>private</dd>', row)
        # The uncertain access status has its own dot; no status word (round 5).
        self.assertIn('class="mc-field-dot is-uncertain"', row)
        self.assertNotIn('data-access-status-word', row)
        self.assertNotIn('Access: Uncertain', row)

    def test_not_applicable_field_of_the_own_type_shows_text_and_description(self):
        row = self.row(self.page('W2CardNeural2026.V1-pls'), '/recording/field_strength')
        self.assertIn('data-missing="not_applicable"', row)
        self.assertIn('N/A (electrophysiology)', row)
        self.assertIn('<span class="mc-empty is-na">Not applicable</span>', row)
        self.assertIn('No magnet is used in electrophysiology.', row)

    def test_card_has_only_the_paths_of_its_own_type(self):
        PATH_SETS = website_paths.PATH_SETS
        neural = self.page('W2CardNeural2026.V1-pls')
        behavioral = self.page('W2CardBehavior2026-i2n')
        neural_only = set(PATH_SETS['neural']) - set(PATH_SETS['behavioral'])
        behavioral_only = set(PATH_SETS['behavioral']) - set(PATH_SETS['neural'])
        for path in behavioral_only:
            self.assertNotIn(f'data-path="{path}"', neural)
        for path in neural_only:
            self.assertNotIn(f'data-path="{path}"', behavioral)
        self.assertIn('data-path="/experimental_paradigm/paradigm"', behavioral)
        self.assertIn('data-path="/recording/brain_region"', neural)
        # A behavioral N/A field of its own type is shown as not applicable.
        self.assertIn('data-missing="not_applicable"',
                      self.row(behavioral, '/experimental_paradigm/feedback'))

    def test_status_badges_notes_sources_brainscore_and_task_words(self):
        html = self.page('W2CardNeural2026.V1-pls')
        modality = self.row(html, '/recording/modality')
        self.assertIn('data-status="probable"', modality)
        # A probable value has no dot and no word on the benchmark card (round 5).
        self.assertNotIn('mc-field-dot', modality)
        self.assertNotIn('data-status-word', modality)
        # The curation note stays in the published entry; the card shows the dot (round 3).
        self.assertNotIn('Dissent: 2/3 say Utah array.', modality)
        # The sources are in the Sources section of the dialog, not in the row.
        self.assertNotIn('data-source=', modality)
        self.assertNotIn('href="https://doi.org/10.1000/w2card"', modality)
        region = self.row(html, '/recording/brain_region')
        # Its only detail was its sources, so it has no fold-out; no status word, no dot.
        self.assertNotIn('class="bmc-detail"', region)
        self.assertIn('data-status="verified"', region)
        self.assertNotIn('data-status-word', region)
        self.assertNotIn('mc-field-dot', region)
        self.assertIn('Brain-Score differs from the paper',
                      self.row(html, '/response_processing/time_window'))
        task = self.row(html, '/subjects/task_during_recording')
        self.assertIn('data-task-word>passive-viewing', task)
        self.assertIn('168 units', self.row(html, '/recording/number_of_neurons_or_sites'))
        # An absent key is not stated and has no badge.
        absent = self.row(html, '/subjects/sex')
        self.assertIn('Not stated', absent)
        self.assertNotIn('data-status', absent)
        self.assertNotIn('data-path="/common/data_access"', html)

    def test_layout_summary_then_key_facts_then_details(self):
        html = self.page('W2CardNeural2026.V1-pls')
        headline = html.index('data-banner-summary>A neural test card</p>')
        key_facts = html.index('data-key-facts')
        details = html.index('data-benchmark-details')
        self.assertLess(headline, key_facts)
        self.assertLess(key_facts, details)
        facts = html[key_facts:details]
        order = [facts.index(f'data-path="{path}"') for path in website_paths.KEY_FACTS['neural']]
        self.assertEqual(order, sorted(order))
        self.assertLess(facts.index('data-path="/common/benchmark_type"'),
                        facts.index('data-path="/common/date_added"'))
        # Summary, overall confidence, DOI and data access are never ordinary rows.
        for path in website_paths.HEADER_PATHS:
            self.assertNotIn(f'data-path="{path}"', html)
        # No inline details section any more: the details are behind one control.
        self.assertNotIn('data-benchmark-card-details', html)
        self.assertNotIn('>Benchmark details</h2>', html)
        self.assertIn('<details class="mc-panel bmc-section" id="details-subjects" data-section="subjects" open>', html)
        self.assertRegex(html, r'\d+ of \d+ documented')

    def test_all_details_control_and_dialog(self):
        html = self.page('W2CardNeural2026.V1-pls')
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        card = card_module.build_card(record)
        self.assertEqual(card['details_total'], len(website_paths.DETAILS['neural']))
        self.assertEqual(card['details_documented'], sum(s['documented'] for s in card['sections']))
        # One control at the end of the at-a-glance grid, before the doc hint and the provenance box.
        control = html.index('data-benchmark-details-open')
        self.assertLess(html.index('data-key-facts'), control)
        self.assertLess(control, html.index('mc-doc-hint'))
        self.assertIn(f"{card['details_documented']} of {card['details_total']} documented</span>", html)
        self.assertEqual(html.count('data-benchmark-details-open'), 1)
        # Without JavaScript the <details> element opens the content in place; the dialog is empty.
        self.assertIn('<details class="bmc-all-details" id="details" data-benchmark-details>', html)
        body = html[html.index('data-benchmark-details-body'):html.index('id="bmc-details-dialog"')]
        for section in card['sections']:
            self.assertIn(f'id="details-{section["slug"]}"', body)
        self.assertIn('data-path="/recording/field_strength"', body)
        self.assertIn('No magnet is used in electrophysiology.', body)  # not-applicable description
        self.assertIn('Brain-Score differs from the paper', body)
        dialog = html[html.index('id="bmc-details-dialog"'):]
        dialog = dialog[:dialog.index('</dialog>')]
        self.assertIn('class="mc-schema-dialog bmc-details-dialog"', dialog)
        self.assertIn('data-benchmark-details-target></div>', dialog)
        self.assertIn('Collapse all', dialog)
        self.assertIn('class="mc-schema-close" autofocus>Close', dialog)
        self.assertIn('benchmarks/js/benchmark-details.js', html)

    def test_no_details_control_without_a_card(self):
        for identifier in ('W2CardMinimum2026-cv', 'W2CardNothing2026-none'):
            with self.subTest(identifier=identifier):
                html = self.page(identifier)
                self.assertNotIn('data-benchmark-details', html)
                self.assertNotIn('bmc-details-dialog', html)

    def test_behavioral_key_facts(self):
        html = self.page('W2CardBehavior2026-i2n')
        facts = html[html.index('data-key-facts'):html.index('data-benchmark-details')]
        self.assertIn('data-path="/experimental_paradigm/paradigm"', facts)
        self.assertIn('<dt>Behavioral task', facts)
        self.assertIn('<dt>Subjects', facts)
        self.assertNotIn('data-path="/recording/brain_region"', html)

    def test_citation_key_fact_has_the_doi_link(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        record.fields['/common/citation'] = {'value': 'W2 Card (2026) <i>x</i>', 'missing': 'stated',
                                             'status': 'verified', 'sources': []}
        record.fields['/common/doi'] = {'value': '10.1000/w2card', 'missing': 'stated',
                                        'status': 'verified', 'sources': []}
        record.save()
        benchmark = instance('W2CardNeural2026.V1-pls')

        def citation():
            response = benchmark_view.view(RequestFactory().get('/'), id=benchmark.id, domain='vision')
            return self.row(response.content.decode(), '/common/citation')
        row = citation()
        self.assertIn('W2 Card (2026) &lt;i&gt;x&lt;/i&gt;', row)
        self.assertIn('href="https://doi.org/10.1000/w2card"', row)
        record.fields['/common/doi']['value'] = 'javascript:alert(1)'
        record.save()
        self.assertNotIn('javascript:', citation())

    def test_badge_is_computed_from_documented_fields_not_the_curated_value(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        record.overall_confidence = 'low'  # the curated value stays in the data only
        record.fields['/common/overall_confidence']['note'] = 'Computed: 1 High of 9 fields.'
        record.save()
        card = card_module.build_card(record)
        counts = dict(card['verification'])
        counts[card_module.count_status(record.fields['/common/overall_confidence'])] -= 1
        d = counts['verified'] + counts['probable'] + counts['uncertain']
        self.assertGreaterEqual(d, 10)
        score = (counts['verified'] + 0.5 * counts['probable']) / d
        expected = 'high' if score >= 0.75 else 'medium' if score >= 0.5 else 'low'
        self.assertEqual(card['overall_confidence']['status'], expected)
        self.assertEqual(card['overall_confidence']['documented'], d)
        box = self.provenance(self.page('W2CardNeural2026.V1-pls'))
        self.assertIn(f'data-overall-confidence="{expected}" title="Computed from {d} documented fields"', box)
        self.assertNotIn('mc-field-dot', box)  # the computed badge has no dot of its own
        self.assertNotIn('Computed: 1 High', box)
        self.assertIn('undocumented</dd>', box)  # the counts box keeps the undocumented count

    def test_no_badge_below_ten_documented_fields(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardBehavior2026-i2n')
        card = card_module.build_card(record)
        documented = card['verification']['documented']
        self.assertLess(documented - 1, 10)
        self.assertIsNone(card['overall_confidence'])
        html = self.page('W2CardBehavior2026-i2n')
        self.assertNotIn('data-overall-confidence', html)

    @staticmethod
    def provenance(html):
        start = html.index('model-metadata-provenance')
        return html[start:html.index('</div>\n</div>', start)]

    def test_provenance_box_has_counts_and_overall_confidence(self):
        html = self.page('W2CardNeural2026.V1-pls')
        start = html.index('model-metadata-provenance')
        box = html[start:html.index('</div>\n</div>', start)]
        self.assertIn('Metadata provenance', box)
        self.assertIn('data-overall-confidence="high"', box)
        self.assertIn('<span class="mc-badge is-confidence-high">High</span>', box)
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        card = card_module.build_card(record)
        counts = card['verification']
        self.assertEqual(counts['total'], len(website_paths.PATH_SETS['neural']) - 1)  # data access is in public data
        self.assertEqual(counts['total'], counts['verified'] + counts['probable'] + counts['uncertain']
                         + counts['undocumented'])
        self.assertIn(f"<strong>{counts['verified']}</strong> verified", box)
        self.assertIn(f"<strong>{counts['undocumented']}</strong> undocumented", box)
        self.assertGreater(counts['probable'], 0)

    def test_minimum_and_no_record_have_no_provenance_box(self):
        self.assertNotIn('model-metadata-provenance', self.page('W2CardMinimum2026-cv'))
        self.assertNotIn('model-metadata-provenance', self.page('W2CardNothing2026-none'))

    def test_schema_badge_and_dialog_show_the_published_entry(self):
        html = self.page('W2CardNeural2026.V1-pls')
        heading = html[html.index('data-benchmark-card'):html.index('data-key-facts')]
        self.assertIn('data-schema-open', heading)
        self.assertIn('>Schema v2.0</button>', heading)
        details = html[html.index('id="bmc-details-dialog"'):]
        self.assertIn('data-schema-open', details[:details.index('</dialog>')])  # badge in the dialog header
        self.assertEqual(html.count('id="mc-schema-dialog"'), 1)
        start = html.index('id="mc-schema-dialog"')
        dialog = html[start:html.index('</dialog>', start)]
        self.assertIn('metadata.yaml · Schema v2.0', dialog)
        self.assertIn('published entry of this benchmark', dialog)
        self.assertIn('<code>brain-score/w2-card-test</code>', dialog)
        self.assertIn('pull request #12', dialog)
        self.assertIn('schema_version: &#x27;2.0&#x27;', dialog)
        self.assertIn('W2CardNeural2026.V1-pls:', dialog)
        self.assertIn('A &lt;script&gt;x&lt;/script&gt; summary', dialog)
        self.assertNotIn('<script>x</script>', html)
        self.assertNotIn('annotated template', dialog)
        self.assertIn("benchmarks/js/model-card.js", html)

    def test_edit_entry_is_disabled_without_contributions(self):
        # The model page rule: without the GitHub App settings the entry is a disabled button.
        html = self.page('W2CardNeural2026.V1-pls')
        self.assertIn('fa-pen', html)
        self.assertIn('Propose an edit', html)
        self.assertIn('disabled title="GitHub metadata contributions are not enabled', html)
        self.assertNotIn('data-metadata-edit-open', html)
        self.assertNotIn('mc-metadata-editor-dialog"', html)
        self.assertIn('Add metadata', self.page('W2CardMinimum2026-cv'))

    def test_schema_badge_states(self):
        minimum = self.page('W2CardMinimum2026-cv')
        self.assertIn('>Schema v2.0</button>', minimum)
        self.assertIn('W2CardMinimum2026-cv:', minimum)
        # A card with no stored publication keeps the badge and says so in the dialog.
        alias = self.page('W2CardNoVersion2026.V1-pls')
        self.assertIn('>Schema v2.0</button>', alias)
        self.assertIn('No published document is stored for this benchmark.', alias)
        nothing = self.page('W2CardNothing2026-none')
        self.assertNotIn('data-schema-open', nothing)
        self.assertNotIn('mc-schema-dialog', nothing)

    def test_source_url_that_is_not_https_is_not_a_link(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardNeural2026.V1-pls')
        for field in record.fields.values():
            for source in field.get('sources') or []:
                source['url'] = 'javascript:alert(1)'
        record.save()
        html = self.page('W2CardNeural2026.V1-pls')
        self.assertNotIn('javascript:', html)
        section = self.sources_section(html)
        self.assertIn('data-source="dataset_paper"', section)
        self.assertNotIn('<a href', section)

    def test_row_fold_out_has_no_sources_and_its_label_follows_its_content(self):
        html = self.page('W2CardSources2026.V1-pls')
        self.assertNotIn('class="bmc-sources"', html)
        self.assertNotIn('and sources</summary>', html)
        self.assertNotIn('uration note', html)
        # Its only detail is a curation note, which the card leaves out: no fold-out.
        self.assertNotIn('class="bmc-detail"', self.row(html, '/recording/modality'))
        for path, label in (('/recording/field_strength', 'Description'),
                            ('/common/data_public', 'Description')):
            with self.subTest(path=path):
                row = self.row(html, path)
                self.assertIn(f'<summary>{label}</summary>', row)
                self.assertNotIn('data-source=', row)
        # A row whose only detail was its sources has no fold-out.
        self.assertNotIn('class="bmc-detail"', self.row(html, '/recording/brain_region'))
        self.assertNotIn('class="bmc-detail"', self.row(html, '/common/benchmark_type'))
        # The hint: a dot marks an uncertain value; the Sources section lists the sources.
        self.assertIn('A dot marks an uncertain value; the Sources section of All benchmark details '
                      'lists the sources.', html)
        self.assertNotIn('probable or uncertain', html)
        self.assertNotIn('open it for its sources', html)

    def test_rows_show_no_status_words_and_a_dot_only_for_uncertain(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardSources2026.V1-pls')
        record.fields['/recording/brain_region']['status'] = 'uncertain'
        record.save()
        html = self.page('W2CardSources2026.V1-pls')
        card = html[html.index('data-benchmark-card'):]
        card = card[:card.index('</dialog>')]
        self.assertIn('data-card-sources', card)  # the dialog is in the checked part
        for marker in ('data-status-word', 'data-row-status', 'data-access-status-word',
                       'bmc-detail-status', 'bmc-row-status', 'mc-tag is-'):
            self.assertNotIn(marker, card)
        rows = [self.row(html, path) for path in
                website_paths.KEY_FACTS['neural'] + website_paths.DETAILS['neural']
                if f'data-path="{path}"' in html]
        self.assertTrue(any('data-status="verified"' in row for row in rows))  # the attribute stays
        for row in rows:
            for word in ('Verified', 'Probable', 'Uncertain', 'Undocumented'):
                self.assertNotIn(f'>{word}<', row)
        # A dot only for an uncertain value; a probable one has none.
        self.assertIn('class="mc-field-dot is-uncertain"', self.row(html, '/recording/brain_region'))
        for path in ('/recording/modality', '/common/dataset'):  # probable
            self.assertIn('data-status="probable"', self.row(html, path))
            self.assertNotIn('mc-field-dot', self.row(html, path))
        self.assertEqual(card.count('class="mc-field-dot'), card.count('class="mc-field-dot is-uncertain"'))

    def test_curation_notes_are_not_on_the_card_or_in_the_dialog(self):
        note = ('Capped at Medium: no dataset paper exists; value comes from Brain-Score '
                'plugin code and the curation workbook.')
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardSources2026.V1-pls')
        for path in ('/recording/modality', '/recording/brain_region', '/common/overall_confidence',
                     '/common/data_public'):
            record.fields[path]['note'] = note
        record.save()
        html = self.page('W2CardSources2026.V1-pls')
        card = html[html.index('data-benchmark-card'):]
        card = card[:card.index('</dialog>')]
        self.assertIn('data-card-sources', card)  # the dialog is in the checked part
        start = html.index('model-metadata-provenance')
        for part in (card, html[start:html.index('</div>\n</div>', start)]):
            self.assertNotIn('Capped at Medium', part)
            self.assertNotIn('uration note', part)
        # The rows keep their status attribute; the card shows confidence by dots only.
        for path, status in (('/recording/modality', 'probable'), ('/recording/brain_region', 'verified')):
            with self.subTest(path=path):
                self.assertIn(f'data-status="{status}"', self.row(html, path))

    def test_missing_value_description_has_no_fold_out(self):
        # The owner's example: a runtime-only ceiling whose description only says it is missing.
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardSources2026.V1-pls')
        record.fields['/reliability/ceiling/ceiling_value'] = {
            'value': None, 'missing': 'runtime_only', 'status': 'uncertain',
            'description': 'Not stated (computed at runtime)', 'brainscore': None, 'unit': None,
            'tags': [], 'note': None, 'sources': [{'name': 'dataset_paper', **PAPER}]}
        record.save()
        html = self.page('W2CardSources2026.V1-pls')
        row = self.row(html, '/reliability/ceiling/ceiling_value')
        self.assertIn('Runtime only', row)
        self.assertNotIn('class="bmc-detail"', row)
        self.assertNotIn('computed at runtime', row)
        self.assertIn('class="mc-field-dot is-uncertain"', row)
        # Label, dot and value only.
        dd = row[row.index('<dd>'):row.index('</dd>')]
        self.assertEqual(re.sub(r'<[^>]+>|\s+', ' ', dd).split(), ['Runtime', 'only'])
        self.assertIn('<dt>Ceiling', row)
        self.assertNotIn('Uncertain<', row)
        # An informative description stays in its fold-out.
        field_strength = self.row(html, '/recording/field_strength')
        self.assertIn('<summary>Description</summary>', field_strength)
        self.assertIn('No magnet is used in electrophysiology.', field_strength)

    def test_sources_section_lists_each_source_once_after_the_fields(self):
        html = self.page('W2CardSources2026.V1-pls')
        section = self.sources_section(html)
        body = html[html.index('data-benchmark-details-body'):html.index('id="bmc-details-dialog"')]
        # One section, inside the dialog body, after the last field section.
        self.assertEqual(html.count('data-card-sources'), 1)
        self.assertIn('id="details-sources" data-section="sources"', body)
        self.assertLess(body.index('id="details-stimulus_presentation"'), body.index('id="details-sources"'))
        self.assertNotIn('data-card-sources', html[:html.index('data-benchmark-details-body')])
        # Each source once, in card order, deduplicated by name.
        names = ['dataset_paper', 'dataset_documentation', 'benchmark_code', 'curation_workbook']
        for name in names:
            self.assertEqual(section.count(f'data-source="{name}"'), 1, name)
        self.assertEqual(section.count('data-source="'), len(names))
        self.assertIn('4 sources</span>', section)
        paper = self.source_item(section, 'dataset_paper')
        self.assertIn('<a href="https://doi.org/10.1000/w2card" target="_blank" rel="noopener noreferrer">Dataset paper</a>', paper)
        self.assertIn('data-source-kind>Paper', paper)
        self.assertIn('W2 Card et al. (2026). &lt;b&gt;A paper&lt;/b&gt;.', paper)  # escaped
        self.assertIn('Cited by: Subjects, Recording, Stimulus presentation, Data and metric</p>', paper)
        code = self.source_item(section, 'benchmark_code')
        self.assertIn('href="https://github.com/w2card/benchmark"', code)
        self.assertIn('Cited by: Subjects, Recording, Response processing, Data and metric</p>', code)
        workbook = self.source_item(section, 'curation_workbook')
        self.assertIn('data-source-unreviewed>unreviewed', workbook)
        self.assertNotIn('<a href', workbook)
        self.assertIn('Cited by: Data and metric</p>', workbook)
        # A very long citation folds: a short summary, the full text inside.
        documentation = self.source_item(section, 'dataset_documentation')
        self.assertIn('data-citation-long', documentation)
        self.assertIn(LONG_CITATION.strip(), documentation)
        self.assertNotIn('data-citation-long', paper)

    def test_no_sources_section_without_sources(self):
        for identifier in ('W2CardBehavior2026-i2n', 'W2CardMinimum2026-cv'):
            with self.subTest(identifier=identifier):
                html = self.page(identifier)
                self.assertNotIn('data-card-sources', html)
                self.assertNotIn('id="details-sources"', html)

    def test_proposal_sources_are_in_their_own_subsection_after_the_curated_sources(self):
        benchmark = instance('W2CardSources2026.V1-pls')

        def render():
            response = benchmark_view.view(RequestFactory().get('/'), id=benchmark.id, domain='vision')
            self.assertEqual(response.status_code, 200)
            html = response.content.decode()
            start = html.index('data-card-sources')
            return html, html[start:html.index('id="bmc-details-dialog"', start)]

        _, before = render()
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardSources2026.V1-pls')
        proposal = {'name': 'proposal_c6d6c59cf51b354a_other', 'kind': 'other',
                    'url': 'https://www.mschrimpf.com/w2card'}
        no_url = {'name': 'proposal_0123456789abcdef_paper_new', 'kind': 'paper'}
        record.fields['/recording/brain_region']['sources'].insert(0, proposal)
        record.fields['/subjects/species']['sources'].append(no_url)
        record.save()
        html, section = render()
        self.assertNotIn('c6d6c59cf51b354a', html.replace('data-source="proposal_c6d6c59cf51b354a_other"', ''))
        self.assertNotIn('0123456789abcdef', html.replace('data-source="proposal_0123456789abcdef_paper_new"', ''))
        self.assertNotIn('Proposal c6d6', html)
        self.assertIn('6 sources</span>', section)
        curated, proposed = section.split('data-proposal-sources-title', 1)
        # The curated list keeps its content and order.
        names = re.findall(r'data-source="([^"]+)"', before)
        self.assertEqual(sorted(names), sorted(['dataset_paper', 'dataset_documentation', 'benchmark_code',
                                                'curation_workbook']))
        self.assertEqual(re.findall(r'data-source="([^"]+)"', curated), names)
        self.assertEqual(self.source_item(curated, names[0]), self.source_item(before, names[0]))
        self.assertEqual(proposed.count('Proposed through the website</h4>'), 1)
        self.assertEqual(re.findall(r'data-source="([^"]+)"', proposed),
                         ['proposal_c6d6c59cf51b354a_other', 'proposal_0123456789abcdef_paper_new'])
        item = self.source_item(proposed, 'proposal_c6d6c59cf51b354a_other')
        self.assertIn('<a href="https://www.mschrimpf.com/w2card" target="_blank" '
                      'rel="noopener noreferrer">mschrimpf.com</a>', item)
        self.assertIn('data-source-kind>Other', item)
        self.assertIn('Cited by: Recording</p>', item)
        bare = self.source_item(proposed, 'proposal_0123456789abcdef_paper_new')
        self.assertIn('Website proposal', bare)
        self.assertNotIn('<a href', bare)
        self.assertIn('data-source-kind>Paper', bare)

    def test_proposal_source_url_that_is_not_https_is_not_a_link(self):
        record = BenchmarkMetadataRecord.objects.get(identifier='W2CardSources2026.V1-pls')
        record.fields['/recording/brain_region']['sources'] = [
            {'name': 'proposal_c6d6c59cf51b354a_other', 'kind': 'other', 'url': 'http://example.org/x'}]
        record.save()
        html = self.page('W2CardSources2026.V1-pls')
        item = self.source_item(html[html.index('data-proposal-sources'):], 'proposal_c6d6c59cf51b354a_other')
        self.assertIn('example.org', item)
        self.assertNotIn('<a href', item)

    def test_no_proposal_subsection_without_proposal_sources(self):
        html = self.page('W2CardSources2026.V1-pls')
        self.assertIn('data-card-sources', html)
        self.assertNotIn('Proposed through the website', html)
        self.assertNotIn('data-proposal-sources', html)

    @staticmethod
    def sources_section(html):
        start = html.index('data-card-sources')
        return html[start:html.index('</ul>', start)]

    @staticmethod
    def source_item(section, name):
        start = section.index(f'data-source="{name}"')
        return section[start:section.index('</li>', start)]

    @staticmethod
    def row(html, path):
        start = html.index(f'data-path="{path}"')
        return html[start:html.index('class="bmc-row', start + 1) if 'class="bmc-row' in html[start + 1:]
                    else len(html)]


@skipUnless(metadata_available(), 'Install core with metadata support')
@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run materialized view tests with web.metadata_test_settings on disposable PostgreSQL')
class BenchmarkContextViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create(email='w2-view-test@example.invalid')
        root = BenchmarkType.objects.create(identifier='average_vision', owner=owner, visible=True)
        cls.ids = {}
        for identifier in ('W2ViewNeural2026.V1-pls', 'W2ViewAlias2026.V1.public-pls',
                           'W2ViewMinimum2026-cv', 'W2ViewNothing2026-none'):
            leaf = instance(identifier, parent=root, owner=owner)
            model = Model.objects.create(name='w2-view-' + identifier.lower(), owner=owner, public=True)
            Score.objects.create(model=model, benchmark=leaf, score_raw=0.5, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
        write_records('vision', {
            'W2ViewNeural2026.V1-pls': neural_entry(),
            'W2ViewAlias2026public.V1-pls': neural_entry(score_identifier='W2ViewAlias2026.V1.public-pls'),
            'W2ViewMinimum2026-cv': minimum_entry(),
        })
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')
        cls.context = {row.benchmark_type_id: row for row in FinalBenchmarkContext.objects.filter(
            benchmark_type_id__startswith='W2View')}

    def test_record_joins_by_identifier_and_by_alias(self):
        neural = self.context['W2ViewNeural2026.V1-pls'].benchmark_metadata
        self.assertEqual(neural['brain_region'], 'v1')
        self.assertEqual(neural['tasks'], ['passive-viewing', 'fixation'])
        self.assertEqual(neural['recording_sites'], '168 units')
        self.assertNotIn('fields', neural)
        alias = self.context['W2ViewAlias2026.V1.public-pls'].benchmark_metadata
        self.assertEqual(alias['identifier'], 'W2ViewAlias2026public.V1-pls')

    def test_no_record_is_null_and_minimum_record_is_an_object(self):
        self.assertIsNone(self.context['W2ViewNothing2026-none'].benchmark_metadata)
        minimum = self.context['W2ViewMinimum2026-cv'].benchmark_metadata
        self.assertIs(minimum['has_card'], False)
        self.assertEqual(minimum['brain_region'], 'v1')
        self.assertIsNone(minimum['species'])
        self.assertEqual(minimum['tasks'], [])
        self.assertIs(public_data_value(minimum), True)

    def test_old_code_still_reads_the_placeholder_columns(self):
        # The FinalBenchmarkContext of the code deployed before 0036 selects these columns.
        with connection.cursor() as cursor:
            cursor.execute("""SELECT meta_id, benchmark_data_meta, benchmark_metric_meta,
                                     benchmark_stimuli_meta FROM mv_final_benchmark_context
                              WHERE benchmark_type_id = 'W2ViewNeural2026.V1-pls'""")
            self.assertEqual(cursor.fetchone(), (None, None, None, None))

    def test_leaderboard_filter_data_and_options(self):
        import json
        from benchmarks.views.leaderboard import get_ag_grid_context
        cache.clear()
        context = get_ag_grid_context(user=None, domain='vision', show_public=True)
        entries = {entry['identifier']: entry for entry in json.loads(context['benchmark_metadata'])}
        neural = entries['W2ViewNeural2026.V1-pls_v2']
        self.assertEqual((neural['region'], neural['species'], neural['task']),
                         ('v1', 'macaque', ['passive-viewing', 'fixation']))
        self.assertIs(neural['data_publicly_available'], True)
        self.assertEqual(neural['num_stimuli'], 2560)
        nothing = entries['W2ViewNothing2026-none_v2']
        self.assertEqual((nothing['region'], nothing['task'], nothing['data_publicly_available']),
                         (None, [], None))
        regions = json.loads(context['filter_options'])['benchmark_regions']
        self.assertIn({'value': 'v1', 'label': 'V1'}, regions)
        cache.clear()


class OverallConfidenceRuleTests(SimpleTestCase):
    """``metadata_display.overall_confidence`` (Rule C), without a database or core."""

    def level(self, verified, probable, uncertain):
        from benchmarks.metadata_display import overall_confidence
        badge = overall_confidence(verified, probable, uncertain)
        return badge and badge['status']

    def test_boundaries(self):
        self.assertEqual(self.level(5, 5, 0), 'high')     # score 0.75
        self.assertEqual(self.level(5, 4, 1), 'medium')   # 0.70
        self.assertEqual(self.level(0, 10, 0), 'medium')  # 0.50
        self.assertEqual(self.level(0, 9, 1), 'low')      # 0.45
        self.assertEqual(self.level(10, 0, 0), 'high')
        self.assertEqual(self.level(0, 0, 10), 'low')

    def test_minimum_documented_fields(self):
        self.assertIsNone(self.level(9, 0, 0))  # d = 9: no badge
        self.assertEqual(self.level(10, 0, 0), 'high')  # d = 10
        self.assertIsNone(self.level(0, 0, 0))  # d = 0

    def test_real_cards(self):
        from benchmarks.metadata_display import overall_confidence
        # The owner's example (tong.Coggan2024_fMRI, 27 undocumented fields are not counted).
        owner = overall_confidence(22, 12, 1)
        self.assertEqual((owner['status'], owner['score'], owner['documented']), ('high', 0.8, 35))
        bmd = overall_confidence(18, 29, 2)  # BMD2024
        self.assertEqual((bmd['status'], bmd['score']), ('medium', 0.66))


class DescriptionRuleTests(SimpleTestCase):
    """``description_adds_nothing`` and the row fold-out, without a database or core."""

    def test_description_equal_to_the_value_has_no_fold_out(self):
        row = card_module._row('/recording/modality', stored_field('Utah array', description='Utah array.'))
        self.assertEqual(row['value'], 'Utah array')
        self.assertIsNone(row['description'])
        self.assertFalse(row['has_detail'])
        self.assertEqual(row['status'], 'verified')
        self.assertIsNone(row['dot'])  # a dot only for an uncertain value

    def test_informative_description_stays(self):
        # Real descriptions of vision master.
        row = card_module._row('/recording/brain_region',
                               stored_field('v1', description='V1 (retinotopy V1v + V1d), bilateral'))
        self.assertTrue(row['has_detail'])
        self.assertEqual(row['detail_label'], 'Description')
        long_none = ('None: train and test images are disjoint within each split (same sites in both; '
                     'stratified so all objects appear in train and test)')
        self.assertFalse(card_module.description_adds_nothing(long_none, 'None'))
        self.assertFalse(card_module.description_adds_nothing(
            'Not stated (computed at runtime). Smoke-test notebook output shows 0.5586.', 'Runtime only'))
        self.assertFalse(card_module.description_adds_nothing(
            'No magnet is used in electrophysiology.', 'N/A (electrophysiology)', 'N/A (electrophysiology)'))

    def test_rule_cases(self):
        hides = card_module.description_adds_nothing
        self.assertTrue(hides('Not stated (computed at runtime)', 'Runtime only'))
        self.assertTrue(hides('N/A (electrophysiology, not MRI)', 'N/A (electrophysiology)'))
        self.assertTrue(hides('  none (no Spearman-Brown)  ', 'None'))
        self.assertTrue(hides('Unknown', 'Not stated'))
        self.assertTrue(hides('V1', 'V1 (retinotopy)'))  # contained in the value
        self.assertTrue(hides('(N/A (electrophysiology))', 'Not applicable', 'N/A (electrophysiology)'))
        self.assertFalse(hides('Nonetheless the paper reports 4 subjects', 'Not stated'))  # whole words only
        self.assertTrue(hides('', 'V1'))
        limit = card_module.INFORMATIVE_LENGTH
        self.assertTrue(hides('Not stated (' + 'a' * (limit - 13) + ')', 'Not stated'))  # 80 characters
        self.assertFalse(hides('Not stated (' + 'a' * (limit - 12) + ')', 'Not stated'))  # 81 characters

    def test_missing_text_with_a_colon_stays(self):
        hides = card_module.description_adds_nothing
        self.assertFalse(hides('None: no shared images or concepts between train and test', 'None'))
        self.assertTrue(hides('None:', 'Not stated'))  # nothing after the colon

    def test_short_parenthesis_form_is_hidden(self):
        hides = card_module.description_adds_nothing
        self.assertTrue(hides('Not stated (computed at runtime)', 'Runtime only'))  # the owner's example
        self.assertTrue(hides('Not stated (computed at runtime with the linear metric)', 'Runtime only'))
        self.assertTrue(hides('Not stated (no confidence ratings reported)', 'Not stated'))
        self.assertTrue(hides('N/A (EEG, not MRI)', 'N/A (EEG)'))


@skipUnless(metadata_available(), 'Install core with metadata support')
class CardSourcesTests(SimpleTestCase):
    """``_card_sources`` without a database: dedup, order, link safety and the cited-by list."""

    def test_dedup_order_links_and_cited_by(self):
        paper = {'name': 'paper', 'kind': 'paper', 'citation': 'P', 'url': 'https://doi.org/10.1/x'}
        bad = {'name': 'bad', 'kind': 'other', 'citation': 'Bad', 'url': 'http://example.org'}
        fields = {
            '/common/dataset': {'sources': [paper]},
            '/subjects/species': {'sources': [paper, bad]},
            '/recording/modality': {'sources': [dict(paper, citation='other text')]},
            '/other/path': {'sources': [{'name': 'outside', 'kind': 'other'}]},
        }
        sources = card_module._card_sources(
            ('/common/dataset', '/subjects/species', '/recording/modality', '/subjects/sex'), fields)
        self.assertEqual([source['name'] for source in sources], ['paper', 'bad'])
        self.assertEqual(sources[0]['citation'], 'P')  # the first one wins
        self.assertEqual(sources[0]['url'], 'https://doi.org/10.1/x')
        self.assertIsNone(sources[1]['url'])  # only https links
        self.assertIsNone(sources[1]['citation'])  # a citation that only repeats the name
        self.assertEqual(sources[0]['cited_by'], ['Data and metric', 'Subjects', 'Recording'])
        self.assertEqual(sources[1]['cited_by'], ['Subjects'])

    def test_no_sources(self):
        self.assertEqual(card_module._card_sources(('/common/dataset',), {'/common/dataset': {}}), [])
        self.assertEqual(card_module._card_sources(('/common/dataset',), {}), [])


@skipUnless(metadata_available(), 'Install core with metadata support')
class CoreDriftGuardTests(SimpleTestCase):
    """The website copies of the core tables (``benchmark_metadata.paths``) equal core."""

    def test_path_sets_equal_core_for_both_types(self):
        from brainscore_core.metadata.benchmarks import PATH_SETS
        self.assertEqual(set(PATH_SETS), set(website_paths.PATH_SETS))
        for kind in ('neural', 'behavioral'):
            with self.subTest(kind=kind):
                # Sets, not order: the website keeps its own card order.
                self.assertEqual(set(website_paths.PATH_SETS[kind]), set(PATH_SETS[kind]))
                self.assertEqual(len(website_paths.PATH_SETS[kind]), len(PATH_SETS[kind]))

    def test_card_order_is_complete_and_has_no_repeats(self):
        for kind in ('neural', 'behavioral'):
            with self.subTest(kind=kind):
                order = website_paths.PATH_SETS[kind]
                self.assertEqual(len(order), len(set(order)))
                self.assertTrue(set(website_paths.KEY_FACTS[kind]) <= set(order))

    def test_token_paths_and_every_token_has_a_label(self):
        from brainscore_core.metadata.vocabularies import BENCHMARK_TOKENS
        self.assertEqual(website_paths.TOKEN_PATHS, set(BENCHMARK_TOKENS))
        for path, tokens in BENCHMARK_TOKENS.items():
            for token in tokens:
                with self.subTest(path=path, token=token):
                    label = display_label(token)
                    self.assertTrue(label)
                    # Without a table line, the label rule applies: ``_`` to space, first capital.
                    if token.lower() not in TOKEN_LABELS:
                        words = token.replace('_', ' ')
                        self.assertEqual(label, words[:1].upper() + words[1:])


@contextmanager
def core_blocked():
    """Make each ``import brainscore_core...`` fail, as on a website with no core installed."""
    saved = {name: module for name, module in sys.modules.items()
             if name == 'brainscore_core' or name.startswith('brainscore_core.')}
    for name in saved:
        sys.modules[name] = None
    sys.modules['brainscore_core'] = None
    try:
        yield
    finally:
        for name in [name for name in sys.modules
                     if name == 'brainscore_core' or name.startswith('brainscore_core.')]:
            del sys.modules[name]
        sys.modules.update(saved)


def stored_field(value, status='verified', **extra):
    """One value of the ``fields`` column, as core ``to_tables`` stores it."""
    return {'value': value, 'missing': 'stated', 'status': status, 'description': None,
            'brainscore': None, 'unit': None, 'tags': [], 'sources': [], 'note': None, **extra}


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run materialized view tests with web.metadata_test_settings on disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class CoreBlockedPageTests(TestCase):
    """GET pages read only stored rows: they render with ``brainscore_core`` blocked.

    The records are written with the ORM, not with core, so this test also runs
    where core is not installed.
    """

    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create(email='w2-nocore-test@example.invalid')
        root = BenchmarkType.objects.create(identifier='average_vision', owner=owner, visible=True)
        cls.benchmarks = {}
        cls.model = Model.objects.create(name='w2-nocore-model', owner=owner, public=True)
        for identifier in ('W2NoCoreCard2026.V1-pls', 'W2NoCoreMinimum2026-cv', 'W2NoCoreNothing2026-none'):
            leaf = instance(identifier, parent=root, owner=owner)
            cls.benchmarks[identifier] = leaf
            Score.objects.create(model=cls.model, benchmark=leaf, score_raw=0.5, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
        BenchmarkMetadataRecord.objects.create(
            domain='vision', identifier='W2NoCoreCard2026.V1-pls', template='neural',
            dataset='W2NoCore2026', card_version=2, summary='A card stored without core',
            overall_confidence='high', has_card=True, data_public='yes', recorded_data_access='public',
            species='macaque', brain_region='v1', tasks=['fixation'], stimulus_count=2560,
            recording_sites='168 units',
            fields={
                '/common/dataset': stored_field('W2NoCore2026'),
                '/common/stimulus_count': stored_field(2560),
                '/recording/brain_region': stored_field('v1'),
                '/recording/number_of_neurons_or_sites': stored_field(168, unit='units'),
                '/recording/field_strength': stored_field(
                    'N/A (electrophysiology)', status=None, missing='not_applicable',
                    description='No magnet is used.'),
                '/stimulus_presentation/fixation_requirement': stored_field(False),
                '/experimental_paradigm/paradigm': stored_field('A behavioral field'),
            })
        publish('vision', 'W2NoCoreCard2026.V1-pls', {'common': {'dataset': 'W2NoCore2026'}})
        BenchmarkMetadataRecord.objects.create(
            domain='vision', identifier='W2NoCoreMinimum2026-cv', template='neural',
            dataset='W2NoCore2026 minimum', has_card=False, data_public='yes',
            recorded_data_access='not_stated', brain_region='v1', tasks=[], stimulus_count=1152,
            fields={})
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def get(self, url):
        with core_blocked():
            with self.assertRaises(ImportError):
                __import__('brainscore_core.metadata')
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()

    def test_benchmark_page_with_a_card(self):
        html = self.get(f"/benchmark/vision/{self.benchmarks['W2NoCoreCard2026.V1-pls'].id}")
        self.assertIn('data-benchmark-card', html)
        self.assertIn('data-banner-summary>A card stored without core</p>', html)
        self.assertEqual(html.count('A card stored without core'), 1)
        self.assertIn('2,560 stimuli', html)
        self.assertIn('168 units', html)
        self.assertIn('data-missing="not_applicable"', html)
        self.assertIn('No magnet is used.', html)
        self.assertIn('class="bmc-value">No</span>', BenchmarkCardPageTests.row(html, '/stimulus_presentation/fixation_requirement'))
        # The owner rule: a field of the other type is never shown.
        self.assertNotIn('data-path="/experimental_paradigm/paradigm"', html)
        self.assertNotIn('A behavioral field', html)
        # The schema dialog reads the stored publication with the website's PyYAML.
        self.assertIn('>Schema v2.0</button>', html)
        self.assertIn('W2NoCoreCard2026.V1-pls:', html)

    def test_benchmark_page_with_a_minimum_record(self):
        html = self.get(f"/benchmark/vision/{self.benchmarks['W2NoCoreMinimum2026-cv'].id}")
        self.assertIn('No curated metadata for this benchmark.', html)
        self.assertNotIn('data-banner-summary', html)

    def test_benchmark_page_with_no_record(self):
        html = self.get(f"/benchmark/vision/{self.benchmarks['W2NoCoreNothing2026-none'].id}")
        self.assertIn('No curated metadata for this benchmark.', html)

    def test_leaderboard(self):
        self.get('/vision/leaderboard/')
        html = self.get('/vision/leaderboard/content/')
        self.assertIn('W2NoCoreCard2026.V1-pls', html)

    def test_model_page(self):
        html = self.get(f'/model/vision/{self.model.id}')
        self.assertIn('recordings from 168 units in V1', html)

    def test_compare_and_explore(self):
        self.get('/vision/compare/')
        self.get('/vision/explore/')


class SampleStimuliTests(SimpleTestCase):
    """Samples show only when their files exist: collected in STATIC_ROOT or found by a finder."""

    def setUp(self):
        from tempfile import TemporaryDirectory
        self.root = TemporaryDirectory()
        self.dirs = TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.addCleanup(self.dirs.cleanup)

    @staticmethod
    def add(base, identifier, numbers):
        from pathlib import Path
        folder = Path(base) / 'benchmarks' / 'img' / 'benchmark_samples' / identifier
        folder.mkdir(parents=True)
        for number in numbers:
            (folder / f'{number}.png').write_bytes(b'png')

    def test_collected_files_in_static_root(self):
        from benchmarks.views.benchmark import sample_stimuli
        self.add(self.root.name, 'W2Sample2026-x_v1', [0, 1, 12])
        with override_settings(STATIC_ROOT=self.root.name, STATICFILES_DIRS=[self.dirs.name]):
            self.assertEqual(sample_stimuli('W2Sample2026-x_v1'), [
                '/static/benchmarks/img/benchmark_samples/W2Sample2026-x_v1/0.png',
                '/static/benchmarks/img/benchmark_samples/W2Sample2026-x_v1/1.png'])
            self.assertEqual(sample_stimuli('W2Sample2026-x_v2'), [])

    def test_source_files_found_by_the_finders(self):
        from benchmarks.views.benchmark import sample_stimuli
        self.add(self.dirs.name, 'W2Sample2026-y_v3', [2])
        with override_settings(STATIC_ROOT=self.root.name, STATICFILES_DIRS=[self.dirs.name]):
            self.assertEqual(sample_stimuli('W2Sample2026-y_v3'),
                             ['/static/benchmarks/img/benchmark_samples/W2Sample2026-y_v3/2.png'])

    def test_identifier_cannot_leave_the_sample_folder(self):
        from benchmarks.views.benchmark import sample_stimuli
        for identifier in ('../x', 'a/b', 'a\\b', ''):
            self.assertEqual(sample_stimuli(identifier), [])

    def test_template_has_nothing_without_samples_and_the_images_with_them(self):
        self.assertEqual(render_to_string('benchmarks/_benchmark_samples.html', {'sample_stimuli': []}).strip(), '')
        html = render_to_string('benchmarks/_benchmark_samples.html',
                                {'sample_stimuli': ['/static/a/0.png', '/static/a/1.png']})
        self.assertEqual(html.count('class="stimulus_sample"'), 2)
        self.assertIn('Sample stimuli', html)
        self.assertNotIn('onerror', html)


@override_settings(ROOT_URLCONF='benchmarks.urls')
class SampleStimuliPageTests(TestCase):
    def page(self, identifier, version, samples):
        from unittest.mock import patch
        benchmark = instance(identifier, version)
        with patch('benchmarks.views.benchmark.sample_stimuli', return_value=samples):
            response = benchmark_view.view(RequestFactory().get('/'), id=benchmark.id, domain='vision')
        return response.content.decode()

    def test_samples_are_first_and_only_once(self):
        BenchmarkMetadataRecord.objects.create(
            domain='vision', identifier='W2Samples2026.V1-pls', template='neural', dataset='W2Samples2026',
            has_card=True, fields={'/common/summary': {'value': 'Samples card', 'missing': 'stated'}})
        html = self.page('W2Samples2026.V1-pls', 1, ['/static/w2/0.png', '/static/w2/1.png'])
        self.assertLess(html.index('data-sample-stimuli'), html.index('data-benchmark-card'))
        self.assertEqual(html.count('Sample stimuli'), 1)
        self.assertEqual(html.count('class="stimulus_sample"'), 2)

    def test_no_samples_no_block(self):
        html = self.page('W2NoSamples2026-none', 1, [])
        self.assertNotIn('data-sample-stimuli', html)
        self.assertNotIn('Sample stimuli', html)
        self.assertNotIn('samples-unavailable', html)
        self.assertNotIn('stimulus_sample', html)


@override_settings(ROOT_URLCONF='benchmarks.urls')
class ScoreViolinTests(TestCase):
    """The violin plot has the scores of the page table: public models, this instance, no NaN."""

    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create(email='w2-violin-test@example.invalid')
        kind = BenchmarkType.objects.create(identifier='W2Violin2026.V1-pls', domain='vision',
                                            owner=owner, visible=True)
        cls.v1 = BenchmarkInstance.objects.create(benchmark_type=kind, version=1, ceiling=0.8)
        cls.v2 = BenchmarkInstance.objects.create(benchmark_type=kind, version=2, ceiling=0.8)
        rows = [('w2-violin-a', True, 0.2), ('w2-violin-b', True, 0.6), ('w2-violin-c', True, 1.1),
                ('w2-violin-private', False, 0.9), ('w2-violin-nan', True, float('nan')),
                ('w2-violin-null', True, None)]
        for name, public, ceiled in rows:
            model = Model.objects.create(name=name, owner=owner, public=public)
            Score.objects.create(model=model, benchmark=cls.v1, score_raw=ceiled, score_ceiled=ceiled,
                                 start_timestamp=timezone.now())
        other = Model.objects.create(name='w2-violin-other-version', owner=owner, public=True)
        Score.objects.create(model=other, benchmark=cls.v2, score_raw=0.5, score_ceiled=0.5,
                             start_timestamp=timezone.now())

    def page(self, benchmark):
        response = benchmark_view.view(RequestFactory().get('/'), id=benchmark.id, domain='vision')
        return response.content.decode()

    def data(self, html):
        import json
        start = html.index('id="benchmark-score-distribution"')
        return json.loads(html[html.index('>', start) + 1:html.index('</script>', start)])

    def test_values_follow_the_table_visibility_version_and_no_nan(self):
        html = self.page(self.v1)
        data = self.data(html)
        self.assertEqual(sorted(data['values']), [0.2, 0.6, 1.1])
        self.assertEqual(sorted(data['names']), ['w2-violin-a', 'w2-violin-b', 'w2-violin-c'])
        self.assertEqual((data['n'], data['median'], data['min'], data['max']), (3, 0.6, 0.2, 1.1))
        self.assertEqual(data['above_one'], 1)
        self.assertNotIn('ceiling', data)
        self.assertNotIn('w2-violin-private', html[html.index('data-score-violin'):html.index('</figure>')])
        caption = html[html.index('data-violin-caption'):html.index('</figcaption>')]
        self.assertIn('Ceiled scores of 3 public model scores.', caption)
        self.assertIn('Median 0.60, min 0.20, max 1.10.', caption)
        self.assertNotIn('Dotted line', caption)
        self.assertNotIn('ceiling', caption)
        self.assertIn('1 score is above 1, drawn at 1.', caption)
        self.assertIn('benchmarks/js/benchmark-violin.js', html)
        self.assertIn('https://cdn.plot.ly/plotly-3.3.0.min.js', html)

    def test_the_box_is_in_the_side_column_under_the_ceiling(self):
        html = self.page(self.v1)
        side = html[html.index('class="frame-side"'):]
        self.assertIn('data-score-violin', side)
        self.assertLess(side.index('Ceiling'), side.index('data-score-violin'))
        self.assertLess(side.index('data-score-violin'), side.index('Data: '))
        self.assertLess(side.index('data-score-violin'), side.index('Metric: '))
        self.assertEqual(html.count('data-score-violin'), 1)
        main = html[html.index('class="frame-main"'):html.index('class="frame-side"')]
        self.assertNotIn('Score distribution', main)

    def test_fewer_than_two_scores_is_the_empty_state(self):
        html = self.page(self.v2)
        # No distribution with one score: no side box at all (Layout round 5).
        self.assertNotIn('data-score-violin', html)
        self.assertNotIn('data-violin-empty', html)
        self.assertNotIn('id="benchmark-score-violin"', html)
        self.assertNotIn('id="benchmark-score-distribution"', html)

    def test_distribution_function(self):
        from types import SimpleNamespace
        from benchmarks.views.benchmark import score_distribution
        row = lambda ceiled, raw, name: SimpleNamespace(score_ceiled=ceiled, score_raw=raw,
                                                        model=SimpleNamespace(name=name))
        self.assertEqual(score_distribution([], False), {'n': 0})
        data = score_distribution([row(0.5, 0.4, 'a'), row(-0.1, 0.0, 'a'), row(None, 0.3, 'b')], False)
        self.assertEqual((data['n'], data['models'], data['below_zero']), (2, 1, 1))
        engineering = score_distribution([row(0.5, 0.4, 'a'), row(0.6, 0.7, 'b')], True)
        self.assertEqual(engineering['values'], [0.4, 0.7])
        self.assertTrue(engineering['is_engineering'])

    def test_model_names_are_escaped_in_the_json(self):
        model = Model.objects.create(name='</script><b>x', owner=User.objects.get(email='w2-violin-test@example.invalid'),
                                     public=True)
        Score.objects.create(model=model, benchmark=self.v2, score_raw=0.3, score_ceiled=0.3,
                             start_timestamp=timezone.now())
        html = self.page(self.v2)
        self.assertNotIn('</script><b>x', html)
        self.assertIn('\\u003C/script\\u003E\\u003Cb\\u003Ex', html)
