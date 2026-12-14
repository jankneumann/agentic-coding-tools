"""Archetype principle injection and its size budget.

Spec delta: specs/agent-archetypes/spec.md of change
inject-citable-principle-files-into-archetype-prompts
- Archetype principle injection
- Principles block size budget
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
import yaml

from src.agents_config import (
    PROCEDURE_MODE_SENTENCES,
    get_archetype,
    get_phase_mapping,
    load_archetypes_config,
    reset_archetypes_config,
    resolve_archetype_for_phase,
)
from src.principle_pointers import (
    PRINCIPLES_BLOCK_BUDGET_CHARS,
    PRINCIPLES_BLOCK_HEADER,
    PRINCIPLES_DIR_ENV,
    principles_block,
    principles_dir,
)

_COORDINATOR = Path(__file__).resolve().parents[1]
_REAL_ARCHETYPES = _COORDINATOR / "archetypes.yaml"
_REPO_PRINCIPLES = _COORDINATOR.parent / "docs" / "principles"


@pytest.fixture(autouse=True)
def _clean_cache():
    reset_archetypes_config()
    yield
    reset_archetypes_config()


def _raw_roster() -> dict:
    return yaml.safe_load(_REAL_ARCHETYPES.read_text())


def _bar(pid: str) -> str:
    text = (_REPO_PRINCIPLES / f"{pid}.md").read_text(encoding="utf-8")
    meta = yaml.safe_load(text.split("---", 2)[1])
    return " ".join(meta["bar"].split())


def _write_principle(directory: Path, pid: str, bar: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pid}.md").write_text(
        f"---\nid: {pid}\ntitle: T\napplies_when: Always.\nbar: {bar}\n---\n\n# T\n",
        encoding="utf-8",
    )


def _roster(tmp_path: Path, principles: list[str], mode: str | None = None) -> Path:
    mode_line = f"    procedure_mode: {mode}\n" if mode else ""
    text = textwrap.dedent(
        """\
        schema_version: 5
        archetypes:
          implementer:
            write_capable: true
            model: sonnet
        {mode_line}    principles: {principles}
            system_prompt: |
              You are a focused implementer.
          runner:
            write_capable: false
            model: haiku
            system_prompt: |
              Execute and report.
        phase_mapping:
          IMPLEMENT:
            archetype: implementer
          SUBMIT_PR:
            archetype: runner
        """
    ).format(mode_line=mode_line, principles=principles)
    path = tmp_path / "archetypes.yaml"
    path.write_text(text)
    return path


# --- shipped roster ---------------------------------------------------------


def test_principles_dir_resolves_to_the_repo_files() -> None:
    assert principles_dir() == _REPO_PRINCIPLES


_SHIPPED_PHASES = sorted(yaml.safe_load(_REAL_ARCHETYPES.read_text())["phase_mapping"])


@pytest.mark.parametrize("phase", _SHIPPED_PHASES)
def test_every_shipped_phase_prompt_carries_its_principles(phase: str) -> None:
    load_archetypes_config(_REAL_ARCHETYPES)
    resolved = resolve_archetype_for_phase(phase, {})
    declared = _raw_roster()["archetypes"][resolved.archetype].get("principles", [])
    if not declared:
        assert PRINCIPLES_BLOCK_HEADER not in resolved.system_prompt
        return
    for pid in declared:
        assert f"- {pid}: {_bar(pid)}" in resolved.system_prompt, (phase, pid)
    # The block comes after the procedure sentence, at the end of the prompt.
    sentence = PROCEDURE_MODE_SENTENCES.get(get_archetype(resolved.archetype).procedure_mode)
    block_at = resolved.system_prompt.index(PRINCIPLES_BLOCK_HEADER)
    if sentence is not None:
        assert resolved.system_prompt.index(sentence) < block_at
    assert resolved.system_prompt.endswith(_bar(declared[-1]))


def test_shipped_roster_assigns_principles_to_working_archetypes() -> None:
    """The seed assignment is present, so the per-phase test above is not vacuous."""
    archetypes = _raw_roster()["archetypes"]
    assert "test-behaviour-not-wiring" in archetypes["implementer"]["principles"]
    assert "attack-the-premise" in archetypes["architect"]["principles"]
    assert "principles" not in archetypes["runner"]


def test_shipped_principles_blocks_fit_the_budget() -> None:
    """Size budget: the text principles add to any resolved prompt is bounded."""
    load_archetypes_config(_REAL_ARCHETYPES)
    for phase in get_phase_mapping():
        resolved = resolve_archetype_for_phase(phase, {})
        prompt = resolved.system_prompt
        start = prompt.find(PRINCIPLES_BLOCK_HEADER)
        added = prompt[start:] if start >= 0 else ""
        assert len(added) <= PRINCIPLES_BLOCK_BUDGET_CHARS, (phase, len(added))


def test_runner_prompt_still_ends_with_its_procedure_sentence() -> None:
    load_archetypes_config(_REAL_ARCHETYPES)
    runner = get_archetype("runner")
    assert runner is not None and runner.principles == ()
    phases = [p for p, e in get_phase_mapping().items() if e.archetype == "runner"]
    assert phases, "no phase maps to runner"
    prompt = resolve_archetype_for_phase(phases[0], {}).system_prompt
    assert prompt.endswith(PROCEDURE_MODE_SENTENCES[runner.procedure_mode])


# --- synthetic rosters ------------------------------------------------------


def test_archetype_without_principles_is_byte_identical(tmp_path: Path) -> None:
    load_archetypes_config(_roster(tmp_path, ["fix-root-causes"]))
    assert resolve_archetype_for_phase("SUBMIT_PR", {}).system_prompt == "Execute and report.\n"


def test_block_follows_procedure_sentence(tmp_path: Path) -> None:
    load_archetypes_config(_roster(tmp_path, ["fix-root-causes"], mode="verbatim"))
    prompt = resolve_archetype_for_phase("IMPLEMENT", {}).system_prompt
    expected = (
        "You are a focused implementer.\n\n"
        + PROCEDURE_MODE_SENTENCES["verbatim"]
        + "\n\n"
        + PRINCIPLES_BLOCK_HEADER
        + f"\n- fix-root-causes: {_bar('fix-root-causes')}"
    )
    assert prompt == expected


def test_unknown_principle_fails_the_load_naming_archetype_and_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as exc_info:
        load_archetypes_config(_roster(tmp_path, ["no-such-principle"]))
    message = str(exc_info.value)
    assert "'implementer'" in message
    assert "'no-such-principle'" in message


def test_over_budget_block_fails_the_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    principles = tmp_path / "principles"
    ids = [f"long-principle-{n}" for n in range(7)]
    for pid in ids:
        _write_principle(principles, pid, "x" * 190)
    monkeypatch.setenv(PRINCIPLES_DIR_ENV, str(principles))
    with pytest.raises(ValueError) as exc_info:
        load_archetypes_config(_roster(tmp_path, ids))
    message = str(exc_info.value)
    assert "'implementer'" in message
    assert str(PRINCIPLES_BLOCK_BUDGET_CHARS) in message


def test_missing_principles_dir_fails_only_when_principles_are_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(PRINCIPLES_DIR_ENV, str(tmp_path / "absent"))
    with pytest.raises(ValueError, match="no principles directory"):
        load_archetypes_config(_roster(tmp_path, ["fix-root-causes"]))
    reset_archetypes_config()
    (tmp_path / "archetypes.yaml").write_text(
        "schema_version: 5\narchetypes:\n  runner:\n    write_capable: false\n"
        "    model: haiku\n    system_prompt: Run.\n"
    )
    load_archetypes_config(tmp_path / "archetypes.yaml")
    assert get_archetype("runner").principles == ()


def test_principles_block_is_empty_for_no_principles() -> None:
    assert principles_block(()) == ""


def test_dockerfile_ships_the_principles() -> None:
    dockerfile = (_COORDINATOR / "Dockerfile").read_text()
    assert dockerfile.count("COPY docs/principles/ /app/docs/principles/") == 1
