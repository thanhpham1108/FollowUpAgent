"""Lazy aliases for existing callers of the database module."""

from typing import TYPE_CHECKING

from app.persistence.session import get_engine, get_session_factory
from app.persistence.session import open_session as get_db
from app.persistence.tables import Base

if TYPE_CHECKING:
    engine = get_engine()
    SessionLocal = get_session_factory()


__all__ = ["Base", "SessionLocal", "engine", "get_db"]


def __getattr__(name: str):
    if name == "engine":
        return get_engine()
    if name == "SessionLocal":
        return get_session_factory()
    raise AttributeError(name)
