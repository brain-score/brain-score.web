"""Small, batched metadata facets for the public comparison cohort."""
import math
import re

from django.db.models import Prefetch
from django.db.models.functions import Lower

from benchmarks.models import (
    ModelMetadataContributor, ModelMetadataDataset, ModelMetadataRecord,
    ModelMetadataRelationship,
)
from .licenses import license_labels


_ARCHITECTURES = {
    'dcnn': 'CNN',
    'cnn': 'CNN',
    'convolutional_neural_network': 'CNN',
    'convolutional': 'CNN',
    'vision_transformer': 'Transformer',
    'transformer': 'Transformer',
    'recurrent_convolutional_neural_network': 'Recurrent CNN',
    'hybrid_convolutional_transformer': 'Hybrid CNN/Transformer',
    'hybrid_biological_convolutional': 'Hybrid biological/CNN',
    'raw_pixels': 'Pixels',
}
_SUPERVISION = {
    'supervised': 'Supervised',
    'self_supervised': 'Self-supervised',
    'weakly_supervised': 'Weakly supervised',
    'contrastive_pretrain_supervised_finetune': 'Contrastive + supervised',
    'supervised_neural_alignment': 'Supervised + neural alignment',
}
_RELATIONSHIPS = {
    'variant_of': 'Variant of another model',
    'fine_tuned_from': 'Fine-tuned from another model',
    'derived_from': 'Derived from another model',
}


def architecture_labels(value):
    """Normalize explicit family labels; never infer architecture from model names."""
    if not value:
        return []
    parts = re.split(r'[,;]', value)
    return sorted({_ARCHITECTURES.get(part.strip().lower(), part.strip())
                   for part in parts if part.strip()}, key=str.casefold)


def _labels(values):
    return sorted({value.strip() for value in values
                   if isinstance(value, str) and value.strip()}, key=str.casefold)


def _label(value, aliases=None):
    if not value or not value.strip():
        return []
    value = value.strip()
    return [(aliases or {}).get(value.lower(), value.replace('_', ' '))]


def _number(value):
    """Keep missing, malformed, and non-finite values out of numeric categories."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _licenses(value):
    scopes = {'Code license': 'Code', 'Weights license': 'Weights',
              'Code + weights license': 'Code + weights'}
    return _labels([
        '{}: {}'.format(scopes[item['scope']], item['label'])
        if item['scope'] in scopes else item['label']
        for item in license_labels(value)
    ])


def model_facets(model, record=None):
    """An existing canonical record is authoritative, including missing values."""
    if record is not None:
        datasets = list(record.datasets.all())

        def dataset_names(roles):
            return _labels(row.dataset_name for row in datasets if row.role in roles)

        height, width = record.input_height, record.input_width
        return {
            'architecture': architecture_labels(record.architecture_family),
            'training_data': dataset_names({'training', 'pretraining', 'fine_tuning'}),
            'pretraining_data': dataset_names({'pretraining'}),
            'fine_tuning_data': dataset_names({'fine_tuning'}),
            'evaluation_data': dataset_names({'test', 'validation'}),
            'supervision': _label(record.supervision_type, _SUPERVISION),
            'recurrent': [] if record.recurrent is None else ['Yes' if record.recurrent else 'No'],
            'input_modality': _label(record.input_modality, {
                'image': 'Image', 'text': 'Text', 'audio': 'Audio',
                'video': 'Video', 'multimodal': 'Multimodal'}),
            'input_resolution': ['{} × {} px'.format(height, width)]
                if height is not None and width is not None and height > 0 and width > 0 else [],
            'parameter_count': _number(record.parameter_count),
            'visual_degrees': _number(record.visual_degrees),
            'license': _licenses(record.license),
            'organizations': _labels(row.name for row in record.contributors.all()
                                     if row.kind == 'organizations'),
            'weights_provider': _labels([record.weights_provider]),
            'lineage': _labels(_RELATIONSHIPS.get(row.relationship, row.relationship)
                               for row in record.relationships.all()),
            'metadata_source': ['Curated metadata'],
            'origin': 'database',
        }
    legacy = getattr(model, 'model_meta', None) or {}
    if not isinstance(legacy, dict):
        legacy = {}
    return {
        'architecture': architecture_labels(legacy.get('architecture')),
        'training_data': _labels((legacy.get('training_dataset') or '').split(',')),
        'parameter_count': _number(legacy.get('total_parameter_count')),
        'metadata_source': ['Submission metadata'] if any(legacy.values()) else [],
        'origin': 'submission',
    }


def load_model_facets(models, domain):
    """Read facets in four queries, only for the supplied public-only context."""
    names = {model.name.lower() for model in models}
    if not names:
        return {}
    records = ModelMetadataRecord.objects.filter(domain__iexact=domain).annotate(
        metadata_name=Lower('identifier')).filter(metadata_name__in=names).only(
            'id', 'identifier', 'architecture_family', 'supervision_type', 'recurrent',
            'input_modality', 'input_height', 'input_width', 'parameter_count',
            'visual_degrees', 'license', 'weights_provider').prefetch_related(
                Prefetch('datasets', queryset=ModelMetadataDataset.objects.only(
                    'id', 'record_id', 'dataset_name', 'role')),
                Prefetch('contributors', queryset=ModelMetadataContributor.objects.filter(
                    kind='organizations').only('id', 'record_id', 'name', 'kind')),
                Prefetch('relationships', queryset=ModelMetadataRelationship.objects.only(
                    'id', 'record_id', 'relationship')))
    by_name = {record.identifier.lower(): record for record in records}
    return {str(model.model_id): model_facets(model, by_name.get(model.name.lower()))
            for model in models}
