#!/usr/bin/env bash
# Canonical deploy: preflight -> restore runtime state -> build -> recreate -> backup -> cleanup
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INFRA_REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
LOG_PREFIX="[deploy $(date '+%Y-%m-%d %H:%M:%S')]"
CANONICAL_COMPOSE="$INFRA_REPO_ROOT/deploy/docker-compose.yml"
if [[ -n "${COMPOSE_FILE:-}" && "$COMPOSE_FILE" != "$CANONICAL_COMPOSE" ]]; then
  echo "Use the canonical Compose file: $CANONICAL_COMPOSE" >&2
  exit 2
fi
ENV_FILE="${ENV_FILE:-${INFRA_RUNTIME_ENV_FILE:-/srv/infra/runtime/infra.deploy.env}}"
check_only=0
while (( $# )); do
  case "$1" in
    --env-file)
      if (( $# < 2 )); then echo "--env-file needs a path" >&2; exit 2; fi
      ENV_FILE="$2"
      shift 2
      ;;
    --check) check_only=1; shift ;;
    -h|--help) echo "Usage: $0 [--env-file PATH] [--check]"; exit 0 ;;
    *) echo "Unsupported argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
if [[ ! -r "$ENV_FILE" ]]; then
  echo "Runtime environment file is not readable: $ENV_FILE" >&2
  exit 2
fi
if (( ! check_only )) && [[ "$ENV_FILE" -ef "$INFRA_REPO_ROOT/deploy/.env.example" ]]; then
  echo "Example credentials may only be used with --check" >&2
  exit 2
fi
# Keep restore and backup on the same runtime environment as Compose.
export ENV_FILE INFRA_RUNTIME_ENV_FILE="$ENV_FILE" INFRA_ENV_FILE="$ENV_FILE"
compose=(docker compose --env-file "$ENV_FILE" -f "$CANONICAL_COMPOSE")

# Pipe the resolved model directly, never save or print its environment values.
"${compose[@]}" config --format json | python3 "$INFRA_REPO_ROOT/scripts/release_sources.py" verify-compose
if (( check_only )); then exit 0; fi

echo "$LOG_PREFIX Deploy starting..."

# 1. Pull state from Drive.
echo "$LOG_PREFIX Pulling state..."
bash "$SCRIPT_DIR/pull-state.sh"

# 2. Rebuild canonical stack.
echo "$LOG_PREFIX Building canonical stack..."
"${compose[@]}" build --no-cache frontend backend worker stellai orchestra

# 3. Recreate containers.
echo "$LOG_PREFIX Recreating containers..."
"${compose[@]}" up -d --remove-orphans

# 4. Health check.
echo "$LOG_PREFIX Running health checks..."
for i in $(seq 1 12); do
  STATUS=$(curl -s --max-time 5 http://127.0.0.1:8000/api/v1/health 2>/dev/null || echo "fail")
  if echo "$STATUS" | grep -q '"status":"ok"'; then
    echo "$LOG_PREFIX Backend healthy ✓"
    break
  fi
  [ $i -eq 12 ] && { echo "$LOG_PREFIX ERROR: backend did not become healthy"; exit 1; }
  echo "$LOG_PREFIX Waiting ($i/12)..."
  sleep 10
done

# 5. Immediate post-deploy backup.
echo "$LOG_PREFIX Running post-deploy backup..."
bash "$SCRIPT_DIR/backup-state.sh"

# 6. Cleanup.
echo "$LOG_PREFIX Running cleanup..."
bash "$SCRIPT_DIR/cleanup.sh"

echo "$LOG_PREFIX Deploy complete."
