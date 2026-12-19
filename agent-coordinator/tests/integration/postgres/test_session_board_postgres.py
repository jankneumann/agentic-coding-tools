"""Session registration, handles and the status read against real PostgreSQL.

The first test here registers through ``DiscoveryService.register`` on the
schema as migrated. Before migration 047 it fails, because the service passes
``p_delegated_from`` to a database function that does not take it.
"""

from __future__ import annotations

import asyncio
import uuid

import asyncpg
import pytest

from src.discovery import DiscoveryService

from .conftest import POSTGRES_DSN

pytestmark = pytest.mark.integration


def _sid() -> str:
    return f"board-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def no_reserved(monkeypatch):
    """Registration with no configured principals, so only the test's names matter."""
    monkeypatch.setattr("src.discovery._reserved_handle_names", lambda: [])


@pytest.fixture
def discovery(postgres_db, no_reserved):
    return DiscoveryService(db=postgres_db)


async def _row(session_id: str) -> asyncpg.Record:
    conn = await asyncpg.connect(dsn=POSTGRES_DSN, timeout=5.0)
    try:
        row = await conn.fetchrow("SELECT * FROM agent_sessions WHERE id = $1", session_id)
    finally:
        await conn.close()
    assert row is not None
    return row


async def _sql(statement: str, *args: object) -> None:
    conn = await asyncpg.connect(dsn=POSTGRES_DSN, timeout=5.0)
    try:
        await conn.execute(statement, *args)
    finally:
        await conn.close()


class TestRegistrationOnCurrentSchema:
    async def test_register_with_delegated_from_succeeds(self, discovery):
        sid = _sid()
        result = await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=sid,
            capabilities=["coding"],
            delegated_from="jan",
        )

        assert result.success is True
        assert result.session_id == sid
        assert result.handle == "claude-1"
        row = await _row(sid)
        assert row["delegated_from"] == "jan"
        assert row["handle"] == "claude-1"

    async def test_registration_without_board_fields(self, discovery):
        sid = _sid()
        result = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )

        assert result.success is True
        row = await _row(sid)
        assert row["handle"] is not None
        assert row["project"] is None
        assert row["change_id"] is None
        assert row["phase"] is None

    async def test_board_fields_are_stored(self, discovery):
        sid = _sid()
        await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=sid,
            project="owner/repo",
            change_id="add-x",
            phase="IMPLEMENT",
            phase_source="loop-state",
            tasks_done=2,
            tasks_total=9,
            work_package="wp-a",
            delivery_mode="hook",
            metadata={"host": "box"},
        )

        row = await _row(sid)
        assert (row["project"], row["change_id"], row["phase"]) == (
            "owner/repo",
            "add-x",
            "IMPLEMENT",
        )
        assert (row["phase_source"], row["tasks_done"], row["tasks_total"]) == (
            "loop-state",
            2,
            9,
        )
        assert (row["work_package"], row["delivery_mode"]) == ("wp-a", "hook")
        assert row["last_event"] == "session_start"
        assert row["last_report_at"] is not None
        assert row["needs_human"] is False


class TestHandleAssignment:
    async def test_lowest_free_number(self, discovery):
        sids = [_sid() for _ in range(3)]
        for sid in sids:
            await discovery.register(
                agent_id="claude-local", agent_type="claude_code", session_id=sid
            )
        # claude-2 ends; claude-1 and claude-3 stay live
        await _sql("UPDATE agent_sessions SET ended_at = NOW() WHERE id = $1", sids[1])

        result = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )

        assert result.handle == "claude-2"

    async def test_two_sessions_one_agent_have_distinct_handles(self, discovery):
        a = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )
        b = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )

        assert a.handle != b.handle

    async def test_concurrent_registrations_get_different_handles(self, discovery):
        results = await asyncio.gather(
            *[
                discovery.register(
                    agent_id="claude-local", agent_type="claude_code", session_id=_sid()
                )
                for _ in range(8)
            ]
        )

        assert all(r.success for r in results)
        assert len({r.handle for r in results}) == 8

    async def test_prefix_per_agent_type(self, discovery):
        codex = await discovery.register(
            agent_id="codex-local", agent_type="codex", session_id=_sid()
        )
        other = await discovery.register(
            agent_id="x", agent_type="Cloud_Agent", session_id=_sid()
        )

        assert codex.handle == "codex-1"
        assert other.handle == "cloud-agent-1"

    async def test_requested_handle_is_used_when_free(self, discovery):
        result = await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=_sid(),
            requested_handle="reviewer",
        )

        assert result.handle == "reviewer"

    async def test_requested_handle_in_use(self, discovery):
        await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=_sid(),
            requested_handle="reviewer",
        )

        second = await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=_sid(),
            requested_handle="reviewer",
        )

        assert second.success is True
        assert second.handle != "reviewer"
        assert second.handle == "claude-1"

    async def test_malformed_requested_handle_gets_generated_handle(self, discovery):
        result = await discovery.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=_sid(),
            requested_handle="Not A Handle!",
        )

        assert result.success is True
        assert result.handle == "claude-1"

    async def test_requested_handle_equal_to_human_id(self, postgres_db, monkeypatch):
        monkeypatch.setattr("src.discovery._reserved_handle_names", lambda: ["jan", "claude-local"])
        service = DiscoveryService(db=postgres_db)

        result = await service.register(
            agent_id="claude-local",
            agent_type="claude_code",
            session_id=_sid(),
            requested_handle="jan",
        )

        assert result.success is True
        assert result.handle != "jan"

    async def test_generated_handle_skips_configured_name(self, postgres_db, monkeypatch):
        monkeypatch.setattr("src.discovery._reserved_handle_names", lambda: ["claude-1"])
        service = DiscoveryService(db=postgres_db)

        result = await service.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )

        assert result.handle == "claude-2"

    async def test_unique_index_backstops_duplicate_live_handles(self, discovery):
        sid = _sid()
        await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )
        other = _sid()
        await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=other
        )

        with pytest.raises(asyncpg.UniqueViolationError):
            await _sql("UPDATE agent_sessions SET handle = 'claude-1' WHERE id = $1", other)


class TestReRegistration:
    async def test_same_session_keeps_handle(self, discovery):
        sid = _sid()
        first = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )
        await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )

        again = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )

        assert again.handle == first.handle == "claude-1"

    async def test_reregistering_clears_ended_at(self, discovery):
        sid = _sid()
        await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )
        await _sql("UPDATE agent_sessions SET ended_at = NOW() WHERE id = $1", sid)

        await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )

        assert (await _row(sid))["ended_at"] is None

    async def test_ended_session_whose_handle_was_taken_gets_a_new_one(self, discovery):
        sid = _sid()
        first = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )
        assert first.handle == "claude-1"
        await _sql("UPDATE agent_sessions SET ended_at = NOW() WHERE id = $1", sid)
        taker = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )
        assert taker.handle == "claude-1"

        again = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid
        )

        assert again.success is True
        assert again.handle == "claude-2"
        assert (await _row(sid))["ended_at"] is None


class TestStatusOnPostgres:
    async def test_report_is_stored_and_listed_in_groups(self, discovery, monkeypatch):
        from src import session_board

        monkeypatch.setattr(session_board, "get_db", lambda: discovery.db)
        sid = _sid()
        reg = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=sid, project="o/r"
        )
        await discovery.record_status(
            sid,
            "claude-local",
            {"change_id": "add-x", "phase": "IMPLEMENT", "last_event": "tick", "tasks_total": 3},
        )

        body = await session_board.build_agent_status()

        sessions = [
            s
            for p in body["projects"]
            for e in p["efforts"]
            for s in e["sessions"]
            if s["session_id"] == sid
        ]
        assert len(sessions) == 1
        assert sessions[0]["handle"] == reg.handle
        assert sessions[0]["phase"] == "IMPLEMENT"
        assert sessions[0]["state"] == "working"
        assert isinstance(sessions[0]["metadata"], dict)

    async def test_end_event_frees_the_handle(self, discovery):
        sid = _sid()
        await discovery.register(agent_id="claude-local", agent_type="claude_code", session_id=sid)

        await discovery.record_status(sid, "claude-local", {"last_event": "end"})

        assert (await _row(sid))["ended_at"] is not None
        nxt = await discovery.register(
            agent_id="claude-local", agent_type="claude_code", session_id=_sid()
        )
        assert nxt.handle == "claude-1"


class TestStatusReadLatency:
    async def test_p95_under_200ms_at_50_sessions(self, discovery, monkeypatch):
        import time

        from src import session_board

        monkeypatch.setattr(session_board, "get_db", lambda: discovery.db)
        for i in range(50):
            sid = _sid()
            await discovery.register(
                agent_id="claude-local",
                agent_type="claude_code",
                session_id=sid,
                project=f"o/r{i % 3}",
            )
            await discovery.record_status(
                sid,
                "claude-local",
                {"change_id": f"change-{i % 5}", "phase": "IMPLEMENT", "last_event": "tick"},
            )

        samples: list[float] = []
        for _ in range(40):
            start = time.perf_counter()
            body = await session_board.build_agent_status()
            samples.append(time.perf_counter() - start)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        print(f"status read p95 over 50 sessions: {p95 * 1000:.1f} ms")

        assert sum(len(e["sessions"]) for p in body["projects"] for e in p["efforts"]) == 50
        assert p95 < 0.2
