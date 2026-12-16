"""Run the exact CronJob shell body with fake df and pg_dump commands."""
import os
from pathlib import Path
import subprocess
import textwrap

import pytest

MANIFEST = (
    Path(__file__).resolve().parents[1]
    / "packages/ragleap-ops/k8s/db-backup-cronjob.yaml"
)


@pytest.mark.parametrize(
    ("available", "df_status", "minimum", "dump_status", "expected"),
    [
        ("1024", "0", "1024", "0", "Backup written"),
        ("1023", "0", "1024", "0", "Not enough free disk space"),
        ("2048", "0", "3000", "0", "Not enough free disk space"),
        ("broken", "0", "1024", "0", "Cannot measure free disk space"),
        ("2048", "1", "1024", "0", "Cannot measure free disk space"),
        ("2048", "0", "0", "0", "must be a positive integer"),
        ("2048", "0", "1024", "1", ""),
    ],
)
def test_backup_preflight(tmp_path, available, df_status, minimum, dump_status, expected):
    commands = MANIFEST.read_text().split("                - |\n", 1)[1]
    commands = textwrap.dedent(commands.split("              envFrom:", 1)[0])
    commands = commands.replace("/backups", str(tmp_path / "backups"))
    (tmp_path / "backups").mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()
    stubs = {
        "df": (
            "printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n"
            "/dev/test 2048 1024 %s 50%% /backups\\n' \"$AVAILABLE\"\n"
            'exit "$DF_STATUS"\n'
        ),
        "pg_dump": (
            'touch "$MARKER"\n'
            "printf 'test SQL\\n'\n"
            'exit "$DUMP_STATUS"\n'
        ),
    }
    for name, body in stubs.items():
        stub = tools / name
        stub.write_text("#!/bin/sh\n" + body)
        stub.chmod(0o755)
    marker = tmp_path / "dump-called"
    result = subprocess.run(
        ["sh", "-c", commands],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "AVAILABLE": available,
            "DF_STATUS": df_status,
            "MARKER": str(marker),
            "DUMP_STATUS": dump_status,
            "BACKUP_MIN_FREE_KIB": minimum,
            "POSTGRES_USER": "test",
            "POSTGRES_DB": "test",
        },
    )
    success = expected == "Backup written"
    assert (result.returncode == 0) == success
    assert expected in result.stdout + result.stderr
    assert marker.exists() == (success or dump_status == "1")
    files = list((tmp_path / "backups").iterdir())
    if success:
        assert len(files) == 1 and files[0].name.endswith(".sql")
        assert files[0].read_text() == "test SQL\n"
    else:
        assert files == []
