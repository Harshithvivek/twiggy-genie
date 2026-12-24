from __future__ import annotations

import sys


def main() -> int:
    try:
        from sqlalchemy import inspect
        from sqlalchemy.exc import SQLAlchemyError

        from app.database import engine, init_db

        created_tables = init_db()
        table_names = sorted(inspect(engine).get_table_names())
    except (RuntimeError, SQLAlchemyError) as exc:
        print(f"Database initialization failed: {exc}", file=sys.stderr)
        return 1

    print("PostgreSQL connection verified.")
    if created_tables:
        print(f"Created tables: {', '.join(created_tables)}")
    else:
        print("No tables needed to be created.")
    print(f"Database tables ({len(table_names)}): {', '.join(table_names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
