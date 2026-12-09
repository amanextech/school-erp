"""Request-scoped sessions.

Transaction rule: the application service that performs an operation calls
``session.commit()`` (or uses ``with session.begin():``). Nothing commits on its
behalf, and repository read methods must never commit. Anything not committed is
rolled back when the request ends.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.config import app_settings, authority_settings
from app.db.engine import create_database_engine


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """The application engine, built on first use with application credentials."""
    return create_database_engine(app_settings())


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: ``session: Session = Depends(get_session)``."""
    with get_session_factory()() as session:
        try:
            yield session
        except BaseException:
            session.rollback()
            raise


@lru_cache(maxsize=1)
def get_authority_engine() -> Engine:
    """For operations marked ``authority_operation``; nothing else should use it."""
    return create_database_engine(authority_settings())


@lru_cache(maxsize=1)
def get_authority_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_authority_engine(), expire_on_commit=False)


def get_authority_session() -> Iterator[Session]:
    """FastAPI dependency for changes to identity, roles, grants and organizations."""
    with get_authority_session_factory()() as session:
        try:
            yield session
        except BaseException:
            session.rollback()
            raise


def dispose_engine() -> None:
    """Close pooled connections (application shutdown, or tests changing settings)."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    if get_authority_engine.cache_info().currsize:
        get_authority_engine().dispose()
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    get_authority_session_factory.cache_clear()
    get_authority_engine.cache_clear()
