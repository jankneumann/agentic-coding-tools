"""Direct PostgreSQL client using asyncpg.

Backend for self-hosted PostgreSQL, Amazon RDS, Neon, etc. — the default
database backend (DB_BACKEND=postgres); asyncpg is a base dependency of
agent-coordinator, so no extra install is required.

This client translates the DatabaseClient protocol methods into standard SQL
executed via asyncpg's connection pool.
"""

import json
import logging
import re
from datetime import datetime
from typing import Any
from urllib.parse import unquote

import asyncpg  # noqa: I001

from .config import PostgresConfig

logger = logging.getLogger(__name__)

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# PostgREST `is.` operands, mapped to their SQL keywords.
_IS_FILTER_VALUES = {"null": "NULL", "true": "TRUE", "false": "FALSE"}
# datetime.now(UTC).isoformat() and common Zulu variants. Requires a
# timezone so we don't swallow date-only or naive strings that belong
# on TEXT columns.
_ISO_DT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _parse_iso_datetime(val: str) -> datetime | None:
    """Parse an ISO-8601 timestamp if `val` looks like one.

    DatabaseClient callers write TIMESTAMPTZ values as ISO strings so
    the PostgREST JSON backend can serialize them. asyncpg rejects those
    strings (`DataError: invalid input for query argument $N`) and
    requires a datetime instance instead.
    """
    if not _ISO_DT_RE.match(val):
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None


def _coerce_filter_value(val: str) -> Any:
    """Coerce a PostgREST filter string value to the appropriate Python type.

    asyncpg requires typed parameters — passing a string for an int or
    timestamptz column causes a type mismatch error.

    A UUID-shaped value stays a string. asyncpg takes a string for a uuid
    column, but it refuses a ``UUID`` object for a TEXT column, and the shape
    of a value does not say which kind of column it is compared with:
    ``agent_sessions.id`` is TEXT and Claude Code names its sessions with UUIDs.
    """
    if val.lower() in ("true", "false"):
        return val.lower() == "true"
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    parsed = _parse_iso_datetime(val)
    if parsed is not None:
        return parsed
    return val


def _decode_query_value(val: str) -> str:
    """Reverse ``issue_service._encode_query_value``.

    ``query()`` splits ``query_params`` on ``&`` before it reaches here, so a
    filter value that contained a delimiter arrives percent-encoded. Decoding
    is exact because the encoder escaped ``%`` first.
    """
    return unquote(val)


def _parse_postgrest_array_literal(val: str) -> list[str]:
    """Parse a PostgREST ``cs.{a,b,"c:d"}`` array literal into strings.

    Label filters are TEXT[]; do not coerce items through ``_coerce_filter_value``
    or a task key like ``1.1`` would become a float.
    """
    inner = val.strip()
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    if not inner:
        return []
    items: list[str] = []
    current: list[str] = []
    in_quotes = False
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and in_quotes and i + 1 < len(inner):
            current.append(inner[i + 1])
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
            i += 1
            continue
        if ch == "," and not in_quotes:
            items.append("".join(current))
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    if current:
        items.append("".join(current))
    return [item.strip() for item in items if item.strip()]


def _validate_identifier(identifier: str, *, allow_qualified: bool = False) -> str:
    """Validate SQL identifiers used for dynamic SQL construction."""
    parts = identifier.split(".") if allow_qualified else [identifier]
    if not parts or any(not _IDENT_RE.match(part) for part in parts):
        raise ValueError(f"Unsafe identifier: {identifier}")
    return identifier


def _validate_select_clause(select: str) -> str:
    """Validate a restricted SELECT projection string."""
    if select.strip() == "*":
        return select
    columns = [col.strip() for col in select.split(",")]
    if not columns:
        raise ValueError("Empty select clause")
    for col in columns:
        _validate_identifier(col, allow_qualified=True)
    return ", ".join(columns)


def _encode_jsonb_param(value: Any) -> str:
    """Encode a jsonb/json codec parameter for asyncpg's text wire format.

    ``_serialize_for_asyncpg`` (and some callers, e.g. ``work_queue.py``'s
    manual ``json.dumps`` for ``agent_requirements``) already turn dicts and
    lists into JSON text before the value reaches asyncpg, so this pass
    through the value untouched when it is already a ``str`` — encoding an
    already-serialized string again would double-encode it (the column would
    store a quoted JSON string instead of the object). Anything that was
    *not* pre-serialized (e.g. a raw list or dict that reached asyncpg
    without going through ``_serialize_for_asyncpg``) still gets encoded
    correctly here. asyncpg binds a Python ``None`` parameter to SQL NULL
    without invoking a registered codec's encoder, but the ``"null"``
    fallback here is defensive in case that ever changes: it round-trips
    through ``json.loads`` back to ``None``, matching prior NULL semantics.
    """
    if value is None:
        return "null"
    return value if isinstance(value, str) else json.dumps(value)


async def _register_jsonb_codecs(conn: asyncpg.Connection) -> None:
    """Register jsonb/json type codecs so query() results decode natively.

    asyncpg returns ``jsonb``/``json`` columns as raw text unless a type
    codec is registered on the connection — this is why
    ``DirectPostgresClient.query()`` previously handed back ``Task.result``
    (and ``input_data``/``agent_requirements``) as a JSON string instead of a
    dict. ``rpc()`` masked this for function results with an ad hoc
    ``isinstance(result, str)`` decode; registering the codec here makes
    decoding uniform (by declared column/return type) across ``query()``,
    ``insert()``, ``update()``, and ``rpc()``, and makes that ad hoc decode
    in ``rpc()`` a harmless no-op going forward.
    """
    for typename in ("jsonb", "json"):
        await conn.set_type_codec(
            typename,
            schema="pg_catalog",
            encoder=_encode_jsonb_param,
            decoder=json.loads,
            format="text",
        )


def _serialize_for_asyncpg(value: Any) -> Any:
    """Adapt Python values to asyncpg parameter types.

    - dicts become JSON strings for jsonb columns
    - ISO-8601 timestamp strings become datetime for timestamptz columns
    - lists are left as-is (asyncpg handles PostgreSQL arrays natively)

    Services emit ISO strings to satisfy the PostgREST JSON contract;
    this adapter converts them so asyncpg does not raise DataError on
    TIMESTAMPTZ binds (the issue_close completed_at/closed_at path).
    """
    if isinstance(value, dict):
        return json.dumps(value)
    if isinstance(value, str):
        parsed = _parse_iso_datetime(value)
        if parsed is not None:
            return parsed
    return value


class DirectPostgresClient:
    """Direct PostgreSQL client using asyncpg connection pool.

    Translates the DatabaseClient interface to standard SQL.
    Use when connecting directly to PostgreSQL without PostgREST.
    """

    def __init__(self, config: PostgresConfig | None = None):
        self._config = config or PostgresConfig()
        self._pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                dsn=self._config.dsn,
                min_size=self._config.pool_min,
                max_size=self._config.pool_max,
                init=_register_jsonb_codecs,
            )
        return self._pool

    async def rpc(self, function_name: str, params: dict[str, Any]) -> Any:
        """Call a PostgreSQL function.

        Translates to: SELECT function_name(p1 := $1, p2 := $2, ...)
        """
        _validate_identifier(function_name, allow_qualified=True)
        pool = await self._get_pool()

        # Build named parameter call — serialize dicts/lists for JSONB params
        param_names = list(params.keys())
        param_values = [_serialize_for_asyncpg(v) for v in params.values()]
        param_clause = ", ".join(
            f"{name} := ${i + 1}" for i, name in enumerate(param_names)
        )

        query = f"SELECT {function_name}({param_clause})"
        async with pool.acquire() as conn:
            row = await conn.fetchrow(query, *param_values)
            if row is None:
                return None
            result = row[0]
            # Belt-and-suspenders: the jsonb/json codec registered in
            # _register_jsonb_codecs() should already decode a JSONB function
            # result to a dict/list. Keep this as a harmless fallback in case
            # a result column ever resolves to a type the codec doesn't cover.
            if isinstance(result, str):
                try:
                    return json.loads(result)
                except (json.JSONDecodeError, TypeError):
                    pass
            return result

    async def query(
        self,
        table: str,
        query_params: str | None = None,
        select: str = "*",
    ) -> list[dict[str, Any]]:
        """Query a table with optional PostgREST-style filters.

        Translates PostgREST filter syntax to SQL WHERE clauses.
        """
        pool = await self._get_pool()

        where_clauses: list[str] = []
        order_clause = ""
        limit_clause = ""
        values: list[Any] = []
        param_idx = 1

        if query_params:
            for part in query_params.split("&"):
                if part.startswith("order="):
                    order_parts = part[6:].split(".")
                    col = _validate_identifier(order_parts[0], allow_qualified=True)
                    is_desc = len(order_parts) > 1 and order_parts[1] == "desc"
                    direction = "DESC" if is_desc else "ASC"
                    order_clause = f" ORDER BY {col} {direction}"
                elif part.startswith("limit="):
                    limit_clause = f" LIMIT {int(part[6:])}"
                elif "=eq." in part:
                    col, val = part.split("=eq.", 1)
                    # Accept PostgREST-style JSONB text extraction:
                    #   parameters->>change_id=eq.<value>
                    # becomes: parameters->>'change_id' = $N
                    if "->>" in col:
                        jsonb_col, jsonb_key = col.split("->>", 1)
                        _validate_identifier(jsonb_col, allow_qualified=True)
                        _validate_identifier(jsonb_key)
                        where_clauses.append(
                            f"{jsonb_col}->>'{jsonb_key}' = ${param_idx}"
                        )
                    else:
                        _validate_identifier(col, allow_qualified=True)
                        where_clauses.append(f"{col} = ${param_idx}")
                    values.append(_coerce_filter_value(_decode_query_value(val)))
                    param_idx += 1
                elif "=gt." in part:
                    col, val = part.split("=gt.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    val = _decode_query_value(val)
                    if val == "now()":
                        where_clauses.append(f"{col} > NOW()")
                    else:
                        where_clauses.append(f"{col} > ${param_idx}")
                        values.append(_coerce_filter_value(val))
                        param_idx += 1
                elif "=gte." in part:
                    col, val = part.split("=gte.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    where_clauses.append(f"{col} >= ${param_idx}")
                    values.append(_coerce_filter_value(_decode_query_value(val)))
                    param_idx += 1
                elif "=lte." in part:
                    col, val = part.split("=lte.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    where_clauses.append(f"{col} <= ${param_idx}")
                    values.append(_coerce_filter_value(_decode_query_value(val)))
                    param_idx += 1
                elif "=lt." in part:
                    col, val = part.split("=lt.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    val = _decode_query_value(val)
                    if val == "now()":
                        where_clauses.append(f"{col} < NOW()")
                    else:
                        where_clauses.append(f"{col} < ${param_idx}")
                        values.append(_coerce_filter_value(val))
                        param_idx += 1
                elif "=is." in part:
                    col, val = part.split("=is.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    keyword = _IS_FILTER_VALUES.get(_decode_query_value(val).lower())
                    if keyword is None:
                        raise ValueError(f"unsupported query filter: {part!r}")
                    where_clauses.append(f"{col} IS {keyword}")
                elif "=in." in part:
                    col, val = part.split("=in.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    # Parse PostgREST IN syntax: (val1,val2,val3)
                    in_values = val.strip("()").replace('"', "").split(",")
                    placeholders = ", ".join(
                        f"${param_idx + i}" for i in range(len(in_values))
                    )
                    where_clauses.append(f"{col} IN ({placeholders})")
                    values.extend(
                        _coerce_filter_value(_decode_query_value(v)) for v in in_values
                    )
                    param_idx += len(in_values)
                elif "=cs." in part:
                    col, val = part.split("=cs.", 1)
                    _validate_identifier(col, allow_qualified=True)
                    cs_values = _parse_postgrest_array_literal(
                        _decode_query_value(val)
                    )
                    where_clauses.append(f"{col} @> ${param_idx}::text[]")
                    values.append(cs_values)
                    param_idx += 1
                elif part:
                    # A filter this translator does not understand used to be
                    # dropped silently, widening the query to every row: `lt`
                    # and `is` were missing, so expiry sweeps hit live rows (#634).
                    raise ValueError(f"unsupported query filter: {part!r}")

        where = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        safe_select = _validate_select_clause(select)
        safe_table = _validate_identifier(table, allow_qualified=True)
        query_sql = (
            f"SELECT {safe_select} FROM {safe_table}{where}{order_clause}{limit_clause}"
        )

        async with pool.acquire() as conn:
            rows = await conn.fetch(query_sql, *values)
            return [dict(row) for row in rows]

    async def insert(
        self,
        table: str,
        data: dict[str, Any],
        return_data: bool = True,
    ) -> dict[str, Any]:
        """Insert a row into a table."""
        pool = await self._get_pool()

        columns = list(data.keys())
        _validate_identifier(table, allow_qualified=True)
        for col in columns:
            _validate_identifier(col, allow_qualified=False)
        values = [_serialize_for_asyncpg(v) for v in data.values()]
        placeholders = ", ".join(f"${i + 1}" for i in range(len(columns)))
        col_list = ", ".join(columns)

        returning = " RETURNING *" if return_data else ""
        query = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}){returning}"

        async with pool.acquire() as conn:
            if return_data:
                row = await conn.fetchrow(query, *values)
                return dict(row) if row else {}
            else:
                await conn.execute(query, *values)
                return {}

    async def update(
        self,
        table: str,
        match: dict[str, Any],
        data: dict[str, Any],
        return_data: bool = True,
    ) -> list[dict[str, Any]]:
        """Update matching rows in a table."""
        pool = await self._get_pool()

        set_parts = []
        _validate_identifier(table, allow_qualified=True)
        values: list[Any] = []
        idx = 1

        for col, val in data.items():
            _validate_identifier(col, allow_qualified=False)
            set_parts.append(f"{col} = ${idx}")
            values.append(_serialize_for_asyncpg(val))
            idx += 1

        where_parts = []
        for col, val in match.items():
            _validate_identifier(col, allow_qualified=False)
            where_parts.append(f"{col} = ${idx}")
            values.append(val)
            idx += 1

        set_clause = ", ".join(set_parts)
        where_clause = " AND ".join(where_parts)
        returning = " RETURNING *" if return_data else ""

        query = f"UPDATE {table} SET {set_clause} WHERE {where_clause}{returning}"

        async with pool.acquire() as conn:
            if return_data:
                rows = await conn.fetch(query, *values)
                return [dict(row) for row in rows]
            else:
                await conn.execute(query, *values)
                return []

    async def delete(
        self,
        table: str,
        match: dict[str, Any],
    ) -> None:
        """Delete matching rows from a table."""
        pool = await self._get_pool()
        _validate_identifier(table, allow_qualified=True)

        where_parts = []
        values: list[Any] = []
        for idx, (col, val) in enumerate(match.items(), 1):
            _validate_identifier(col, allow_qualified=False)
            where_parts.append(f"{col} = ${idx}")
            values.append(val)

        where_clause = " AND ".join(where_parts)
        query = f"DELETE FROM {table} WHERE {where_clause}"

        async with pool.acquire() as conn:
            await conn.execute(query, *values)

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def terminate(self) -> None:
        """Abruptly close every pooled connection, synchronously.

        ``close()`` waits for in-flight queries and needs a running event loop.
        This does neither. It exists for teardown paths that run *after* a loop
        is gone: pytest gives every test its own loop, and a fire-and-forget
        audit insert still in flight when that loop closes leaves its
        connection mid-protocol on the server — ``active``, waiting for a Sync
        that never arrives, holding RowExclusiveLock on ``audit_log`` inside an
        implicit transaction. The next app startup's migration pass then blocks
        on that lock indefinitely (#463). Terminating the pool kills the
        backend and releases it.
        """
        pool, self._pool = self._pool, None
        if pool is None:
            return
        try:
            pool.terminate()
            return
        except RuntimeError as exc:
            if "Event loop is closed" not in str(exc):
                raise
            # The loop that owns these transports is gone, so
            # transport.abort() cannot schedule the socket close and raises
            # instead. Left there, the sockets — and the server backends
            # behind them, transaction and lock included — stay open. Close
            # them here; the backend sees EOF and aborts.
        holders = list(getattr(pool, "_holders", ()))
        live = [h for h in holders if getattr(h, "_con", None) is not None]
        closed = 0
        for holder in live:
            transport = getattr(holder._con, "_transport", None)
            # Close through the OWNING socket object, never os.close() on its
            # descriptor number: the object would still believe it owns the
            # fd, and when it is garbage-collected later it would close that
            # number again — by which point another file may have been given
            # it. That double close surfaced as "Bad file descriptor" inside
            # an unrelated YAML read several tests later.
            sock = getattr(transport, "_sock", None)
            if sock is None:
                continue
            try:
                sock.close()
            except OSError:
                pass
            closed += 1
        if live and not closed:
            # This path depends on asyncpg/asyncio private attributes
            # (_holders, _con, _transport, _sock). If a future version renames
            # any of them the loop above degrades to a no-op — and the leak
            # this method exists to stop returns with no error. Say so.
            logger.warning(
                "DirectPostgresClient.terminate(): %d live pooled connection(s) "
                "but no socket could be located to close — asyncpg internals "
                "may have changed; these connections, and any locks they hold, "
                "will leak until the process exits.",
                len(live),
            )
