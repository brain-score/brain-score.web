from types import SimpleNamespace
from unittest import skipIf

from django.conf import settings
from django.test import TestCase

from benchmarks.model_metadata.comparison import load_model_facets, model_facets
from benchmarks.models import (ModelMetadataRecord, ModelMetadataDataset,
                               ModelMetadataContributor, ModelMetadataRelationship)


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Metadata comparison tests require an isolated database')
class CompareMetadataTests(TestCase):
    def model(self, model_id, name, legacy=None):
        return SimpleNamespace(model_id=model_id, name=name, model_meta=legacy)

    def test_canonical_metadata_takes_precedence_and_excludes_evaluation_datasets(self):
        record = ModelMetadataRecord.objects.create(
            domain='vision', identifier='EXACT:checkpoint', architecture_family='vision_transformer')
        for ordinal, (name, role) in enumerate([
                ('LAION', 'pretraining'), ('ImageNet', 'fine_tuning'), ('NSD', 'test')]):
            ModelMetadataDataset.objects.create(record=record, ordinal=ordinal, dataset_name=name, role=role)
        model = self.model(1, 'exact:CHECKPOINT', {'architecture': 'DCNN', 'training_dataset': 'Wrong'})
        with self.assertNumQueries(4):
            result = load_model_facets([model], 'vision')
        self.assertEqual(result['1']['architecture'], ['Transformer'])
        self.assertEqual(result['1']['training_data'], ['ImageNet', 'LAION'])
        self.assertEqual(result['1']['pretraining_data'], ['LAION'])
        self.assertEqual(result['1']['fine_tuning_data'], ['ImageNet'])
        self.assertEqual(result['1']['evaluation_data'], ['NSD'])
        self.assertEqual(result['1']['origin'], 'database')

    def test_missing_canonical_values_stay_missing_and_domain_isolated(self):
        ModelMetadataRecord.objects.create(domain='vision', identifier='same')
        ModelMetadataRecord.objects.create(domain='language', identifier='same', architecture_family='transformer')
        model = self.model(1, 'same', {'architecture': 'DCNN', 'training_dataset': 'ImageNet'})
        self.assertEqual(load_model_facets([model], 'vision')['1']['architecture'], [])
        self.assertEqual(load_model_facets([model], 'vision')['1']['training_data'], [])
        self.assertEqual(load_model_facets([model], 'language')['1']['architecture'], ['Transformer'])

    def test_submission_fallback_and_duplicate_names_keep_model_ids(self):
        model = self.model(1, 'same', {'architecture': 'DCNN, Transformer',
                                     'training_dataset': 'ImageNet, LAION, ImageNet'})
        second = self.model(2, 'same')
        result = load_model_facets([model, second], 'vision')
        self.assertEqual(set(result), {'1', '2'})
        self.assertEqual(result['1']['architecture'], ['CNN', 'Transformer'])
        self.assertEqual(result['1']['training_data'], ['ImageNet', 'LAION'])
        self.assertEqual(result['2']['architecture'], [])

    def test_missing_metadata_is_not_inferred_from_checkpoint_name(self):
        facets = model_facets(self.model(1, 'vit_imagenet'))
        self.assertEqual(facets['architecture'], [])
        self.assertEqual(facets['training_data'], [])
        self.assertIsNone(facets['parameter_count'])
        self.assertEqual(facets['metadata_source'], [])

    def test_queries_stay_bounded_and_do_not_return_unrequested_models(self):
        for i in range(8):
            record = ModelMetadataRecord.objects.create(domain='vision', identifier='model-' + str(i),
                                                       architecture_family='convolutional_neural_network')
            ModelMetadataDataset.objects.create(record=record, ordinal=0, role='training', dataset_name='ImageNet')
        models = [self.model(i, 'model-' + str(i)) for i in range(7)]
        with self.assertNumQueries(4):
            result = load_model_facets(models, 'vision')
        self.assertEqual(len(result), 7)
        self.assertNotIn('7', result)

    def test_informative_facets_preserve_roles_numeric_values_and_license_scope(self):
        record = ModelMetadataRecord.objects.create(
            domain='vision', identifier='documented', supervision_type='self_supervised',
            recurrent=False, input_modality='image', input_height=224, input_width=384,
            parameter_count=100000000, parameter_count_exact=False, visual_degrees=8,
            license='Submission code: MIT; torchvision weights: BSD-3-Clause',
            weights_provider='Torchvision')
        ModelMetadataContributor.objects.create(record=record, ordinal=0,
                                                kind='organizations', name='Example Lab')
        ModelMetadataContributor.objects.create(record=record, ordinal=0,
                                                kind='creators', name='Researcher')
        ModelMetadataRelationship.objects.create(record=record, ordinal=0,
                                                 base_name='base', relationship='fine_tuned_from')
        with self.assertNumQueries(4):
            facets = load_model_facets([self.model(1, 'documented')], 'vision')['1']
        self.assertEqual(facets['supervision'], ['Self-supervised'])
        self.assertEqual(facets['recurrent'], ['No'])
        self.assertEqual(facets['input_resolution'], ['224 × 384 px'])
        self.assertEqual(facets['input_modality'], ['Image'])
        self.assertEqual(facets['parameter_count'], 100000000)
        self.assertEqual(facets['visual_degrees'], 8)
        self.assertEqual(facets['license'], ['Code: MIT', 'Weights: BSD-3-Clause'])
        self.assertEqual(facets['organizations'], ['Example Lab'])
        self.assertEqual(facets['lineage'], ['Fine-tuned from another model'])
        self.assertEqual(facets['weights_provider'], ['Torchvision'])

    def test_missing_canonical_numbers_and_boolean_are_not_filled_from_submission(self):
        record = ModelMetadataRecord.objects.create(domain='vision', identifier='sparse',
                                                    input_height=224, visual_degrees=float('nan'))
        facets = model_facets(self.model(1, 'sparse', {'total_parameter_count': 100}), record)
        self.assertIsNone(facets['parameter_count'])
        self.assertIsNone(facets['visual_degrees'])
        self.assertEqual(facets['recurrent'], [])
        self.assertEqual(facets['input_resolution'], [])
        self.assertEqual(facets['license'], [])

    def test_submission_parameter_count_requires_a_nonnegative_finite_number(self):
        for value in [None, '', True, -1, 'unknown', float('nan'), float('inf')]:
            self.assertIsNone(model_facets(self.model(1, 'model', {
                'total_parameter_count': value}))['parameter_count'])
        self.assertEqual(model_facets(self.model(1, 'model', {
            'total_parameter_count': 0}))['parameter_count'], 0)
