"""Exercise the real preflight and scale-down shell bodies with inert tools."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

MANIFEST = (
    Path(__file__).resolve().parents[1]
    / "packages/ragleap-ops/k8s/neo4j-backup-cronjob.yaml"
)


def _pod_spec():
    cronjob = next(
        doc for doc in yaml.safe_load_all(MANIFEST.read_text())
        if doc["kind"] == "CronJob"
    )
    return cronjob["spec"]["jobTemplate"]["spec"]["template"]["spec"]


class TestNeo4jBackupPreflight(unittest.TestCase):
    def test_guard_precedes_scale_down_and_uses_dump_pvc(self):
        pod = _pod_spec()
        preflight, scale_down, *_ = pod["initContainers"]
        self.assertEqual(preflight["name"], "backup-space-preflight")
        self.assertNotIn("restartPolicy", preflight)
        self.assertEqual(scale_down["name"], "scale-down")
        dump = next(c for c in pod["containers"] if c["name"] == "dump")
        mount = next(m for m in dump["volumeMounts"] if m["mountPath"] == "/backups")
        self.assertEqual(preflight["volumeMounts"], [dict(mount, readOnly=True)])
        volume = next(v for v in pod["volumes"] if v["name"] == mount["name"])
        self.assertEqual(volume["persistentVolumeClaim"]["claimName"], "ragleap-backup-data")

    @unittest.skipUnless(shutil.which("sh"), "requires a POSIX shell")
    def test_inert_init_sequence(self):
        pod = _pod_spec()
        preflight, scale_down, *_ = pod["initContainers"]
        self.assertEqual(preflight["name"], "backup-space-preflight")
        self.assertEqual(scale_down["name"], "scale-down")
        cases = [
            # available, df status, configured floor, expected outcome/error
            ("1024", "0", None, None),
            ("1023", "0", None, "Not enough free disk space"),
            ("2048", "0", "", None),
            ("3000", "0", "3000", None),
            ("2999", "0", "3000", "Not enough free disk space"),
            ("2048", "0", "0", "must be a positive integer"),
            ("2048", "0", "-1", "must be a positive integer"),
            ("2048", "0", "abc", "must be a positive integer"),
            ("2048", "0", "999999999999999999999", "must be a positive integer"),
            ("broken", "0", "1024", "Cannot measure free disk space"),
            ("", "0", "1024", "Cannot measure free disk space"),
            ("2048", "1", "1024", "Cannot measure free disk space"),
            ("999999999999999999999", "0", "1024", "Not enough free disk space"),
        ]
        for available, df_status, minimum, error in cases:
            with self.subTest(available=available, status=df_status, minimum=minimum):
                with tempfile.TemporaryDirectory() as directory:
                    tmp = Path(directory)
                    commands = {
                        "df": """[ "$LC_ALL" = "C" ] && [ "$*" = "-Pk /backups" ] || exit 42
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\n'
if [ -n "$AVAILABLE" ]; then
  printf '/dev/test 4096 2048 %s 50%% /backups\\n' "$AVAILABLE"
fi
exit "$DF_STATUS"
""",
                        "kubectl": 'printf "%s\\n" "$*" >> "$MARKER"\n',
                    }
                    for name, body in commands.items():
                        path = tmp / name
                        path.write_text("#!/bin/sh\n" + body)
                        path.chmod(0o755)
                    marker = tmp / "kubectl-called"
                    env = {
                        **os.environ,
                        "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                        "AVAILABLE": available,
                        "DF_STATUS": df_status,
                        "MARKER": str(marker),
                    }
                    env.pop("BACKUP_MIN_FREE_KIB", None)
                    if minimum is not None:
                        env["BACKUP_MIN_FREE_KIB"] = minimum
                    result = subprocess.run(
                        preflight["command"], env=env, text=True,
                        capture_output=True, check=False,
                    )
                    # Kubernetes only starts the next init container on success.
                    if result.returncode == 0:
                        subprocess.run(scale_down["command"], env=env, check=True)
                    if error is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(
                            marker.read_text().splitlines(),
                            ["scale deployment ragleap-neo4j --replicas=0",
                             "wait --for=delete pod -l app=ragleap-neo4j --timeout=120s"],
                        )
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(error, result.stderr)
                        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
