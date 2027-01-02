"""Prepare the file of an SQLite store without ever opening one that already exists.

Closing any descriptor of a file drops the POSIX locks this process holds on it, also the locks SQLite
took through other descriptors (https://sqlite.org/howtocorrupt.html)."""
from __future__ import annotations

import os
import stat


def create_private(path: str) -> None:
    """Create `path` with mode 0600 if it does not exist; an existing file is not opened."""
    try:
        fd = os.open(os.path.realpath(path), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    os.close(fd)


def remove_other_access(path: str) -> None:
    """Remove the permissions of other users from a file this process owns (POSIX only)."""
    euid = getattr(os, "geteuid", None)
    if euid is None:
        return
    info = os.stat(path)
    if info.st_uid == euid():
        os.chmod(path, stat.S_IMODE(info.st_mode) & ~0o007)
