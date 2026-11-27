"""Shared PostgreSQL connection pool for the bot's Aiven database."""
from __future__ import annotations

import asyncio
import os

import asyncpg

Pool = asyncpg.Pool

_pool: Pool | None = None
_pool_lock = asyncio.Lock()


async def create_pool() -> Pool:
    """Return the shared Aiven PostgreSQL pool, creating it on first use."""
    global _pool

    if _pool is not None:
        return _pool

    async with _pool_lock:
        if _pool is not None:
            return _pool

        database_url = os.getenv("DATABASE_URL", "").strip()
        if not database_url:
            raise RuntimeError("A variável DATABASE_URL não está configurada.")

        _pool = await asyncpg.create_pool(
            dsn=database_url,
            ssl="require",
            min_size=1,
            max_size=10,
            command_timeout=30,
            timeout=20,
        )
        return _pool


async def close_pool() -> None:
    """Close the shared pool when the bot shuts down."""
    global _pool

    async with _pool_lock:
        if _pool is not None:
            await _pool.close()
            _pool = None
