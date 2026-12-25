from fastapi import Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def make_pool(database_url: str) -> ConnectionPool:
    # PostgresSaver and the API share these settings: autocommit, dict rows,
    # and no prepared statements (required behind Supabase's poolers).
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=10,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
        open=False,
    )


CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def lock_checkpoint_tables(pool: ConnectionPool) -> None:
    """LangGraph creates its tables in `public`, which Supabase exposes to browsers. Row level security
    with no policy closes them; the backend owns them, so it is unaffected."""
    with pool.connection() as conn:
        for table in CHECKPOINT_TABLES:
            conn.execute(f"alter table if exists {table} enable row level security")


def get_pool(request: Request) -> ConnectionPool:
    return request.app.state.pool
