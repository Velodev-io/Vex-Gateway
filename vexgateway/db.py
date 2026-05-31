"""Database configuration and helper utilities.

Establishes SQLite connections, initializes schema, and provides clean sessions.
"""

import contextlib
import json
import os
from datetime import datetime, timezone
from typing import Any
import aiosqlite

from vexgateway.models import (
    AuthStrategy,
    ProviderConfig,
    ProviderHealth,
    ProviderHealthStatus,
    ProviderType,
)


@contextlib.asynccontextmanager
async def _get_conn(db_path: str):
    """Connect to SQLite database and apply pragmas as an async context manager."""
    async with aiosqlite.connect(db_path) as conn:
        # Enable WAL mode, set synchronous write to NORMAL, and enforce foreign keys
        await conn.execute("PRAGMA journal_mode = WAL;")
        await conn.execute("PRAGMA synchronous = NORMAL;")
        await conn.execute("PRAGMA foreign_keys = ON;")
        yield conn


async def init_db(db_path: str) -> None:
    """Initialize the database directories and apply tables schema."""
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    async with _get_conn(db_path) as conn:
        # Create providers table
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS providers (
                provider_id TEXT PRIMARY KEY,
                provider_type TEXT NOT NULL,
                base_url TEXT NOT NULL,
                auth_strategy TEXT NOT NULL,
                api_key_ref TEXT,
                enabled INTEGER NOT NULL,
                priority INTEGER NOT NULL,
                model_map TEXT NOT NULL,
                capabilities TEXT NOT NULL,
                timeout_seconds INTEGER NOT NULL,
                max_retries INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

        # Create provider_health table
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS provider_health (
                provider_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                last_check_at TEXT NOT NULL,
                error_rate REAL NOT NULL,
                avg_latency_ms REAL,
                consecutive_failures INTEGER NOT NULL,
                history TEXT NOT NULL DEFAULT '{}',
                FOREIGN KEY (provider_id) REFERENCES providers (provider_id) ON DELETE CASCADE
            );
            """
        )

        # Apply indexes
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_providers_enabled_priority
            ON providers(enabled, priority);
            """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_providers_type
            ON providers(provider_type);
            """
        )

        # Create usage_metrics table
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_metrics (
                request_id TEXT PRIMARY KEY,
                session_id TEXT,
                provider_id TEXT NOT NULL,
                normalized_model TEXT,
                upstream_model TEXT,
                task_type TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL,
                completion_tokens INTEGER NOT NULL,
                total_tokens INTEGER NOT NULL,
                latency_ms INTEGER NOT NULL,
                estimated_cost REAL NOT NULL,
                fallback_used INTEGER NOT NULL,
                timestamp TEXT NOT NULL
            );
            """
        )
        # Create indexes on session_id and provider_id for performance
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_usage_metrics_session
            ON usage_metrics(session_id);
            """
        )
        await conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_usage_metrics_provider
            ON usage_metrics(provider_id);
            """
        )
        await conn.commit()


def _row_to_provider(row: sqlite3.Row) -> ProviderConfig:
    """Map a DB row back to a ProviderConfig object."""
    return ProviderConfig(
        provider_id=row[0],
        provider_type=ProviderType(row[1]),
        base_url=row[2],
        auth_strategy=AuthStrategy(row[3]),
        api_key_ref=row[4],
        enabled=bool(row[5]),
        priority=row[6],
        model_map=json.loads(row[7]),
        capabilities=json.loads(row[8]),
        timeout_seconds=row[9],
        max_retries=row[10],
        created_at=datetime.fromisoformat(row[11]),
        updated_at=datetime.fromisoformat(row[12]),
    )


def _row_to_health(row: sqlite3.Row) -> ProviderHealth:
    """Map a DB row back to a ProviderHealth object."""
    return ProviderHealth(
        provider_id=row[0],
        status=ProviderHealthStatus(row[1]),
        last_check_at=datetime.fromisoformat(row[2]),
        error_rate=row[3],
        avg_latency_ms=row[4],
        consecutive_failures=row[5],
        history=row[6],
    )


async def insert_provider(db_path: str, provider: ProviderConfig) -> None:
    """Insert a new provider into the database."""
    async with _get_conn(db_path) as conn:
        try:
            await conn.execute(
                """
                INSERT INTO providers (
                    provider_id, provider_type, base_url, auth_strategy, api_key_ref,
                    enabled, priority, model_map, capabilities, timeout_seconds,
                    max_retries, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    provider.provider_id,
                    provider.provider_type.value,
                    provider.base_url,
                    provider.auth_strategy.value,
                    provider.api_key_ref,
                    1 if provider.enabled else 0,
                    provider.priority,
                    json.dumps(provider.model_map),
                    json.dumps(provider.capabilities),
                    provider.timeout_seconds,
                    provider.max_retries,
                    provider.created_at.isoformat(),
                    provider.updated_at.isoformat(),
                ),
            )
            await conn.commit()
        except aiosqlite.IntegrityError as e:
            raise ValueError(f"Provider '{provider.provider_id}' already exists.") from e


async def get_provider_by_id(db_path: str, provider_id: str) -> ProviderConfig | None:
    """Retrieve a single provider from database."""
    async with _get_conn(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM providers WHERE provider_id = ?;", (provider_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return _row_to_provider(row)
            return None


async def list_providers(db_path: str, enabled_only: bool = False) -> list[ProviderConfig]:
    """Retrieve all providers from database ordered by enabled state first, then priority, then ID."""
    async with _get_conn(db_path) as conn:
        query = "SELECT * FROM providers"
        params = ()
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY enabled DESC, priority ASC, provider_id ASC;"

        async with conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [_row_to_provider(row) for row in rows]


async def update_provider(
    db_path: str, provider_id: str, fields: dict[str, Any]
) -> ProviderConfig | None:
    """Update non-null fields of a provider and update the updated_at timestamp."""
    if not fields:
        return await get_provider_by_id(db_path, provider_id)

    async with _get_conn(db_path) as conn:
        # Check if provider exists
        async with conn.execute(
            "SELECT 1 FROM providers WHERE provider_id = ?;", (provider_id,)
        ) as cursor:
            exists = await cursor.fetchone()
            if not exists:
                return None

        query_parts = []
        params = []
        for key, value in fields.items():
            query_parts.append(f"{key} = ?")
            if key in ("model_map", "capabilities"):
                params.append(json.dumps(value))
            elif key == "enabled":
                params.append(1 if value else 0)
            else:
                params.append(value)

        # Always update updated_at
        now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        query_parts.append("updated_at = ?")
        params.append(now)

        params.append(provider_id)
        update_query = f"UPDATE providers SET {', '.join(query_parts)} WHERE provider_id = ?;"

        await conn.execute(update_query, params)
        await conn.commit()

    return await get_provider_by_id(db_path, provider_id)


async def delete_provider(db_path: str, provider_id: str) -> bool:
    """Remove a provider from database. Cascade delete should clean health record."""
    async with _get_conn(db_path) as conn:
        async with conn.execute(
            "SELECT 1 FROM providers WHERE provider_id = ?;", (provider_id,)
        ) as cursor:
            exists = await cursor.fetchone()
            if not exists:
                return False

        await conn.execute("DELETE FROM providers WHERE provider_id = ?;", (provider_id,))
        await conn.commit()
        return True


async def upsert_provider_health(db_path: str, health: ProviderHealth) -> None:
    """Insert or update health telemetry records for a provider."""
    async with _get_conn(db_path) as conn:
        await conn.execute(
            """
            INSERT INTO provider_health (
                provider_id, status, last_check_at, error_rate, avg_latency_ms, consecutive_failures, history
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider_id) DO UPDATE SET
                status = excluded.status,
                last_check_at = excluded.last_check_at,
                error_rate = excluded.error_rate,
                avg_latency_ms = excluded.avg_latency_ms,
                consecutive_failures = excluded.consecutive_failures,
                history = excluded.history;
            """,
            (
                health.provider_id,
                health.status.value,
                health.last_check_at.isoformat(),
                health.error_rate,
                health.avg_latency_ms,
                health.consecutive_failures,
                health.history,
            ),
        )
        await conn.commit()


async def get_provider_health(db_path: str, provider_id: str) -> ProviderHealth | None:
    """Retrieve health state for a single provider."""
    async with _get_conn(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM provider_health WHERE provider_id = ?;", (provider_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return _row_to_health(row)
            return None


async def list_provider_health(db_path: str) -> list[ProviderHealth]:
    """Retrieve health states for all recorded providers."""
    async with _get_conn(db_path) as conn:
        async with conn.execute("SELECT * FROM provider_health;") as cursor:
            rows = await cursor.fetchall()
            return [_row_to_health(row) for row in rows]


async def check_db(db_path: str) -> bool:
    """Verify that the database is accessible and responsive."""
    try:
        async with _get_conn(db_path) as conn:
            async with conn.execute("SELECT 1 FROM providers LIMIT 1;") as cursor:
                await cursor.fetchone()
                return True
    except Exception:
        return False


async def insert_usage_metric(db_path: str, metric: dict[str, Any]) -> None:
    """Insert a usage metric record into the database."""
    async with _get_conn(db_path) as conn:
        await conn.execute(
            """
            INSERT INTO usage_metrics (
                request_id, session_id, provider_id, normalized_model, upstream_model,
                task_type, prompt_tokens, completion_tokens, total_tokens, latency_ms,
                estimated_cost, fallback_used, timestamp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                metric["request_id"],
                metric["session_id"],
                metric["provider_id"],
                metric["normalized_model"],
                metric["upstream_model"],
                metric["task_type"],
                metric["prompt_tokens"],
                metric["completion_tokens"],
                metric["total_tokens"],
                metric["latency_ms"],
                metric["estimated_cost"],
                1 if metric["fallback_used"] else 0,
                metric["timestamp"],
            ),
        )
        await conn.commit()


async def get_usage_summary(
    db_path: str, session_id: str | None = None, provider_id: str | None = None
) -> dict[str, Any]:
    """Get summarized usage metrics optionally filtered by session or provider."""
    async with _get_conn(db_path) as conn:
        query = """
            SELECT 
                COUNT(*) as total_requests,
                SUM(prompt_tokens) as total_prompt_tokens,
                SUM(completion_tokens) as total_completion_tokens,
                SUM(total_tokens) as total_tokens,
                SUM(estimated_cost) as total_estimated_cost,
                AVG(latency_ms) as avg_latency_ms,
                SUM(fallback_used) as fallback_count
            FROM usage_metrics
        """
        conditions = []
        params = []
        if session_id is not None:
            conditions.append("session_id = ?")
            params.append(session_id)
        if provider_id is not None:
            conditions.append("provider_id = ?")
            params.append(provider_id)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        async with conn.execute(query, params) as cursor:
            row = await cursor.fetchone()
            if row and row[0] > 0:
                return {
                    "total_requests": row[0],
                    "total_prompt_tokens": row[1] or 0,
                    "total_completion_tokens": row[2] or 0,
                    "total_tokens": row[3] or 0,
                    "total_estimated_cost": row[4] or 0.0,
                    "avg_latency_ms": row[5] or 0.0,
                    "fallback_count": row[6] or 0,
                }
            return {
                "total_requests": 0,
                "total_prompt_tokens": 0,
                "total_completion_tokens": 0,
                "total_tokens": 0,
                "total_estimated_cost": 0.0,
                "avg_latency_ms": 0.0,
                "fallback_count": 0,
            }


async def list_usage_metrics(
    db_path: str, session_id: str | None = None, provider_id: str | None = None
) -> list[dict[str, Any]]:
    """List individual usage metrics records optionally filtered by session or provider."""
    async with _get_conn(db_path) as conn:
        query = "SELECT * FROM usage_metrics"
        conditions = []
        params = []
        if session_id is not None:
            conditions.append("session_id = ?")
            params.append(session_id)
        if provider_id is not None:
            conditions.append("provider_id = ?")
            params.append(provider_id)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY timestamp DESC"

        async with conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "request_id": row[0],
                    "session_id": row[1],
                    "provider_id": row[2],
                    "normalized_model": row[3],
                    "upstream_model": row[4],
                    "task_type": row[5],
                    "prompt_tokens": row[6],
                    "completion_tokens": row[7],
                    "total_tokens": row[8],
                    "latency_ms": row[9],
                    "estimated_cost": row[10],
                    "fallback_used": bool(row[11]),
                    "timestamp": row[12],
                }
                for row in rows
            ]

