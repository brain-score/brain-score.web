import csv
import importlib.util
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from unittest import skipIf, skipUnless
from django.conf import settings

from bs4 import BeautifulSoup
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, SimpleTestCase, TestCase

from benchmarks.model_metadata import repository
from benchmarks.model_metadata.github import metadata_available
from benchmarks.model_metadata.catalog import TABLES, read_catalog, scalar_fields
from benchmarks.models import ModelMetadataRecord, ModelMetadataRelationship
from benchmarks.views.model import build_model_card_metadata, view

from benchmarks.tests.metadata_fixtures import write_catalog_fixture


@skipUnless(metadata_available(), 'Install core with metadata support')
@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run metadata database tests with web.metadata_test_settings on disposable PostgreSQL')
class MetadataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.data = write_catalog_fixture(directory.name)
        call_command('import_model_metadata', cls.data, stdout=StringIO())

    def setUp(self):
        cache.clear()  # anonymous model-card renders are page-cached

    def import_catalog(self, directory=None, **options):
        call_command('import_model_metadata', directory or self.data, stdout=StringIO(), **options)

    def test_recovery_import_requires_an_explicit_catalog_path(self):
        with self.assertRaises(CommandError):
            call_command('import_model_metadata', dry_run=True)

    def modified_catalog(self, table, change):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for path in self.data.glob('*.csv'):
            with path.open(newline='') as stream:
                reader = csv.DictReader(stream)
                fields, rows = reader.fieldnames, list(reader)
            if path.stem == table:
                rows = change(rows)
            with (Path(directory.name) / path.name).open('w', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
        return directory.name

    def test_every_imported_scalar_and_child_value_matches_catalog(self):
        tables = read_catalog(self.data)
        for name, (model, ordering) in TABLES.items():
            with self.subTest(table=name):
                actual = []
                for record in model.objects.select_related(*([] if name == 'models' else ['record'])):
                    row = {field.name: getattr(record, field.name) for field in scalar_fields(model)}
                    if name != 'models':
                        row.update(domain=record.record.domain, identifier=record.record.identifier)
                    actual.append(row)
                self.assertCountEqual(actual, tables[name])

    def test_all_cards_match_csv_context(self):
        tables = {}
        for name in TABLES:
            with (self.data / f'{name}.csv').open(newline='', encoding='utf-8') as stream:
                tables[name] = list(csv.DictReader(stream))
        expected = repository._build_catalog(tables)
        for (domain, identifier), card in expected.items():
            with self.subTest(identifier=identifier):
                actual = repository.get_model_metadata(domain, identifier)
                self.assertEqual(actual, card)

    def test_repeat_import_retains_record_ids_and_unrelated_models(self):
        unrelated = ModelMetadataRecord.objects.create(domain='vision', identifier='unrelated')
        ids = dict(ModelMetadataRecord.objects.values_list('identifier', 'pk'))
        self.import_catalog()
        self.assertEqual(ids, dict(ModelMetadataRecord.objects.values_list('identifier', 'pk')))
        self.assertTrue(ModelMetadataRecord.objects.filter(pk=unrelated.pk).exists())

    def test_partial_import_preserves_other_models(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        selected = ModelMetadataRecord.objects.order_by('identifier').first().identifier
        for path in self.data.glob('*.csv'):
            with path.open(newline='') as stream:
                reader = csv.DictReader(stream)
                fields, rows = reader.fieldnames, [row for row in reader if row['identifier'] == selected]
            with (Path(directory.name) / path.name).open('w', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
        self.import_catalog(directory.name)
        self.assertEqual(ModelMetadataRecord.objects.count(), 3)

    def test_dry_run_and_empty_catalog_never_delete(self):
        self.import_catalog(dry_run=True, wipe=True)
        self.assertEqual(ModelMetadataRecord.objects.count(), 3)
        directory = self.modified_catalog('models', lambda rows: [])
        for wipe in (False, True):
            with self.subTest(wipe=wipe), self.assertRaises(CommandError):
                self.import_catalog(directory, wipe=wipe)
            self.assertEqual(ModelMetadataRecord.objects.count(), 3)

    def test_invalid_input_leaves_database_unchanged(self):
        cases = [
            ('models', 'recurrent', 'maybe'),
            ('models', 'parameter_count', '-1'),
            ('models', 'visual_degrees', 'nan'),
            ('models', 'identifier', ''),
            ('models', 'weights_provider', 'x' * 501),
            ('assertions', 'status', 'inferred'),
            ('model_datasets', 'role', 'unknown'),
            ('contributors', 'identifier', 'orphan'),
        ]
        for table, field, value in cases:
            with self.subTest(table=table, field=field):
                def change(rows):
                    rows[0][field] = value
                    return rows
                directory = self.modified_catalog(table, change)
                with self.assertRaises(CommandError):
                    self.import_catalog(directory, wipe=True)
                self.assertEqual(ModelMetadataRecord.objects.count(), 3)

    def test_duplicate_case_and_child_keys_are_rejected(self):
        for table in ('models', 'assertions', 'model_datasets'):
            def change(rows):
                row = dict(rows[0])
                row['identifier'] = row['identifier'].upper()
                return rows + [row]
            with self.subTest(table=table), self.assertRaises(CommandError):
                self.import_catalog(self.modified_catalog(table, change))

    def test_missing_headers_rejected(self):
        directory = self.modified_catalog('models', lambda rows: rows)
        path = Path(directory) / 'models.csv'
        path.write_text(path.read_text().replace('training_objective', 'unknown_column', 1))
        with self.assertRaisesMessage(CommandError, 'invalid headers'):
            self.import_catalog(directory)

    def test_database_failure_rolls_back_wipe_and_updates(self):
        with patch('benchmarks.models.ModelMetadataDataset.objects.bulk_create',
                   side_effect=IntegrityError('simulated failure')):
            with self.assertRaisesMessage(CommandError, 'rolled back'):
                self.import_catalog(wipe=True)
        self.assertEqual(ModelMetadataRecord.objects.count(), 3)
        self.assertEqual(TABLES['model_datasets'][0].objects.count(), 12)

    def test_upgrade_normalizes_legacy_confidence_statuses(self):
        from django.apps import apps
        from django.db import connection
        from importlib import import_module
        assertions = TABLES['assertions'][0]
        record = assertions.objects.first()
        migration = import_module('benchmarks.migrations.0029_complete_model_metadata')
        for old, new in (('inferred', 'probable'), ('low', 'uncertain')):
            assertions.objects.filter(pk=record.pk).update(status=old)
            migration.normalize_confidence(apps, SimpleNamespace(connection=connection))
            record.refresh_from_db()
            self.assertEqual(record.status, new)

    def test_case_insensitive_constraint_and_lookup_preserve_checkpoints(self):
        name = 'vit_base_patch16_clip_224:openai_ft_in1k'
        self.assertIsNotNone(repository.get_model_metadata('vision', name.upper()))
        self.assertIsNone(repository.get_model_metadata('vision', name.replace('in1k', 'in12k_in1k')))
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelMetadataRecord.objects.create(domain='VISION', identifier=name.upper())

    def test_database_updates_are_visible_without_worker_restart(self):
        record = ModelMetadataRecord.objects.first()
        repository.get_model_metadata(record.domain, record.identifier)
        record.training_objective = 'Updated objective'
        record.save()
        with patch('csv.DictReader', side_effect=AssertionError('runtime CSV read')):
            self.assertEqual(repository.get_model_metadata(record.domain, record.identifier)['objective'],
                             'Updated objective')

    def test_database_read_has_bounded_queries(self):
        with self.assertNumQueries(8):
            repository.get_model_metadata('vision', 'resnet-50-robust')

    def test_fallback_and_empty_page_context(self):
        for meta in ({}, {'architecture': 'CNN', 'total_parameter_count': 25000000}):
            card = build_model_card_metadata(SimpleNamespace(name='not-curated', model_meta=meta))
            self.assertEqual(card['source_label'], 'Submission metadata')
            self.assertEqual(card['verification']['verified'], 0)
            self.assertEqual(card['verification']['total'], len(repository.ALL_FIELD_SLOTS))
            self.assertEqual(card['has_header_content'], bool(meta))
            self.assertEqual(card['has_card_content'], bool(meta))

    def test_empty_page_hides_metadata_containers_and_keeps_actions(self):
        model = SimpleNamespace(name='not-curated', domain='vision', public=True,
                                model_id=1, id=1, user=None, submitter=None, scores=[],
                                model_meta={}, visual_degrees=8, layers={})
        request = RequestFactory().get('/model/vision/1')
        request.user = AnonymousUser()
        context = dict(models=[model], benchmarks=[], benchmark_parents={},
                       uniform_parents={}, not_shown_set=set(), BASE_DEPTH=1)
        with patch('benchmarks.views.model.FinalModelContext.objects.get', return_value=model), \
                patch('benchmarks.views.model.model_live_state', return_value=(True, None, None)), \
                patch('benchmarks.views.model.get_context', return_value=context), \
                patch('benchmarks.views.model.load_and_build_score_trend', return_value=None), \
                patch('benchmarks.views.model.load_and_build_rank_trend', return_value=None), \
                patch('benchmarks.model_metadata.github.configured', return_value=True), \
                patch('benchmarks.model_metadata.github.domains', return_value={'vision': {}}):
            response = view(request, 1, 'vision')
        soup = BeautifulSoup(response.content, 'html.parser')
        for selector in ('.mc-hero-stats', '.model-metadata', '.model-intended-use',
                         '.model-eval-io', '.model-metadata-provenance'):
            self.assertIsNone(soup.select_one(selector), selector)
        self.assertEqual(soup.select_one('[data-metadata-edit-open]').get_text(' ', strip=True), 'Add metadata')
        self.assertEqual(soup.select_one('[data-schema-open]').get_text(strip=True), 'Schema v2.0')
        self.assertEqual(len(soup.select('#mc-schema-dialog')), 1)
        self.assertEqual(soup.select_one('[data-metadata-dialog]')['data-edit-url'], '/model/vision/1/metadata/edit/')

    def test_visual_angle_uses_metadata_when_evaluation_value_is_missing(self):
        record = ModelMetadataRecord.objects.get(identifier='resnet-50-robust')
        for evaluation_angle, metadata_angle, expected in (
                (None, 8, '8 degrees'), (12, 8, '12 degrees'),
                (None, None, 'Not documented')):
            with self.subTest(evaluation_angle=evaluation_angle, metadata_angle=metadata_angle):
                record.visual_degrees = metadata_angle
                record.save()
                cache.clear()
                model = SimpleNamespace(name=record.identifier, domain='vision', public=True,
                                        model_id=1, id=1, user=None, submitter=None, scores=[],
                                        model_meta={}, visual_degrees=evaluation_angle, layers={})
                request = RequestFactory().get('/model/vision/1')
                request.user = AnonymousUser()
                context = dict(models=[model], benchmarks=[], benchmark_parents={},
                               uniform_parents={}, not_shown_set=set(), BASE_DEPTH=1)
                with patch('benchmarks.views.model.FinalModelContext.objects.get', return_value=model), \
                        patch('benchmarks.views.model.model_live_state', return_value=(True, None, None)), \
                        patch('benchmarks.views.model.get_context', return_value=context), \
                        patch('benchmarks.views.model.load_and_build_score_trend', return_value=None), \
                        patch('benchmarks.views.model.load_and_build_rank_trend', return_value=None):
                    response = view(request, 1, 'vision')
                soup = BeautifulSoup(response.content, 'html.parser')
                angle_card = next(card for card in soup.select('.model-sidebar-card')
                                  if card.select_one('.model-sidebar-title').get_text(' ', strip=True) == 'Visual angle')
                text = angle_card.get_text(' ', strip=True)
                self.assertIn(expected, text)
                self.assertEqual('Declared in Schema v2.0 metadata.' in text,
                                 evaluation_angle is None and metadata_angle is not None)

    def test_partial_metadata_hides_only_empty_sections(self):
        from django.template.loader import render_to_string

        card = build_model_card_metadata(SimpleNamespace(name='not-curated', model_meta={
            'architecture': 'CNN', 'total_parameter_count': 0}))
        html = ''.join(render_to_string('benchmarks/' + name, {'model_metadata': card})
                       for name in ('_model_metadata.html', '_model_metadata_intended_use.html',
                                    '_model_metadata_eval_io.html'))
        soup = BeautifulSoup(html, 'html.parser')
        self.assertIsNotNone(soup.select_one('.model-metadata'))
        self.assertIsNone(soup.select_one('.model-intended-use'))
        self.assertIsNone(soup.select_one('.model-eval-io'))
        self.assertEqual(card['parameter_count_display'], '≈0')

    def test_family_and_supervision_only_metadata_keep_header_targets_visible(self):
        from django.template.loader import render_to_string

        card = build_model_card_metadata(SimpleNamespace(name='not-curated', model_meta={}))
        card.update(architecture_family='vision_transformer', supervision_type='supervised')
        card = repository.finalize_card_context(card, 'repository')
        self.assertTrue(card['has_header_content'])
        self.assertTrue(card['has_card_content'])
        self.assertTrue(card['has_metadata_content'])
        html = render_to_string('benchmarks/_model_metadata.html', {'model_metadata': card})
        soup = BeautifulSoup(html, 'html.parser')
        self.assertIsNotNone(soup.select_one('#mc-at-a-glance-body'))
        self.assertIn('Vision transformer', soup.get_text())
        self.assertIn('Supervised', soup.get_text())

    def test_lineage_casing_cycles_and_external_base(self):
        for name in ('test-parent', 'test-child', 'test-sibling'):
            ModelMetadataRecord.objects.create(domain='vision', identifier=name, display_name=name)
        for child, base in [('test-child', 'TEST-PARENT'), ('test-sibling', 'test-parent'),
                            ('test-parent', 'TEST-CHILD')]:
            ModelMetadataRelationship.objects.create(
                record=ModelMetadataRecord.objects.get(identifier=child), ordinal=0,
                base_identifier=base, base_name=base, relationship='variant_of')
        card = repository.get_model_metadata('vision', 'test-child')
        self.assertLessEqual(len(card['lineage']['ancestors']), 2)
        self.assertIn('test-sibling', [row['identifier'] for row in card['lineage']['related_models']])
        ModelMetadataRelationship.objects.filter(record__identifier='test-parent').update(base_identifier='external')
        card = repository.get_model_metadata('vision', 'test-child')
        self.assertIn('external', repository.lineage_identifiers(card))
        linked = repository.with_model_card_ids(card, {'EXTERNAL': 12, 'test-parent': 13})
        self.assertEqual(linked['lineage']['ancestors'][0]['model_card_id'], 12)

    def test_lineage_name_only_siblings_from_database(self):
        for name, base_identifier, base_name in [('test-ln-a', None, 'Test-LN Parent'),
                                                 ('test-ln-b', None, 'test_ln parent'),
                                                 ('test-ln-c', 'test-ln-parent', 'Parent')]:
            record = ModelMetadataRecord.objects.create(domain='vision', identifier=name, display_name=name)
            ModelMetadataRelationship.objects.create(
                record=record, ordinal=0, base_identifier=base_identifier, base_name=base_name,
                relationship='variant_of')
        card = repository.get_model_metadata('vision', 'test-ln-a')
        related = [row['identifier'] for row in card['lineage']['related_models']]
        self.assertEqual(sorted(related), ['test-ln-b', 'test-ln-c'])

    def test_complete_page_preserves_original_metadata_layout(self):
        model = SimpleNamespace(name='resnet-50-robust', domain='vision', public=True,
                                model_id=1, id=1, user=None, submitter=None, scores=[],
                                model_meta={}, visual_degrees=8, layers={})
        request = RequestFactory().get('/model/vision/1')
        request.user = AnonymousUser()
        context = dict(models=[model], benchmarks=[], benchmark_parents={},
                       uniform_parents={}, not_shown_set=set(), BASE_DEPTH=1)
        with patch('benchmarks.views.model.FinalModelContext.objects.get', return_value=model), \
                patch('benchmarks.views.model.model_live_state', return_value=(True, None, None)), \
                patch('benchmarks.views.model.get_context', return_value=context), \
                patch('benchmarks.views.model.load_and_build_score_trend', return_value=None), \
                patch('benchmarks.views.model.load_and_build_rank_trend', return_value=None):
            response = view(request, 1, 'vision')
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, 'html.parser')
        self.assertIsNotNone(soup.select_one('#scores'))
        for selector in ('.mc-hero-stats', '.mc-specs', '.mc-grid', '.mc-use-grid',
                         '.model-eval-io', '.mc-verification-bar'):
            self.assertIsNotNone(soup.select_one(selector), selector)
        self.assertContains(response, 'Curated metadata')
        self.assertIn('width=device-width', soup.select_one('meta[name=viewport]')['content'])


class ConverterConfidenceTests(SimpleTestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / 'scripts/build_model_metadata_catalog.py'
        spec = importlib.util.spec_from_file_location('metadata_converter', path)
        self.converter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.converter)

    def test_parameter_counts_preserve_exactness_without_rounding(self):
        for text, expected in [('61,100,840', (61100840, True)),
                               ('about 61,100,840', (61100840, False)),
                               ('61100840.0', (61100840, True)),
                               ('~20M', (20000000, False))]:
            with self.subTest(text=text):
                self.assertEqual(self.converter.parse_parameter_count(text), expected)

    def test_meaningful_negative_and_uncertainty_notes_are_preserved(self):
        for text in ['No architecture; raw pixels', 'No training data - hand-crafted filters',
                     'Not known for this checkpoint; paper reports another variant']:
            self.assertEqual(self.converter._clean(text), text)
        for text in ['N/A', 'unknown', 'not documented']:
            self.assertIsNone(self.converter._clean(text))
        self.assertEqual(self.converter.classify_confidence('Medium-High (weights uncertain)'),
                         'medium_high')

    def test_scratch_training_is_not_fine_tuning(self):
        model = {'identifier': 'convnext_tiny_imagenet_full_seed-0', 'raw': {
            'base_model': 'ConvNeXt-Tiny (trained from scratch, not fine-tuned)',
            'training_process': 'Train from scratch'}}
        rows = self.converter.build_relationships(model, {})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['relationship'], 'variant_of')
        model['raw']['base_model'] = 'None (purpose-built architecture)'
        self.assertEqual(self.converter.build_relationships(model, {}), [])

    def test_multiple_named_parents_are_preserved(self):
        model = {'identifier': 'AlexNet_SIN_fov12',
                 'raw': {'base_model': 'AlexNet, AlexNet-SIN'}}
        rows = self.converter.build_relationships(model, {'alexnet': 'alexnet', 'alexnetsin': 'AlexNet_SIN'})
        self.assertEqual([r['base_identifier'] for r in rows], ['alexnet', 'AlexNet_SIN'])

    def test_dataset_notes_do_not_become_datasets_or_disappear(self):
        rows = self.converter.parse_training_datasets(
            'ImageNet-1k; single-stage training, no separate pretraining corpus',
            '~1.28M training images / 50K validation images')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['name'], 'ImageNet-1k')
        self.assertIn('no separate pretraining corpus', rows[0]['count'])
        self.assertIn('50K validation', rows[0]['count'])
        self.assertEqual(self.converter.parse_training_datasets('No training data - hand-crafted', ''), [])

    def test_unknown_dataset_claims_are_not_dataset_names(self):
        for text in ['training_dataset field is null in metadata; identifier implies ImageNet',
                     'Unconfirmed - checkpoint training data not stated',
                     'N/A - untrained, no training data']:
            self.assertEqual(self.converter.parse_training_datasets(text, ''), [])
        rows = self.converter.parse_training_datasets(
            'Base CrossViT: ImageNet; adversarial fine-tuning dataset not specified', '')
        self.assertEqual([(r['name'], r['role']) for r in rows], [('ImageNet', 'pretraining')])
        self.assertIn('not specified', rows[0]['count'])

    def test_dataset_stage_arrows_and_parenthetical_notes(self):
        rows = self.converter.parse_training_datasets(
            'ImageNet-22k (pretrain; original release) -> ImageNet-1k (fine-tune)', '')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['name'], 'ImageNet-22k (pretrain; original release)')
        self.assertEqual(rows[1]['role'], 'fine_tuning')
        rows = self.converter.parse_training_datasets(
            'ImageNet-22k (pretrain) → ImageNet-1k (fine-tune)', '')
        self.assertEqual([r['role'] for r in rows], ['pretraining', 'fine_tuning'])
        rows = self.converter.parse_training_datasets(
            'Stage 1: ImageNet-22k Stage 2: ImageNet-1k', '')
        self.assertEqual([r['role'] for r in rows], ['pretraining', 'fine_tuning'])
        self.assertEqual([r['name'] for r in rows], ['ImageNet-22k', 'ImageNet-1k'])

    def test_final_crop_is_input_resolution(self):
        self.assertEqual(self.converter.parse_resolution(
            'Resize to 256x256, center crop to 224x224'), (224, 224, 3))

    def test_conversion_preserves_original_notes_in_evidence(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            workbook = root / 'workbook.csv'
            notes = 'ImageNet-22k ~14M; ImageNet-1k ~1.28M; checkpoint scale unconfirmed'
            with workbook.open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(['Field', 'Type', 'Source', 'Question', 'example'])
                for label, value in [
                    ('model_ID', 'example'), ('base model', 'parent'),
                    ('Dataset_source (training_data)',
                     'Pretrain: ImageNet-22k; Fine-tune: ImageNet-1k'),
                    ('dataset_size', notes), ('Creator', 'Example author'),
                    ('Recommended applications', 'Classification'),
                ]:
                    writer.writerow([label, '', '', '', value])
            with patch('sys.argv', ['converter', str(workbook), '--out', str(root / 'out')]):
                self.converter.main()
            import json
            evidence = json.loads((root / 'out/workbook-claims.json').read_text())
            self.assertEqual(evidence['models'][0]['raw']['dataset_size'], notes)
            self.assertEqual(evidence['models'][0]['identifier'], 'example')
            with (root / 'out/model_datasets.csv').open() as stream:
                datasets = list(csv.DictReader(stream))
            self.assertEqual([row['role'] for row in datasets], ['pretraining', 'fine_tuning'])
            self.assertTrue(all('all stages' not in row['description'] for row in datasets))

    def test_colors_and_unannotated_values_use_shared_vocabulary(self):
        path = Path(__file__).resolve().parents[2] / 'scripts/build_model_metadata_catalog.py'
        spec = importlib.util.spec_from_file_location('metadata_converter', path)
        converter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(converter)
        self.assertEqual(converter._classify_fill('FFFFE599'), 'probable')
        self.assertEqual(converter._classify_fill('FFFF0000'), 'uncertain')
        self.assertEqual(converter._classify_fill('FFF6F8F9'), 'undocumented')
        self.assertIsNone(converter._classify_fill('FFFFFFFF'))
        self.assertEqual(converter.assertion_status('supervised', 'supervision'), 'probable')
        self.assertEqual(converter.assertion_status('', 'supervision', 'verified'), 'undocumented')
        self.assertEqual(converter.assertion_status('supervised', 'supervision', 'verified'), 'verified')
        self.assertEqual(converter.assertion_status('61100840', 'parameter_count', 'undocumented'),
                         'undocumented')


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run metadata database tests with web.metadata_test_settings on disposable PostgreSQL')
class PublicLineageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.db import connection
        from django.utils import timezone
        from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, User
        owner = User.objects.create(email='metadata-test@example.invalid')
        kind = BenchmarkType.objects.create(identifier='average_vision', owner=owner, visible=True)
        leaf = BenchmarkType.objects.create(identifier='metadata-test-leaf', owner=owner,
                                            visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        cls.site_models = {}
        for name, public in [('External-Base', True), ('private-sibling', False), ('child', True)]:
            model = Model.objects.create(name=name, owner=owner, public=public)
            cls.site_models[name] = model
            Score.objects.create(model=model, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
        for name in ('child', 'private-sibling'):
            record = ModelMetadataRecord.objects.create(domain='vision', identifier=name)
            ModelMetadataRelationship.objects.create(record=record, ordinal=0,
                base_identifier='external-base', base_name='External base', relationship='variant_of')
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')

    def test_public_external_base_resolves_and_private_sibling_is_absent(self):
        card = build_model_card_metadata(self.site_models['child'])
        self.assertEqual(card['lineage']['ancestors'][0]['model_card_id'],
                         self.site_models['External-Base'].pk)
        self.assertEqual(card['lineage']['related_models'], [])
        self.assertEqual(card['lineage']['hidden_related_count'], 0)

    def test_private_page_is_not_found_for_anonymous_users(self):
        # a visitor without rights gets the response of an unknown id (views/model.py)
        response = self.client.get(f'/model/vision/{self.site_models["private-sibling"].pk}')
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, 'data-model-metadata', status_code=404)
        self.assertNotContains(response, 'data-model-lineage', status_code=404)

    @skipUnless(metadata_available(), 'Install core with metadata support')
    def test_public_check_reports_unmatched_identifiers_without_writes(self):
        output = StringIO()
        with TemporaryDirectory() as directory:
            call_command('import_model_metadata', write_catalog_fixture(directory),
                         dry_run=True, check_public=True, stdout=output)
        self.assertIn('No public model page:', output.getvalue())
        self.assertEqual(ModelMetadataRecord.objects.count(), 2)


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run metadata database tests with web.metadata_test_settings on disposable PostgreSQL')
class FinalModelContextV2MetadataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.db import connection
        from django.utils import timezone
        from benchmarks.models import (BenchmarkInstance, BenchmarkType, FinalModelContext, Model,
                                       ModelMeta, Score, User)
        owner = User.objects.create(email='filters-v2-test@example.invalid')
        kind = BenchmarkType.objects.create(identifier='average_vision', owner=owner, visible=True)
        leaf = BenchmarkType.objects.create(identifier='filters-v2-leaf', owner=owner,
                                            visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        rows = {
            # name: (v1 architecture, v1 parameters, v2 family, v2 parameters, v2 recurrent)
            'V2-Cnn': ('Transformer', 5, 'convolutional_neural_network', 25_000_000, None),
            'v2-hybrid': ('DCNN', 5, 'hybrid_convolutional_transformer', None, False),
            'v2-rcnn': ('DCNN', 5, 'recurrent_convolutional_neural_network', None, True),
            'v2-vone': ('DCNN', 5, 'hybrid_biological_convolutional', None, True),
            'v2-other': ('DCNN, RNN, SKIP_CONNECTIONS', 7, 'other', None, True),
            'v1-only': ('Hybrid', 9, None, None, None),
        }
        for name, (architecture, parameters, family, v2_parameters, recurrent) in rows.items():
            model = Model.objects.create(name=name, owner=owner, public=True)
            ModelMeta.objects.create(model=model, architecture=architecture,
                                     total_parameter_count=parameters, total_layers=3,
                                     model_size_mb=1.5, runnable=False)
            Score.objects.create(model=model, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
            if family:
                ModelMetadataRecord.objects.create(domain='vision', identifier=name.lower(),
                                                   architecture_family=family,
                                                   parameter_count=v2_parameters,
                                                   recurrent=recurrent)
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')
        cls.meta = {row.name: row.model_meta for row in FinalModelContext.objects.all()}

    def test_v2_family_wins_and_keeps_the_filter_label(self):
        self.assertEqual(self.meta['V2-Cnn']['architecture'], 'DCNN')
        self.assertEqual(self.meta['V2-Cnn']['total_parameter_count'], 25_000_000)

    def test_v2_family_expands_into_several_tags(self):
        self.assertEqual(self.meta['v2-hybrid']['architecture'], 'DCNN, Transformer, Hybrid')
        self.assertEqual(self.meta['v2-rcnn']['architecture'], 'DCNN, RNN')
        self.assertEqual(self.meta['v2-vone']['architecture'], 'DCNN, RNN')

    def test_unmapped_family_and_missing_count_fall_back_to_v1(self):
        self.assertEqual(self.meta['v2-other']['architecture'], 'DCNN, RNN, SKIP_CONNECTIONS')
        self.assertEqual(self.meta['v2-other']['total_parameter_count'], 7)
        self.assertEqual(self.meta['v1-only']['architecture'], 'Hybrid')
        self.assertEqual(self.meta['v1-only']['total_parameter_count'], 9)

    def test_runnable_size_and_layers_stay_on_v1(self):
        for meta in self.meta.values():
            self.assertIs(meta['runnable'], False)
            self.assertEqual(meta['total_layers'], 3)
            self.assertEqual(meta['model_size_mb'], 1.5)


class MetadataEvidenceDisplayTests(SimpleTestCase):
    @skipUnless(metadata_available(), 'Install core with metadata support')
    def test_input_uncertainty_survives_interface_evidence_in_either_order(self):
        from brainscore_core.metadata.storage import to_tables

        document = {
            'schema_version': '2.0', 'domain': 'vision',
            'models': {'example': {
                'io': {'interface': 'Classifier', 'input_format': 'Resolution disputed',
                       'output_format': 'Class logits'},
                'sources': {
                    'loader': {'kind': 'other', 'citation': 'Loader code'},
                    'processor': {'kind': 'huggingface', 'citation': 'Processor config'},
                },
                'assertions': [
                    {'path': '/io/interface', 'status': 'probable', 'sources': ['loader']},
                    {'path': '/io/input_format', 'status': 'uncertain',
                     'sources': ['processor']},
                    {'path': '/io/output_format', 'status': 'probable',
                     'sources': ['loader']},
                ],
            }},
        }
        tables = to_tables(document)
        tables = {name: [{key: '' if value is None else str(value)
                          for key, value in row.items()} for row in rows]
                  for name, rows in tables.items()}
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                tables['assertions'] = sorted(tables['assertions'],
                                              key=lambda row: row['path'], reverse=reverse)
                card = repository._build_catalog(tables)[('vision', 'example')]
                card = repository.finalize_card_context(card, 'database')
                badges = card['field_badges']
                self.assertEqual(badges['eval_input_format']['status'], 'uncertain')
                self.assertIn('Processor config', badges['eval_input_format']['source'])
                self.assertEqual(badges['eval_output_format']['status'], 'probable')
                self.assertNotIn('Processor config', badges['eval_output_format']['source'])


class ModelCardDotTests(SimpleTestCase):
    """The model card shows a dot beside a field title only for an uncertain value."""

    def card(self, more=(), curated=''):
        tables = {name: [] for name in ('model_datasets', 'intended_use', 'contributors',
                                        'model_relationships')}
        row = {name.name: '' for name in scalar_fields(TABLES['models'][0])}
        row.update(domain='vision', identifier='dots', display_name='Dots', architecture_description='CNN',
                   parameter_count='1000', input_height='224', input_width='224', recurrent='false',
                   input_format='Images', output_format='Logits', version='1',
                   curation_confidence=curated)
        row.update({field: 'x' for field, _ in more})
        tables['models'] = [row]
        tables['assertions'] = [
            dict(domain='vision', identifier='dots', path=path, status=status, source=source)
            for path, status, source in (('/model/architecture', 'verified', 'Paper'),
                                         ('/model/parameter_count', 'probable', 'Loader code'),
                                         ('/model/input_resolution', 'uncertain', 'Processor config'),
                                         ('/io/output_format', 'probable', 'Loader code'))
        ] + [dict(domain='vision', identifier='dots', path=path, status='verified', source='Paper')
             for _, path in more]
        card = repository._build_catalog(tables)[('vision', 'dots')]
        card = repository.finalize_card_context(card, 'database')
        card.setdefault('lineage', {'has_relationships': False})
        return card

    def test_dots_only_for_uncertain_values(self):
        card = self.card()
        self.assertEqual(set(card['field_dots']), {'input_resolution_display'})
        self.assertEqual(card['field_dots']['input_resolution_display'],
                         {'status': 'uncertain', 'source': 'Processor config'})
        # The counts still see every status: 2 probable assertions and 3 documented fields with
        # no assertion (probable, "Confidence not documented") have no dot.
        self.assertEqual((card['verification']['verified'], card['verification']['probable'],
                          card['verification']['uncertain']), (1, 5, 1))

    MORE = (('supervision_description', '/model/supervision'), ('weights_provider', '/provenance/weights_provider'),
            ('checkpoint_identifier', '/provenance/checkpoint'), ('training_process', '/training/process'),
            ('license', '/legal/license'))

    def test_no_overall_confidence_badge_while_switched_off(self):
        from django.template.loader import render_to_string
        self.assertIs(repository.MODEL_OVERALL_CONFIDENCE_BADGE, False)
        card = self.card(self.MORE, curated='high')
        self.assertEqual(card['verification']['documented'], 12)
        self.assertIsNone(card['overall_confidence'])
        html = render_to_string('benchmarks/_model_metadata_provenance.html', {'model_metadata': card})
        self.assertNotIn('data-overall-confidence', html)
        self.assertNotIn('mc-badge is-confidence', html)
        self.assertIn('undocumented</dd>', html)  # the counts box stays

    @patch.object(repository, 'MODEL_OVERALL_CONFIDENCE_BADGE', True)
    def test_overall_confidence_badge_is_computed_when_switched_on(self):
        # 7 documented fields: no badge.
        self.assertIsNone(self.card()['overall_confidence'])
        # 12 documented fields: 6 verified, 5 probable, 1 uncertain -> (6 + 2.5) / 12 = 0.71: medium,
        # whatever the curated value says.
        card = self.card(self.MORE, curated='high')
        self.assertEqual(card['verification']['documented'], 12)
        self.assertEqual(card['overall_confidence'],
                         {'status': 'medium', 'label': 'Medium', 'score': 0.71, 'documented': 12})
        from django.template.loader import render_to_string
        html = render_to_string('benchmarks/_model_metadata_provenance.html', {'model_metadata': card})
        self.assertIn('data-overall-confidence="medium" title="Computed from 12 documented fields"', html)
        self.assertIn('<span class="mc-badge is-confidence-medium">Medium</span>', html)
        self.assertNotIn('mc-field-dot', html)

    def test_rendered_card_has_one_uncertain_dot_and_no_status_word(self):
        from django.template.loader import render_to_string
        card = self.card()
        html = ''.join(render_to_string(name, {'model_metadata': card}) for name in (
            'benchmarks/_model_metadata.html', 'benchmarks/_model_metadata_eval_io.html'))
        self.assertEqual(html.count('class="mc-field-dot'), 1)
        self.assertIn('class="mc-field-dot is-uncertain" title="Uncertain — Processor config"', html)
        self.assertNotIn('Loader code', html)
        self.assertIn('A dot marks an uncertain value', html)
        for word in ('Verified', 'Probable', 'Undocumented'):
            self.assertNotIn(f'>{word}<', html)


class LicenseLabelTests(SimpleTestCase):
    def test_aliases_and_applicable_license_are_selected(self):
        from benchmarks.model_metadata.licenses import license_labels
        cases = [
            ('Apache 2.0', ['Apache-2.0']),
            ('GNU GPL v3+', ['GPL-3.0-or-later']),
            ('CC-BY-NC 4.0', ['CC-BY-NC-4.0']),
            ('BSD-3-Clause (torchvision). Historical code is BSD-2-Clause.', ['BSD-3-Clause']),
            ('Apache-2.0 (HF tag); LAION-2B metadata CC-BY 4.0', ['Apache-2.0']),
            ('Apache-2.0 (checkpoint); original code MIT-licensed', ['Apache-2.0']),
            ('Submission code: MIT; timm weights: Apache 2.0', ['MIT', 'Apache-2.0']),
            ('Submission code: MIT; timm weights: MIT (per HF model card)', ['MIT']),
            ('Same as ReAlnet04', [None]),
            ('BSD-3-Clause-Clear', [None]),
            ('', []),
        ]
        for text, identifiers in cases:
            with self.subTest(text=text):
                self.assertEqual([item['identifier'] for item in license_labels(text)], identifiers)

    def test_code_license_does_not_claim_unknown_weights_are_licensed(self):
        from benchmarks.model_metadata.licenses import license_labels
        labels = license_labels('Submission code: MIT; underlying weights license unconfirmed')
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0]['scope'], 'Code license')
        self.assertFalse(labels[0]['uncertain'])
        self.assertTrue(license_labels('Submission code: MIT (assumed)')[0]['uncertain'])


class LineageSiblingTests(SimpleTestCase):
    """Sibling grouping by parent identifier, or by normalized parent name."""

    def lineage(self, parents, identifier):
        models, relationships = {}, {}
        for name, base_identifier, base_name in parents:
            key = ('vision', name.lower())
            models[key] = {'identifier': name, 'display_name': name}
            if base_identifier is not None or base_name is not None:
                relationships[key] = {'base_identifier': base_identifier or '',
                                      'base_name': base_name or '', 'relationship': 'variant_of'}
        repository._attach_lineage(models, relationships)
        self.models = models
        return models[('vision', identifier.lower())]['lineage']

    def related(self, parents, identifier):
        return [row['identifier'] for row in self.lineage(parents, identifier)['related_models']]

    def test_identifiers_match_exactly_not_by_normalized_form(self):
        parents = [('a', 'resnet-50', 'ResNet-50'), ('b', 'RESNET-50', 'x'), ('c', 'resnet_50', 'ResNet-50')]
        self.assertEqual(self.related(parents, 'a'), ['b'])
        self.assertEqual(self.related(parents, 'c'), [])

    def test_name_only_parents_join_by_normalized_name(self):
        parents = [('a', None, 'ResNet-50'), ('b', None, 'resnet 50'), ('c', 'resnet-50', 'Other'),
                   ('d', None, 'ResNet-101'), ('e', None, 'ResNet-50 SimCLR (Chen 2020)'),
                   ('f', None, 'ShuffleNetV2 x1.0'), ('g', None, 'shufflenet_v2 x10'),
                   ('h', None, ' - '), ('i', None, '_')]
        self.assertEqual(sorted(self.related(parents, 'a')), ['b', 'c'])
        self.assertEqual(sorted(self.related(parents, 'c')), ['a', 'b'])
        self.assertEqual(self.related(parents, 'd'), [])
        self.assertEqual(self.related(parents, 'e'), [])
        self.assertEqual(self.related(parents, 'f'), [])
        self.assertEqual(self.related(parents, 'h'), [])

    def test_siblings_are_symmetric(self):
        parents = [('a', None, 'ResNet-50'), ('b', 'resnet-50', ''), ('c', 'RESNET_50', ''),
                   ('d', None, 'resnet 50'), ('e', 'Resnet-50', '')]
        for name, *_ in parents:
            for other in self.related(parents, name):
                self.assertIn(name, self.related(parents, other), (name, other))
        self.assertNotIn('c', self.related(parents, 'b'))
        self.assertIn('c', self.related(parents, 'a'))

    def test_parent_name_creates_no_child_or_ancestor_link(self):
        parents = [('resnet-50', None, None), ('a', None, 'ResNet-50'), ('b', None, 'resnet-50')]
        lineage = self.lineage(parents, 'a')
        self.assertEqual(lineage['ancestors'], [
            {'identifier': '', 'display_name': 'ResNet-50', 'has_metadata': False}])
        self.assertEqual(self.models[('vision', 'resnet-50')]['lineage']['related_models'], [])
        self.assertEqual(self.related(parents, 'a'), ['b'])

    def test_children_first_then_siblings_by_identifier_similarity(self):
        parents = [('resnet-50-robust', 'resnet-50', ''), ('zz-child', 'resnet-50-robust', ''),
                   ('aa-child', 'resnet-50-robust', ''), ('alexnet', None, 'ResNet 50'),
                   ('resnet-50-robust-v2', None, 'ResNet-50'), ('resnet-50-ssl', 'resnet-50', '')]
        self.assertEqual(self.related(parents, 'resnet-50-robust'), [
            'aa-child', 'zz-child', 'resnet-50-robust-v2', 'resnet-50-ssl', 'alexnet'])


class SameArchitectureListTests(SimpleTestCase):
    """The name-derived "Same architecture" list (rules 3 and 4)."""

    def members(self, name, public_models, first_parents=None):
        return repository.same_architecture(name, 'vision', public_models, first_parents or {})

    def test_members_by_name_key_or_by_recorded_parent(self):
        same = self.members('resnet50_new', [
            ('resnet50_new', 1), ('resnet50_other', 2), ('resnet101_x', 3), ('CE-Barlow_lmda_01', 4),
            ('CE-MMCR_lmda_01', 5), ('alexnet', 6), ('Resnet50_Other', 7)],
            {'ce-barlow_lmda_01': (None, 'ResNet-50'), 'ce-mmcr_lmda_01': ('resnet-101', 'ResNet-101'),
             'alexnet': ('resnet-50', 'ResNet-50 SimCLR')})
        self.assertEqual(same['key'], 'resnet50')
        self.assertEqual(same['label'], 'ResNet-50')
        self.assertEqual(sorted((row['display_name'], row['model_card_id']) for row in same['models']),
                         [('CE-Barlow_lmda_01', 4), ('resnet50_other', 2)])  # alexnet: own key differs

    def test_order_by_name_similarity_and_hidden_count(self):
        names = ['resnet50_st_wzc_seed2', 'resnet50_ewcon_wzc', 'resnet50_st_wzc_seed1', 'resnet50_aaa',
                 'resnet50_st_wzc_seed3']
        same = self.members('resnet50_st_wzc_seed0', [(name, index) for index, name in enumerate(names)])
        self.assertEqual([row['display_name'] for row in same['models']][:3], [
            'resnet50_st_wzc_seed1', 'resnet50_st_wzc_seed2', 'resnet50_st_wzc_seed3'])
        self.assertEqual(same['hidden_count'], 2)

    def test_no_list_without_key_members_or_vision_domain(self):
        self.assertIsNone(self.members('CE-Barlow_lmda_01', [('resnet50', 1)]))
        self.assertIsNone(self.members('resnet50_a', [('resnet50_a', 1), ('resnet101', 2)]))

    def test_parent_admits_only_a_name_without_a_different_key(self):
        same = self.members('resnet50_new', [('voneresnet-50', 1), ('CE-Barlow_lmda_01', 2), ('resnet50_b', 3)],
                            {'voneresnet-50': ('resnet-50', 'ResNet-50'), 'ce-barlow_lmda_01': (None, 'ResNet-50'),
                             'resnet50_b': (None, 'ResNet-50')})
        self.assertEqual([row['display_name'] for row in same['models']], ['resnet50_b', 'CE-Barlow_lmda_01'])

    def test_models_listed_as_related_variants_are_not_repeated(self):
        same = repository.same_architecture('resnet50_new', 'vision', [('resnet50_a', 1), ('ResNet50_B', 2)], {},
                                            exclude={'resnet50_b'})
        self.assertEqual([row['display_name'] for row in same['models']], ['resnet50_a'])
        self.assertIsNone(repository.same_architecture('resnet50_a', 'language', [('resnet50_b', 2)], {}))


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run metadata database tests with web.metadata_test_settings on disposable PostgreSQL')
class SameArchitecturePageTests(TestCase):
    """Rules 2, 5 and 6 on rendered pages. Names are unique so that real rows do not collide."""

    @classmethod
    def setUpTestData(cls):
        from django.db import connection
        from django.utils import timezone
        from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, User
        # The project's User is inactive by default; an inactive account is anonymous after login.
        owner = User.objects.create(email='same-architecture-test@example.invalid', is_active=True)
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier='average_vision', defaults=dict(owner=owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier='zzsa-same-architecture-leaf', owner=owner,
                                            visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        cls.site = {}
        for name, public in [('zzsa_resnet50_new', True), ('zzsa_resnet50_beta', True),
                             ('zzsa_resnet50_hiddenpriv', False), ('zzsa_resnet101_gamma', True),
                             ('zzsa_barlow_delta', True), ('zzsa_resnet50_child', True),
                             ('zzsa_alexnet_record', True), ('zzsa_alexnet_other', True),
                             ('zzsa_kid_epsilon', True), ('zzsa_plain_model', True),
                             ('zzsa_alexnet_kid2', True), ('zzsa_secret_kid', False),
                             ('zzsa_public_top', True), ('zzsa_secret_mid', False), ('zzsa_grandkid', True),
                             ('zzsa_grandkid_ext', True), ('zzsa_grandkid_null', True),
                             ('zzsa_resnet50_ownprivate', False)]:
            model = Model.objects.create(name=name, owner=owner, public=public)
            cls.site[name] = model
            Score.objects.create(model=model, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
        for name, base_identifier, base_name in [
                ('zzsa_barlow_delta', None, 'ResNet-50'), ('zzsa_resnet50_child', None, 'ResNet 50'),
                ('zzsa_alexnet_record', None, None), ('zzsa_kid_epsilon', 'zzsa_alexnet_record', 'x'),
                ('zzsa_resnet50_hiddenpriv', None, 'ResNet-50'),
                ('zzsa_alexnet_kid2', 'zzsa_alexnet_record', 'x'),
                ('zzsa_secret_kid', 'zzsa_resnet50_child', 'zzsa_resnet50_child'),
                ('zzsa_public_top', None, None), ('zzsa_secret_mid', 'zzsa_public_top', 'zzsa_public_top'),
                ('zzsa_grandkid', 'zzsa_secret_mid', 'zzsa_secret_mid'),
                # the displayed parent name is a private-only model, the identifier is not a site page
                ('zzsa_grandkid_ext', 'external-distinct-id', 'zzsa_secret_mid'),
                ('zzsa_grandkid_null', None, 'zzsa_secret_mid')]:
            record = ModelMetadataRecord.objects.create(domain='vision', identifier=name, display_name=name)
            if base_name:
                ModelMetadataRelationship.objects.create(record=record, ordinal=0, base_identifier=base_identifier,
                                                         base_name=base_name, relationship='variant_of')
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')

    def setUp(self):
        cache.clear()

    def page(self, name, user=None):
        response = self.client.get(f'/model/vision/{self.site[name].pk}')
        self.assertEqual(response.status_code, 200)
        request_user = response.wsgi_request.user
        if user is None:
            self.assertFalse(request_user.is_authenticated)
        else:  # the request really runs as this account
            self.assertTrue(request_user.is_authenticated)
            self.assertEqual(request_user.pk, user.pk)
        return response.content.decode()

    def visit(self, name, user):
        cache.clear()
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.page(name, user)

    def test_new_submission_without_record_gets_the_list_without_private_models(self):
        html = self.page('zzsa_resnet50_new')
        soup = BeautifulSoup(html, 'html.parser')
        card = soup.select_one('[data-model-lineage]')
        self.assertIn('Same architecture: ResNet-50', card.get_text(' ', strip=True))
        self.assertIn('Grouped by model name', card.get_text(' ', strip=True))
        names = [link.get_text(strip=True) for link in card.select(
            '#model-lineage-same-architecture .mc-lineage-related-name')]
        for member in ('zzsa_resnet50_beta', 'zzsa_barlow_delta', 'zzsa_resnet50_child'):
            self.assertIn(member, names)
            self.assertIn(f'/model/vision/{self.site[member].pk}', html)
        self.assertNotIn('zzsa_resnet50_new', names)
        self.assertNotIn('zzsa_resnet101_gamma', names)
        self.assertNotIn('zzsa_resnet50_hiddenpriv', html)
        private_id = self.site['zzsa_resnet50_hiddenpriv'].pk
        self.assertNotIn(f'/model/vision/{private_id}"', html)
        self.assertNotIn(f'model_b={private_id}"', html)
        self.assertIsNone(card.select_one('#model-lineage-same-architecture .mc-tag'))
        self.assertIsNotNone(card.select_one('#model-lineage-same-architecture .mc-lineage-compare'))
        self.assertIsNone(card.select_one('.mc-lineage-tree'))

    def test_recorded_parent_shows_no_list(self):
        html = self.page('zzsa_resnet50_child')
        self.assertNotIn('Same architecture', html)
        self.assertIn('data-model-lineage', html)

    def test_record_without_parent_shows_children_and_list_together(self):
        soup = BeautifulSoup(self.page('zzsa_alexnet_record'), 'html.parser')
        card = soup.select_one('[data-model-lineage]')
        variants = [row.get_text(strip=True) for row in card.select(
            '#model-lineage-related-variants .mc-lineage-related-name')]
        same = [row.get_text(strip=True) for row in card.select(
            '#model-lineage-same-architecture .mc-lineage-related-name')]
        self.assertEqual(variants, ['zzsa_alexnet_kid2', 'zzsa_kid_epsilon'])
        self.assertIn('zzsa_alexnet_other', same)
        self.assertNotIn('zzsa_alexnet_kid2', same)  # already under Related variants
        self.assertIn('Same architecture: AlexNet', card.get_text(' ', strip=True))
        self.assertIsNotNone(card.select_one('#model-lineage-related-variants a[href]'))

    def test_at_most_one_more_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        for name in ('zzsa_resnet50_new', 'zzsa_alexnet_record'):
            with self.subTest(name=name):
                with CaptureQueriesContext(connection) as queries:
                    card = build_model_card_metadata(self.site[name])
                self.assertIsNotNone(card['lineage']['same_architecture'])
                with patch('benchmarks.views.model.architecture_for_name', return_value=None), \
                        CaptureQueriesContext(connection) as without:
                    build_model_card_metadata(self.site[name])
                self.assertLessEqual(len(queries) - len(without), 1)

    def viewers(self):
        from benchmarks.models import User
        owner = self.site['zzsa_resnet50_hiddenpriv'].owner
        other, _ = User.objects.get_or_create(email='zzsa-other@example.invalid', defaults=dict(is_active=True))
        admin, _ = User.objects.get_or_create(email='zzsa-admin@example.invalid',
                                              defaults=dict(is_superuser=True, is_staff=True, is_active=True))
        return [('anonymous', None), ('other account', other), ('owner', owner), ('superuser', admin)]

    def test_private_relatives_are_absent_for_every_viewer(self):
        for viewer, user in self.viewers():
            for page, present, absent in [
                    ('zzsa_resnet50_child', ['ResNet 50', 'zzsa_barlow_delta'],
                     ['zzsa_resnet50_hiddenpriv', 'zzsa_secret_kid']),
                    ('zzsa_grandkid', [], ['zzsa_secret_mid', 'zzsa_public_top']),
                    ('zzsa_grandkid_ext', [], ['zzsa_secret_mid', 'zzsa_public_top', 'external-distinct-id']),
                    ('zzsa_grandkid_null', [], ['zzsa_secret_mid', 'zzsa_public_top'])]:
                with self.subTest(viewer=viewer, page=page):
                    html = self.visit(page, user)
                    for name in present:
                        self.assertIn(name, html)
                    for name in absent:
                        self.assertNotIn(name, html)
                    if page.startswith('zzsa_grandkid'):
                        soup = BeautifulSoup(html, 'html.parser')
                        self.assertEqual(soup.select('.mc-lineage-ancestor'), [])  # chain stops
                        self.assertNotIn('Same architecture', html)

    def test_recorded_parent_page_needs_no_more_queries_than_the_metadata_read(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        child = self.site['zzsa_resnet50_child']
        with CaptureQueriesContext(connection) as metadata_only:
            repository.get_model_metadata('vision', child.name)
        with CaptureQueriesContext(connection) as card:
            built = build_model_card_metadata(child)
        self.assertEqual(len(card), len(metadata_only))
        ids = {row['identifier']: row['model_card_id'] for row in built['lineage']['related_models']}
        self.assertEqual(ids['zzsa_barlow_delta'], self.site['zzsa_barlow_delta'].pk)
        self.assertTrue(all(ids.values()))  # public pages only

    def viewer_pages(self, name):
        for viewer, user in self.viewers():
            yield viewer, self.visit(name, user)

    def test_record_labels_equal_to_private_names_show_the_identifier(self):
        records = ModelMetadataRecord.objects
        for sibling_label in ('zzsa_secret_mid', ' ZZSA_Secret_Mid ', 'zzsa_secret_mid\t'):
            records.filter(identifier='zzsa_barlow_delta').update(display_name=sibling_label)
            records.filter(identifier='zzsa_resnet50_child').update(display_name=sibling_label.replace('mid', 'kid'))
            for viewer, html in self.viewer_pages('zzsa_resnet50_child'):
                with self.subTest(label=sibling_label, viewer=viewer):
                    self.assertNotIn('secret', html.lower())  # text, hidden rows and compare attributes
                    soup = BeautifulSoup(html, 'html.parser')
                    self.assertEqual(soup.select_one('.mc-lineage-current').get_text(strip=True),
                                     'zzsa_resnet50_child')
                    link = soup.find('a', href=f'/model/vision/{self.site["zzsa_barlow_delta"].pk}')
                    self.assertEqual(link.get_text(strip=True), 'zzsa_barlow_delta')
                    self.assertIn('Compare with zzsa_barlow_delta', html)

    def test_normal_labels_are_unchanged(self):
        ModelMetadataRecord.objects.filter(identifier='zzsa_barlow_delta').update(display_name='Barlow Delta Label')
        ModelMetadataRecord.objects.filter(identifier='zzsa_resnet50_child').update(display_name='Child Label')
        for viewer, html in self.viewer_pages('zzsa_resnet50_child'):
            with self.subTest(viewer=viewer):
                soup = BeautifulSoup(html, 'html.parser')
                self.assertEqual(soup.select_one('.mc-lineage-current').get_text(strip=True), 'Child Label')
                self.assertIn('Barlow Delta Label', html)
                self.assertIn('Compare with Barlow Delta Label', html)

    def test_linked_ancestor_label(self):
        relationship = ModelMetadataRelationship.objects.filter(record__identifier='zzsa_kid_epsilon')
        for base_name, shown in (('AlexNet Record Label', True), (' ZZSA_SECRET_MID ', False)):
            relationship.update(base_name=base_name)
            for viewer, html in self.viewer_pages('zzsa_kid_epsilon'):
                with self.subTest(base_name=base_name, viewer=viewer):
                    soup = BeautifulSoup(html, 'html.parser')
                    ancestors = soup.select('.mc-lineage-ancestor a')
                    if shown:
                        self.assertEqual([(a.get_text(strip=True), a['href']) for a in ancestors], [(
                            base_name, f'/model/vision/{self.site["zzsa_alexnet_record"].pk}')])
                    else:
                        self.assertEqual(soup.select('.mc-lineage-ancestor'), [])
                        self.assertNotIn('secret', html.lower())

    def test_private_model_page_shows_the_card_only_to_its_owner_and_a_superuser(self):
        from benchmarks.models import Model
        public_ids = set(Model.objects.filter(public=True).values_list('pk', flat=True))  # also real rows
        private = {model.name: model for model in Model.objects.filter(public=False)}
        for page in ('zzsa_resnet50_hiddenpriv', 'zzsa_resnet50_ownprivate'):
            for viewer, user in self.viewers():
                with self.subTest(page=page, viewer=viewer):
                    if viewer in ('anonymous', 'other account'):
                        # no rights: the response of an unknown id (views/model.py)
                        cache.clear()
                        self.client.logout()
                        if user:
                            self.client.force_login(user)
                        self.assertEqual(self.client.get(f'/model/vision/{self.site[page].pk}').status_code, 404)
                        continue
                    html = self.visit(page, user)
                    soup = BeautifulSoup(html, 'html.parser')
                    card = soup.select_one('[data-model-lineage]')
                    # owner and superuser: the card of the owner's own model, public relatives only
                    self.assertIsNotNone(card)
                    if page == 'zzsa_resnet50_hiddenpriv':  # recorded parent: related rows, no list
                        self.assertEqual(card.select_one('.mc-lineage-current').get_text(strip=True), page)
                        self.assertIsNone(card.select_one('#model-lineage-same-architecture'))
                        rows = card.select('#model-lineage-related-variants .mc-lineage-related-name')
                    else:  # no record, no parent: only the name-derived list
                        self.assertIsNone(card.select_one('.mc-lineage-tree'))
                        rows = card.select('#model-lineage-same-architecture .mc-lineage-related-name')
                    self.assertTrue(rows)
                    for row in rows:
                        self.assertNotIn(row.get_text(strip=True), set(private) - {page})
                        self.assertIn(int(row['href'].rsplit('/', 1)[1]), public_ids)
                    labels = {node.get_text(strip=True) for node in card.select(
                        '.mc-lineage-current, .mc-lineage-ancestor, .mc-lineage-related-name')}
                    for link in card.select('.mc-lineage-compare'):
                        self.assertIn(int(link['href'].rsplit('model_b=', 1)[1]), public_ids)
                        labels.update(link[attribute].removeprefix('Compare with ') for attribute in ('title', 'aria-label'))
                    # exact labels: real public names such as bp_resnet50_julios contain private names
                    self.assertFalse(labels & (set(private) - {page}))

    @staticmethod
    def failing(match):
        from django.db import DatabaseError

        def wrapper(execute, sql, params, many, context):
            if match(sql):
                raise DatabaseError('simulated failure')
            return execute(sql, params, many, context)
        return wrapper

    def test_site_page_failure_serves_curated_page_without_lineage(self):
        from django.db import connection
        site_query = self.failing(lambda sql: 'mv_final_model_context' in sql and 'UNION' in sql)
        names = ('zzsa_resnet50_child', 'zzsa_alexnet_record', 'zzsa_grandkid')
        ModelMetadataRecord.objects.filter(identifier__in=names).update(
            architecture_description='zzsa curated architecture')
        for name in names:
            with self.subTest(name=name):
                cache.clear()
                with connection.execute_wrapper(site_query), \
                        self.assertLogs('benchmarks.model_metadata.repository', 'ERROR') as logs:
                    html = self.page(name)
                self.assertIn('Could not read site model pages', logs.output[0])
                self.assertIn('zzsa curated architecture', html)  # the curated record, not the fallback
                self.assertNotIn('Submission metadata', html)
                self.assertNotIn('data-model-lineage', html)
                for hidden in ('zzsa_resnet50_hiddenpriv', 'zzsa_secret_kid', 'zzsa_secret_mid', 'Same architecture'):
                    self.assertNotIn(hidden, html)

    def test_failing_primary_record_read_still_raises(self):
        from django.db import DatabaseError, connection
        record_read = self.failing(lambda sql: '"brainscore_model_metadata"' in sql and 'LIMIT 1' in sql)
        with connection.execute_wrapper(record_read), self.assertRaises(DatabaseError):
            build_model_card_metadata(self.site['zzsa_resnet50_child'])

    def test_model_with_neither_list_has_no_lineage_card(self):
        self.assertNotIn('data-model-lineage', self.page('zzsa_plain_model'))
