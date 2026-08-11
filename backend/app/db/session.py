"""Database session management."""

import time
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

# Ensure all table models are registered on SQLModel.metadata
from app.db import models as _models  # noqa: F401

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        settings.ensure_dirs()
        url = f"sqlite:///{settings.sqlite_path}"
        _engine = create_engine(
            url,
            echo=False,
            # SQLite is single-writer. The agent opens several short-lived
            # sessions per request (one per tool call) that can overlap
            # with background ingestion writes — without WAL + a real busy
            # timeout, concurrent writers hit "database is locked" instead
            # of just waiting their turn.
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

    return _engine


def init_db() -> None:
    engine = get_engine()
    SQLModel.metadata.create_all(engine)


def get_session() -> Generator[Session, None, None]:
    with Session(get_engine()) as session:
        yield session


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    session = Session(get_engine())
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def run_with_retry(work, retries: int = 5, base_delay: float = 0.2) -> None:
    """Run a unit of work against a fresh Session, retrying on transient
    SQLite lock errors. SQLite's busy_timeout should absorb lock contention
    on its own, but hasn't fully eliminated "database is locked" under real
    concurrent load in this app (agent tool calls + background ingestion
    writing at the same time) — this is a second layer so a transient lock
    surfaces as a short delay, not a 500.

    `work` is called as `work(session)` and must not commit itself — each
    retry gets a brand-new session/transaction, so `work` should build its
    objects fresh each call rather than reuse state from a prior attempt
    (a rolled-back session can't safely resume a partially-flushed object
    graph)."""
    for attempt in range(retries):
        session = Session(get_engine())
        try:
            work(session)
            session.commit()
            return
        except OperationalError as e:
            session.rollback()
            if "locked" not in str(e).lower() or attempt == retries - 1:
                raise
            time.sleep(base_delay * (2**attempt))
        finally:
            session.close()
