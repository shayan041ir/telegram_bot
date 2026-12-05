from contextlib import asynccontextmanager

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config import settings
from migration import convert, schema

engine = create_async_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

if engine.dialect.name == "sqlite":

    @event.listens_for(engine.sync_engine, "connect")
    def sqlite_options(db, _):
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=15000")


@asynccontextmanager
async def transaction():
    async with SessionLocal() as session, session.begin():
        if engine.dialect.name == "sqlite":
            await session.execute(text("BEGIN IMMEDIATE"))
        yield session


async def init_db():
    # A database-scoped advisory lock serializes startup of bot and web workers.
    async with engine.connect() as conn:
        mysql = conn.dialect.name == "mysql"
        if mysql:
            locked = await conn.scalar(
                text("SELECT GET_LOCK(CONCAT('filmshop:', LEFT(DATABASE(), 48)), 60)")
            )
            if locked != 1:
                raise RuntimeError("Database migration lock timed out")
            await conn.commit()
        try:
            async with conn.begin():
                if conn.dialect.name == "sqlite":
                    await conn.execute(text("BEGIN IMMEDIATE"))
                await conn.run_sync(schema)
                async with SessionLocal(bind=conn) as s:
                    await convert(s)
                    await s.commit()
        finally:
            if mysql:
                await conn.execute(
                    text(
                        "SELECT RELEASE_LOCK(CONCAT('filmshop:', LEFT(DATABASE(), 48)))"
                    )
                )


if __name__ == "__main__":
    import asyncio

    async def main():
        await init_db()
        await engine.dispose()

    asyncio.run(main())
