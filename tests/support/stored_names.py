"""Register an element with a database model that renames its stored names."""

import types

import sqlalchemy as sa

from protean import DatabaseModel
from tests.shared import provider_adapter


def register_renamed(domain, element, renames):
    """Register ``element`` with a database model in the rename form of the adapter under test."""
    database_type = provider_adapter(domain, "default").__class__.database_type
    if database_type in ("memory", "elasticsearch"):
        body = dict(renames)
    else:
        body = {name: sa.Column(stored) for name, stored in renames.items()}
    model = types.new_class(
        f"{element.__name__}Model",
        (DatabaseModel,),
        {
            "part_of": element,
            "database_type": database_type,
            "schema_name": f"renamed_{element.__name__.lower()}",
        },
        lambda namespace: namespace.update(body),
    )
    domain.register(element)
    domain.register(model)
