"""Exercise the release script in a temporary tree without SSH or systemd."""

import os
import subprocess
from pathlib import Path


def test_roll_back_changed_and_unready_releases(tmp_path):
    root = tmp_path / "service"
    root.mkdir()
    script = Path(".agents/skills/server-deploy/scripts/release.sh").read_text()
    script = script.replace("/opt/verify", str(root)).replace("/var/lib/verify", str(root))
    script = script.replace("/proc/$pid/cwd", "$state/mock-cwd")
    env = dict(os.environ, PATH=f"{tmp_path}:/usr/bin:/bin")

    def run(command, expected=True):
        result = subprocess.run(
            ["bash", "-s", "--", command],
            input=script,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
        assert (result.returncode == 0) == expected, result.stderr

    def executable(path, body):
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    executable(
        tmp_path / "systemctl",
        """
if [[ $1 == start ]]; then
    dir=$(readlink -e current)
    ln -sfn "$dir" mock-cwd
    echo "123 $dir 3.1.0" > mcp.ready
fi""",
    )
    executable(tmp_path / "curl", "test ! -e current/broken")
    executable(tmp_path / "sleep", "exit 0")
    executable(tmp_path / "uv", "exit 0")

    def stage(suffix):
        path = root / ("release." + suffix)
        for directory in (
            ".agents/skills/server-deploy/scripts",
            "features",
            "verify_app",
            "tests_py",
            "tests",
            "prompts",
            ".venv/bin",
        ):
            (path / directory).mkdir(parents=True)
        for file in (
            ".agents/skills/server-deploy/scripts/release.sh",
            "pyproject.toml",
            "run-verify.sh",
            "tunnel.sh",
            "uv.lock",
            ".managed-by-verify",
        ):
            (path / file).touch()
        executable(path / ".venv/bin/python", "echo 3.1.0")
        (root / "candidate").unlink(missing_ok=True)
        (root / "candidate").symlink_to(path)
        run("test")
        return path

    old = stage("00000001")
    run("restart")
    new = stage("00000002")
    (new / "uv.lock").write_text("changed")
    run("restart", False)
    assert (root / "current").resolve() == old
    run("test")
    (new / "broken").touch()
    run("restart", False)
    assert (root / "current").resolve() == old
    (new / "broken").unlink()
    run("restart")
    assert (root / "current").resolve() == new
    run("rollback")
    assert (root / "current").resolve() == old
