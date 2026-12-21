#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export GRADIO_ANALYTICS_ENABLED=False
export MEDICAL_API_BASE_URL="${MEDICAL_API_BASE_URL:-http://127.0.0.1:8010}"
exec .venv/bin/python -m frontend.gradio_app
