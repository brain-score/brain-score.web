"""Display labels for benchmark metadata tokens, paths and sections (design 7.1, 7.2)."""
import re
from urllib.parse import urlsplit

# Tokens that need more than a capital letter. A new vocabulary word needs a
# line here only when the rule of ``display_label`` gives the wrong text.
TOKEN_LABELS = {
    'v1': 'V1',
    'v2': 'V2',
    'v4': 'V4',
    'it': 'IT',
    'froi': 'fROI',
    'divide_by_sqrt_split_half_r': 'Divide by sqrt of split-half r',
}

# Workbook field names where the rule of ``path_label`` gives another text.
FIELD_LABELS = {
    '/common/citation': 'Source paper citation',
    '/common/doi': 'DOI',
    '/common/data_public': 'Is the data public?',
    '/common/data_normalized': 'Is the data normalized?',
    '/common/metric_reference': "Link to metric's paper",
    '/subjects/awake_or_anesthetized': 'Awake/anesthetized',
    '/recording/tr': 'TR',
    '/response_processing/binning_sorting_normalization':
        'Temporal binning / spike sorting / threshold normalization',
    '/reliability/unit_inclusion_and_stability/units_before_after_filtering':
        'Number of units before and after filtering',
    '/evaluation/data_splits/train_test_overlap': 'Training/test overlap',
    '/reliability/ceiling/ceiling_summary': 'Ceiling description',
    '/reliability/ceiling/temporal': 'Temporal?',
    '/stimulus_presentation/masking': 'Masking?',
    '/experimental_paradigm/feedback': 'Feedback?',
    '/image_level/human_human_ceiling': 'Human-human ceiling',
    '/common/stimulus_count': 'Number of stimuli',
    '/common/benchmark_version': 'Benchmark version',
}

SECTION_LABELS = {
    'image_level': 'Image-level',
    'common': 'Data and metric',
}

# Short labels of the key facts at the top of the card (Layout round 1).
KEY_FACT_LABELS = {
    '/common/benchmark_type': 'Benchmark type',
    '/recording/brain_region': 'Brain region',
    '/subjects/species': 'Species',
    '/subjects/species_of_subject': 'Subjects',
    '/subjects/number_of_subjects': 'Number of subjects',
    '/recording/modality': 'Recording method',
    '/recording/number_of_neurons_or_sites': 'Recording sites',
    '/subjects/task_during_recording': 'Task during recording',
    '/experimental_paradigm/paradigm': 'Behavioral task',
    '/experimental_paradigm/response_format': 'Response format',
    '/common/stimulus_count': 'Stimuli',
    '/common/metric_type': 'Metric',
    '/reliability/ceiling/ceiling_value': 'Ceiling',
    '/common/data_public': 'Public data',
    '/common/citation': 'Citation',
    '/common/dataset': 'Dataset',
    '/common/benchmark_version': 'Version',
    '/common/date_added': 'Date added',
}

ACCESS_LABELS = (
    ('recorded_data', 'Recorded data'),
    ('stimulus_set', 'Stimulus set'),
    ('brainscore_copy', 'Brain-Score copy'),
)


def _sentence(word):
    text = word.replace('_', ' ')
    return text[:1].upper() + text[1:]


def display_label(token):
    """Label of a controlled word: the table, else ``_`` to space and a first capital."""
    if token is None:
        return None
    token = str(token)
    return TOKEN_LABELS.get(token.lower()) or _sentence(token)


def path_label(path):
    """Field label of a value path, as the workbook names it."""
    return FIELD_LABELS.get(path) or _sentence(path.rsplit('/', 1)[1])


def key_fact_label(path):
    return KEY_FACT_LABELS.get(path) or path_label(path)


def section_label(slug):
    return SECTION_LABELS.get(slug) or _sentence(slug)


def access_label(value):
    """``not_stated`` is shown as ``not stated``."""
    return value.replace('_', ' ') if value else None


# The source key that the website editor makes (``model_metadata.editor.cite_source``):
# ``proposal_`` + 16 hex digits of the URL hash + ``_`` + kind, with zero or more ``_new``.
PROPOSAL_SOURCE_KEY = re.compile(r'proposal_[0-9a-f]{16}_[a-z]+(?:_new)*')
PROPOSAL_SOURCE_FALLBACK = 'Website proposal'


def is_proposal_source(name):
    """True for a source key that the website editor made; a curated key never matches."""
    return isinstance(name, str) and PROPOSAL_SOURCE_KEY.fullmatch(name) is not None


def proposal_source_label(url):
    """The host of a website proposal source without ``www.``; never the hash of its key."""
    try:
        host = urlsplit(url).hostname if isinstance(url, str) else None
    except ValueError:
        host = None
    if host and host.startswith('www.'):
        host = host[len('www.'):]
    return host or PROPOSAL_SOURCE_FALLBACK


def source_label(source):
    """The label of one card source: the host for a website proposal, else ``display_label``."""
    name = source.get('name') or source.get('kind')
    if is_proposal_source(source.get('name')):
        return proposal_source_label(source.get('url'))
    return display_label(name)
