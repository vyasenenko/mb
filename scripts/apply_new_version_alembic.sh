#!/usr/bin/env bash
# Apply Alembic migrations: local docker compose (default) or kubectl pod (k8s).
set -euo pipefail

MODE="${1:-local}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ "${MODE}" = "local" ]; then
  echo "Running alembic upgrade head (docker compose)..."
  docker compose -f "${ROOT}/docker-compose.yaml" run --rm backend sh -c \
    'alembic current; alembic upgrade head; alembic current'
  exit 0
fi

if [ "${MODE}" = "k8s" ]; then
  NS="${K8S_NAMESPACE:-pickup-platform}"
  POD="$(kubectl -n "${NS}" get pods -l app=backend -o jsonpath='{.items[0].metadata.name}')"
  echo "Using pod=${POD} namespace=${NS}"
  kubectl -n "${NS}" exec "${POD}" -- sh -c \
    'alembic current; alembic upgrade head; alembic current'
  exit 0
fi

echo "Usage: $0 [local|k8s]"
exit 2
