"""Tests for the database client factory pattern."""

import json
import tomllib
from pathlib import Path

import pytest

from src.config import reset_config
from src.db import DatabaseClient, SupabaseClient, create_db_client, reset_db

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"

try:
    from src.db_postgres import (
        DirectPostgresClient,
        _coerce_filter_value,
        _encode_jsonb_param,
        _register_jsonb_codecs,
        _serialize_for_asyncpg,
        _validate_identifier,
        _validate_select_clause,
    )

    HAS_ASYNCPG = True
except ImportError:
    HAS_ASYNCPG = False


class TestDatabaseClientProtocol:
    """Tests for the DatabaseClient protocol."""

    def test_supabase_client_implements_protocol(self):
        """SupabaseClient should satisfy the DatabaseClient protocol."""
        client = SupabaseClient()
        assert isinstance(client, DatabaseClient)

    def test_protocol_has_required_methods(self):
        """DatabaseClient protocol should define all required methods."""
        assert hasattr(DatabaseClient, "rpc")
        assert hasattr(DatabaseClient, "query")
        assert hasattr(DatabaseClient, "insert")
        assert hasattr(DatabaseClient, "update")
        assert hasattr(DatabaseClient, "delete")
        assert hasattr(DatabaseClient, "close")


class TestAsyncpgIsABaseDependency:
    """DB_BACKEND defaults to "postgres" (#456), so asyncpg must be installed
    by a plain, extra-free install — not gated behind the optional
    ``postgres`` extra.

    Before this fix, ``asyncpg`` lived only in ``[project.optional-
    dependencies].postgres``. A base install (``pip install
    agent-coordinator`` / ``uv sync`` with no extras) then hit the dynamic
    import in ``create_db_client()`` and raised ``ImportError`` for the
    *default* configuration — the package could not start out of the box.
    See the P1 review finding on PR #464.
    """

    def test_asyncpg_is_a_base_dependency_in_pyproject(self) -> None:
        data = tomllib.loads(PYPROJECT.read_text())
        base_deps = data["project"]["dependencies"]
        assert any(dep.split(">=")[0].split("==")[0].strip() == "asyncpg" for dep in base_deps), (
            "asyncpg must be a base dependency (not only in an optional extra) "
            "because DB_BACKEND defaults to 'postgres'."
        )

    def test_asyncpg_is_importable_without_the_postgres_extra(self) -> None:
        """This is the actual failure mode: the dynamic import in
        create_db_client()/db_postgres.py must succeed on whatever
        environment this test suite runs in, without requiring an extra.
        """
        import importlib

        importlib.import_module("asyncpg")


class TestCreateDbClient:
    """Tests for the create_db_client factory function."""

    @pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
    def test_factory_returns_postgres_by_default(self, monkeypatch):
        """With DB_BACKEND unset the factory must pick PostgreSQL.

        This asserted ``supabase`` until the default was flipped (#456). It also
        read the *ambient* ``DB_BACKEND`` instead of clearing it, so it silently
        tested whatever the developer's shell happened to export rather than the
        default — clearing the variable is what makes this a default test at all.
        """
        from src.db_postgres import DirectPostgresClient

        monkeypatch.delenv("DB_BACKEND", raising=False)
        reset_config()
        reset_db()
        client = create_db_client()
        assert isinstance(client, DirectPostgresClient)

    def test_factory_returns_supabase_explicitly(self, monkeypatch):
        """DB_BACKEND=supabase should return SupabaseClient."""
        monkeypatch.setenv("DB_BACKEND", "supabase")
        reset_config()
        reset_db()
        client = create_db_client()
        assert isinstance(client, SupabaseClient)

    def test_factory_raises_on_unknown_backend(self, monkeypatch):
        """Unknown backend should raise ValueError."""
        monkeypatch.setenv("DB_BACKEND", "unknown")
        reset_config()
        reset_db()
        with pytest.raises(ValueError, match="Unknown database backend"):
            create_db_client()

    def test_factory_raises_import_error_for_postgres_without_asyncpg(self, monkeypatch):
        """DB_BACKEND=postgres without asyncpg installed should raise ImportError."""
        monkeypatch.setenv("DB_BACKEND", "postgres")
        reset_config()
        reset_db()
        # asyncpg may or may not be installed; if not, we should get ImportError
        try:
            client = create_db_client()
            # If asyncpg is installed, client should satisfy protocol
            assert isinstance(client, DatabaseClient)
        except ImportError as e:
            assert "asyncpg" in str(e)


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestPostgresFilterParsing:
    """Tests for PostgREST filter parsing in DirectPostgresClient."""

    def test_coerce_filter_value_uuid(self):
        """A UUID-shaped value stays a string: it fits uuid and TEXT columns alike."""
        val = _coerce_filter_value("a1b2c3d4-e5f6-7890-abcd-ef1234567890")
        assert val == "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
        assert isinstance(val, str)

    def test_coerce_filter_value_int(self):
        """Test that integer strings are coerced to int."""
        assert _coerce_filter_value("42") == 42
        assert isinstance(_coerce_filter_value("42"), int)

    def test_coerce_filter_value_bool(self):
        """Test that boolean strings are coerced to bool."""
        assert _coerce_filter_value("true") is True
        assert _coerce_filter_value("false") is False

    def test_coerce_filter_value_string(self):
        """Test that regular strings pass through."""
        assert _coerce_filter_value("hello") == "hello"

    def test_gte_lte_filter_parsing(self):
        """Test that gte/lte filters are recognized in query params.

        Verifies the fix for the Codex review comment about
        AuditService.query() emitting gte/lte operators that were
        silently ignored on DB_BACKEND=postgres.
        """
        import inspect

        from src.db_postgres import DirectPostgresClient

        source = inspect.getsource(DirectPostgresClient.query)
        assert "=gte." in source, "query() should handle gte filters"
        assert "=lte." in source, "query() should handle lte filters"
        assert ">=" in source, "gte should translate to >= operator"
        assert "<=" in source, "lte should translate to <= operator"

    def test_cs_filter_parsing(self):
        """Array-contains (cs) must translate to @> so label filters work.

        Silently ignoring cs was how list_issues post-filtered after LIMIT
        and hid newly inserted issues (#429).
        """
        import inspect

        from src.db_postgres import DirectPostgresClient

        source = inspect.getsource(DirectPostgresClient.query)
        assert "=cs." in source, "query() should handle cs (contains) filters"
        assert "@>" in source, "cs should translate to PostgreSQL @>"

    def test_parse_postgrest_array_literal(self):
        from src.db_postgres import _parse_postgrest_array_literal

        assert _parse_postgrest_array_literal("{api,followup}") == ["api", "followup"]
        assert _parse_postgrest_array_literal('{"change:__probe__"}') == ["change:__probe__"]
        assert _parse_postgrest_array_literal('{"task:1.1","change:foo"}') == [
            "task:1.1",
            "change:foo",
        ]

    def test_validate_identifier_accepts_safe_names(self):
        assert _validate_identifier("work_queue") == "work_queue"
        result = _validate_identifier("public.work_queue", allow_qualified=True)
        assert result == "public.work_queue"

    def test_validate_identifier_rejects_unsafe_names(self):
        with pytest.raises(ValueError, match="Unsafe identifier"):
            _validate_identifier("work_queue; DROP TABLE users")

        with pytest.raises(ValueError, match="Unsafe identifier"):
            _validate_identifier("public.work_queue;--", allow_qualified=True)

    def test_validate_select_clause_rejects_unsafe_projection(self):
        assert _validate_select_clause("*") == "*"
        assert _validate_select_clause("id, task_type") == "id, task_type"

        with pytest.raises(ValueError, match="Unsafe identifier"):
            _validate_select_clause("id, task_type; DROP TABLE work_queue")

    def test_coerce_filter_value_iso_datetime(self):
        """ISO timestamps in filters must become datetime for asyncpg."""
        from datetime import datetime

        val = _coerce_filter_value("2026-08-19T12:34:56.789123+00:00")
        assert isinstance(val, datetime)
        assert val.tzinfo is not None

    def test_coerce_filter_value_leaves_non_timestamp_strings(self):
        assert _coerce_filter_value("completed") == "completed"
        assert _coerce_filter_value("2026-08-19") == "2026-08-19"

    @pytest.mark.asyncio
    async def test_query_decodes_filter_values_before_coercion(self):
        """PostgREST-escaped values must bind as their original Python values."""
        from datetime import datetime

        captured: dict = {}

        class FakeConn:
            async def fetch(self, query, *args):
                captured["query"] = query
                captured["args"] = args
                return []

        class FakeAcquire:
            async def __aenter__(self):
                return FakeConn()

            async def __aexit__(self, *exc):
                return None

        class FakePool:
            def acquire(self):
                return FakeAcquire()

        client = DirectPostgresClient()
        client._pool = FakePool()  # type: ignore[assignment]

        await client.query(
            "routing_spend_ledger",
            "model=eq.vendor%2Bmodel%23v1%25"
            "&lower_bound=gt.alpha%2Bbeta"
            "&occurred_at=gte.2026-09-16T00:00:00%2B00:00"
            "&finished_at=lte.2026-09-16T23:59:59%2B00:00"
            "&state=in.(ready%2Bsoon,blocked%23reason)",
        )

        args = captured["args"]
        assert args[:2] == ("vendor+model#v1%", "alpha+beta")
        assert isinstance(args[2], datetime)
        assert args[2].isoformat() == "2026-09-16T00:00:00+00:00"
        assert isinstance(args[3], datetime)
        assert args[3].isoformat() == "2026-09-16T23:59:59+00:00"
        assert args[4:] == ("ready+soon", "blocked#reason")


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestSerializeForAsyncpg:
    """Services write ISO timestamp strings (PostgREST JSON contract).

    asyncpg rejects those strings for TIMESTAMPTZ columns with
    DataError: invalid input for query argument $N. The postgres
    adapter must coerce them to datetime before binding.
    """

    def test_iso_timestamp_becomes_datetime(self):
        from datetime import datetime

        # datetime.now(UTC).isoformat() — the issue_close payload shape
        raw = "2026-08-19T12:34:56.789123+00:00"
        out = _serialize_for_asyncpg(raw)
        assert isinstance(out, datetime)
        assert out.isoformat() == raw

    def test_zulu_timestamp_becomes_datetime(self):
        from datetime import datetime

        out = _serialize_for_asyncpg("2026-08-19T12:34:56Z")
        assert isinstance(out, datetime)
        assert out.utcoffset() is not None

    def test_plain_strings_pass_through(self):
        assert _serialize_for_asyncpg("completed") == "completed"
        assert _serialize_for_asyncpg("Done in PR #42") == "Done in PR #42"

    def test_dicts_still_json_encoded(self):
        import json

        out = _serialize_for_asyncpg({"body": "hello"})
        assert out == json.dumps({"body": "hello"})

    def test_datetime_objects_pass_through(self):
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        assert _serialize_for_asyncpg(now) is now


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestPostgresUpdateTimestampBinding:
    """Prove-it: issue_close's UPDATE binds datetime, not ISO strings.

    Reproduction of DataError: invalid input for query argument $2 —
    $1 is status, $2 is completed_at. Without coercion asyncpg rejects
    the ISO string against TIMESTAMPTZ.
    """

    @pytest.mark.asyncio
    async def test_update_binds_iso_timestamps_as_datetime(self):
        from datetime import datetime
        from uuid import uuid4

        captured: dict = {}

        class FakeConn:
            async def fetch(self, query, *args):
                captured["query"] = query
                captured["args"] = args
                return []

        class FakeAcquire:
            async def __aenter__(self):
                return FakeConn()

            async def __aexit__(self, *exc):
                return None

        class FakePool:
            def acquire(self):
                return FakeAcquire()

        client = DirectPostgresClient()
        client._pool = FakePool()  # type: ignore[assignment]

        issue_id = uuid4()
        await client.update(
            "work_queue",
            match={"id": issue_id},
            data={
                "status": "completed",
                "completed_at": "2026-08-19T12:34:56.789123+00:00",
                "closed_at": "2026-08-19T12:34:56.789123+00:00",
            },
        )

        args = captured["args"]
        # $1 status, $2 completed_at, $3 closed_at, $4 match id
        assert args[0] == "completed"
        assert isinstance(args[1], datetime), (
            f"completed_at ($2) must be datetime, not ISO string — got {type(args[1]).__name__}"
        )
        assert isinstance(args[2], datetime)
        assert args[3] == issue_id


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestEncodeJsonbParam:
    """DirectPostgresClient._encode_jsonb_param — the jsonb codec's encoder.

    Regression coverage for Canonical Validation 6: DirectPostgresClient.query()
    never decoded jsonb columns, so Task.result came back as a raw JSON string
    instead of a dict under DB_BACKEND=postgres. The fix registers a jsonb/json
    type codec on the pool; this encoder is the write side of that codec and
    must not double-encode values _serialize_for_asyncpg (or a caller) already
    turned into JSON text.
    """

    def test_pre_serialized_string_passes_through_unchanged(self):
        """A string already produced by json.dumps() must not be re-encoded.

        _serialize_for_asyncpg() already turns dicts into JSON strings before
        asyncpg sees them; some callers (e.g. work_queue.py's
        agent_requirements) do the same by hand. If the encoder re-encoded an
        already-serialized string, the column would store a quoted JSON
        string instead of the object.
        """
        already_serialized = json.dumps({"reason": "cancelled_by_projection_reconcile"})
        assert _encode_jsonb_param(already_serialized) == already_serialized

    def test_dict_not_pre_serialized_gets_encoded(self):
        out = _encode_jsonb_param({"a": 1})
        assert out == json.dumps({"a": 1})
        assert json.loads(out) == {"a": 1}

    def test_list_not_pre_serialized_gets_encoded(self):
        out = _encode_jsonb_param(["x", "y"])
        assert out == json.dumps(["x", "y"])

    def test_none_encodes_to_json_null(self):
        """Defensive: even if asyncpg ever invoked the encoder for a NULL
        parameter, it must round-trip to Python None, not raise or store the
        literal string 'None'.
        """
        out = _encode_jsonb_param(None)
        assert json.loads(out) is None

    def test_plain_string_that_is_not_json_passes_through(self):
        # e.g. a caller that (incorrectly) binds a bare string to a jsonb
        # column — still must not be double-json-encoded.
        assert _encode_jsonb_param("not json") == "not json"


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestRegisterJsonbCodecs:
    """DirectPostgresClient._register_jsonb_codecs — the pool init hook."""

    @pytest.mark.asyncio
    async def test_registers_jsonb_and_json_with_text_codec(self):
        calls: list[dict] = []

        class FakeConn:
            async def set_type_codec(self, typename, *, schema, encoder, decoder, format):
                calls.append(
                    {
                        "typename": typename,
                        "schema": schema,
                        "encoder": encoder,
                        "decoder": decoder,
                        "format": format,
                    }
                )

        await _register_jsonb_codecs(FakeConn())  # type: ignore[arg-type]

        typenames = {call["typename"] for call in calls}
        assert typenames == {"jsonb", "json"}
        for call in calls:
            assert call["schema"] == "pg_catalog"
            assert call["format"] == "text"
            assert call["encoder"] is _encode_jsonb_param
            assert call["decoder"] is json.loads

    @pytest.mark.asyncio
    async def test_registered_codec_round_trips_a_dict(self):
        """Prove the encoder/decoder pair registered here actually round-trips."""
        registered: dict = {}

        class FakeConn:
            async def set_type_codec(self, typename, *, schema, encoder, decoder, format):
                registered[typename] = (encoder, decoder)

        await _register_jsonb_codecs(FakeConn())  # type: ignore[arg-type]

        encoder, decoder = registered["jsonb"]
        payload = {"reason": "cancelled_by_projection_reconcile"}
        # Simulate asyncpg's write path (encoder) followed by its read path
        # from the same wire text (decoder) — this is the exact regression
        # covered by TestCompleteTaskTerminalCancellation in
        # tests/integration/postgres/test_work_queue_postgres.py.
        wire_text = encoder(payload)
        assert decoder(wire_text) == payload


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestPoolRegistersJsonbCodecInit:
    """DirectPostgresClient._get_pool() must wire the codec into the pool."""

    @pytest.mark.asyncio
    async def test_get_pool_passes_init_hook_to_create_pool(self, monkeypatch):
        import src.db_postgres as db_postgres_module

        captured_kwargs: dict = {}

        async def fake_create_pool(**kwargs):
            captured_kwargs.update(kwargs)
            return "fake-pool"

        monkeypatch.setattr(db_postgres_module.asyncpg, "create_pool", fake_create_pool)

        client = DirectPostgresClient()
        pool = await client._get_pool()

        assert pool == "fake-pool"
        assert captured_kwargs.get("init") is db_postgres_module._register_jsonb_codecs


class TestResetDb:
    """``reset_db`` must terminate the outgoing client, not just forget it."""

    def test_reset_db_terminates_the_outgoing_client(self):
        """Dropping the reference alone leaked every pooled connection (#463).

        One of them, left mid-transaction by a task killed with its event loop,
        held a lock on ``audit_log`` that blocked the next app startup's
        migration pass indefinitely.
        """
        from src import db as db_module

        class _Client:
            terminated = False

            def terminate(self) -> None:
                self.terminated = True

        client = _Client()
        db_module._db = client  # type: ignore[assignment]
        try:
            reset_db()
            assert client.terminated
            assert db_module._db is None
        finally:
            db_module._db = None


@pytest.mark.skipif(not HAS_ASYNCPG, reason="asyncpg not installed")
class TestTerminateClosedLoopFallback:
    """``terminate()`` after the event loop is gone (#463 review notes).

    The fallback reaches into asyncpg/asyncio private attributes. These tests
    pin, without a database, that it closes through the owning socket object,
    that it says so loudly if those internals ever stop matching, and that it
    only swallows the one ``RuntimeError`` it exists to handle.
    """

    @staticmethod
    def _client_with_pool(pool):
        from src.config import PostgresConfig

        client = DirectPostgresClient(PostgresConfig(dsn="postgresql://unused/none"))
        client._pool = pool
        return client

    def test_closes_through_the_owning_socket_object(self):
        class _Sock:
            closed = False

            def close(self):
                self.closed = True

        class _Transport:
            def __init__(self):
                self._sock = _Sock()

        class _Con:
            def __init__(self):
                self._transport = _Transport()

        class _Holder:
            def __init__(self, con):
                self._con = con

        class _Pool:
            def __init__(self):
                self._holders = [_Holder(_Con()), _Holder(None)]  # one never connected

            def terminate(self):
                raise RuntimeError("Event loop is closed")

        pool = _Pool()
        client = self._client_with_pool(pool)
        client.terminate()

        assert pool._holders[0]._con._transport._sock.closed
        assert client._pool is None

    def test_warns_when_internals_no_longer_match(self, caplog):
        """A renamed private attribute must not turn the fallback into a silent no-op."""
        import logging

        class _Con:  # has no _transport — the shape after a hypothetical rename
            pass

        class _Holder:
            def __init__(self):
                self._con = _Con()

        class _Pool:
            _holders = [_Holder()]

            def terminate(self):
                raise RuntimeError("Event loop is closed")

        with caplog.at_level(logging.WARNING, logger="src.db_postgres"):
            self._client_with_pool(_Pool()).terminate()

        assert "no socket could be located" in caplog.text

    def test_other_runtime_errors_propagate(self):
        class _Pool:
            _holders = []

            def terminate(self):
                raise RuntimeError("something unrelated")

        with pytest.raises(RuntimeError, match="something unrelated"):
            self._client_with_pool(_Pool()).terminate()


class TestPyJWTFloorIsHeld:
    """PyJWT must stay at or above 2.14.0.

    2.13.0 carries ten advisories, and two of them are not mitigated by
    anything in this codebase:

    - ``CVE-2026-102267`` — ``PyJWKClient`` followed HTTP redirects while
      fetching a JWKS without validating the destination, so a redirect from
      the configured endpoint could supply authoritative key material.
    - ``CVE-2026-101917`` — ``PyJWKClient`` issued unbounded JWKS requests
      driven by an attacker-controlled ``kid``.

    Both land on ``src/cloudflare_access.py``, which constructs a real
    ``jwt.PyJWKClient`` to verify Cloudflare's RSA-signed JWKS. The fix is the
    library version; there is no application-level workaround.

    The algorithm-confusion advisory (``CVE-2026-102273``) is separately
    defended here — both decode sites pin their algorithm list explicitly,
    ``["RS256"]`` in cloudflare_access and ``["HS256"]`` in event_stream — but
    that defence is a property of those two call sites, not of the dependency,
    and a third JWT consumer added later would not inherit it.

    A floor in pyproject is the durable guard: a lockfile can be regenerated
    downward, a constraint cannot be satisfied downward.
    """

    def test_pyjwt_floor_is_at_least_2_14(self) -> None:
        data = tomllib.loads(PYPROJECT.read_text())
        groups: list[list[str]] = [data["project"]["dependencies"]]
        groups += list(data["project"].get("optional-dependencies", {}).values())

        specs = [dep for group in groups for dep in group if dep.lower().startswith("pyjwt")]
        assert specs, "PyJWT must be declared; cloudflare_access and event_stream import it"

        for spec in specs:
            _, _, floor = spec.partition(">=")
            assert floor, f"PyJWT must carry a >= floor, got {spec!r}"
            major, minor = (int(part) for part in floor.strip().strip('"').split(".")[:2])
            assert (major, minor) >= (2, 14), (
                f"PyJWT floor {floor.strip()} is below 2.14.0, which reintroduces the "
                f"PyJWKClient JWKS redirect and unbounded-fetch advisories that "
                f"cloudflare_access.py is exposed to ({spec!r})."
            )


def _capturing_client():
    """A DirectPostgresClient whose pool records the SQL and args it is given."""
    captured: dict = {}

    class FakeConn:
        async def fetch(self, query, *args):
            captured["query"] = query
            captured["args"] = args
            return []

    class FakeAcquire:
        async def __aenter__(self):
            return FakeConn()

        async def __aexit__(self, *exc):
            return None

    class FakePool:
        def acquire(self):
            return FakeAcquire()

    client = DirectPostgresClient()
    client._pool = FakePool()  # type: ignore[assignment]
    return client, captured


class TestFilterOperatorCoverage:
    """Every PostgREST operator a caller uses must reach the WHERE clause (#634).

    `lt` and `is` had no branch and were silently dropped, so e.g. "delete
    tokens with expires_at < now" deleted every token on the Postgres backend.
    """

    @pytest.mark.asyncio
    async def test_lt_filters_and_binds_a_datetime(self):
        from datetime import datetime

        client, captured = _capturing_client()
        await client.query(
            "agent_sessions",
            "status=eq.active&last_heartbeat=lt.2026-10-04T00:00:00%2B00:00",
        )

        assert "last_heartbeat < $2" in captured["query"]
        assert isinstance(captured["args"][1], datetime)

    @pytest.mark.asyncio
    async def test_lt_now_uses_server_time(self):
        client, captured = _capturing_client()
        await client.query("notification_tokens", "expires_at=lt.now()")

        assert "expires_at < NOW()" in captured["query"]
        assert captured["args"] == ()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("value", "sql"),
        [("null", "used_at IS NULL"), ("true", "used_at IS TRUE"), ("false", "used_at IS FALSE")],
    )
    async def test_is_filters(self, value, sql):
        client, captured = _capturing_client()
        await client.query("notification_tokens", f"token=eq.t&used_at=is.{value}")

        assert sql in captured["query"]

    @pytest.mark.asyncio
    async def test_unsupported_filter_is_rejected_not_dropped(self):
        client, _captured = _capturing_client()

        with pytest.raises(ValueError, match="unsupported query filter"):
            await client.query("approval_queue", "status=eq.pending&expires_at=neq.x")
