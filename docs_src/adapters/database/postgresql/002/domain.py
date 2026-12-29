# --8<-- [start:full]
import os

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "postgresql",
    "database_uri": os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
    ),
}


class User(Aggregate):
    name: str | None = field(max_length=50, default=None)
    age: int | None = None


class UserModel(DatabaseModel, part_of=User, schema_name="users"):
    pass


domain.init()
# --8<-- [end:full]


# --8<-- [start:raw]
def users_older_than(age):
    return domain.databases["default"].raw(
        "SELECT * FROM users WHERE age > :age", {"age": age}
    )


# --8<-- [end:raw]
