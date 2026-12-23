#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
target=${DEPLOY_HOST:-root@mcp.verifychat.cloud}
ssh_cmd=(ssh -o StrictHostKeyChecking=yes -o ForwardAgent=no -o ControlPath=~/.ssh/verify-%C)
remote() { "${ssh_cmd[@]}" "$target" "$@"; }
case "${1:-status}" in
 open) "${ssh_cmd[@]}" -MNf "$target" ;;
 close) "${ssh_cmd[@]}" -O exit "$target" ;;
 status) remote 'systemctl is-active verify-tunnel && curl -fsS localhost:8080/readyz' ;;
 autostart) remote 'systemctl is-enabled verify-tunnel && systemctl is-active verify-tunnel' ;;
 logs) remote 'tail -50 /var/log/verify/verify.log' ;;
 upload)
    tar --exclude=__pycache__ -czf - verify_app tests_py tests/stdio_smoke.py tests/test_release.py .agents/skills/server-deploy/scripts/release.sh features prompts pyproject.toml uv.lock run-verify.sh tunnel.sh README.md |
      remote 'set -eu
        cd /opt/verify
        exec 8>.deploy.lock
        flock -n 8
        dir=$(mktemp -d /opt/verify/release.XXXXXXXX)
        tar -xzf - --no-same-owner -C "$dir"
        chmod 755 "$dir"
        touch "$dir/.managed-by-verify"
        ln -s ../verify.env "$dir/verify.env"
        ln -s ../tunnel.env "$dir/tunnel.env"
        ln -sfn "$dir" candidate'
    ;;
 build|test|busy|restart|rollback|reboot|check)
    remote bash -s -- "$1" < .agents/skills/server-deploy/scripts/release.sh
    ;;
 *) echo "Unknown deployment command" >&2; exit 2 ;;
esac
