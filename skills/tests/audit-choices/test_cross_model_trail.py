"""Cross-family auditor independence, resolvable evidence pointers, and the
decision-trail vs transcript comparison for audit-choices.

Change: audit-decision-trails-cross-model-against-the-transcript.
Every transcript and roster here is synthetic.
"""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "skills" / "audit-choices" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(REPO_ROOT / "skills"))

import auditor_selection  # noqa: E402
import run_audit  # noqa: E402
from shared import archetype_roster  # noqa: E402

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)

FIXTURE_ROSTER = """
    model_aliases:
      claude_code:
        premium: {model: claude-fixture-premium, thinking: high}
      codex:
        premium: {model: gpt-fixture-premium, thinking: medium}
      antigravity:
        premium: gemini-fixture-premium
      local:
        premium: qwen-fixture-local
    archetypes:
      reviewer:
        write_capable: false
        model: premium
"""

SESSION_LOG = """\
# Session Log: my-change

---

## Phase: Implementation (2026-11-30)

**Agent**: fixture | **Session**: N/A

### Decisions
1. **Retry budget of three per request** — conservative default for flaky upstreams.

### Context
Implemented the client.
"""


def _git(repo_root, *args):
    return subprocess.run(
        ["git", "-C", str(repo_root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture()
def roster(tmp_path):
    path = tmp_path / "archetypes.yaml"
    path.write_text(textwrap.dedent(FIXTURE_ROSTER).lstrip())
    archetype_roster.clear_archetypes_raw_cache()
    yield path
    archetype_roster.clear_archetypes_raw_cache()


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "a@b.c")
    _git(root, "config", "user.name", "Test")
    change_dir = root / "openspec" / "changes" / "my-change"
    change_dir.mkdir(parents=True)
    (change_dir / "proposal.md").write_text("# Proposal\n\nDo the thing.\n")
    (change_dir / "session-log.md").write_text(SESSION_LOG)
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")
    base = _git(root, "rev-parse", "HEAD")
    target = root / "skills" / "example" / "client.py"
    target.parent.mkdir(parents=True)
    target.write_text("RETRIES = 3\n\n\ndef call():\n    return RETRIES\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "implement the client")
    head = _git(root, "rev-parse", "HEAD")
    return {"root": root, "change_dir": change_dir, "base": base, "head": head}


def _candidate(head, *, choice="Retry budget of three per request", evidence=None):
    entry = {
        "choice": choice,
        "scenario": "WHEN an upstream call times out THEN the client retries up to 3 times.",
        "gap": "The design left retry policy unspecified.",
        "reach": "Future callers inherit a 3-retry default.",
        "verdict": "sound",
        "verdict_rationale": "Matches conservative defaults used elsewhere.",
        "confidence": "medium",
        "provenance": {"commits": [head], "files": ["skills/example/client.py"]},
    }
    if evidence is not None:
        entry["evidence"] = evidence
    return entry


def _run(repo, roster, **kwargs):
    kwargs.setdefault("candidates", [_candidate(repo["head"])])
    return run_audit.run_audit(
        repo_root=repo["root"],
        change_id="my-change",
        base_sha=repo["base"],
        head_sha=repo["head"],
        run_id="run-001",
        now=NOW,
        git_sha=repo["head"],
        archetypes_path=roster,
        **kwargs,
    )


def _ledger(repo):
    doc = json.loads((repo["change_dir"] / "choices.json").read_text())
    md = (repo["change_dir"] / "choices.md").read_text()
    return doc, md


CROSS = {"vendor": "codex", "archetype": "reviewer", "dispatch_mode": "subagent"}
AUTHOR = {"vendor": "claude_code"}


# ── Outcome 1: a same-family audit is refused or recorded as degraded ─────


class TestIndependence:
    def test_same_vendor_audit_is_refused_and_writes_nothing(self, repo, roster):
        result = _run(repo, roster, author=AUTHOR, auditor={"vendor": "claude_code", "archetype": "reviewer"})
        assert result.ok is False
        assert result.refused is True
        assert result.independence == "refused"
        assert "not independent" in result.error
        assert not (repo["change_dir"] / "choices.json").exists()
        assert not (repo["change_dir"] / "choices.md").exists()

    def test_same_family_on_another_vendor_is_refused(self, repo, roster):
        result = _run(repo, roster, author={"vendor": "gemini"}, auditor={"vendor": "antigravity"})
        assert result.refused is True

    def test_same_family_dispatched_with_a_reason_is_still_refused(self, repo, roster):
        auditor = {"vendor": "claude_code", "dispatch_mode": "subagent", "degraded_reason": "x"}
        assert _run(repo, roster, author=AUTHOR, auditor=auditor).refused is True

    def test_inline_fallback_with_reason_is_recorded_as_degraded(self, repo, roster):
        auditor = {
            "vendor": "claude_code",
            "archetype": "reviewer",
            "dispatch_mode": "inline-fallback",
            "degraded_reason": "only one vendor reachable in this harness",
        }
        result = _run(repo, roster, author=AUTHOR, auditor=auditor)
        assert result.ok is True and result.refused is False
        doc, md = _ledger(repo)
        assert doc["auditor"]["independence"] == "degraded"
        assert doc["auditor"]["degraded_reason"] == "only one vendor reachable in this harness"
        assert "degraded" in md and "only one vendor reachable in this harness" in md

    def test_missing_auditor_identity_is_unverified_not_independent(self, repo, roster):
        result = _run(repo, roster)
        assert result.ok is True
        doc, _ = _ledger(repo)
        assert doc["auditor"]["independence"] == "unverified"
        assert doc["auditor"]["degraded_reason"]

    def test_unknown_author_is_unverified(self, repo, roster):
        assert _run(repo, roster, auditor=CROSS).ok is True
        doc, _ = _ledger(repo)
        assert doc["auditor"]["independence"] == "unverified"
        assert "author identity not supplied" in doc["auditor"]["degraded_reason"]

    def test_cross_family_records_model_from_roster_tier(self, repo, roster):
        assert _run(repo, roster, author=AUTHOR, auditor=CROSS).ok is True
        doc, _ = _ledger(repo)
        auditor = doc["auditor"]
        assert auditor["independence"] == "cross-family"
        assert auditor["model"] == "gpt-fixture-premium"
        assert auditor["tier"] == "premium"
        assert auditor["family"] == "openai"
        assert auditor["author_family"] == "anthropic"

    def test_cli_exits_zero_on_refusal(self, repo, tmp_path, capsys, monkeypatch):
        candidates = tmp_path / "candidates.json"
        candidates.write_text(json.dumps([_candidate(repo["head"])]))
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "run_audit.py",
                "--repo-root", str(repo["root"]),
                "--change-id", "my-change",
                "--base-sha", repo["base"],
                "--head-sha", repo["head"],
                "--candidates", str(candidates),
                "--run-id", "run-cli",
                "--author-vendor", "claude_code",
                "--auditor-vendor", "claude_code",
            ],
        )
        assert run_audit._cli() == 0
        assert "audit-choices: WARNING" in capsys.readouterr().err
        assert not (repo["change_dir"] / "choices.json").exists()


# ── Outcome 2: evidence must be a resolvable pointer ─────────────────────


class TestEvidencePointers:
    @pytest.mark.parametrize(
        "evidence",
        [
            ["the agent said so in chat"],
            ["commit:" + "0" * 40],  # well-formed but not in the audited range
            ["file:skills/example/client.py:99"],  # past the end of the file
            ["file:skills/example/missing.py:1"],
            ["transcript:evt-does-not-exist"],
            [],
        ],
    )
    def test_unresolvable_evidence_drops_the_entry(self, repo, roster, evidence):
        result = _run(repo, roster, candidates=[_candidate(repo["head"], evidence=evidence)])
        assert result.ok is True
        assert result.kept_count == 0 and result.dropped_count == 1
        doc, _ = _ledger(repo)
        assert doc["entries"] == []

    def test_resolvable_evidence_is_kept_and_rendered(self, repo, roster):
        evidence = [f"commit:{repo['head']}", "file:skills/example/client.py:1"]
        result = _run(repo, roster, candidates=[_candidate(repo["head"], evidence=evidence)])
        assert result.kept_count == 1
        doc, md = _ledger(repo)
        assert doc["entries"][0]["evidence"] == evidence
        assert "file:skills/example/client.py:1" in md

    def test_transcript_pointer_resolves_against_supplied_transcript(self, repo, roster, tmp_path):
        path = _normalized_transcript(tmp_path)
        candidate = _candidate(repo["head"], evidence=["transcript:evt-2"])
        result = _run(repo, roster, candidates=[candidate], transcript_path=path)
        assert result.kept_count == 1


# ── Outcome 3: a decision in the transcript but not the trail is reported ─


def _normalized_transcript(tmp_path: Path) -> Path:
    events = [
        {
            "event_id": "evt-1",
            "session_id": "sess-fixture",
            "harness": "claude_code_cli",
            "role": "user",
            "content": [{"type": "text", "text": "Please add retries to the client."}],
        },
        {
            "event_id": "evt-2",
            "session_id": "sess-fixture",
            "harness": "claude_code_cli",
            "role": "assistant",
            "content": [
                {
                    "type": "text",
                    "text": "I'll use a retry budget of three per request. "
                    "Decision: cache upstream tokens in a process-local dictionary keyed by tenant.",
                }
            ],
        },
    ]
    path = tmp_path / "transcript.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    return path


class TestTrailComparison:
    def test_decision_absent_from_session_log_is_missing_from_trail(self, repo, roster, tmp_path):
        result = _run(repo, roster, author=AUTHOR, auditor=CROSS, transcript_path=_normalized_transcript(tmp_path))
        assert result.ok is True
        missing = [f for f in result.trail_findings if f["kind"] == "missing-from-trail"]
        assert len(missing) == 1
        assert "process-local dictionary" in missing[0]["decision"]
        assert missing[0]["evidence"] == ["transcript:evt-2"]
        # The recorded retry decision matched the trail, so it is not reported.
        assert not any("retry" in f["decision"].lower() for f in missing)

        doc, md = _ledger(repo)
        assert doc["trail_findings"] == result.trail_findings
        assert doc["transcript"]["session_id"] == "sess-fixture"
        assert doc["transcript"]["event_count"] == 2
        assert "missing-from-trail" in md and "transcript:evt-2" in md

    def test_trail_decision_absent_from_transcript_is_reported(self, repo, roster, tmp_path):
        path = tmp_path / "t.jsonl"
        path.write_text(
            json.dumps(
                {"event_id": "e1", "role": "assistant", "content": [{"type": "text", "text": "Done."}]}
            )
            + "\n"
        )
        result = _run(repo, roster, transcript_path=path)
        reverse = [f for f in result.trail_findings if f["kind"] == "missing-from-transcript"]
        assert [f["session_log_ref"] for f in reverse] == ["my-change#D1"]

    def test_author_is_inferred_from_transcript_harness(self, repo, roster, tmp_path):
        result = _run(
            repo, roster, auditor={"vendor": "claude_code"}, transcript_path=_normalized_transcript(tmp_path)
        )
        assert result.refused is True

    def test_raw_claude_code_session_through_adapter(self, repo, roster, tmp_path):
        base_dir = tmp_path / "projects"
        (base_dir / "fixture-project").mkdir(parents=True)
        lines = [
            {"type": "summary", "version": "1.0"},
            {
                "type": "human",
                "uuid": "raw-1",
                "timestamp": "2026-11-30T10:00:00Z",
                "message": {"content": "Add retries please."},
            },
            {
                "type": "assistant",
                "uuid": "raw-2",
                "timestamp": "2026-11-30T10:00:05Z",
                "message": {
                    "content": [
                        {"type": "text", "text": "Decided to store webhook payloads in a dead-letter queue."}
                    ]
                },
            },
        ]
        (base_dir / "fixture-project" / "sess-raw.jsonl").write_text(
            "\n".join(json.dumps(line) for line in lines) + "\n"
        )
        result = _run(
            repo,
            roster,
            auditor=CROSS,
            transcript_harness="claude_code_cli",
            transcript_session="sess-raw",
            transcript_base_dir=str(base_dir),
        )
        assert result.ok is True
        doc, _ = _ledger(repo)
        assert doc["auditor"]["author_vendor"] == "claude_code"
        assert doc["auditor"]["independence"] == "cross-family"
        missing = [f for f in result.trail_findings if f["kind"] == "missing-from-trail"]
        assert missing and missing[0]["evidence"] == ["transcript:raw-2"]

    def test_unreadable_transcript_is_an_error_not_a_silent_skip(self, repo, roster, tmp_path):
        result = _run(repo, roster, transcript_path=tmp_path / "absent.jsonl")
        assert result.ok is False and result.error.startswith("transcript:")
        assert not (repo["change_dir"] / "choices.json").exists()

    def test_missing_raw_session_is_an_error_not_an_empty_transcript(self, repo, roster, tmp_path):
        # Adapters log and return no events for an unknown session; treating
        # that as an empty transcript would report every recorded decision as
        # missing-from-transcript and overwrite a valid earlier ledger.
        base_dir = tmp_path / "projects"
        (base_dir / "fixture-project").mkdir(parents=True)
        result = _run(
            repo,
            roster,
            auditor=CROSS,
            transcript_harness="claude_code_cli",
            transcript_session="no-such-session",
            transcript_base_dir=str(base_dir),
        )
        assert result.ok is False and result.error.startswith("transcript:")
        assert not (repo["change_dir"] / "choices.json").exists()

    def test_empty_author_record_still_infers_author_from_transcript(self, repo, roster, tmp_path):
        # The CLI passes {"vendor": None, "model": None} when no author flag is
        # given; that record is truthy but says nothing.
        result = _run(
            repo,
            roster,
            author={"vendor": None, "model": None},
            auditor={"vendor": "claude_code"},
            transcript_path=_normalized_transcript(tmp_path),
        )
        assert result.refused is True

    def test_cli_without_author_flags_infers_author_from_transcript(
        self, repo, roster, tmp_path, capsys, monkeypatch
    ):
        candidates = tmp_path / "candidates.json"
        candidates.write_text(json.dumps([_candidate(repo["head"])]))
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "run_audit.py",
                "--repo-root", str(repo["root"]),
                "--change-id", "my-change",
                "--base-sha", repo["base"],
                "--head-sha", repo["head"],
                "--candidates", str(candidates),
                "--run-id", "run-cli",
                "--auditor-vendor", "claude_code",
                "--transcript", str(_normalized_transcript(tmp_path)),
            ],
        )
        assert run_audit._cli() == 0
        assert not (repo["change_dir"] / "choices.json").exists()

    def test_secrets_in_transcript_decisions_are_redacted(self, tmp_path):
        import transcript_trail

        path = tmp_path / "s.jsonl"
        secret = "ghp_" + "a" * 36
        path.write_text(
            json.dumps(
                {
                    "event_id": "s1",
                    "role": "assistant",
                    "content": [{"type": "text", "text": f"Decided to rotate the token {secret} weekly."}],
                }
            )
            + "\n"
        )
        decisions = transcript_trail.extract_decisions(transcript_trail.load_normalized_jsonl(path))
        assert decisions and secret not in decisions[0]["text"]


# ── Outcome 4: the rendered ledger ends with an Attention section ────────


class TestAttention:
    def test_ledger_ends_with_attention_naming_reviewer_model(self, repo, roster):
        low = dict(_candidate(repo["head"], choice="Swallow timeout errors silently"), confidence="low")
        low["verdict"] = "unsound"
        _run(repo, roster, author=AUTHOR, auditor=CROSS, candidates=[_candidate(repo["head"]), low])
        _, md = _ledger(repo)
        sections = [line for line in md.splitlines() if line.startswith("## ")]
        assert sections[-1] == "## Attention"
        attention = md.split("## Attention", 1)[1]
        assert "gpt-fixture-premium" in attention
        assert "Read these first" in attention
        assert "Swallow timeout errors silently" in attention

    def test_attention_present_with_no_entries(self, repo, roster):
        _run(repo, roster, candidates=[])
        _, md = _ledger(repo)
        assert [line for line in md.splitlines() if line.startswith("## ")][-1] == "## Attention"
        attention = md.split("## Attention", 1)[1]
        assert "unverified" in attention
        assert "Nothing flagged" in attention


# ── auditor_selection: pick a cross-family auditor from the roster ───────


class TestAuditorSelection:
    def test_selects_cross_family_vendor_from_roster(self, roster):
        pick = auditor_selection.select_auditor(author_vendor="claude_code", archetypes_path=roster)
        assert pick["status"] == "cross-family"
        assert pick["vendor"] == "codex"
        assert pick["model"] == "gpt-fixture-premium"
        assert pick["family"] == "openai"

    def test_codex_author_gets_a_non_openai_auditor(self, roster):
        pick = auditor_selection.select_auditor(author_vendor="codex", archetypes_path=roster)
        assert pick["status"] == "cross-family" and pick["family"] != "openai"

    def test_only_same_family_available_is_degraded_with_reason(self, roster):
        pick = auditor_selection.select_auditor(
            author_vendor="claude_code", available=["claude_code"], archetypes_path=roster
        )
        assert pick["status"] == "degraded"
        assert pick["dispatch_mode"] == "inline-fallback"
        assert pick["degraded_reason"]

    def test_unknown_author_family_is_degraded(self, roster):
        pick = auditor_selection.select_auditor(author_vendor="pi", archetypes_path=roster)
        assert pick["status"] == "degraded"
        assert pick["degraded_reason"]
