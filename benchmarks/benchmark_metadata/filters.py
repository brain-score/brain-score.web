"""Leaderboard filter values and model page values from the typed columns
of ``mv_final_benchmark_context.benchmark_metadata`` (design 7.2, 7.3)."""

from .labels import display_label

# Vocabulary order of the option lists (core BENCHMARK_TOKENS); other tokens follow by label.
REGION_ORDER = ('v1', 'v2', 'v4', 'it', 'language_network')
SPECIES_ORDER = ('human', 'macaque')


def public_data_value(metadata):
    """``data_publicly_available`` of one benchmark: the recorded data decides (design 7.2).

    ``None`` (no record, or a record with no ``/common/data_public`` field) is kept
    by the public filter, which hides only an explicit ``False``.
    """
    if not metadata:
        return None
    recorded = metadata.get('recorded_data_access')
    if recorded is None:
        return None
    if recorded == 'public':
        return True
    if recorded in ('partial', 'private'):
        return False
    return metadata.get('data_public') == 'yes'


def filter_entry(metadata):
    """The metadata part of one entry of the leaderboard filter data."""
    metadata = metadata or {}
    return {
        'region': metadata.get('brain_region'),
        'species': metadata.get('species'),
        'task': list(metadata.get('tasks') or []),
        'data_publicly_available': public_data_value(metadata) if metadata else None,
        'num_stimuli': metadata.get('stimulus_count'),
        'stimulus_access': metadata.get('stimulus_access'),
        'brainscore_access': metadata.get('brainscore_access'),
    }


def options(tokens, order):
    """Option list of a checkbox filter: ``value`` (the token) and ``label``, in vocabulary order."""
    def key(token):
        return (order.index(token), '') if token in order else (len(order), display_label(token))
    return [{'value': token, 'label': display_label(token)}
            for token in sorted({token for token in tokens if token}, key=key)]


def model_page_meta(metadata):
    """The four values of the benchmark row on the model page, or None."""
    if not metadata:
        return None
    meta = {}
    if metadata.get('recording_sites'):
        meta['number_of_recording_sites'] = metadata['recording_sites']
    if metadata.get('brain_region'):
        meta['recording_sites'] = display_label(metadata['brain_region'])
    if metadata.get('tasks'):
        meta['behavioral_task'] = ', '.join(metadata['tasks'])
    if metadata.get('stimulus_count'):
        meta['number_of_stimuli'] = metadata['stimulus_count']
    return meta or None
