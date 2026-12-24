from __future__ import annotations

import os
from collections.abc import Generator
from importlib import import_module
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_FILE)


def _database_url() -> str:
    value = os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError(
            f"DATABASE_URL is not set. Add it to {ENV_FILE} or the process environment."
        )

    scheme, separator, remainder = value.partition("://")
    if separator:
        authority, slash, path = remainder.partition("/")
        credentials, at, host = authority.rpartition("@")
        if at and "@" in credentials:
            credentials = credentials.replace("@", "%40")
            value = f"{scheme}://{credentials}@{host}{slash}{path}"

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError(
            "DATABASE_URL could not be parsed. URL-encode reserved characters "
            "in the username or password (for example, @ as %40)."
        ) from None
    if url.drivername != "postgresql+psycopg":
        raise RuntimeError(
            "DATABASE_URL must use PostgreSQL with psycopg "
            "(postgresql+psycopg://...). SQLite is not supported."
        )
    return value


DATABASE_URL = _database_url()
engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def verify_database_connection() -> None:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise RuntimeError(
            "Could not connect to PostgreSQL. Check that the service is running "
            "and that DATABASE_URL credentials and URL-encoding are correct."
        ) from None


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> list[str]:
    import_module("app.models")

    verify_database_connection()
    existing_tables = set(inspect(engine).get_table_names())
    Base.metadata.create_all(bind=engine)
    return sorted(set(inspect(engine).get_table_names()) - existing_tables)
