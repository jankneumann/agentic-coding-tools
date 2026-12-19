"""``coordination-cli agents [--watch]`` (design D13)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from src import board_cli
from src.coordination_cli import main


def _session(handle: str, **extra: Any) -> dict[str, Any]:
    return {
        "session_id": f"id-{handle}",
        "handle": handle,
        "agent_id": "claude-local",
        "agent_type": "claude_code",
        "phase": "IMPLEMENT",
        "tasks_done": 4,
        "tasks_total": 12,
        "state": "working",
        "needs_human": False,
        "queued_messages": 0,
        "last_report_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
        **extra,
    }


PAYLOAD = {
    "generated_at": datetime.now(UTC).isoformat(),
    "projects": [
        {
            "project": "o/r",
            "efforts": [
                {
                    "change_id": "add-x",
                    "sessions": [_session("claude-1"), _session("codex-1", phase="PLAN")],
                },
                {"change_id": None, "sessions": [_session("claude-2", state="stale")]},
            ],
        }
    ],
}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COORDINATION_API_URL", "http://coord.test")
    monkeypatch.setenv("COORDINATION_API_KEY", "secret")


def _stub_get(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_get(url: str, **kwargs: Any) -> httpx.Response:
        calls.append({"url": url, **kwargs})
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(board_cli.httpx, "get", fake_get)
    return calls


def test_one_row_per_session(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _stub_get(monkeypatch, PAYLOAD)

    assert main(["agents"]) == 0

    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.strip()]
    rows = [ln for ln in lines if any(h in ln for h in ("claude-1", "codex-1", "claude-2"))]
    assert len(rows) == 3
    first = next(r for r in rows if "claude-1" in r)
    for part in ("o/r", "add-x", "IMPLEMENT", "4/12", "5m"):
        assert part in first
    assert "stale" in next(r for r in rows if "claude-2" in r)
    assert calls[0]["url"] == "http://coord.test/status/agents"
    assert calls[0]["headers"]["X-API-Key"] == "secret"


def test_session_without_change_shows_dash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_get(monkeypatch, PAYLOAD)

    main(["agents"])

    row = next(ln for ln in capsys.readouterr().out.splitlines() if "claude-2" in ln)
    assert "-" in row.split("claude-2", 1)[1]


def test_watch_redraws_until_interrupted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _stub_get(monkeypatch, PAYLOAD)
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(board_cli.time, "sleep", fake_sleep)

    assert main(["agents", "--watch", "--interval", "3"]) == 0

    assert len(calls) == 2
    assert sleeps == [3, 3]
    assert capsys.readouterr().out.count("claude-1") == 2


def test_unreachable_coordinator_is_one_line_and_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(board_cli.httpx, "get", boom)

    assert main(["agents"]) != 0

    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert "coord.test" in err[0]


def test_rejected_key_is_one_line_and_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def deny(url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(401, request=httpx.Request("GET", url))

    monkeypatch.setattr(board_cli.httpx, "get", deny)

    assert main(["agents"]) != 0

    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_missing_url_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("COORDINATION_API_URL")

    assert main(["agents"]) != 0

    assert "COORDINATION_API_URL" in capsys.readouterr().err


# ------------------------------------------------------------- msg and board-key

import hashlib  # noqa: E402
import os  # noqa: E402
import stat  # noqa: E402
from pathlib import Path  # noqa: E402


@pytest.fixture
def key_file(tmp_path: Path) -> Path:
    path = tmp_path / "board-key"
    path.write_text("jans-board-key\n")
    path.chmod(0o600)
    return path


@pytest.fixture
def requests_seen(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def fake(method: str, url: str, **kwargs: Any) -> httpx.Response:
        seen.append({"method": method, "url": url, **kwargs})
        if url.endswith("/messages/inbox"):
            payload: dict[str, Any] = {
                "deliveries": [
                    {
                        "message_id": "m1",
                        "kind": "note",
                        "sender_handle": "alpha",
                        "body": "hello jan",
                        "created_at": "2026-01-01T00:00:00+00:00",
                    }
                ],
                "remaining": 0,
            }
        else:
            payload = {"message": {"id": "m2", "deliveries": []}, "duplicate": False}
        return httpx.Response(200, json=payload, request=httpx.Request(method, url))

    monkeypatch.setattr(board_cli.httpx, "request", fake)
    return seen


def test_msg_send_posts_as_the_person_with_the_board_key(
    key_file: Path, requests_seen: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["msg", "send", "@alpha stop now", "--board-key-file", str(key_file)])

    assert code == 0
    call = requests_seen[0]
    assert (call["method"], call["url"]) == ("POST", "http://coord.test/messages")
    assert call["headers"]["X-Board-Key"] == "jans-board-key"
    assert call["headers"]["X-API-Key"] == "secret"
    assert call["json"]["body"] == "@alpha stop now"
    assert call["json"]["source"] == "cli"
    assert len(call["json"]["request_id"]) >= 8
    assert "jans-board-key" not in capsys.readouterr().out


def test_msg_reply_sets_reply_to(key_file: Path, requests_seen: list[dict[str, Any]]) -> None:
    assert main(["msg", "reply", "m1", "thanks", "--board-key-file", str(key_file)]) == 0
    assert requests_seen[0]["json"]["reply_to"] == "m1"
    assert requests_seen[0]["json"]["body"] == "thanks"


def test_msg_inbox_lists_queued_messages(
    key_file: Path, requests_seen: list[dict[str, Any]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["msg", "inbox", "--board-key-file", str(key_file)]) == 0
    out = capsys.readouterr().out
    assert "alpha" in out and "hello jan" in out and "m1" in out
    assert requests_seen[0]["method"] == "GET"


def test_the_key_file_can_come_from_an_env_var_naming_a_path(
    monkeypatch: pytest.MonkeyPatch, key_file: Path, requests_seen: list[dict[str, Any]]
) -> None:
    monkeypatch.setenv("COORDINATION_BOARD_KEY_FILE", str(key_file))
    assert main(["msg", "send", "hi"]) == 0
    assert requests_seen[0]["headers"]["X-Board-Key"] == "jans-board-key"


def test_the_key_file_defaults_to_the_config_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, requests_seen: list[dict[str, Any]]
) -> None:
    monkeypatch.delenv("COORDINATION_BOARD_KEY_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    default = tmp_path / ".config" / "coordination-cli" / "board-key"
    default.parent.mkdir(parents=True)
    default.write_text("from-default\n")
    default.chmod(0o600)
    assert main(["msg", "send", "hi"]) == 0
    assert requests_seen[0]["headers"]["X-Board-Key"] == "from-default"


def test_the_key_value_is_never_taken_from_an_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    requests_seen: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("COORDINATION_BOARD_KEY_FILE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("COORDINATION_BOARD_KEY", "from-env")
    assert main(["msg", "send", "hi"]) != 0
    assert requests_seen == []
    assert "from-env" not in capsys.readouterr().err


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o660])
def test_a_group_or_other_readable_key_file_is_refused(
    key_file: Path,
    requests_seen: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
    mode: int,
) -> None:
    key_file.chmod(mode)
    assert main(["msg", "send", "hi", "--board-key-file", str(key_file)]) != 0
    assert requests_seen == []
    err = capsys.readouterr().err
    assert "chmod 600" in err and "jans-board-key" not in err


def test_an_empty_key_file_is_refused(
    key_file: Path, requests_seen: list[dict[str, Any]]
) -> None:
    key_file.write_text("\n")
    assert main(["msg", "send", "hi", "--board-key-file", str(key_file)]) != 0
    assert requests_seen == []


def test_a_rejected_board_key_is_one_line(
    monkeypatch: pytest.MonkeyPatch, key_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def deny(method: str, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            403, json={"error": "invalid_board_key"}, request=httpx.Request(method, url)
        )

    monkeypatch.setattr(board_cli.httpx, "request", deny)
    assert main(["msg", "send", "hi", "--board-key-file", str(key_file)]) != 0
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "invalid_board_key" in err[0]


def test_unknown_recipient_shows_suggestions(
    monkeypatch: pytest.MonkeyPatch, key_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(method: str, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            422,
            json={"error": "unknown_recipient", "unknown": ["alpah"], "suggestions": ["alpha"]},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(board_cli.httpx, "request", refuse)
    assert main(["msg", "send", "@alpah hi", "--board-key-file", str(key_file)]) != 0
    err = capsys.readouterr().err
    assert "alpah" in err and "alpha" in err


def test_board_key_new_prints_the_key_once_and_its_hash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(board_cli, "_declared_humans", lambda: ["jan"])
    assert main(["board-key", "new", "--human", "jan"]) == 0
    out = capsys.readouterr().out
    key = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("board key: "))
    digest = hashlib.sha256(key.encode()).hexdigest()
    assert out.count(key) == 1
    assert out.count(digest) >= 1
    assert "COORDINATION_BOARD_KEYS" in out and '"jan"' in out


def test_board_key_new_refuses_an_undeclared_person(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(board_cli, "_declared_humans", lambda: ["jan"])
    assert main(["board-key", "new", "--human", "mallory"]) != 0
    captured = capsys.readouterr()
    assert "mallory" in captured.err and captured.out == ""


def test_board_key_new_needs_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(board_cli, "_declared_humans", lambda: ["jan"])
    monkeypatch.setattr(board_cli.httpx, "request", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr(board_cli.httpx, "get", lambda *a, **k: pytest.fail("network"))
    assert main(["board-key", "new", "--human", "jan"]) == 0


def test_key_file_mode_check_uses_real_permissions(key_file: Path) -> None:
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
