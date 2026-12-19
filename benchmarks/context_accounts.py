"""The account JSON of ``FinalModelContext`` rows, reduced before a context goes into a cache.

``user``, ``owner`` and ``submitter`` of ``mv_final_model_context`` held every column of
``brainscore_user`` before migration 0037, the password hash included. The code that puts a
context into a cache (``benchmarks.utils.cache_get_context``) passes it through
``reduce_context_accounts`` first, so a cached context holds only the keys that the website
reads, with the view of 0036 and with the view of 0037.
"""

ACCOUNT_KEYS = ('id', 'display_name', 'email')
ACCOUNT_COLUMNS = ('user', 'owner', 'submitter')


def reduce_account(value):
    """The allowed keys of one account object; None for anything that is not an object."""
    if not isinstance(value, dict):
        return None
    return {key: value[key] for key in ACCOUNT_KEYS if key in value}


def reduce_context_accounts(data):
    """Reduce, in place, the account columns of every ``FinalModelContext`` in ``data``.

    ``data`` is a context: dicts, lists, tuples and sets, at any depth, hold the rows.
    Returns ``data``.
    """
    from benchmarks.models import FinalModelContext

    seen = set()
    stack = [data]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, FinalModelContext):
            for column in ACCOUNT_COLUMNS:
                setattr(item, column, reduce_account(getattr(item, column, None)))
        elif isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, (list, tuple, set, frozenset)):
            stack.extend(item)
    return data
