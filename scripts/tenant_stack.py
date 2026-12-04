#!/usr/bin/env python3
"""Model A of docs/multi-tenant.md: one deployment per tenant. This script PREPARES a tenant and PRINTS the commands. It never runs
Docker, git or anything else, and it never prints a secret.

    python3 scripts/tenant_stack.py create acme [--root DIR] [--repo URL] [--ref TAG]
    python3 scripts/tenant_stack.py list [--root DIR]
    python3 scripts/tenant_stack.py commands acme [--root DIR] [--repo URL] [--ref TAG]

A tenant is its own checkout with its own .env, started under its own compose project name (-p ragleap-NAME). That gives it its own
containers, network and volumes, and its own ./grants folder (the compose file mounts that path relative to the checkout). The script
only chooses the six host ports (one block of ten per tenant, from 20000, skipping ports that are in use) and makes the secrets the
stack needs, and writes them to ROOT/NAME/tenant.env (mode 0600). The owner adds the model provider key to the checkout's .env himself.

Not run against Docker by the author. Starting, upgrading, backing up and removing a tenant are the operator's commands.
"""
import argparse
import json
import os
import pathlib
import re
import secrets
import socket
import sys

DEFAULT_ROOT = "~/ragleap-tenants"
DEFAULT_REPO = "https://github.com/ragleap/ragleap-core.git"
BASE_PORT = 20000
BLOCK = 10
MAX_PORT = 65000
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_RESERVED = frozenset({"all", "any", "global", "system", "public", "admin", "root", "null", "none"})
# Port variable -> offset in the tenant's block. Each name is one the compose file reads (tests/test_tenant_stack.py checks that).
PORT_VARS = (("APP_PORT", 0), ("DB_PORT", 1), ("VOICE_PORT", 2), ("NEO4J_HTTP_PORT", 3), ("NEO4J_BOLT_PORT", 4), ("REDIS_PORT", 5))


class StackError(Exception):
    """A message that is safe to show: fixed text, never a secret and never an operating-system error text."""


def valid_name(name) -> bool:
    return isinstance(name, str) and bool(_ID.match(name)) and not name.endswith("-") and name not in _RESERVED


def _root(root) -> pathlib.Path:
    return pathlib.Path(root).expanduser()


def _port_free(port) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _load(root):
    path = root / "registry.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StackError("The tenant registry is damaged. Fix or remove registry.json and try again.")
    if not isinstance(data, dict) or not all(isinstance(v, dict) and isinstance(v.get("block"), int) for v in data.values()):
        raise StackError("The tenant registry is damaged. Fix or remove registry.json and try again.")
    return data


def _save(root, data):
    tmp = root / "registry.json.tmp"
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, root / "registry.json")


def _ports(block):
    base = BASE_PORT + block * BLOCK
    return {var: base + off for var, off in PORT_VARS}


def _next_block(used):
    block = 0
    while BASE_PORT + block * BLOCK + BLOCK <= MAX_PORT:
        if block not in used and all(_port_free(p) for p in _ports(block).values()):
            return block
        block += 1
    raise StackError("No free block of ports is left.")


def _env_text(name, ports):
    lines = ["# Made by scripts/tenant_stack.py for tenant %s. Keep this file private; do not commit it." % name,
             "COMPOSE_PROJECT_NAME=ragleap-%s" % name, "APP_BIND=127.0.0.1"]
    lines += ["%s=%d" % (var, ports[var]) for var, _ in PORT_VARS]
    lines += ["POSTGRES_PASSWORD=" + secrets.token_hex(24),       # letters and digits only: it goes into a URL
              "NEO4J_PASSWORD=" + secrets.token_hex(24),
              "VOICE_WS_TOKEN=" + secrets.token_urlsafe(32),
              "RAGLEAP_API_KEY=" + secrets.token_urlsafe(32)]
    return "\n".join(lines) + "\n"


def create(name, root=DEFAULT_ROOT):
    if not valid_name(name):
        raise StackError("A tenant name is 1 to 63 lower-case letters, digits or dashes, starting with a letter or digit.")
    root = _root(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = _load(root)
    if name in data or (root / name).exists():
        raise StackError("That tenant already exists. Nothing was changed.")
    block = _next_block({v["block"] for v in data.values()})
    ports = _ports(block)
    folder = root / name
    folder.mkdir(mode=0o700)
    fd = os.open(str(folder / "tenant.env"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(_env_text(name, ports))
    data[name] = {"block": block, "ports": ports}
    _save(root, data)
    return {"name": name, "folder": str(folder), "env_file": str(folder / "tenant.env"), "ports": ports}


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def commands(name, root=DEFAULT_ROOT, repo=DEFAULT_REPO, ref="main"):
    if not valid_name(name):
        raise StackError("A tenant name is 1 to 63 lower-case letters, digits or dashes, starting with a letter or digit.")
    root = _root(root)
    if name not in _load(root):
        raise StackError("That tenant is not in the registry. Create it first.")
    app = root / name / "app"
    p = "-p ragleap-%s" % name
    return [
        "# 1. Get the code for this tenant (its own checkout, so its own ./grants and its own .env):",
        "git clone --branch %s %s %s" % (_q(ref), _q(repo), _q(app)),
        "# 2. Put the tenant settings in place, then add the model provider key yourself (type it into the file; do not paste it into a chat):",
        "cp %s %s && chmod 600 %s" % (_q(root / name / "tenant.env"), _q(app / ".env"), _q(app / ".env")),
        "# 3. Start it (needs more than 3 GB of free disk):",
        "cd %s && docker compose %s up -d --build" % (_q(app), p),
        "# Check it:  curl -s http://127.0.0.1:<APP_PORT>/health   (APP_PORT is in tenant.env)",
        "# Back up its database:",
        "cd %s && docker compose %s exec -T db pg_dump -U ragleap ragleap_core | gzip > %s" % (_q(app), p, _q(root / name / "backup.sql.gz")),
        "# Upgrade it:  cd %s && git fetch && git checkout <tag> && docker compose %s up -d --build" % (_q(app), p),
        "# Stop it:     cd %s && docker compose %s down" % (_q(app), p),
        "# REMOVE it for good (deletes ALL its data and volumes; take a backup first):",
        "#   cd %s && docker compose %s down -v" % (_q(app), p),
    ]


def listing(root=DEFAULT_ROOT):
    data = _load(_root(root))
    return [{"name": n, "ports": data[n]["ports"]} for n in sorted(data)]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Prepare one deployment per tenant. Prints commands; runs nothing.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("create", "commands"):
        s = sub.add_parser(cmd)
        s.add_argument("name")
        s.add_argument("--root", default=DEFAULT_ROOT)
        s.add_argument("--repo", default=DEFAULT_REPO)
        s.add_argument("--ref", default="main")
    s = sub.add_parser("list")
    s.add_argument("--root", default=DEFAULT_ROOT)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "create":
            r = create(a.name, a.root)
            print("Tenant %s prepared." % r["name"])
            print("Settings file (secrets inside, mode 0600): %s" % r["env_file"])
            print("Ports: " + ", ".join("%s=%d" % (k, v) for k, v in r["ports"].items()))
            print("\nNothing was started. The commands to run:\n")
            print("\n".join(commands(a.name, a.root, a.repo, a.ref)))
        elif a.cmd == "commands":
            print("\n".join(commands(a.name, a.root, a.repo, a.ref)))
        else:
            rows = listing(a.root)
            print("\n".join("%s  %s" % (r["name"], " ".join("%s=%d" % kv for kv in r["ports"].items())) for r in rows) or "No tenants yet.")
    except StackError as e:
        print("Error: " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
