"""Shared, lazily connected PostgreSQL pool for the bot's Neon database."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
import time
from typing import Any, AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

Pool = asyncpg.Pool

DATABASE_UNAVAILABLE_MESSAGE = (
    "O banco de dados do bot está inativo, digitado incorretamente ou "
    "simplesmente falhou. Informe ao desenvolvedor."
)


class DatabaseUnavailable(RuntimeError):
    """The configured PostgreSQL service cannot currently be reached."""

    def __init__(self, message: str = DATABASE_UNAVAILABLE_MESSAGE) -> None:
        super().__init__(message)


def _is_connection_error(error: BaseException) -> bool:
    connection_error_types = (
        asyncpg.PostgresConnectionError,
        asyncpg.InterfaceError,
        OSError,
        TimeoutError,
        asyncio.TimeoutError,
    )
    return isinstance(error, connection_error_types)


def is_database_unavailable(error: BaseException | None) -> bool:
    """Recognize database outages, including errors wrapped by a cog."""
    seen: set[int] = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, DatabaseUnavailable) or _is_connection_error(current):
            return True
        original = getattr(current, "original", None)
        current = original or current.__cause__ or current.__context__
    return False


def _neon_dsn(database_url: str) -> str:
    """Normalize Neon Console URLs for asyncpg while preserving credentials."""
    parts = urlsplit(database_url)
    if not parts.scheme or not parts.netloc or not parts.path:
        raise ValueError("DATABASE_URL não parece uma URL PostgreSQL válida.")

    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() != "channel_binding"
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


class _SharedPool:
    """Reconnect on demand so database downtime does not prevent cog loading."""

    def __init__(self) -> None:
        self._pool: Pool | None = None
        self._lock = asyncio.Lock()
        self._retry_after = 0.0
        self._last_error: BaseException | None = None

    def _raise_unavailable(self) -> None:
        if self._last_error is not None:
            raise DatabaseUnavailable() from self._last_error
        raise DatabaseUnavailable()

    async def _get_pool(self) -> Pool:
        if self._pool is not None and not self._pool.is_closing():
            return self._pool
        if time.monotonic() < self._retry_after:
            self._raise_unavailable()

        async with self._lock:
            if self._pool is not None and not self._pool.is_closing():
                return self._pool
            if time.monotonic() < self._retry_after:
                self._raise_unavailable()

            database_url = os.getenv("DATABASE_URL", "").strip()
            if not database_url:
                print("[DATABASE] DATABASE_URL não está configurada.", flush=True)
                raise DatabaseUnavailable() from RuntimeError(
                    "DATABASE_URL não está configurada."
                )

            try:
                self._pool = await asyncpg.create_pool(
                    dsn=_neon_dsn(database_url),
                    ssl="require",
                    min_size=1,
                    max_size=10,
                    command_timeout=30,
                    timeout=20,
                )
                self._last_error = None
                self._retry_after = 0.0
            except Exception as error:
                self._pool = None
                self._last_error = error
                self._retry_after = time.monotonic() + 5.0
                print(
                    "[DATABASE] Falha ao conectar ao PostgreSQL do Neon "
                    f"({type(error).__name__}: {error}).",
                    flush=True,
                )
                raise DatabaseUnavailable() from error
            return self._pool

    async def _invalidate(self) -> None:
        async with self._lock:
            pool, self._pool = self._pool, None
            self._retry_after = time.monotonic() + 3.0
        if pool is not None:
            pool.terminate()

    async def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        try:
            pool = await self._get_pool()
            return await getattr(pool, method)(*args, **kwargs)
        except DatabaseUnavailable:
            raise
        except Exception as error:
            if _is_connection_error(error):
                await self._invalidate()
                raise DatabaseUnavailable() from error
            raise

    async def execute(self, *args: Any, **kwargs: Any) -> str:
        return await self._call("execute", *args, **kwargs)

    async def executemany(self, *args: Any, **kwargs: Any) -> None:
        return await self._call("executemany", *args, **kwargs)

    async def fetch(self, *args: Any, **kwargs: Any) -> list[Any]:
        return await self._call("fetch", *args, **kwargs)

    async def fetchrow(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("fetchrow", *args, **kwargs)

    async def fetchval(self, *args: Any, **kwargs: Any) -> Any:
        return await self._call("fetchval", *args, **kwargs)

    @asynccontextmanager
    async def acquire(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        try:
            pool = await self._get_pool()
            async with pool.acquire(*args, **kwargs) as connection:
                yield connection
        except DatabaseUnavailable:
            raise
        except Exception as error:
            if _is_connection_error(error):
                await self._invalidate()
                raise DatabaseUnavailable() from error
            raise

    async def close(self) -> None:
        async with self._lock:
            pool, self._pool = self._pool, None
            self._retry_after = 0.0
            self._last_error = None
        if pool is not None:
            await pool.close()


_shared_pool = _SharedPool()


async def create_pool() -> _SharedPool:
    """Return a shared lazy pool; connection failures surface on DB use."""
    return _shared_pool


async def close_pool() -> None:
    await _shared_pool.close()


async def respond_database_unavailable(target: Any) -> None:
    """Send the standard outage message to a Discord interaction or context."""
    response = getattr(target, "response", None)
    if response is not None:
        if response.is_done():
            await target.followup.send(
                DATABASE_UNAVAILABLE_MESSAGE,
                ephemeral=True,
            )
        else:
            await response.send_message(
                DATABASE_UNAVAILABLE_MESSAGE,
                ephemeral=True,
            )
        return

    await target.send(DATABASE_UNAVAILABLE_MESSAGE)
