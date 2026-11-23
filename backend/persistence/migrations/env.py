from pathlib import Path

from alembic import context
from sqlalchemy import URL, create_engine

from persistence.schema import metadata


def migrate(connection):
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    from config import settings

    path = Path(settings.audit_database_path)
    url = URL.create("sqlite+pysqlite", database=str(path))
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                migrate(connection)
        finally:
            engine.dispose()
