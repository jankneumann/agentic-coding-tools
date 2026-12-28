"""The AGENTS.md principle index is generated, current, and its links resolve."""

from __future__ import annotations

import re


def test_repo_index_is_current(pf, repo_root):
    agents = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
    assert pf.index_drift(agents, pf.load_principles(repo_root)) == []


def test_repo_index_links_every_principle_and_resolves(pf, repo_root):
    agents = (repo_root / "AGENTS.md").read_text(encoding="utf-8")
    start = agents.index(pf.BEGIN_MARKER)
    end = agents.index(pf.END_MARKER)
    links = re.findall(r"\]\(([^)]+)\)", agents[start:end])
    assert {link.rsplit("/", 1)[-1][:-3] for link in links} == pf.principle_ids(repo_root)
    for link in links:
        assert (repo_root / link).is_file(), link
    assert "(docs/principles/README.md)" in agents


def test_adding_a_principle_makes_the_index_drift(pf, fake_root, write_principle):
    write_principle(fake_root, "first-principle")
    assert pf.main(["--root", str(fake_root), "render", "--write"]) == 0
    assert pf.main(["--root", str(fake_root), "render", "--check"]) == 0
    write_principle(fake_root, "second-principle")
    assert pf.main(["--root", str(fake_root), "render", "--check"]) == 1


def test_write_is_idempotent_and_leaves_the_rest_alone(pf, fake_root, write_principle):
    write_principle(fake_root, "first-principle")
    pf.main(["--root", str(fake_root), "render", "--write"])
    once = (fake_root / "AGENTS.md").read_text(encoding="utf-8")
    pf.main(["--root", str(fake_root), "render", "--write"])
    assert (fake_root / "AGENTS.md").read_text(encoding="utf-8") == once
    assert once.startswith("# Guide\n\nPrinciples: ")
    assert "[first-principle](docs/principles/first-principle.md)" in once


def test_missing_markers_is_reported(pf, fake_root, write_principle):
    (fake_root / "AGENTS.md").write_text("# Guide\n", encoding="utf-8")
    write_principle(fake_root, "first-principle")
    assert pf.main(["--root", str(fake_root), "render", "--check"]) == 1
    assert pf.main(["--root", str(fake_root), "render", "--write"]) == 2
