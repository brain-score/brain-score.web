"""Display rules shared by the benchmark card and the model card.

Pure functions only: the cards build their context with them, and pages that
only show metadata import this module without ``brainscore_core``.
"""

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
