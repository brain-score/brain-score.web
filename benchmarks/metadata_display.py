"""Display rules shared by the benchmark card and the model card.

Pure functions only: the cards build their context with them, and pages that
only show metadata import this module without ``brainscore_core``.
"""
from fractions import Fraction

# A field shows a confidence dot beside its title only for these statuses.
DOT_STATUSES = ('uncertain',)


def confidence_dot(status, source):
    """The dot of one field: ``{'status', 'source'}`` for an uncertain value, else ``None``.

    The dot is the only confidence sign on a card field (no status word);
    ``source`` is the hover text after the status, e.g. the source names.
    """
    if status not in DOT_STATUSES:
        return None
    return {'status': status, 'source': source}


# Overall confidence (Rule C): a weighted mean over the documented fields only.
CONFIDENCE_WEIGHTS = {'verified': Fraction(1), 'probable': Fraction(1, 2), 'uncertain': Fraction(0)}
CONFIDENCE_HIGH = Fraction(3, 4)
CONFIDENCE_MEDIUM = Fraction(1, 2)
# Below this many documented fields the card shows no overall confidence badge.
CONFIDENCE_MIN_DOCUMENTED = 10
CONFIDENCE_LABELS = {'high': 'High', 'medium': 'Medium', 'low': 'Low'}


def overall_confidence(verified, probable, uncertain):
    """The computed overall confidence badge of a card, or ``None`` when too few fields are documented.

    Only documented fields count: d = verified + probable + uncertain; undocumented fields
    are left out. The score is (1 x verified + 0.5 x probable + 0 x uncertain) / d:
    ``high`` when score >= 0.75, ``medium`` when score >= 0.5, else ``low``. No badge when
    d < ``CONFIDENCE_MIN_DOCUMENTED``. The caller leaves the overall confidence field itself
    out of the counts. The curated value of the metadata does not drive the badge.
    """
    documented = verified + probable + uncertain
    if documented < CONFIDENCE_MIN_DOCUMENTED:
        return None
    score = (CONFIDENCE_WEIGHTS['verified'] * verified + CONFIDENCE_WEIGHTS['probable'] * probable
             + CONFIDENCE_WEIGHTS['uncertain'] * uncertain) / documented
    status = 'high' if score >= CONFIDENCE_HIGH else 'medium' if score >= CONFIDENCE_MEDIUM else 'low'
    return {'status': status, 'label': CONFIDENCE_LABELS[status], 'score': round(float(score), 2),
            'documented': documented}
