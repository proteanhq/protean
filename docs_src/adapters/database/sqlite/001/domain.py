# --8<-- [start:full]
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///test.db",
}


class User(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(sa.String(100))
    email = sa.Column(sa.String(255), unique=True)


domain.init()
# --8<-- [end:full]
