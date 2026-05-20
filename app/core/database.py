from sqlmodel import SQLModel, create_engine, Session

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_timeout=30,
    pool_recycle=1800,
)


def create_db_and_tables() -> None:
    """Create tables from SQLModel metadata.

    WARNING: This is for TEST USE ONLY.
    In production, use Alembic migrations: `alembic upgrade head`
    """
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
