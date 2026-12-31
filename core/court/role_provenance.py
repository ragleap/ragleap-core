"""Host-only authorship carried with a concrete reply, not model-provided keys.

The dict shape and JSON serialization are unchanged. The run propagates this
metadata separately when a claim is worked out and assigned a ledger ref.
Uninstrumented host callbacks continue to use ordinary dicts.
"""


class _Authored(dict):
    def __init__(self, value, writers, complete=True):
        super().__init__(value)
        self.writers = frozenset(writers)
        self.complete = complete


def authored(reply, model):
    """Mark the successful model selected by the host, never a field in its reply."""
    return _Authored(reply, (model,))


def attribution(candidate):
    """Return (known writers, complete) for one candidate or a list of claim candidates."""
    if isinstance(candidate, _Authored):
        return candidate.writers, candidate.complete
    if isinstance(candidate, list):
        found = [attribution(part) for part in candidate]
        return frozenset().union(*(writers for writers, _ in found)), all(complete for _, complete in found)
    return frozenset(), False


def bind(candidate, *sources):
    """Propagate known attribution to a new candidate without adding prompt keys."""
    found = [attribution(source) for source in sources]
    writers = frozenset().union(*(writers for writers, _ in found))
    if not writers:
        return candidate
    return _Authored(candidate, writers, all(complete for _, complete in found))
