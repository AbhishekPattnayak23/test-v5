import asyncpg
from typing import Any, Dict, List, Optional


class AsyncPostgresService:
    """
    Base database layer.
    Responsibilities:
    - Manage connection pool
    - Execute queries
    - Return results

    No business logic. No domain-specific code.
    """

    def __init__(self, connection_url: str, min_size: int = 1, max_size: int = 10):
        self.connection_url = connection_url
        self.pool: Optional[asyncpg.Pool] = None
        self.min_size = min_size
        self.max_size = max_size

    # ------------------ Lifecycle ------------------

    async def connect(self):
        if not self.pool:
            self.pool = await asyncpg.create_pool(
                dsn=self.connection_url,
                min_size=self.min_size,
                max_size=self.max_size,
            )

    async def close(self):
        if self.pool:
            await self.pool.close()
            self.pool = None

    # ------------------ Core Execution ------------------

    async def fetch_all(self, query: str, *args) -> List[Dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(query, *args)
            return [dict(row) for row in rows]

    async def fetch_one(self, query: str, *args) -> Optional[Dict[str, Any]]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(query, *args)
            return dict(row) if row else None

    async def execute(self, query: str, *args) -> str:
        async with self.pool.acquire() as conn:
            return await conn.execute(query, *args)

    async def execute_many(self, query: str, args_list: List[tuple]) -> None:
        async with self.pool.acquire() as conn:
            await conn.executemany(query, args_list)

    # ------------------ Transactions ------------------

    async def transaction(self):
        """
        Usage:

        async with db.transaction() as conn:
            await conn.execute(...)
        """
        return self.pool.acquire()

    # ------------------ Health Check ------------------

    async def ping(self) -> bool:
        try:
            async with self.pool.acquire() as conn:
                await conn.execute("SELECT 1")
            return True
        except Exception:
            return False