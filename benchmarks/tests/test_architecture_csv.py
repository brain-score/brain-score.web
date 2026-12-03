import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmarks.model_metadata import architecture


class ArchitectureCsvTests(TestCase):
    def test_lookup_preserves_domain_and_checkpoint_boundaries(self):
        self.assertEqual(architecture.get_csv_architecture(
            'VISION', 'VIT_BASE_PATCH16_CLIP_224:OPENAI_FT_IN1K'), 'vision_transformer')
        self.assertIsNone(architecture.get_csv_architecture(
            'vision', 'vit_base_patch16_clip_224:openai_ft_in12k_in1k'))
        self.assertIsNone(architecture.get_csv_architecture(
            'language', 'vit_base_patch16_clip_224:openai_ft_in1k'))

    def test_blank_missing_and_updated_catalog(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'models.csv'
            with patch.object(architecture, 'CATALOG_PATH', path):
                self.assertIsNone(architecture.get_csv_architecture('vision', 'a'))
                path.write_text('domain,identifier,architecture_family\nvision,a,\n')
                self.assertIsNone(architecture.get_csv_architecture('vision', 'a'))
                path.write_text('domain,identifier,architecture_family\nvision,a,vision_transformer\n')
                os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1000000))
                self.assertEqual(architecture.get_csv_architecture('vision', 'a'), 'vision_transformer')
