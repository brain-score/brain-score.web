"""Website editing protects verified metadata values and their evidence.

One policy for both document kinds: the model rules of ``brainscore_core.metadata``
for models, and its benchmark rules (``benchmarks.is_locked`` and
``policy.verified_changes``, the rules of the PR check) for benchmarks.
"""

from .kinds import MODEL


def editability(entry, path, kind=MODEL):
    if kind is not MODEL:
        from brainscore_core.metadata.benchmarks import FIXED_PATHS, is_locked

        if path in FIXED_PATHS:
            return False, "Maintained by the Brain-Score team."
        if is_locked(entry, path):
            return False, "Verified metadata is protected."
        return True, "Editable with a supporting source."
    from brainscore_core.metadata.policy import is_verified

    if is_verified(entry, path):
        return False, "Verified metadata is protected."
    return True, "Editable with a supporting source."


def protected_changes(before, after, kind=MODEL):
    if kind is not MODEL:
        from brainscore_core.metadata.benchmarks import FIELD_SPECS, FIXED_PATHS
        from brainscore_core.metadata.policy import verified_changes

        return verified_changes(before, after, FIELD_SPECS, FIXED_PATHS)
    from brainscore_core.metadata.policy import evidence, is_verified
    from brainscore_core.metadata.contract import FIELD_SPECS, LIST_PATHS, get_path

    changed = set()
    for path in (*FIELD_SPECS, *LIST_PATHS):
        if is_verified(before, path) and (
            get_path(before, path) != get_path(after, path)
            or evidence(before, path) != evidence(after, path)
        ):
            changed.add(path)
    return sorted(changed)
