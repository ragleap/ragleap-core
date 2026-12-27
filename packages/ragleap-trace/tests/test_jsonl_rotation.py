"""Opt-in local rotation using disposable synthetic span records."""
import json
import os
import stat
from pathlib import Path

import pytest

from ragleap_trace import JsonlExporter, Tracer


def line_bytes(row):
    return len((json.dumps(row, sort_keys=True, allow_nan=False) + "\n").encode("utf-8"))


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def backup(path, index):
    return Path(f"{path}.{index}")


@pytest.mark.parametrize("bad", [0, -1, True, 1.2, "1"])
def test_invalid_max_bytes(tmp_path, bad):
    p = tmp_path / "trace.jsonl"
    with pytest.raises(ValueError):
        JsonlExporter(p, max_bytes=bad)
    assert not p.exists()


@pytest.mark.parametrize("bad", [-1, True, 1.2, "1"])
def test_invalid_backup_count(tmp_path, bad):
    with pytest.raises(ValueError):
        JsonlExporter(tmp_path / "trace.jsonl", max_bytes=100, backup_count=bad)


def test_backup_count_without_limit_refused(tmp_path):
    with pytest.raises(ValueError):
        JsonlExporter(tmp_path / "trace.jsonl", backup_count=1)


def test_exact_boundary_and_rollover_order_across_instances(tmp_path):
    p = tmp_path / "trace.jsonl"
    limit = 2 * line_bytes({"n": 0})
    for start in (0, 4):
        exp = JsonlExporter(p, max_bytes=limit, backup_count=2)
        for n in range(start, start + 4):
            exp.export({"n": n})
        exp.close()
    assert rows(p) == [{"n": 6}, {"n": 7}]
    assert rows(backup(p, 1)) == [{"n": 4}, {"n": 5}]
    assert rows(backup(p, 2)) == [{"n": 2}, {"n": 3}]
    assert not backup(p, 3).exists()
    for item in (p, backup(p, 1), backup(p, 2)):
        assert item.stat().st_size == limit
        if os.name == "posix":
            assert stat.S_IMODE(item.stat().st_mode) == 0o600


def test_zero_backups_discards_previous_complete_lines(tmp_path):
    p = tmp_path / "trace.jsonl"
    e = JsonlExporter(p, max_bytes=line_bytes({"n": 0}), backup_count=0)
    e.export({"n": 0})
    e.export({"n": 1})
    e.close()
    assert rows(p) == [{"n": 1}]
    assert not backup(p, 1).exists()


def test_oversize_rejected_before_rotating(tmp_path):
    p = tmp_path / "trace.jsonl"
    e = JsonlExporter(p, max_bytes=line_bytes({"n": 0}), backup_count=1)
    e.export({"n": 0})
    with pytest.raises(ValueError, match="limit"):
        e.export({"n": "é" * 100})
    assert rows(p) == [{"n": 0}]
    assert not backup(p, 1).exists()
    e.close()


def test_closed_exporter_stays_closed_and_tracer_counts_failure(tmp_path):
    p = tmp_path / "trace.jsonl"
    e = JsonlExporter(p, max_bytes=1, backup_count=1)
    t = Tracer([e])
    with t.span("synthetic"):
        pass
    assert t.dropped == 1
    e.close()
    e.close()
    with pytest.raises(ValueError, match="closed"):
        e.export({})


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permissions")
@pytest.mark.parametrize("slot", [0, 1, 2])
def test_unsafe_existing_slot_refused_without_mutation(tmp_path, slot):
    p = tmp_path / "trace.jsonl"
    unsafe = p if slot == 0 else backup(p, slot)
    unsafe.write_text("untouched\n")
    unsafe.chmod(0o644)
    with pytest.raises(PermissionError):
        JsonlExporter(p, max_bytes=100, backup_count=2)
    assert unsafe.read_text() == "untouched\n"


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink/hardlink checks")
@pytest.mark.parametrize("slot", [0, 1])
@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_rotation_refuses_linked_slots(tmp_path, slot, link):
    target = tmp_path / "unrelated"
    target.write_text("untouched\n")
    target.chmod(0o600)
    p = tmp_path / "trace.jsonl"
    dest = p if slot == 0 else backup(p, slot)
    if link == "hardlink":
        os.link(target, dest)
    else:
        dest.symlink_to(target)
    with pytest.raises(PermissionError):
        JsonlExporter(p, max_bytes=100, backup_count=1)
    assert target.read_text() == "untouched\n"


def test_unsafe_backup_added_after_open_refused_before_rotation(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX permissions")
    p = tmp_path / "trace.jsonl"
    e = JsonlExporter(p, max_bytes=line_bytes({"n": 0}), backup_count=1)
    e.export({"n": 0})
    b = backup(p, 1)
    b.write_text("untouched\n")
    b.chmod(0o644)
    with pytest.raises(PermissionError):
        e.export({"n": 1})
    assert rows(p) == [{"n": 0}]
    assert b.read_text() == "untouched\n"
    e.close()


def test_restart_rejects_existing_oversize_or_partial_active_file(tmp_path):
    p = tmp_path / "trace.jsonl"
    for payload in (b"x" * 100, b"partial"):
        p.write_bytes(payload)
        p.chmod(0o600)
        with pytest.raises(ValueError):
            JsonlExporter(p, max_bytes=30, backup_count=1)
        assert p.read_bytes() == payload


def test_write_error_rolls_back_partial_line(tmp_path, monkeypatch):
    p = tmp_path / "trace.jsonl"
    e = JsonlExporter(p, max_bytes=100, backup_count=1)
    e.export({"n": 0})
    original_write = os.write

    def short_then_fail(fd, data):
        if not hasattr(short_then_fail, "seen"):
            short_then_fail.seen = True
            return original_write(fd, data[:2])
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(os, "write", short_then_fail)
    with pytest.raises(OSError):
        e.export({"n": 1})
    assert rows(p) == [{"n": 0}]
    monkeypatch.setattr(os, "write", original_write)
    e.export({"n": 2})
    assert rows(p) == [{"n": 0}, {"n": 2}]
    e.close()


def test_smaller_backup_count_refuses_previous_extra_slots(tmp_path):
    p = tmp_path / "trace.jsonl"
    limit = line_bytes({"n": 0})
    e = JsonlExporter(p, max_bytes=limit, backup_count=2)
    for n in range(3):
        e.export({"n": n})
    e.close()
    with pytest.raises(ValueError, match="backup_count"):
        JsonlExporter(p, max_bytes=limit, backup_count=1)
    assert rows(backup(p, 2)) == [{"n": 0}]


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory permissions")
def test_refuses_shared_directory_for_rotation(tmp_path):
    p = tmp_path / "trace.jsonl"
    tmp_path.chmod(0o777)
    try:
        with pytest.raises(PermissionError, match="owner-controlled"):
            JsonlExporter(p, max_bytes=100, backup_count=1)
        assert not p.exists()
    finally:
        tmp_path.chmod(0o700)


def test_active_path_replacement_refused_before_writing(tmp_path):
    p = tmp_path / "trace.jsonl"
    exp = JsonlExporter(p, max_bytes=100, backup_count=1)
    exp.export({"n": 0})
    other = tmp_path / "old"
    # Windows may refuse rename of an open descriptor; that OS already
    # prevents this particular replacement.
    try:
        p.rename(other)
    except PermissionError:
        exp.close()
        pytest.skip("open-file rename refused by OS")
    p.write_bytes(b"")
    p.chmod(0o600)
    with pytest.raises(PermissionError):
        exp.export({"n": 1})
    exp.close()
    assert rows(other) == [{"n": 0}]
    assert p.read_bytes() == b""


def test_rotation_rename_failure_closes_exporter(tmp_path, monkeypatch):
    p = tmp_path / "trace.jsonl"
    exp = JsonlExporter(p, max_bytes=line_bytes({"n": 0}), backup_count=1)
    exp.export({"n": 0})

    def fail(*args):
        raise OSError("synthetic rotation failure")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        exp.export({"n": 1})
    with pytest.raises(ValueError, match="closed"):
        exp.export({"n": 2})
    exp.close()
    assert rows(p) == [{"n": 0}]


def test_rotating_descriptor_uses_binary_flag_on_every_open(tmp_path, monkeypatch):
    # Model the Windows CRT binary flag without asking POSIX to interpret it.
    # This verifies flag propagation, not native Windows filesystem behavior.
    native_binary = getattr(os, "O_BINARY", 0)
    binary_flag = native_binary or (1 << 29)
    monkeypatch.setattr(os, "O_BINARY", binary_flag, raising=False)
    original_open = os.open
    calls = []

    def observe(path, flags, mode=0o777, **kwargs):
        calls.append((os.fspath(path), flags))
        actual_flags = flags if native_binary else flags & ~binary_flag
        return original_open(path, actual_flags, mode, **kwargs)

    monkeypatch.setattr(os, "open", observe)
    default = JsonlExporter(tmp_path / "default.jsonl")
    default.close()
    path = tmp_path / "rotating.jsonl"
    rotating = JsonlExporter(path, max_bytes=line_bytes({"n": 0}), backup_count=1)
    rotating.export({"n": 0})
    rotating.export({"n": 1})
    rotating.close()
    assert not calls[0][1] & binary_flag
    assert len(calls[1:]) == 2
    assert all(flags & binary_flag for _, flags in calls[1:])
    assert rows(path) == [{"n": 1}]
    assert rows(backup(path, 1)) == [{"n": 0}]
