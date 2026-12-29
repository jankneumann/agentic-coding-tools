"""Check the registration commands without changing any client or starting a server."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def run(tmp_path, *cmd):
    for name in ("claude", "codex"):
        client = tmp_path / name
        client.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$0.args"\n')
        client.chmod(0o700)
    result = subprocess.run(
        cmd,
        cwd=ROOT,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "POSTGRES_DSN": "postgresql://sample:dummy-value@localhost/example",
        },
        text=True,
        capture_output=True,
    )
    assert "dummy-value" not in result.stdout + result.stderr
    return result


def test_make_registers_cross_repo_launcher_without_echoing_dsn(tmp_path):
    run(tmp_path, "make", "-C", "agent-coordinator", "mcp-setup").check_returncode()
    launcher = str(ROOT / "agent-coordinator/run_mcp.py")
    claude = json.loads((tmp_path / "claude.args").read_text().splitlines()[-1])
    assert claude["args"] == [launcher]
    assert "dummy-value" in claude["env"]["POSTGRES_DSN"]
    assert (tmp_path / "codex.args").read_text().splitlines()[-1] == launcher


def test_profile_requires_a_target_and_checks_cloud_before_replacement(tmp_path):
    for args in (["local"], ["cloud", "all"], ["cloud", "unknown"]):
        assert run(tmp_path, "bash", "scripts/mcp-profile.sh", "switch", *args).returncode
    assert not (tmp_path / "claude.args").exists()
    run(tmp_path, "bash", "scripts/mcp-profile.sh", "switch", "local", "coord").check_returncode()
    calls = (tmp_path / "claude.args").read_text()
    assert "coordination" in calls
    assert "newsletter-aggregator" not in calls
