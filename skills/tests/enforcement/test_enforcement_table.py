"""The AGENTS.md rule table is generated from the registry; drift fails."""

from __future__ import annotations

import copy

import pytest


def test_render_is_deterministic_and_lists_every_rule(er, registry):
    table = er.render_table(registry)
    assert table == er.render_table(copy.deepcopy(registry))
    for rule in er.rules_of(registry):
        assert f"[{rule['id']}]({rule['source']})" in table
    assert er.RENDER_COMMAND in table


def test_docs_rows_render_without_enforcer_or_commit(er, registry):
    docs_row = next(r for r in er.rules_of(registry) if r["level"] == "docs")
    row = next(ln for ln in er.render_table(registry).splitlines() if f"[{docs_row['id']}]" in ln)
    assert row.endswith("| docs | — | — |")


def test_agents_md_table_matches_the_registry(er, registry, repo_root):
    agents = (repo_root / er.AGENTS_REL).read_text(encoding="utf-8")
    assert er.table_drift(agents, registry) == []


def test_editing_the_registry_without_rerendering_is_drift(er, registry, repo_root):
    """Self-test: the drift check detects a registry change the table lacks."""
    agents = (repo_root / er.AGENTS_REL).read_text(encoding="utf-8")
    edited = copy.deepcopy(registry)
    edited["rules"][0]["level"] = "lint"
    drift = er.table_drift(agents, edited)
    assert len(drift) == 1
    assert er.RENDER_COMMAND in drift[0]


def test_hand_editing_the_table_is_drift(er, registry, repo_root):
    agents = (repo_root / er.AGENTS_REL).read_text(encoding="utf-8")
    tampered = agents.replace("| test |", "| lint |", 1)
    assert tampered != agents
    assert er.table_drift(tampered, registry)


def test_missing_markers_are_reported(er, registry):
    assert er.table_drift("# no table here\n", registry) == [
        f"{er.AGENTS_REL}: missing {er.BEGIN_MARKER} / {er.END_MARKER} markers"
    ]
    with pytest.raises(er.RegistryError):
        er.apply_table("# no table here\n", "x")


def test_apply_table_round_trips_and_keeps_surrounding_text(er, registry):
    text = f"intro\n\n{er.BEGIN_MARKER}\nstale\n{er.END_MARKER}\n\noutro\n"
    applied = er.apply_table(text, er.render_table(registry))
    assert applied.startswith("intro\n\n") and applied.endswith("\n\noutro\n")
    assert "stale" not in applied
    assert er.table_drift(applied, registry) == []
    assert er.apply_table(applied, er.render_table(registry)) == applied


def test_render_cli_check_and_write(er, repo_root, tmp_path, capsys):
    (tmp_path / "docs" / "enforcement").mkdir(parents=True)
    (tmp_path / er.REGISTRY_REL).write_text(
        (repo_root / er.REGISTRY_REL).read_text(encoding="utf-8")
    )
    (tmp_path / er.AGENTS_REL).write_text(f"# A\n\n{er.BEGIN_MARKER}\n{er.END_MARKER}\n")
    assert er.main(["--root", str(tmp_path), "render", "--check"]) == 1
    assert er.RENDER_COMMAND in capsys.readouterr().out
    assert er.main(["--root", str(tmp_path), "render", "--write"]) == 0
    assert er.main(["--root", str(tmp_path), "render", "--check"]) == 0
