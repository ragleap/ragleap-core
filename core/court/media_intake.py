"""Opt-in, bounded header observations for court media intake.

Only a short caller-supplied prefix is inspected. This module never opens,
parses, or executes a file and its results are not authenticity judgments.
"""

from typing import Literal, TypedDict

TOOL_NAME = "ragleap.court.media_intake"
TOOL_VERSION = "1.0.0"
MAX_HEADER_BYTES = 16
MAX_EXTENSION_LENGTH = 8

FileKind = Literal[
    "png", "jpeg", "gif", "webp", "pdf", "mp3", "wav", "flac",
    "ogg", "mp4", "m4a", "quicktime", "ebml",
]
HeaderStatus = Literal[
    "header_matches_extension",
    "header_does_not_match_extension",
    "header_unrecognized",
    "extension_not_checked",
    "input_not_checked",
]

_KINDS: dict[str, FileKind] = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".gif": "gif",
    ".webp": "webp",
    ".pdf": "pdf",
    ".mp3": "mp3",
    ".wav": "wav",
    ".flac": "flac",
    ".ogg": "ogg",
    ".oga": "ogg",
    ".mp4": "mp4",
    ".m4a": "m4a",
    ".mov": "quicktime",
    ".webm": "ebml",
    ".mkv": "ebml",
}
_PDF_VERSIONS = tuple(f"%PDF-{version}".encode("ascii") for version in (
    "1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "2.0"
))


class HeaderSignal(TypedDict):
    """JSON-serializable observation; never an authenticity verdict."""

    tool: str
    version: str
    status: HeaderStatus
    expected_kind: FileKind | None
    observed_kind: FileKind | None


def _identify(header: bytes) -> FileKind | None:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    if header[:8] in _PDF_VERSIONS and header[8:9] in (b"\r", b"\n"):
        return "pdf"
    if header.startswith(b"ID3"):
        return "mp3"
    if len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0:
        return "mp3"
    if header.startswith(b"fLaC"):
        return "flac"
    if header.startswith(b"OggS"):
        return "ogg"
    if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
        return "wav"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return "ebml"
    if header[4:8] == b"ftyp" and len(header) >= 12:
        brand = header[8:12]
        if brand in (b"M4A ", b"M4B "):
            return "m4a"
        if brand == b"qt  ":
            return "quicktime"
        return "mp4"
    return None


def inspect_header(extension: str, header: bytes) -> HeaderSignal:
    """Compare an extension token and a prefix without opening or parsing a file."""
    expected = observed = None
    if (
        type(extension) is not str
        or len(extension) > MAX_EXTENSION_LENGTH
        or type(header) is not bytes
        or len(header) > MAX_HEADER_BYTES
    ):
        status: HeaderStatus = "input_not_checked"
    else:
        expected = _KINDS.get(extension.lower())
        observed = _identify(header)
        if expected is None:
            status = "extension_not_checked"
        elif observed is None:
            status = "header_unrecognized"
        elif expected != observed:
            status = "header_does_not_match_extension"
        else:
            status = "header_matches_extension"
    return {
        "tool": TOOL_NAME,
        "version": TOOL_VERSION,
        "status": status,
        "expected_kind": expected,
        "observed_kind": observed,
    }
