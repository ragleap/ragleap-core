"""Making another store for the same file must not drop the locks this process holds (POSIX)."""
import os
import sqlite3
import stat
import subprocess
import sys

import pytest

from ragleap_security.canary import SQLiteCanaryStore
from ragleap_security.ratelimit import SQLiteRateLimiter

STORES = [lambda p: SQLiteRateLimiter(p, 1.0, 5), SQLiteCanaryStore]
posix = pytest.mark.skipif(os.name != "posix", reason="POSIX file locks and modes")

OTHER = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], timeout=0, isolation_level=None)
try:
    db.execute("BEGIN IMMEDIATE")
    print("got")
except sqlite3.OperationalError:
    print("refused")
"""


def other_process(path):
    return subprocess.run([sys.executable, "-c", OTHER, str(path)], capture_output=True, text=True, check=True).stdout.strip()


@posix
@pytest.mark.parametrize("make", STORES, ids=["ratelimit", "canary"])
def test_a_second_store_keeps_the_locks_of_this_process(tmp_path, make, monkeypatch):
    path = tmp_path / "s.db"
    make(path)
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    assert other_process(path) == "refused"
    opened = []
    real_open = os.open

    def watching(p, *args, **kwargs):
        fd = real_open(p, *args, **kwargs)
        opened.append(p)
        return fd

    monkeypatch.setattr(os, "open", watching)
    try:
        make(path)
    except sqlite3.OperationalError:
        pass  # the file is locked: a store may refuse to start, but must not take the lock away
    assert opened == []
    assert other_process(path) == "refused"
    holder.close()


@posix
@pytest.mark.parametrize("make", STORES, ids=["ratelimit", "canary"])
def test_a_new_file_is_private_also_through_a_symlink(tmp_path, make):
    old = os.umask(0)
    try:
        make(tmp_path / "plain.db")
        (tmp_path / "link.db").symlink_to(tmp_path / "target.db")
        make(tmp_path / "link.db")
    finally:
        os.umask(old)
    for name in ("plain.db", "target.db"):
        assert stat.S_IMODE(os.stat(tmp_path / name).st_mode) == 0o600
