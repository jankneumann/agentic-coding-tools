"""Shared fixtures for the rule-to-enforcer registry tests.

The module under test lives in the repository's root ``scripts/`` directory,
which also holds packages (``scripts/ci``) whose names would shadow others if it
went on ``sys.path``. It is therefore loaded by file path.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = REPO_ROOT / "scripts" / "enforcement_registry.py"


def load_enforcement_registry():
    name = "enforcement_registry"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


@pytest.fixture(scope="session")
def er():
    return load_enforcement_registry()


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def registry(er):
    return er.load_registry(REPO_ROOT)
