import os

import pytest


@pytest.fixture
def make_symlink():
    """Skip only when the platform cannot create the symlink fixture."""

    def create(target, link, *, target_is_directory=False):
        if not hasattr(os, "symlink"):
            pytest.skip("this platform does not support symlinks")
        try:
            os.symlink(target, link, target_is_directory=target_is_directory)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("Windows process lacks symlink creation privilege (WinError 1314)")
            raise

    return create
