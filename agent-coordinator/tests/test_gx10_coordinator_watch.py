"""Behaviour of deploy/gx10/coordinator-watch.sh against stand-in binaries.

Each fake appends its argv to a shared log, and reads what to report from files
the test writes, so a test can change the state of the stack between checks.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "gx10" / "coordinator-watch.sh"
RELOAD = "systemctl reload aca-gx10-coordinator.service"

FAKES = {
    "podman": """#!/usr/bin/env bash
echo "podman $*" >>"$FAKE/calls"
name="${*: -1}"
case "$*" in
  *IPAddress*) echo 10.89.3.19 ;;
  *'json .State'*) echo '{"ExitCode":1}' ;;
  inspect*) cat "$FAKE/$name" 2>/dev/null || exit 125 ;;
  logs*) echo "log of $name" ;;
esac
""",
    "systemctl": """#!/usr/bin/env bash
echo "systemctl $*" >>"$FAKE/calls"
case "$1" in
  show) cat "$FAKE/unit" ;;
  reload) exit "$(cat "$FAKE/reload_rc")" ;;
esac
""",
    "curl": """#!/usr/bin/env bash
cat "$FAKE/health"
""",
}
CONNECTED = '{"status":"ok","db":"connected"}'
UNREACHABLE = '{"status":"degraded","db":"unreachable"}'


class Host:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.run_dir = root / "run"
        self.evidence = root / "evidence"
        for name, body in FAKES.items():
            (root / name).write_text(body, encoding="utf-8")
            (root / name).chmod(0o755)
        self.unit("active")
        self.write("reload_rc", "0")
        self.write("health", CONNECTED)
        self.container("coordinator-postgres", "healthy")
        self.container("coordinator-api", "healthy")
        self.container("cloudflared", "running")

    def write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def unit(self, state: str) -> None:
        self.write("unit", state)

    def container(self, service: str, state: str) -> None:
        self.write(f"aca-gx10-coord_{service}_1", state)

    def check(self, times: int = 1) -> list[int]:
        """Exit status of each check; non-zero is an alert."""
        return [
            subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    "PATH": "/usr/bin:/bin",
                    "FAKE": str(self.root),
                    "COORD_PODMAN_BIN": str(self.root / "podman"),
                    "COORD_SYSTEMCTL_BIN": str(self.root / "systemctl"),
                    "COORD_CURL_BIN": str(self.root / "curl"),
                    "COORD_WATCH_RUN_DIR": str(self.run_dir),
                    "COORD_WATCH_EVIDENCE_DIR": str(self.evidence),
                },
                capture_output=True,
                text=True,
            ).returncode
            for _ in range(times)
        ]

    @property
    def calls(self) -> list[str]:
        return (self.root / "calls").read_text(encoding="utf-8").splitlines()

    @property
    def reloads(self) -> int:
        return self.calls.count(RELOAD)


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def test_a_healthy_stack_is_left_alone(host: Host) -> None:
    assert host.check(4) == [0, 0, 0, 0]
    assert host.reloads == 0


def test_a_dead_database_is_repaired_after_three_checks_and_alerts(host: Host) -> None:
    host.container("coordinator-postgres", "exited")
    assert host.check(3) == [0, 0, 1]
    assert host.reloads == 1


def test_a_missing_container_counts_as_down(host: Host) -> None:
    (host.root / "aca-gx10-coord_cloudflared_1").unlink()
    host.check(3)
    assert host.reloads == 1


def test_an_api_without_its_database_is_repaired(host: Host) -> None:
    """Every container healthy, /health answering 200: what the API's own
    healthcheck saw from 2026-11-16 to 2026-12-26."""
    host.write("health", UNREACHABLE)
    host.check(3)
    assert host.reloads == 1


def test_a_brief_fault_is_forgotten(host: Host) -> None:
    for _ in range(3):
        host.write("health", UNREACHABLE)
        host.check(2)
        host.write("health", CONNECTED)
        host.check()
    assert host.reloads == 0


def test_an_exited_container_is_not_judged_by_its_last_health_result() -> None:
    """podman 4.9.3 still inspects an exited container as `healthy`."""
    script = SCRIPT.read_text(encoding="utf-8")
    assert "{{if not .State.Running}}{{.State.Status}}{{else if .State.Health.Status}}" in script


def test_a_deliberate_stop_is_respected(host: Host) -> None:
    host.unit("inactive")
    host.container("coordinator-postgres", "exited")
    assert host.check(12) == [0] * 12
    assert host.reloads == 0


def test_a_repair_never_restarts_the_unit(host: Host) -> None:
    """A restart also starts what the unit Wants=: a stopped analyzer."""
    host.container("coordinator-postgres", "exited")
    host.check(3)
    acted = [c for c in host.calls if c.startswith("systemctl") and " show " not in c]
    assert acted == [RELOAD]


def test_evidence_is_saved_before_the_repair_and_holds_no_environment(host: Host) -> None:
    host.container("coordinator-postgres", "exited")
    host.check(3)
    (saved,) = host.evidence.iterdir()
    assert "ExitCode" in (saved / "coordinator-postgres.state.json").read_text()
    assert "log of" in (saved / "coordinator-postgres.log").read_text()
    calls = host.calls
    last_log = max(i for i, c in enumerate(calls) if c.startswith("podman logs"))
    assert last_log < calls.index(RELOAD)
    assert all("--format" in c for c in calls if c.startswith("podman inspect"))


def test_repairs_stop_after_three_and_alerts_become_hourly(host: Host) -> None:
    host.container("coordinator-postgres", "exited")
    assert host.check(9) == [0, 0, 1] * 3
    assert host.check(5) == [0] * 5
    assert host.reloads == 3
    (host.run_dir / "last_alert").write_text(str(int(time.time()) - 3601))
    assert host.check(2) == [1, 0]


def test_old_repairs_leave_the_window(host: Host) -> None:
    host.run_dir.mkdir()
    old = int(time.time()) - 21601
    (host.run_dir / "repairs").write_text(f"{old}\n" * 3)
    host.container("coordinator-postgres", "exited")
    host.check(3)
    assert host.reloads == 1


def test_a_failed_repair_alerts(host: Host) -> None:
    host.write("reload_rc", "1")
    host.container("coordinator-postgres", "exited")
    assert host.check(3) == [0, 0, 1]


@pytest.mark.parametrize("state", ["failed", "activating"])
def test_a_unit_that_does_not_come_up_alerts_without_a_repair(host: Host, state: str) -> None:
    """systemd already retries the start; a second actor would only collide."""
    host.unit(state)
    assert host.check(11) == [0] * 9 + [1, 0]
    assert host.reloads == 0
