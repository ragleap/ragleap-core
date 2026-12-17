"""
The direct network callers outside the shared HTTP client may only SHRINK (Boardy, Step D0). tests/data/network_callers_baseline.json lists every file
under core/, channels/, sandbox/ and scripts/ that imports a network library, with its number of references, a class and a plan. This test fails when
(1) a file that is not listed starts using one (use core/http_client.py, or classify it in the baseline with a reason in the same PR); (2) a listed file
gains a reference or a new network module; (3) a listed file loses references or stops using the library (lower or remove the entry: that is how a
move is recorded); (4) an entry lacks a class or a plan; (5) the integrations part disagrees with the older egress baseline. Limits, stated: it reads
imports and attribute use of the NAMED modules, so importlib on a computed string, a library that opens its own sockets (a vendor SDK) or a
subprocess running curl are not seen; a literal `__import__("requests")` or `importlib.import_module("requests")` IS refused.
"""
import ast
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE = json.loads((ROOT / "tests" / "data" / "network_callers_baseline.json").read_text(encoding="utf-8"))
SCOPE = ("core", "channels", "sandbox", "scripts")
# a module that can open a connection (plain text, so a new one is a conscious addition)
NET = ("requests", "httpx", "urllib3", "aiohttp", "urllib.request", "http.client", "smtplib", "ftplib", "imaplib", "poplib", "telnetlib", "socket")
CLASSES = {"shared-client", "internal-service", "unix-socket", "operator-script", "probe", "vendor-api", "owner-configured-url",
           "outbound-executor", "embedding-provider"}


def _key(module):
    """The NET entry a module path belongs to (requests.adapters -> requests), or None."""
    for k in NET:
        if module == k or module.startswith(k + "."):
            return k
    return None


def scan_source(source):
    """-> (refs, modules): how many times the named network modules (or names imported from them) are referenced, and which ones."""
    tree = ast.parse(source)
    bound = {}          # local name -> NET key (the name stands for the module or something imported from it)
    pkg = {}            # local name of a package (urllib, http) -> {submodule: NET key} for `import urllib.request`
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                k = _key(a.name)
                if k:
                    modules.add(k)
                    if "." in k and a.asname is None:
                        pkg.setdefault(a.name.split(".")[0], set()).add(k.split(".", 1)[1])
                    else:
                        bound[a.asname or a.name.split(".")[0]] = k
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            k = _key(n.module)
            if k:
                modules.add(k)
                for a in n.names:
                    bound[a.asname or a.name] = k
            else:
                for a in n.names:                        # from urllib import request / from http import client
                    k2 = _key(n.module + "." + a.name)
                    if k2:
                        modules.add(k2)
                        bound[a.asname or a.name] = k2
    refs = 0
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in bound:
            refs += 1
        elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in pkg and n.attr in pkg[n.value.id]:
            refs += 1
    for n in ast.walk(tree):                              # a literal dynamic import of a network module
        if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            if name in ("__import__", "import_module") and _key(n.args[0].value):
                refs += 1
                modules.add(_key(n.args[0].value))
    return refs, sorted(modules)


def scan_tree(root=ROOT):
    found = {}
    for top in SCOPE:
        for f in sorted((root / top).rglob("*.py")):
            refs, mods = scan_source(f.read_text(encoding="utf-8"))
            if mods:
                found[f.relative_to(root).as_posix()] = {"refs": refs, "modules": mods}
    return found


def test_the_scanner_counts_what_it_claims_to_count():
    refs, mods = scan_source("import requests\nimport requests.adapters\nfrom requests import post\nimport urllib.request, urllib.parse\n"
                             "from http import client as hc\nimport socket as s\n"
                             "def f():\n    requests.get(1); post(2); urllib.request.urlopen(3); urllib.parse.quote('x'); hc.HTTPConnection('h'); s.create_connection(1)\n")
    assert mods == ["http.client", "requests", "socket", "urllib.request"] and refs == 5       # requests, post, urllib.request, hc, s
    assert scan_source("import os\nimport urllib.parse\nx = urllib.parse.quote('a')\n") == (0, [])
    assert scan_source("m = __import__('requests')\n")[1] == ["requests"]
    assert scan_source("import importlib\nimportlib.import_module('socket')\n")[1] == ["socket"]
    assert scan_source("import requests\ntry:\n    pass\nexcept requests.RequestException:\n    pass\n") == (1, ["requests"])


def test_no_file_outside_the_baseline_uses_a_network_library():
    found = scan_tree()
    listed = set(BASELINE["callers"]) | set(BASELINE["allowed_everywhere"])
    new = sorted(set(found) - listed)
    assert not new, ("new direct network caller(s) %s: send the call through core/http_client.py (with a named trust level), or classify the file in "
                     "tests/data/network_callers_baseline.json with a class and a plan in the same PR" % new)


def test_a_listed_file_may_not_gain_references_or_modules():
    found = scan_tree()
    for path, entry in BASELINE["callers"].items():
        if path in found:
            assert found[path]["refs"] <= entry["refs"], "%s has %d references, the baseline allows %d" % (path, found[path]["refs"], entry["refs"])
            assert set(found[path]["modules"]) <= set(entry["modules"]), "%s uses a new network module: %s" % (path, sorted(set(found[path]["modules"]) - set(entry["modules"])))


def test_a_listed_file_that_shrank_or_moved_must_be_recorded():
    found = scan_tree()
    for path, entry in BASELINE["callers"].items():
        assert path in found, "%s no longer uses a network library: remove its entry from the baseline (that is how a move is recorded)" % path
        assert found[path]["refs"] == entry["refs"], "%s now has %d references: lower the baseline to that number" % (path, found[path]["refs"])
        assert found[path]["modules"] == sorted(entry["modules"]), "%s now uses %s: update the baseline" % (path, found[path]["modules"])
    for path in BASELINE["allowed_everywhere"]:
        assert path in found, "%s no longer uses a network library: remove it from allowed_everywhere" % path


def test_every_entry_has_a_known_class_and_a_plan():
    for path, entry in {**BASELINE["callers"], **BASELINE["allowed_everywhere"]}.items():
        assert entry["class"] in CLASSES, "%s: unknown class %r" % (path, entry["class"])
        assert len(entry["plan"].strip()) > 10 and (ROOT / path).is_file(), path
    for path, entry in BASELINE["callers"].items():
        assert entry["class"] != "shared-client", "%s: only the client and its adapter are shared-client" % path


def test_the_allowed_files_are_exactly_the_client_and_its_adapter():
    assert sorted(BASELINE["allowed_everywhere"]) == ["core/http_adapter.py", "core/http_client.py"]


def test_the_integrations_part_agrees_with_the_older_egress_baseline():
    older = json.loads((ROOT / "tests" / "data" / "integration_egress_baseline.json").read_text(encoding="utf-8"))
    mine = sorted(pathlib.PurePosixPath(p).name for p in BASELINE["callers"] if p.startswith("core/integrations/"))
    assert mine == sorted(older["legacy_connectors"]), "the connectors that still call requests must be the same list in both baselines"


def test_the_baseline_note_says_what_it_does_not_see():
    note = BASELINE["note"]
    assert "importlib" in note and "vendor" in note and "subprocess" in note
