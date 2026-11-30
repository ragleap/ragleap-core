"""ragleap_agents.skills - Agent Skills (agentskills.io) for the agent loop. Standard library only.

A skill is a folder with a SKILL.md file: YAML frontmatter (a name and a description, at least) and a
Markdown body of instructions. A skill is TEXT THAT TELLS THE MODEL WHAT TO DO, so it is as dangerous as
a prompt. This module therefore:

- never runs anything from a skill (no scripts, no commands, no network) and reads only SKILL.md;
- loads a catalog as TRUSTED only when every file matches a manifest signed with your Key
  (ragleap_security.integrity); anything else must be asked for with untrusted=True and is then fenced as
  untrusted advice and taints the run;
- lets a skill only NARROW the tools an agent may use. In the specification `allowed-tools` pre-approves
  tools; here a skill never approves anything. Approval stays with Policy;
- accepts a strict subset of YAML and refuses hidden characters (zero-width, bidi, control characters).

A signature shows the files were not changed since you signed them. It does not show that they are wise.
Prompt injection is not stopped by any of this; it limits what a skill can do."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Tuple, Union

from ragleap_security.integrity import IntegrityError, Manifest, build_manifest, verify_manifest
from ragleap_security.keys import Key

MANIFEST_NAME = ".manifest.json"
SKILL_FILE = "SKILL.md"
MAX_SKILLS = 64
MAX_FILE_BYTES = 64 * 1024
MAX_BODY_BYTES = 16 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ACTIVE = 3
MAX_PROMPT_BYTES = 24 * 1024
DESCRIPTION_SHOWN = 300
MAX_ENTRIES_UNTRUSTED = 2000
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_KEY = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_TOOL = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_TOP_KEYS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")
_PLAIN_BAD_START = set("[{&*!|>%@`'\"#,?:-")
_MAX_IGNORED = 20
_MAX_METADATA = 32


class SkillError(ValueError):
    """A skill or catalog was refused. `reason` is a fixed code: invalid_argument, unsigned, manifest_invalid,
    integrity_failed, invalid_skill, too_many_skills, too_large, no_such_skill, too_many_active, unsafe_path.
    `detail` says where (a folder name, a line number); it never holds skill text."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    license: Optional[str]
    compatibility: Optional[str]
    metadata: Tuple[Tuple[str, str], ...]
    allowed_tools: Tuple[str, ...]      # plain tool names only; they NARROW the agent's tools, never approve
    ignored_tools: Tuple[str, ...]      # entries that are not plain names, for example Bash(git:*)
    digest: str                         # SHA-256 (hex) of the SKILL.md bytes
    trust: str                          # "trusted" or "untrusted"


class SkillCatalog:
    """Read-only set of skills made by load_skills()."""

    def __init__(self, skills: Mapping[str, Skill], trust: str, _token: object = None):
        if _token is not _MAKE:
            raise SkillError("invalid_argument", "use load_skills()")
        self._skills: Dict[str, Skill] = dict(skills)
        self.trust = trust

    def __len__(self) -> int:
        return len(self._skills)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._skills

    def names(self) -> List[str]:
        return sorted(self._skills)

    def get(self, name: str) -> Skill:
        """The skill with this name. An unknown name and a name this catalog does not hold give the same error."""
        skill = self._skills.get(name) if isinstance(name, str) else None
        if skill is None:
            raise SkillError("no_such_skill")
        return skill

    def listing(self) -> List[Tuple[str, str]]:
        """(name, description shortened for a prompt) for every skill."""
        return [(s.name, s.description[:DESCRIPTION_SHOWN]) for s in (self._skills[n] for n in self.names())]


_MAKE = object()


# ---------------------------------------------------------------- reading files
def _read_skill_file(path: str, limit: int = MAX_FILE_BYTES) -> bytes:
    """Read one regular file (never a symlink, never a hard-linked or special file), at most `limit` bytes."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise SkillError("unsafe_path", "a file is missing, unreadable or a symlink") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SkillError("unsafe_path", "not a regular file")
        if st.st_nlink > 1:
            raise SkillError("unsafe_path", "a hard-linked file")
        with os.fdopen(fd, "rb", closefd=False) as fp:
            data = fp.read(limit + 1)
    finally:
        os.close(fd)
    if len(data) > limit:
        raise SkillError("too_large", "file larger than %d bytes" % limit)
    return data


def _skill_dirs(root: str) -> List[str]:
    try:
        st = os.lstat(root)
    except OSError:
        raise SkillError("unsafe_path", "the directory is missing or unreadable") from None
    if not stat.S_ISDIR(st.st_mode):
        raise SkillError("unsafe_path", "not a directory (a symlink is refused)")
    names: List[str] = []
    try:
        entries = list(os.scandir(root))
    except OSError:
        raise SkillError("unsafe_path", "the directory cannot be listed") from None
    for e in entries:
        if e.name == MANIFEST_NAME:
            continue
        if not _NAME.match(e.name) or len(e.name) > 64:
            raise SkillError("invalid_skill", "unexpected entry %r (a skill folder is named like its skill)" % e.name[:40])
        try:
            if not stat.S_ISDIR(os.lstat(e.path).st_mode):
                raise SkillError("invalid_skill", "%r is not a folder" % e.name)
        except OSError:
            raise SkillError("unsafe_path", "cannot read %r" % e.name) from None
        names.append(e.name)
    if len(names) > MAX_SKILLS:
        raise SkillError("too_many_skills", "more than %d skills" % MAX_SKILLS)
    return sorted(names)


def _check_tree(root: str) -> None:
    """For an unsigned catalog: refuse symlinks and special files anywhere (a signed catalog gets this from the manifest)."""
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in list(dirnames) + list(filenames):
            count += 1
            if count > MAX_ENTRIES_UNTRUSTED:
                raise SkillError("too_large", "more than %d entries" % MAX_ENTRIES_UNTRUSTED)
            try:
                mode = os.lstat(os.path.join(dirpath, name)).st_mode
            except OSError:
                raise SkillError("unsafe_path", "cannot read an entry") from None
            if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise SkillError("unsafe_path", "a symlink or special file under %r" % os.path.relpath(dirpath, root)[:40])


# ---------------------------------------------------------------- the SKILL.md format
def _check_text(text: str, where: str) -> None:
    for i, ch in enumerate(text):
        cat = unicodedata.category(ch)
        if (cat == "Cc" and ch not in "\n\t") or cat in ("Cf", "Co", "Cn", "Zl", "Zp"):
            raise SkillError("invalid_skill", "%s: a control, hidden or unassigned character (U+%04X)" % (where, ord(ch)))


def _scalar(raw: str, lineno: int) -> str:
    """One-line YAML scalar: plain, 'single quoted' or "double quoted". Nothing else."""
    s = raw.strip()
    if not s:
        raise SkillError("invalid_skill", "line %d: an empty value" % lineno)
    if s[0] == "'":
        if len(s) < 2 or s[-1] != "'":
            raise SkillError("invalid_skill", "line %d: an unclosed quote" % lineno)
        inner = s[1:-1]
        if "'" in inner.replace("''", ""):
            raise SkillError("invalid_skill", "line %d: a stray quote" % lineno)
        return inner.replace("''", "'")
    if s[0] == '"':
        if len(s) < 2 or s[-1] != '"':
            raise SkillError("invalid_skill", "line %d: an unclosed quote" % lineno)
        out, i, inner = [], 0, s[1:-1]
        while i < len(inner):
            ch = inner[i]
            if ch == "\\":
                if i + 1 >= len(inner) or inner[i + 1] not in '"\\':
                    raise SkillError("invalid_skill", "line %d: only \\\" and \\\\ are understood in double quotes" % lineno)
                out.append(inner[i + 1])
                i += 2
                continue
            if ch == '"':
                raise SkillError("invalid_skill", "line %d: a stray quote" % lineno)
            out.append(ch)
            i += 1
        return "".join(out)
    if s[0] in _PLAIN_BAD_START:
        if s[0] in "|>":
            raise SkillError("invalid_skill", "line %d: block scalars (| and >) are not supported; use one line" % lineno)
        raise SkillError("invalid_skill", "line %d: a value may not start with %r; quote it" % (lineno, s[0]))
    if ": " in s or " #" in s or s.endswith(":"):
        raise SkillError("invalid_skill", "line %d: a plain value may not contain ': ' or ' #'; quote it" % lineno)
    return s


def _parse_frontmatter(lines: List[str], first_lineno: int) -> Dict[str, object]:
    out: Dict[str, object] = {}
    i = 0
    while i < len(lines):
        line, lineno = lines[i], first_lineno + i
        if not line.strip():
            raise SkillError("invalid_skill", "line %d: an empty line in the frontmatter" % lineno)
        if line[0] in " \t":
            raise SkillError("invalid_skill", "line %d: unexpected indentation" % lineno)
        if line.lstrip().startswith("#"):
            raise SkillError("invalid_skill", "line %d: comments are not supported" % lineno)
        key, sep, rest = line.partition(":")
        if not sep or key != key.strip() or key not in _TOP_KEYS:
            raise SkillError("invalid_skill", "line %d: expected one of %s" % (lineno, ", ".join(_TOP_KEYS)))
        if key in out:
            raise SkillError("invalid_skill", "line %d: duplicate key %r" % (lineno, key))
        if key == "metadata":
            if rest.strip():
                raise SkillError("invalid_skill", "line %d: metadata must be an indented block of key: value lines" % lineno)
            meta: Dict[str, str] = {}
            i += 1
            while i < len(lines) and lines[i].startswith("  "):
                mline, mno = lines[i], first_lineno + i
                if mline.startswith("   ") or mline[2:3] in ("\t", " ", ""):
                    raise SkillError("invalid_skill", "line %d: metadata lines are indented by exactly two spaces" % mno)
                mkey, msep, mrest = mline[2:].partition(":")
                if not msep or not _KEY.match(mkey):
                    raise SkillError("invalid_skill", "line %d: a metadata line is key: value with a plain key" % mno)
                if mkey in meta:
                    raise SkillError("invalid_skill", "line %d: duplicate metadata key" % mno)
                value = _scalar(mrest, mno)
                if len(value) > 256:
                    raise SkillError("invalid_skill", "line %d: a metadata value is longer than 256 characters" % mno)
                meta[mkey] = value
                if len(meta) > _MAX_METADATA:
                    raise SkillError("invalid_skill", "line %d: more than %d metadata entries" % (mno, _MAX_METADATA))
                i += 1
            out[key] = meta
            continue
        if not rest.startswith(" ") or rest.startswith("  "):
            raise SkillError("invalid_skill", "line %d: write 'key: value' with one space after the colon" % lineno)
        out[key] = _scalar(rest, lineno)
        i += 1
    return out


def _parse_skill(data: bytes, folder: str, digest: str, trust: str) -> Skill:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SkillError("invalid_skill", "%s: not valid UTF-8" % folder) from None
    if "\r" in text:
        text = text.replace("\r\n", "\n")  # a lone carriage return stays, and _check_text refuses it
    _check_text(text, folder)
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        raise SkillError("invalid_skill", "%s: the file must start with a --- line" % folder)
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise SkillError("invalid_skill", "%s: the frontmatter is not closed with a --- line" % folder) from None
    fm = _parse_frontmatter(lines[1:end], 2)
    body = "\n".join(lines[end + 1:])
    if len(body.encode("utf-8")) > MAX_BODY_BYTES:
        raise SkillError("too_large", "%s: the body is larger than %d bytes" % (folder, MAX_BODY_BYTES))
    name, desc = fm.get("name"), fm.get("description")
    if not isinstance(name, str) or name != folder:  # the folder name was already checked: a-z, 0-9, single hyphens, 1-64
        raise SkillError("invalid_skill", "%s: the name must be given and equal the folder name" % folder)
    if not isinstance(desc, str) or not 1 <= len(desc) <= 1024:
        raise SkillError("invalid_skill", "%s: description must be 1-1024 characters" % folder)
    lic, comp = fm.get("license"), fm.get("compatibility")
    if lic is not None and (not isinstance(lic, str) or len(lic) > 200):
        raise SkillError("invalid_skill", "%s: license must be at most 200 characters" % folder)
    if comp is not None and (not isinstance(comp, str) or len(comp) > 500):
        raise SkillError("invalid_skill", "%s: compatibility must be at most 500 characters" % folder)
    allowed: List[str] = []
    ignored: List[str] = []
    raw_tools = fm.get("allowed-tools")
    if raw_tools is not None:
        if not isinstance(raw_tools, str) or len(raw_tools) > 1000:
            raise SkillError("invalid_skill", "%s: allowed-tools must be one line of at most 1000 characters" % folder)
        for entry in raw_tools.split():
            if _TOOL.match(entry):
                if entry not in allowed:
                    allowed.append(entry)
            elif len(ignored) < _MAX_IGNORED:
                ignored.append(entry[:64])
    meta = fm.get("metadata") or {}
    return Skill(name=name, description=desc, body=body, license=lic, compatibility=comp,
                 metadata=tuple(sorted(meta.items())), allowed_tools=tuple(allowed), ignored_tools=tuple(ignored),
                 digest=digest, trust=trust)


# ---------------------------------------------------------------- public API
def sign_skills(directory: Union[str, "os.PathLike[str]"], key: Key) -> Manifest:
    """Check every skill under `directory`, then write a signed manifest (`.manifest.json`) next to them.

    Do this once, after you have READ the files. Signing proves the files are unchanged afterwards; it does not
    make their instructions safe. Refuses symlinks and anything load_skills() would refuse."""
    if type(key) is not Key:
        raise SkillError("invalid_argument", "key must be a ragleap_security Key")
    root = os.fspath(directory)
    folders = _skill_dirs(root)
    _check_tree(root)
    for folder in folders:
        data = _read_skill_file(os.path.join(root, folder, SKILL_FILE))
        _parse_skill(data, folder, hashlib.sha256(data).hexdigest(), "trusted")
    try:
        manifest = build_manifest(root, exclude=(MANIFEST_NAME,), key=key)
    except Exception as e:
        raise SkillError("integrity_failed", type(e).__name__) from None
    tmp = os.path.join(root, MANIFEST_NAME + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(manifest.to_json())
        os.replace(tmp, os.path.join(root, MANIFEST_NAME))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return manifest


def load_skills(directory: Union[str, "os.PathLike[str]"], *, key: Optional[Key] = None,
                untrusted: bool = False) -> SkillCatalog:
    """Load a catalog: a directory of skill folders, each with a SKILL.md.

    With `key`, the directory must carry a manifest signed by sign_skills() and every file must match it; any
    changed, added, removed or linked file refuses the whole load. The catalog is then TRUSTED. Without a key
    you must pass untrusted=True; the catalog is then UNTRUSTED: its text is shown to the model fenced as
    advice and using it taints the run. Only SKILL.md is read; scripts, references and assets are never loaded."""
    if key is not None and type(key) is not Key:
        raise SkillError("invalid_argument", "key must be a ragleap_security Key")
    if not isinstance(untrusted, bool):
        raise SkillError("invalid_argument", "untrusted must be True or False")
    if key is not None and untrusted:
        raise SkillError("invalid_argument", "pass a key or untrusted=True, not both")
    if key is None and not untrusted:
        raise SkillError("unsigned", "pass a key for a signed catalog, or untrusted=True")
    root = os.fspath(directory)
    folders = _skill_dirs(root)
    manifest: Optional[Manifest] = None
    if key is not None:
        raw = _read_skill_file(os.path.join(root, MANIFEST_NAME), MAX_MANIFEST_BYTES)
        try:
            manifest = Manifest.from_json(raw)
        except Exception:
            raise SkillError("manifest_invalid", "the manifest cannot be read") from None
        result = verify_manifest(root, manifest, key=key, exclude=(MANIFEST_NAME,))
        if not result.ok:
            parts = [("changed", result.changed), ("missing", result.missing), ("extra", result.extra)]
            detail = "; ".join("%s %s" % (k, ", ".join(v[:3])) for k, v in parts if v) or (result.error or "manifest")
            raise SkillError("integrity_failed", detail[:200])
    else:
        _check_tree(root)
    skills: Dict[str, Skill] = {}
    for folder in folders:
        data = _read_skill_file(os.path.join(root, folder, SKILL_FILE))
        digest = hashlib.sha256(data).hexdigest()
        if manifest is not None:
            listed = manifest.files.get(folder + "/" + SKILL_FILE)
            # the bytes parsed here are the bytes that were signed, even if the file changed since the check above
            if listed is None or not hmac.compare_digest(listed, digest):
                raise SkillError("integrity_failed", "changed %s/%s" % (folder, SKILL_FILE))
        skills[folder] = _parse_skill(data, folder, digest, "untrusted" if manifest is None else "trusted")
    return SkillCatalog(skills, "untrusted" if manifest is None else "trusted", _MAKE)


def narrowed_tools(active: Iterable[Skill], tools: Mapping[str, object]) -> Dict[str, object]:
    """The tools left after active skills narrow them. A skill with no usable tool name in allowed-tools does not
    narrow. The result is always a subset of `tools`; a skill can never add or approve a tool."""
    union = set()
    narrowing = False
    for s in active:
        names = [n for n in s.allowed_tools if n in tools]
        if names:
            narrowing = True
            union.update(names)
    return dict(tools) if not narrowing else {n: t for n, t in tools.items() if n in union}
