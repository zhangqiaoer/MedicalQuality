#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec .venv/bin/python -m uvicorn clinical_qc.api:app --host "${API_HOST:-127.0.0.1}" --port "${API_PORT:-8010}"
