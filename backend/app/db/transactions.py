from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def acquire_sqlite_write_lock(session: AsyncSession) -> None:
    """Serialize a critical read-then-write transaction on file-backed SQLite."""
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(text("BEGIN IMMEDIATE"))
