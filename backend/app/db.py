from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC
from decimal import Decimal
from pathlib import Path

from sqlalchemy import DateTime, String, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from .config import get_settings


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator):
    """Exact INR amounts: stored as text, always surfaced as Decimal (never float)."""

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(Decimal(str(value)).quantize(Decimal("0.01")))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetimes on every backend (SQLite drops tzinfo otherwise)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def normalise_url(url: str) -> str:
    """Accepts the URLs hosting dashboards hand out (postgres://, postgresql://) and selects the psycopg 3 driver."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            url = "postgresql+psycopg://" + url[len(old):]
            break
    if url.startswith("postgresql") and "?" in url:
        # Marketplace pooler URLs carry provider-only params (e.g. supa=...) that libpq rejects.
        from urllib.parse import parse_qsl, urlencode

        base, query = url.split("?", 1)
        kept = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != "supa"]
        url = base + ("?" + urlencode(kept) if kept else "")
    return url


def init_engine(url: str | None = None) -> Engine:
    global _engine, _SessionLocal
    settings = get_settings()
    url = normalise_url(url or settings.effective_database_url)
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if url.startswith("postgresql"):
        # prepare_threshold=None: poolers in transaction mode (Supabase, pgbouncer) cannot keep prepared statements.
        kwargs["connect_args"] = {"prepare_threshold": None, "connect_timeout": 10}
        kwargs.update(pool_size=2, max_overflow=3, pool_recycle=240)
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url.endswith("sqlite://"):
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
        else:
            path = url.replace("sqlite:///", "", 1)
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(url, **kwargs)
    if url.startswith("postgresql") and settings.db_schema:
        with _engine.begin() as conn:
            conn.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{settings.db_schema}"')
        _engine = _engine.execution_options(schema_translate_map={None: settings.db_schema})
    if url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _fk_pragma(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


def session_factory() -> sessionmaker[Session]:
    if _SessionLocal is None:
        init_engine()
    assert _SessionLocal is not None
    return _SessionLocal


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()


def create_all() -> None:
    from sqlalchemy.exc import DBAPIError

    from . import models  # noqa: F401  (register tables)

    try:
        Base.metadata.create_all(get_engine())
    except DBAPIError:  # two cold starts creating tables at once: the loser retries and finds them present
        Base.metadata.create_all(get_engine())
