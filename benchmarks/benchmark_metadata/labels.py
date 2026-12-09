"""Display labels for benchmark metadata tokens, paths and sections (design 7.1, 7.2)."""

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


def section_label(slug):
    return SECTION_LABELS.get(slug) or _sentence(slug)


def access_label(value):
    """``not_stated`` is shown as ``not stated``."""
    return value.replace('_', ' ') if value else None
