"""The public API is a deliberate surface: what ``ragleap_physical`` and ``ragleap_physical.adapters`` export is compared with a committed snapshot.

The snapshot (``tests/public_api_snapshot.json``) lists every name in the two ``__all__`` lists: whether it is a class, a function or a constant; for a class its
base classes, its abstract methods, its dataclass fields or enum members, and its public members; for every callable the names and kinds of its parameters and
whether each has a default. A change to any of that fails the test until the snapshot is regenerated in the same pull request, so a change to the public surface is
made on purpose and is listed in CHANGELOG.md (see docs/versioning.md).

What it does NOT cover: annotations and the values of defaults (their text differs between Python versions), behaviour, names that are not in an ``__all__``, and
the four tool names (they are not Python names; a separate test checks them). Standard library only; no third-party fuzzer or tool.

Regenerate with:  python tests/test_public_api.py --write
"""
import dataclasses
import enum
import importlib
import inspect
import json
import sys
from pathlib import Path

MODULES = ("ragleap_physical", "ragleap_physical.adapters")
SNAPSHOT = Path(__file__).with_name("public_api_snapshot.json")
REGENERATE = "python tests/test_public_api.py --write"


def _params(fn):
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return None
    return [{"name": p.name, "kind": p.kind.name, "has_default": p.default is not p.empty} for p in sig.parameters.values()]


def _member(member):
    if isinstance(member, property):
        return {"kind": "property"}
    if isinstance(member, (staticmethod, classmethod)):
        return {"kind": type(member).__name__, "params": _params(member.__func__)}
    if inspect.isfunction(member):
        return {"kind": "function", "params": _params(member)}
    if inspect.isclass(member):
        return {"kind": "class"}
    return {"kind": "constant", "type": type(member).__name__}


def describe(obj):
    if inspect.isclass(obj):
        d = {"kind": "class", "bases": [b.__name__ for b in obj.__bases__ if b is not object]}
        d["abstract"] = sorted(getattr(obj, "__abstractmethods__", ()))
        if issubclass(obj, enum.Enum):
            d["enum_members"] = list(obj.__members__)
        fields = getattr(obj, "__dataclass_fields__", None)
        if fields:
            d["fields"] = [{"name": n, "has_default": f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING} for n, f in fields.items()]
        members = {}
        for name, member in sorted(vars(obj).items()):
            if (name.startswith("_") and name != "__init__") or isinstance(member, obj):
                continue
            members[name] = _member(member)
        d["members"] = members
        return d
    if inspect.isfunction(obj):
        return {"kind": "function", "params": _params(obj)}
    return {"kind": "constant", "type": type(obj).__name__}


def describe_all():
    out = {}
    for modname in MODULES:
        mod = importlib.import_module(modname)
        names = sorted(mod.__all__)
        out[modname] = {"__all__": names, "names": {n: describe(getattr(mod, n)) for n in names}}
    return {"modules": out}


def canonical(data):
    return json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def _diff(old, new, path="", out=None):
    out = [] if out is None else out
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old) | set(new)):
            if k not in new:
                out.append("%s.%s: in the snapshot, not in the code" % (path, k))
            elif k not in old:
                out.append("%s.%s: in the code, not in the snapshot" % (path, k))
            else:
                _diff(old[k], new[k], "%s.%s" % (path, k), out)
    elif isinstance(old, list) and isinstance(new, list) and old != new:
        if len(old) != len(new) or any(not isinstance(a, (dict, list)) for a in old + new):
            out.append("%s: snapshot %s, code %s" % (path, json.dumps(old, ensure_ascii=False)[:160], json.dumps(new, ensure_ascii=False)[:160]))
        else:
            for i, (a, b) in enumerate(zip(old, new)):
                _diff(a, b, "%s[%d]" % (path, i), out)
    elif old != new:
        out.append("%s: snapshot %r, code %r" % (path, old, new))
    return out


def _snapshot_text():
    return SNAPSHOT.read_bytes().decode("utf-8").replace("\r\n", "\n")


def test_the_public_api_matches_the_snapshot():
    snap = json.loads(_snapshot_text())
    diffs = _diff(snap, describe_all())
    assert not diffs, ("The public API changed:\n  " + "\n  ".join(diffs[:40]) + ("\n  ... and %d more" % (len(diffs) - 40) if len(diffs) > 40 else "")
                       + "\nIf the change is deliberate, regenerate the snapshot with `%s`, commit it in the same pull request and describe the change in CHANGELOG.md." % REGENERATE)


def test_every_name_in_all_exists_and_is_public():
    for modname in MODULES:
        mod = importlib.import_module(modname)
        assert len(set(mod.__all__)) == len(mod.__all__), "a name is listed twice in %s.__all__" % modname
        for name in mod.__all__:
            assert hasattr(mod, name), "%s.__all__ lists %s, which does not exist" % (modname, name)
            assert not name.startswith("_") or name == "__version__", "%s.__all__ lists the private name %s" % (modname, name)


def test_the_snapshot_file_is_canonical_so_that_a_change_is_reviewable():
    text = _snapshot_text()
    assert text == canonical(json.loads(text)), "the snapshot is not in canonical form; regenerate it with `%s`" % REGENERATE


def test_the_description_does_not_depend_on_the_call():
    assert canonical(describe_all()) == canonical(describe_all())


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        with open(SNAPSHOT, "w", encoding="utf-8", newline="") as f:
            f.write(canonical(describe_all()))
        print("wrote", SNAPSHOT)
    else:
        print("usage: python tests/test_public_api.py --write")
        sys.exit(2)
