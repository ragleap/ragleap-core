"""Shared error contract for host-measured usage stores."""


class StoreUnavailable(Exception):
    """The counter store could not verify a read or perform a write."""
