from unittest import TestCase
from unittest.mock import patch

from benchmarks.model_metadata import architecture


class CompareMetadataTests(TestCase):
    def test_lookup_is_keyed_by_casefolded_identifier_within_the_domain(self):
        rows = [
            (' ViT-A ', ' vision_transformer ', 86000000, 'supervised', 'ImageNet', False),
            ('blank', '', None, None, ' ', None),
        ]
        with patch.object(architecture.ModelMetadataRecord, 'objects') as objects:
            objects.filter.return_value.values_list.return_value = rows
            metadata = architecture.get_compare_metadata(' VISION ')
        objects.filter.assert_called_once_with(domain__iexact='VISION')
        self.assertEqual(metadata['vit-a'], {
            'architecture_family': 'vision_transformer',
            'parameter_count': 86000000,
            'supervision': 'supervised',
            'training_data': 'ImageNet',
            'recurrent': 'Not recurrent',
        })
        self.assertEqual(set(metadata['blank'].values()), {None})
