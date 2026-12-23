#!/usr/bin/env bash
# Run over SSH. Hold the deployment lock across validation and switching.
set -euo pipefail
cd /opt/verify
exec 8>.deploy.lock
flock -n 8
state=/var/lib/verify
digest() {
    find .agents/skills/server-deploy/scripts/release.sh verify_app prompts features tests_py tests pyproject.toml uv.lock run-verify.sh tunnel.sh \
        -type f ! -path '*/__pycache__/*' -print0 |
        sort -z | xargs -0 sha256sum | sha256sum
}
verified() (
    cd "$1" || exit 1
    test -s .tested && test "$(digest)" = "$(cat .tested)" &&
        uv sync --locked --extra test --check
)
ready() {
    local pid dir version
    systemctl is-active --quiet verify-tunnel &&
        test -s "$state/mcp.ready" &&
        read -r pid dir version < "$state/mcp.ready" &&
        [[ "$pid" =~ ^[0-9]+$ && "$dir" == "$1" && "$version" == "$2" ]] &&
        test "$(readlink -f "/proc/$pid/cwd")" = "$1" &&
        curl -fsS --max-time 2 http://127.0.0.1:8080/readyz >/dev/null
}
activate() {
    local target=$1 version
    version=$(cd "$target" && .venv/bin/python -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])') || return 1
    systemctl stop verify-tunnel || return 1
    ln -sfn "$target" current || return 1
    systemctl start verify-tunnel || return 1
    for _ in {1..60}; do
        if ready "$target" "$version"; then return 0; fi
        sleep 1
    done
    return 1
}
case "$1" in
 build|test)
    cd candidate
    test "$(pwd -P)" != "$(readlink -f ../current)" || exit 1
    : > .tested
    if [[ $1 == build ]]; then
        uv sync --locked --extra test
    else
        .venv/bin/python -m pytest
        .venv/bin/python tests/stdio_smoke.py
        digest > .tested
    fi
    exit ;;
 check)
    version=$(cd current && .venv/bin/python -m verify_app --version)
    ready "$(readlink -f current)" "${version#Verify }"
    exit ;;
esac
exec 9>>/opt/verify/.review.lock
chmod 644 /opt/verify/.review.lock
flock -n 9 || { echo "Review running"; exit 1; }
case "$1" in
 busy) echo idle; exit ;;
 reboot) systemctl reboot; exit ;;
 rollback) next=previous ;;
 restart) next=candidate ;;
 *) exit 2 ;;
esac
release=$(readlink -e "$next")
old=$(readlink -e current || true)
verified "$release" || { echo "Release is untested or changed"; exit 1; }
if ! activate "$release"; then
    echo "Activation failed" >&2
    if [[ -n "$old" && "$old" != "$release" ]]; then
        activate "$old" || { echo "Rollback failed" >&2; exit 2; }
        echo "Previous release restored" >&2
    else
        systemctl stop verify-tunnel
    fi
    exit 1
fi
if [[ -n "$old" && "$old" != "$release" ]]; then ln -sfn "$old" previous; fi
flock -u 9
# Only clean managed releases after a successful switch. Keep all named targets.
for path in /opt/verify/release.????????; do
    [[ -d "$path" && ! -L "$path" && -f "$path/.managed-by-verify" ]] || continue
    if [[ "$path" -ef current || "$path" -ef previous || "$path" -ef candidate ]]; then continue; fi
    find "$path" -xdev -depth -delete
done
