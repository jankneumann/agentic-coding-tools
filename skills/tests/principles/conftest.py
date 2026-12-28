"""Shared fixtures for the principle-file tests.

``scripts/principle_files.py`` lives in the repository's root ``scripts/``
directory, which also holds packages whose names would shadow others if it went
on ``sys.path``, so it is loaded by file path (as ``tests/enforcement`` does).
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = REPO_ROOT / "scripts" / "principle_files.py"

GOOD_PRINCIPLE = """\
---
id: {pid}
title: Example principle
applies_when: You change the example subsystem.
bar: The diff contains a test that fails when the example behaviour is removed.
{extra}---

# Example principle
"""


def load_principle_files():
    name = "principle_files"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


@pytest.fixture(scope="session")
def pf():
    return load_principle_files()


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def fake_root(tmp_path: Path) -> Path:
    """A minimal repo: the real rule registry, an empty principles dir, AGENTS.md markers."""
    (tmp_path / "docs" / "enforcement").mkdir(parents=True)
    shutil.copy(
        REPO_ROOT / "docs" / "enforcement" / "rules.yaml",
        tmp_path / "docs" / "enforcement" / "rules.yaml",
    )
    (tmp_path / "docs" / "principles").mkdir(parents=True)
    (tmp_path / "AGENTS.md").write_text(
        "# Guide\n\nPrinciples: <!-- GENERATED: begin principles-index -->"
        "<!-- GENERATED: end principles-index -->\n",
        encoding="utf-8",
    )
    return tmp_path


def _write_principle(root: Path, pid: str, text: str | None = None, extra: str = "") -> Path:
    path = root / "docs" / "principles" / f"{pid}.md"
    body = text if text is not None else GOOD_PRINCIPLE.format(pid=pid, extra=extra)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture(scope="session")
def write_principle():
    """``write_principle(root, pid, text=None, extra="")`` writes docs/principles/<pid>.md."""
    return _write_principle


@pytest.fixture(scope="session")
def good_principle() -> str:
    """Template of a valid principle file; format with ``pid`` and ``extra`` lines."""
    return GOOD_PRINCIPLE
