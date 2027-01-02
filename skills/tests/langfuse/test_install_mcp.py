"""Exercise the installer with no network, user configuration or real keys."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2]
INSTALLER = SKILLS / "langfuse/scripts/install-mcp.sh"
pytestmark = pytest.mark.skipif(not shutil.which("jq"), reason="installer requires jq")


def install(repo, *flags, check=True):
    for name in ("codex", "grok"):
        cli = repo / name
        cli.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$0.args"\n')
        cli.chmod(0o700)
    result = subprocess.run(
        ["bash", str(INSTALLER), "--repo-root", str(repo), *flags],
        cwd=repo,
        env={
            "PATH": f"{repo}:{os.environ['PATH']}",
            "HOME": str(repo),
            "LANGFUSE_SECRET_KEY": "mock-sensitive-value",
            "LANGFUSE_BASIC_AUTH": "mock-sensitive-value",
        },
        capture_output=True,
        text=True,
        check=check,
    )
    assert "mock-sensitive-value" not in result.stdout + result.stderr
    for path in repo.rglob("*"):
        if path.is_file():
            assert "mock-sensitive-value" not in path.read_text(), path
    return result


def test_default_is_project_only_and_matches_template(tmp_path):
    target = tmp_path / ".mcp.json"
    other = {"command": "other"}
    target.write_text(json.dumps({"mcpServers": {"other": other}}))
    install(tmp_path)
    first = target.read_bytes()
    install(tmp_path)
    assert first == target.read_bytes()
    assert not list(tmp_path.glob("*.args"))
    servers = json.loads(first)["mcpServers"]
    assert servers.pop("other") == other
    for template in (SKILLS.parent / ".mcp.json", SKILLS / "langfuse/.mcp/mcp.json"):
        assert servers == json.loads(template.read_text())["mcpServers"]
    assert servers["langfuse"]["headers"] == {"Authorization": "Bearer ${LANGFUSE_SECRET_KEY}"}


def test_explicit_clients_use_environment_and_selected_region(tmp_path):
    install(tmp_path, "--codex", "--grok", "--host", "us")
    url = "https://us.cloud.langfuse.com/api/public/mcp"
    assert (tmp_path / "codex.args").read_text().splitlines() == [
        "mcp",
        "add",
        "langfuse",
        "--url",
        url,
        "--bearer-token-env-var",
        "LANGFUSE_SECRET_KEY",
    ]
    assert (tmp_path / "grok.args").read_text().splitlines() == [
        "mcp",
        "add",
        "--scope",
        "user",
        "--transport",
        "http",
        "langfuse",
        url,
        "--header",
        "Authorization: Bearer ${LANGFUSE_SECRET_KEY}",
    ]


def test_legacy_skips_and_prompt_denies_are_idempotent(tmp_path):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_text('{"permissions":{"deny":["Edit"]}}')
    for _ in range(2):
        install(tmp_path, "--no-grok", "--lock-read-only")
    assert (tmp_path / "codex.args").exists()
    assert not (tmp_path / "grok.args").exists()
    denies = json.loads(settings.read_text())["permissions"]["deny"]
    assert len(denies) == 4 and "Edit" in denies


def test_missing_settings_does_not_claim_read_only(tmp_path):
    result = install(tmp_path, "--claude-only", "--lock-read-only", check=False)
    assert result.returncode != 0
    assert not (tmp_path / ".mcp.json").exists()


@pytest.mark.parametrize("original", ["", "{}", "{"])
def test_malformed_config_or_conflicting_flags_leave_original_in_place(tmp_path, original):
    target = tmp_path / ".mcp.json"
    target.write_text(original)
    flags = ("--codex", "--claude-only") if original == "{}" else ()
    assert install(tmp_path, *flags, check=False).returncode
    assert target.read_text() == original
    assert not list(tmp_path.glob("*.args"))
