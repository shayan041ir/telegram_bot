from contextlib import asynccontextmanager

from sqlalchemy import event, inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config import settings
from models import Base, Ledger, Shop, User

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


def migrate(conn):
    inspector = inspect(conn)
    if "products" in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns("products")}
        if "price_stars" in columns and "price_coins" not in columns:
            conn.execute(
                text("ALTER TABLE products RENAME COLUMN price_stars TO price_coins")
            )
    Base.metadata.create_all(conn)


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
                await conn.run_sync(migrate)
                async with SessionLocal(bind=conn) as s:
                    await opening_balances(s)
                    await s.commit()
        finally:
            if mysql:
                await conn.execute(
                    text(
                        "SELECT RELEASE_LOCK(CONCAT('filmshop:', LEFT(DATABASE(), 48)))"
                    )
                )


async def opening_balances(s):
    if not await s.get(Shop, 1):
        s.add(Shop(id=1))
    # Existing balances become opening entries once, before serving requests.
    users = select(User).where(
        User.coin_balance != 0,
        ~select(Ledger.id).where(Ledger.user_id == User.id).exists(),
    )
    for user in (await s.scalars(users)).all():
        s.add(
            Ledger(
                user_id=user.id,
                delta=user.coin_balance,
                reference=f"opening:{user.id}",
                note="مانده انتقالی",
            )
        )


if __name__ == "__main__":
    import asyncio

    async def main():
        await init_db()
        await engine.dispose()

    asyncio.run(main())
