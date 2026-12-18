#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if (( $# == 0 )); then
  echo "Usage: $0 --env-file PATH [--check]" >&2
  exit 2
fi
# Deployment and preflight both resolve deploy/docker-compose.yml in one place.
exec bash "$ROOT/ops/scripts/deploy.sh" "$@"
