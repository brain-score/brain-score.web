"""Read the model metadata used for Compare filters and plot colors."""
from benchmarks.models import ModelMetadataRecord


def _text(value):
    return (value or '').strip() or None


def get_compare_metadata(domain):
    """Return the Compare filter and color fields for each documented checkpoint.

    The result is keyed by casefolded identifier within one domain. Ignore case
    and surrounding whitespace, but do not guess matches between different
    checkpoints.
    """
    rows = ModelMetadataRecord.objects.filter(domain__iexact=domain.strip()).values_list(
        'identifier', 'architecture_family', 'parameter_count', 'supervision_type', 'dataset_summary',
        'recurrent')
    return {
        identifier.strip().casefold(): {
            'architecture_family': _text(architecture_family),
            'parameter_count': parameter_count,
            'supervision': _text(supervision_type),
            'training_data': _text(dataset_summary),
            'recurrent': None if recurrent is None else 'Recurrent' if recurrent else 'Not recurrent',
        }
        for identifier, architecture_family, parameter_count, supervision_type, dataset_summary, recurrent in rows
    }
