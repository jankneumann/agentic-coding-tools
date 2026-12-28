"""Session-log principle citations: an id must exist, and (given the transcript) be read."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

LOG = """\
# Session Log: example-change

---

## Phase: Plan (2026-12-14)

**Agent**: claude_code | **Session**: N/A

### Decisions
1. **Keep one CLI** `architectural: agent-archetypes` `principle: {first}` — one entry point
2. **Drop the cache** — nothing reads it

---

## Phase: Implementation (2026-12-14)

### Decisions
1. **Census before third fix** `principle: {second}` — two fixes shared a premise
"""


def _log(tmp_path: Path, first: str, second: str = "attack-the-premise") -> Path:
    path = tmp_path / "session-log.md"
    path.write_text(LOG.format(first=first, second=second), encoding="utf-8")
    return path


def _transcript(tmp_path: Path, events: list[dict]) -> Path:
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return path


def _claude_read(pid: str) -> dict:
    return {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "name": "Read",
                    "input": {"file_path": f"/repo/docs/principles/{pid}.md"},
                }
            ]
        },
    }


def _codex_read(pid: str) -> dict:
    return {
        "type": "response_item",
        "payload": {
            "type": "function_call",
            "name": "shell",
            "arguments": json.dumps({"command": ["cat", f"docs/principles/{pid}.md"]}),
        },
    }


def _cite(pf, repo_root: Path, *args: str) -> int:
    return pf.main(["--root", str(repo_root), "citations", *args])


def test_parse_citations_reads_phase_decision_and_id(pf, tmp_path):
    text = _log(tmp_path, "build-the-lever").read_text(encoding="utf-8")
    cites = pf.parse_citations(text)
    assert [(c.phase, c.decision, c.principle) for c in cites] == [
        ("Plan", "Keep one CLI", "build-the-lever"),
        ("Implementation", "Census before third fix", "attack-the-premise"),
    ]


def test_unknown_principle_id_fails(pf, repo_root, tmp_path, capsys):
    log = _log(tmp_path, "no-such-principle")
    assert _cite(pf, repo_root, str(log)) == 1
    out = capsys.readouterr().out
    assert "cites unknown principle 'no-such-principle'" in out
    assert "decision 'Keep one CLI'" in out


def test_known_principles_pass_and_say_read_check_not_run(pf, repo_root, tmp_path, capsys):
    log = _log(tmp_path, "build-the-lever")
    assert _cite(pf, repo_root, str(log)) == 0
    out = capsys.readouterr().out
    assert "OK 2 citations" in out
    assert "read-in-session check not evaluated" in out


def test_phase_filter_scopes_the_check(pf, repo_root, tmp_path):
    log = _log(tmp_path, "build-the-lever", second="no-such-principle")
    assert _cite(pf, repo_root, str(log), "--phase", "Plan") == 0
    assert _cite(pf, repo_root, str(log), "--phase", "Implementation") == 1


def test_cited_but_never_read_fails_with_transcript(pf, repo_root, tmp_path, capsys):
    log = _log(tmp_path, "build-the-lever")
    transcript = _transcript(tmp_path, [_claude_read("attack-the-premise")])
    assert _cite(pf, repo_root, str(log), "--transcript", str(transcript)) == 1
    out = capsys.readouterr().out
    assert "cites 'build-the-lever' but the session never read" in out
    assert out.count("FAIL") == 1  # attack-the-premise was read, so only one failure


@pytest.mark.parametrize("reader", [_claude_read, _codex_read])
def test_cited_and_read_passes(pf, repo_root, tmp_path, reader):
    log = _log(tmp_path, "build-the-lever")
    transcript = _transcript(tmp_path, [reader("build-the-lever"), reader("attack-the-premise")])
    assert _cite(pf, repo_root, str(log), "--transcript", str(transcript)) == 0


def test_injected_bar_text_in_a_prompt_is_not_a_read(pf, repo_root, tmp_path):
    """The archetype prompt names the path, but only a tool call counts as reading it."""
    log = _log(tmp_path, "build-the-lever")
    prompt = {
        "type": "user",
        "message": {"content": "read docs/principles/build-the-lever.md before citing it"},
    }
    transcript = _transcript(tmp_path, [prompt, _claude_read("attack-the-premise")])
    assert _cite(pf, repo_root, str(log), "--transcript", str(transcript)) == 1


def test_non_string_type_fields_do_not_break_the_scan(pf, repo_root, tmp_path):
    """Real transcripts carry JSON schemas whose `type` is a list or an object."""
    log = _log(tmp_path, "build-the-lever")
    schema_event = {
        "type": "system",
        "tools": [{"input_schema": {"type": {"anyOf": ["string"]}}}, {"type": ["a", "b"]}],
    }
    transcript = _transcript(
        tmp_path, [schema_event, _claude_read("build-the-lever"), _claude_read("attack-the-premise")]
    )
    assert _cite(pf, repo_root, str(log), "--transcript", str(transcript)) == 0


def test_usage_errors(pf, repo_root, tmp_path):
    assert _cite(pf, repo_root) == 2
    assert _cite(pf, repo_root, "--all", str(_log(tmp_path, "build-the-lever"))) == 2
    assert _cite(pf, repo_root, str(tmp_path / "missing.md")) == 2


def test_every_session_log_in_the_repo_cites_only_existing_principles(pf, repo_root):
    assert _cite(pf, repo_root, "--all") == 0
