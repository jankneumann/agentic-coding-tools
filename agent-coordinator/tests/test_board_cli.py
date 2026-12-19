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
