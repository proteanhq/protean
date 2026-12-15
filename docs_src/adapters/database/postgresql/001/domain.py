# --8<-- [start:full]
import os

import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.adapters.database.sqlalchemy import SqlalchemyModel
from protean.fields import Integer, String

domain = Domain()
domain.config["databases"]["default"] = {
    "provider": "postgresql",
    "database_uri": os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
    ),
}


class Provider(Aggregate):
    name: String()
    age: Integer()


class ProviderCustomModel(DatabaseModel, part_of=Provider):
    name = sa.Column(sa.Text)
    age = sa.Column(sa.Integer)


domain.init()
with domain.domain_context():
    database_model_cls = domain.repository_for(Provider)._database_model
    assert issubclass(database_model_cls, SqlalchemyModel)
# --8<-- [end:full]
