#!/usr/bin/env bash
# Runs the roles twice inside a throwaway container (default ubuntu:22.04; set IMAGE to ubuntu:24.04, debian:12 or debian:13 for the others).
# Never touches the host. Usage: bash tests/container_test.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="${IMAGE:-ubuntu:22.04}"
docker run --rm -v "$HERE":/pkg:ro "$IMAGE" bash /pkg/tests/inside_container.sh
