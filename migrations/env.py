"""Run migrations on the configured lab or a caller-owned test connection."""

from alembic import context

from bugreplay.storage import connect_lab
from bugreplay.storage.schema import metadata


def migrate(connection):
    context.configure(connection=connection, target_metadata=metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


provided = context.config.attributes.get("connection")
if provided is not None:
    migrate(provided)
else:
    engine = connect_lab()
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()
