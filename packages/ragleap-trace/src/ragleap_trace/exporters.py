"""Exporters. An exporter is any object with export(span_dict)."""

from __future__ import annotations

import json
import os
import stat
import threading
from typing import Any


class InMemoryExporter:
    """Keeps finished spans in a list (for tests and short-lived tools)."""

    def __init__(self) -> None:
        self.spans: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def export(self, span: dict[str, Any]) -> None:
        with self._lock:
            self.spans.append(span)


class JsonlExporter:
    """Appends one JSON object per line. The file is created with mode 0600.

    An existing file readable by group or others is refused (fail closed).
    Size-based rotation is opt-in. A rotating exporter owns the active path and
    numbered backup paths exclusively, in a trusted directory. A line larger
    than max_bytes is refused rather than truncated.
    """

    def __init__(
        self, path: str | os.PathLike, *, max_bytes: int | None = None, backup_count: int = 0
    ) -> None:
        if max_bytes is not None and (
            not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0
        ):
            raise ValueError("max_bytes must be a positive integer or None")
        if not isinstance(backup_count, int) or isinstance(backup_count, bool) or backup_count < 0:
            raise ValueError("backup_count must be a non-negative integer")
        if max_bytes is None and backup_count:
            raise ValueError("backup_count requires max_bytes")
        self.path = os.fspath(path)
        self._lock = threading.Lock()
        self._max_bytes = max_bytes
        self._backup_count = backup_count
        self._fd: int | None = None
        if max_bytes is not None:
            self._rotation_path = os.path.abspath(os.fsdecode(self.path))
            parent = os.stat(os.path.dirname(self._rotation_path))
            if os.name == "posix" and (
                parent.st_uid != os.geteuid() or stat.S_IMODE(parent.st_mode) & 0o022
            ):
                raise PermissionError("rotation requires an owner-controlled directory")
            self._backup_slots()
            self._fd = self._open_rotating()
            return
        if os.path.exists(self.path) and os.name == "posix":
            mode = stat.S_IMODE(os.stat(self.path).st_mode)
            if mode & 0o077:
                raise PermissionError(
                    f"{self.path} is accessible by group/others (mode {oct(mode)}); "
                    "refusing to write traces to it"
                )
        self._fd = os.open(
            self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600
        )

    @staticmethod
    def _check_private(info: os.stat_result) -> None:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise PermissionError("rotation requires a single-link regular trace file")
        if os.name == "posix" and stat.S_IMODE(info.st_mode) & 0o077:
            raise PermissionError("rotation refuses trace files accessible by group/others")

    def _slot(self, path: str) -> os.stat_result | None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        self._check_private(info)
        return info

    def _backup_slots(self) -> list[int]:
        # Inspect only our exact numbered namespace. Never silently delete a
        # prior configuration's extra backups or arbitrary adjacent files.
        parent, name = os.path.split(self._rotation_path)
        prefix = name + "."
        slots = []
        for entry in os.listdir(parent):
            if not os.path.normcase(entry).startswith(os.path.normcase(prefix)):
                continue
            suffix = entry[len(prefix):]
            if not suffix.isascii() or not suffix.isdecimal() or suffix.startswith("0"):
                continue
            index = int(suffix)
            if index > self._backup_count:
                raise ValueError("existing rotation backups exceed backup_count")
            info = self._slot(os.path.join(parent, entry))
            if info is not None:
                if info.st_size > self._max_bytes:
                    raise ValueError("existing rotation backup exceeds size limit")
                slots.append(index)
        return sorted(slots, reverse=True)

    def _open_rotating(self) -> int:
        expected = self._slot(self._rotation_path)
        # Windows CRT text-mode translation would break encoded byte accounting.
        flags = (os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        if expected is None:
            flags |= os.O_CREAT | os.O_EXCL
        fd = os.open(self._rotation_path, flags, 0o600)
        try:
            actual = os.fstat(fd)
            self._check_private(actual)
            linked = self._slot(self._rotation_path)
            if (linked is None or not os.path.samestat(actual, linked)
                    or expected is not None and not os.path.samestat(actual, expected)):
                raise PermissionError("trace path changed during open")
            if actual.st_size > self._max_bytes:
                raise ValueError("existing active trace exceeds size limit")
            if actual.st_size:
                os.lseek(fd, -1, os.SEEK_END)
                if os.read(fd, 1) != b"\n":
                    raise ValueError("existing active trace has an incomplete line")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _active_size(self) -> int:
        actual = os.fstat(self._fd)
        self._check_private(actual)
        linked = self._slot(self._rotation_path)
        if linked is None or not os.path.samestat(actual, linked):
            raise PermissionError("active trace path changed")
        return actual.st_size

    def _rollover(self) -> None:
        slots = self._backup_slots()
        self._active_size()
        # On filesystems with case-insensitive aliases, refuse any unexpected
        # destination rather than replacing an unenumerated file.
        destinations = {index + 1 for index in slots if index < self._backup_count}
        if self._backup_count:
            destinations.add(1)
        for index in destinations:
            if self._slot(f"{self._rotation_path}.{index}") is not None and index not in slots:
                raise PermissionError("unexpected existing rotation destination")
        # Close before rename, including on Windows. If a filesystem error
        # interrupts rotation, fail closed instead of continuing on a stale fd.
        fd, self._fd = self._fd, None
        os.close(fd)
        for index in slots:
            source = f"{self._rotation_path}.{index}"
            if index == self._backup_count:
                os.unlink(source)
            else:
                os.replace(source, f"{self._rotation_path}.{index + 1}")
        if self._backup_count:
            os.replace(self._rotation_path, f"{self._rotation_path}.1")
        else:
            os.unlink(self._rotation_path)
        self._fd = self._open_rotating()

    def _export_rotating(self, line: bytes) -> None:
        if len(line) > self._max_bytes:
            raise ValueError("span line exceeds max_bytes limit")
        size = self._active_size()
        if size + len(line) > self._max_bytes:
            self._rollover()
            size = 0
        # The lock and exclusive-writer contract let us roll back a recoverable
        # partial write to the last complete line without truncating prior spans.
        offset = 0
        try:
            while offset < len(line):
                count = os.write(self._fd, line[offset:])
                if count <= 0:
                    raise OSError("trace write made no progress")
                offset += count
        except BaseException:
            try:
                os.ftruncate(self._fd, size)
            except OSError:
                fd, self._fd = self._fd, None
                os.close(fd)
                raise
            raise

    def export(self, span: dict[str, Any]) -> None:
        line = json.dumps(span, sort_keys=True, allow_nan=False) + "\n"
        with self._lock:
            if self._fd is None:
                raise ValueError("exporter is closed")
            encoded = line.encode("utf-8")
            if self._max_bytes is None:
                os.write(self._fd, encoded)
            else:
                self._export_rotating(encoded)

    def close(self) -> None:
        with self._lock:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
