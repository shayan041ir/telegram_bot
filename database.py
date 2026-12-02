from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession
from config import settings
from models import Base

engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def init_db():
    # MVP bootstrap. Use Alembic migrations before production deployments.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
