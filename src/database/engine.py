"""Database engine and session management for SENTINEL."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.core.config import get_settings


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for SENTINEL ORM models."""


def _configure_sqlite_connection(dbapi_conn: object, _connection_record: object, busy_timeout_ms: int) -> None:
    cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)};")
    cursor.close()


def create_sentinel_engine(database_url: str | None = None, busy_timeout_ms: int | None = None) -> Engine:
    settings = get_settings()
    url = database_url or settings.database_url
    timeout_ms = busy_timeout_ms if busy_timeout_ms is not None else settings.sqlite_busy_timeout_ms

    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        # Ensure parent directory exists for file-backed SQLite DBs
        if url.startswith("sqlite:///") and not url.endswith(":memory:"):
            db_path = Path(url.replace("sqlite:///", "", 1))
            db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )

    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _on_sqlite_connect(dbapi_conn: object, connection_record: object) -> None:
            _configure_sqlite_connection(dbapi_conn, connection_record, timeout_ms)

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create all tables and enforce append-only SQLite triggers on audit_logs."""
    import src.database.models  # noqa: F401  (register ORM metadata)

    Base.metadata.create_all(bind=engine)

    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update "
                    "BEFORE UPDATE ON audit_logs "
                    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only and immutable'); END;"
                )
            )
            conn.execute(
                text(
                    "CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete "
                    "BEFORE DELETE ON audit_logs "
                    "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only and immutable'); END;"
                )
            )


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Provide a transactional database session scope."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
