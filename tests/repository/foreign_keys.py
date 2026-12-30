"""Foreign key constraints for the repository tests. Protean creates none of its own."""

import pytest
from sqlalchemy import ForeignKeyConstraint, event

from tests.shared import provider_adapter


def _enforce_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys = ON")


def recreate_with_foreign_key(domain, element, column, **options):
    """Recreate the schema with an enforced foreign key from ``column`` of ``element`` to its ``id``.

    ``options`` go to ``ForeignKeyConstraint``. Skips the test when the provider has no
    foreign keys.
    """
    provider = provider_adapter(domain, "default")
    engine = getattr(provider, "_engine", None)
    if engine is None:
        pytest.skip("the provider has no foreign keys")
    provider.drop_schema()
    table = domain.repository_for(element)._database_model.__table__
    link = table.c[column]
    # SQL Server requires both columns of a foreign key to have the same type.
    link.type = table.c.id.type
    table.append_constraint(ForeignKeyConstraint([link], [table.c.id], **options))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enforce_foreign_keys)
        engine.dispose()
    provider.create_schema()
