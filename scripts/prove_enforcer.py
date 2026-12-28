#!/usr/bin/env python3
"""prove_enforcer <rule-id> | --all

Show that a registry rule's enforcer fails on the commit recorded for it in
docs/enforcement/rules.yaml. Shorthand for
``python scripts/enforcement_registry.py prove ...``; see that module for how
the proof runs. Needs full git history (``git fetch --unshallow`` in a shallow
clone).
"""

from __future__ import annotations

import sys

from enforcement_registry import main

if __name__ == "__main__":
    sys.exit(main(["prove", *sys.argv[1:]]))
