# Platform support: what is tested, and what is not

Last verified: 2026-12-23. This page lists, for the DevOps libraries (`ragleap-observability`, `ragleap-ops`, `ragleap-app-chart`, `ragleap-terraform`, `ragleap-ansible`, `ragleap-trace`), what a CI run has actually proven on which platform, and what has not been tried. A claim without a run behind it is marked "not tested". Gaps are tracked as issues with the label [`not-yet-tested`](https://github.com/ragleap/ragleap-core/labels/not-yet-tested).

Status words: **tested** (a CI run proves it, named below), **partly** (tested, with a stated limit), **not tested** (no run; it may still work).

## 1. Installing the libraries on Linux distributions

The `Distro smoke` workflow (`.github/workflows/distro-smoke.yml`) runs every Thursday and on demand. In one container per distribution it installs the distribution's Python, creates a virtual environment, installs the six libraries from PyPI, imports them, and checks that the installed version, `__version__` and the newest PyPI release agree. Run 48516630225 (2026-12-10) passed on all 11 images. A deliberately broken run (48507658084, asks for a version that does not exist) failed on all 11, so the check can fail.

| Distribution (image) | Python used | Status |
|---|---|---|
| Ubuntu 22.04 | 3.10 | tested |
| Ubuntu 24.04 | 3.12 | tested |
| Debian 12 | 3.11 | tested |
| Debian 13 | 3.13 | tested |
| Kali Linux (rolling) | 3.14 | tested |
| Parrot Security 7.5 | 3.13 | tested |
| Fedora 45 | 3.15 | tested |
| Rocky Linux 9 | 3.12 (installed on top, default is 3.9) | tested |
| AlmaLinux 9 | 3.12 (installed on top, default is 3.9) | tested |
| Amazon Linux 2023 | 3.13 (installed on top, default is 3.9) | tested |
| Arch Linux | 3.14 | tested |
| Ubuntu Server | same Ubuntu packages as above | not run separately |
| Linux Mint, Lubuntu | Ubuntu-based | not run separately |
| Red Hat Enterprise Linux | Rocky and AlmaLinux are the RHEL-compatible stand-ins | not tested on RHEL itself |
| Puppy Linux | none | not tested, not planned |

What this proves: the packages install and import. What it does not prove: systemd, firewalls, or the Ansible roles on those distributions (section 2).

Two things developers should know, both seen in these runs:

- The libraries need Python 3.10 or newer. Rocky Linux 9, AlmaLinux 9 and Amazon Linux 2023 ship Python 3.9, so install a newer one first (for example `dnf install python3.12`).
- Ubuntu 24.04, Debian 12 and 13, Kali, Parrot and Arch refuse a plain `pip install` outside a virtual environment (PEP 668). Use `python3 -m venv .venv` and install into it, or use `pipx`.

## 2. Ansible roles (`ragleap-ansible`)

| Host | Status |
|---|---|
| Ubuntu 22.04, Ubuntu 24.04, Debian 12 and Debian 13 in containers (`ansible-container-test`) | tested in containers: roles run twice, second run changes nothing; no systemd, sshd reload or firewall enforcement |
| Ubuntu 22.04 and 24.04, GitHub-hosted runners (`ansible-vm-test`, `ansible-vm-firewall-test`) | tested on real hosts; the CPU architecture was not recorded |
| Debian 12 and 13, Ubuntu 24.04 on real hosts | not tested: needs a VM; the container tests above do not prove systemd, an sshd reload or firewall enforcement |
| Ubuntu derivatives (Mint, Lubuntu, Kali, Parrot) | not tested; the roles use `apt` and `ufw`, so they may work |
| RHEL family (RHEL, Rocky, AlmaLinux, Fedora, Amazon Linux) | not supported: the roles use `apt` and `ufw`, there are no `dnf` or `firewalld` tasks |
| Arch Linux | not supported: no `pacman` tasks |
| Puppy Linux | not a target |

A container cannot run systemd, sshd or a firewall, so those parts can only be proven on a real host or VM. Real hosts other than GitHub-hosted Ubuntu runners have not been tried.

## 3. Kubernetes

| What | Status |
|---|---|
| Chart install, chart upgrade and the neo4j backup cronjob on kind with Kubernetes v1.35.8, v1.36.4 and v1.37.0 (single node, node images pinned by digest) | tested (`chart-install-test`, `chart-upgrade-test`, `ops-neo4j-backup-test`) |
| PostgreSQL backup with NetworkPolicy enforced, and restore into a fresh database; neo4j restore into a fresh instance (single node) | tested (`ops-pg-backup-test`, `ops-neo4j-backup-test`) |
| A release installed with Helm 3 and upgraded with Helm 4, and the reverse (single node, Kubernetes v1.37.0) | tested (`chart-upgrade-test`) |
| Ingress with TLS | tested with Traefik (`ingress-tls-test`, weekly and on chart changes): both charts on kind with Kubernetes v1.35.8, a private test CA and echo backends instead of the app. `ragleap-app-chart` blocks the controller unless `ingress.controllerNamespace` is set (0.3.3). Other controllers, Let's Encrypt and an upgrade from 0.6.4 are not tested |
| Velero backup, disaster and restore on kind and k3d, weekly | tested (`velero-test`): kind, and k3s in Docker (k3d) on v1.35.12, v1.36.8, v1.37.3 and v1.37.4, each with static and with default storage (runs 50654369381, 50654406254, 50654482938, 50654445597); the weekly drill uses v1.37.4. Single node, one Velero version (v1.19.0), no systemd k3s install |
| Kubernetes 1.34 and older | no longer tested (1.34 reached end of life on 2026-10-27) |
| Managed Kubernetes (EKS, GKE, AKS), OpenShift, other distributions | not tested |
| More than one node, several zones, autoscaling | not tested |
| k3s installed on a real VM | not tested (the Ansible roles do not install k3s yet) |

## 4. Python versions

| What | Status |
|---|---|
| Unit tests of the six libraries on Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15 | tested (`package-tests` for five libraries, `ragleap-trace-test` for `ragleap-trace`) |
| Installing and importing on 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15 (section 1) | tested |

## 5. Other platforms and CI systems

| What | Status |
|---|---|
| Windows and macOS (the six DevOps libraries listed above) | Tested: installation, import and unit tests passed on `windows-latest` and `macos-latest` with Python 3.10 and 3.15 in [run 51476908637](https://github.com/ragleap/ragleap-core/actions/runs/51476908637). Informative workflow, not a release gate. |
| Windows and macOS (`ragleap-physical`, separate from the six libraries) | One informative CI run (not repeated), [run 49081308370](https://github.com/ragleap/ragleap-core/actions/runs/49081308370): Windows with Python 3.11 and 3.13; macOS with 3.10 and 3.13. |
| arm64 (Apple silicon, AWS Graviton) | not tested |
| CI on GitHub Actions | used for everything above |
| Example pipelines for Jenkins and GitLab CI | planned, not started |

The `ragleap-physical` jobs are informational, not release gates. In the linked run the package install and test steps passed in all four jobs (Windows: 1111 passed, 26 skipped, 1 expected failure and 1 unexpected pass; macOS: 1119 passed, 19 skipped and 1 expected failure). The unexpected pass on Windows is a console test that is allowed to fail on hosted Windows: it fails in some runs and passed in this one (see issue #1336 and the limitation text in the package changelog). This does not verify the other libraries, the full application, or general arm64 support.

## How to help

Pick a "not tested" row, run it on your system, and report the result in the matching `not-yet-tested` issue. A passing or failing report is equally useful. This page is updated only from CI runs or reproducible reports.
