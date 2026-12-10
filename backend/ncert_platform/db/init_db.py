"""Initialize database extensions (pgvector) and tables for local development."""

import asyncio
from sqlalchemy import text

from ncert_platform.db.base import Base, engine
import ncert_platform.db.models  # noqa: F401  # ensure all models are registered


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    print("Database initialized (pgvector enabled, tables created).")


if __name__ == "__main__":
    asyncio.run(init_db())
