"""Configure PostgreSQL migration execution for Alembic."""

from alembic import context

from db.connection import dispose_engine, get_database_url, get_engine


def run_migrations_offline() -> None:
    """Render PostgreSQL SQL without loading the driver or opening a connection."""
    url = get_database_url()
    context.configure(
        dialect_name=url.get_backend_name(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using the project's PostgreSQL engine."""
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        _run_with_connection(supplied)
        return
    engine = get_engine()
    try:
        with engine.connect() as connection:
            _run_with_connection(connection)
    finally:
        dispose_engine()


if getattr(context, "config", None) is not None:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
