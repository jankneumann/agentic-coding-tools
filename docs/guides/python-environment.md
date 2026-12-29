# Python Environment

- **uv for all Python environments**: Use `uv` (not pip, pipenv, or poetry) for dependency management and virtual environments across all Python projects. See [CI](../../.github/workflows/ci.yml) for the pinned setup action. Run these commands from the worktree root so imports match the branch.
- **agent-coordinator**: `uv sync --project agent-coordinator --all-extras` to install. Venv at `agent-coordinator/.venv`.
- **skills (infrastructure)**: `uv sync --project skills --all-extras` to install. Venv at `skills/.venv`. Covers worktree, validation, architecture, and other infrastructure skill scripts.
- **Running tools**: Activate the relevant venv first (`source .venv/bin/activate`) or use the venv's Python directly (e.g., `skills/.venv/bin/python -m pytest`).
