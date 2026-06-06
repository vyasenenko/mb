#!/usr/bin/env bash
# Smoke check: health endpoint and pickup API routes (Phase 01).
set -euo pipefail

BASE="${1:-http://localhost:8000}"

echo "GET ${BASE}/health"
health_code="$(curl -sS -o /tmp/pickup_health_body.txt -w '%{http_code}' "${BASE}/health")"
echo "  → HTTP ${health_code}"
head -c 200 /tmp/pickup_health_body.txt
echo ""

echo "GET ${BASE}/openapi.json (pickup routes)"
paths="$(curl -sS "${BASE}/openapi.json" | python3 -c "
import json, sys
data = json.load(sys.stdin)
for path in sorted(data.get('paths', {})):
    if '/api/v1' in path or path == '/health':
        print(path)
")"
echo "${paths}" | sed 's/^/  • /'

if ! echo "${paths}" | grep -q '/api/v1/pickup-requests'; then
  echo ""
  echo "ERROR: pickup API routes not found in OpenAPI."
  exit 1
fi

legacy="$(curl -sS "${BASE}/openapi.json" | python3 -c "
import json, sys
data = json.load(sys.stdin)
legacy = [p for p in data.get('paths', {}) if any(x in p for x in ('chat', 'conversation', 'upload'))]
print('\n'.join(legacy))
")"
if [ -n "${legacy}" ]; then
  echo ""
  echo "WARNING: legacy AI-agent routes still registered:"
  echo "${legacy}" | sed 's/^/  • /'
fi

echo ""
echo "OK: pickup platform API surface looks healthy."
