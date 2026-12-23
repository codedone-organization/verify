#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if ! command -v tunnel-client >/dev/null 2>&1; then echo 'Install official tunnel-client first (see README.md)' >&2; exit 1; fi
if [[ ! -f tunnel.env ]]; then echo 'Missing tunnel.env; copy tunnel.env.example' >&2; exit 1; fi
unset ANTHROPIC_API_KEY OPENAI_API_KEY DEEPSEEK_API_KEY GEMINI_API_KEY OPENAI_ADMIN_KEY
set -a
source ./tunnel.env
set +a
: "${CONTROL_PLANE_API_KEY:?Set CONTROL_PLANE_API_KEY in tunnel.env}"
: "${CONTROL_PLANE_TUNNEL_ID:?Set CONTROL_PLANE_TUNNEL_ID in tunnel.env}"
if [[ ! -x .venv/bin/python || ! -f verify.env ]]; then echo 'Complete installation and verify.env first' >&2; exit 1; fi
if [[ ! "$PWD" =~ ^[a-zA-Z0-9_./-]+$ ]]; then echo 'Move Verify to a path without spaces or shell-special characters, e.g. ~/verify-tunnel' >&2; exit 1; fi
command_path="$PWD/run-verify.sh"
if [[ "$PWD" == /opt/verify/* ]]; then command_path=/opt/verify/current/run-verify.sh; fi
case "${1:-run}" in
  init) exec tunnel-client init --sample sample_mcp_stdio_local --profile verify --tunnel-id "$CONTROL_PLANE_TUNNEL_ID" --mcp-command "$command_path" ;;
  doctor) exec tunnel-client doctor --profile verify --explain ;;
  run) export MCP_STDIO_FAILURE_POLICY=exit; exec tunnel-client run --profile verify --health.listen-addr 127.0.0.1:8080 ;;
  *) echo 'Usage: ./tunnel.sh {init|doctor|run}' >&2; exit 2 ;;
esac
