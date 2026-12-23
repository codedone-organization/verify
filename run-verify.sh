#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ -f verify.env ]]; then set -a; source ./verify.env; set +a; fi
unset OPENAI_ADMIN_KEY LANGCHAIN_TRACING_V2 LANGSMITH_TRACING LANGCHAIN_TRACING CONTROL_PLANE_API_KEY CONTROL_PLANE_TUNNEL_ID
exec .venv/bin/python -m verify_app "$@"
