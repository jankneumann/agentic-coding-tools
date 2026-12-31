"""Drift guard for the effects-journal entry schema (design D11).

The canonical schema lives in ``openspec/schemas/``. While the change that
introduced it is still active, its draft under the change's ``contracts/``
directory must stay byte-identical. The change directory is located with
``change_dir()`` so the test survives archival.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from openspec_paths import change_dir, repo_root_from

ROOT = repo_root_from(__file__, 3)
CHANGE_ID = "add-effects-journal-core-with-replay-policies"
CANONICAL = ROOT / "openspec" / "schemas" / "effects-journal-entry.schema.json"
DRAFT = change_dir(ROOT, CHANGE_ID) / "contracts" / "schemas" / "effects-journal-entry.schema.json"


def _object_nodes(node: Any, path: str = "#") -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield path, node
        for key, value in node.items():
            yield from _object_nodes(value, f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _object_nodes(value, f"{path}/{index}")


def test_canonical_schema_exists() -> None:
    assert CANONICAL.is_file(), f"canonical schema missing at {CANONICAL}"


def test_canonical_schema_matches_change_draft_byte_for_byte() -> None:
    if not DRAFT.is_file():
        pytest.skip("change draft is gone (archived without contracts); nothing to compare")
    assert CANONICAL.read_bytes() == DRAFT.read_bytes(), (
        "openspec/schemas/effects-journal-entry.schema.json drifted from the change's "
        "contracts/ draft; promote the draft byte-identically or bump contracts.revision"
    )


def test_canonical_schema_is_valid_draft_2020_12() -> None:
    schema = json.loads(CANONICAL.read_text())
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)


def test_every_object_node_rejects_unknown_properties() -> None:
    schema = json.loads(CANONICAL.read_text())
    nodes = list(_object_nodes(schema))
    assert nodes, "expected at least the root object node"
    for path, node in nodes:
        closed = node.get("additionalProperties") is False or "propertyNames" in node
        assert closed, f"object node {path} accepts unknown properties"
