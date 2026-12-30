# --8<-- [start:full]
import os

from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "mysql",
    "database_uri": os.environ.get(
        "MYSQL_URL", "mysql+pymysql://root:protean@localhost:3306/protean"
    ),
}


# --8<-- [start:key_columns]
class User(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)  # fine
    bio: str | None = field(max_length=4000, default=None)  # fine, not a key column
    # raises: past the key limit
    token: str | None = field(max_length=1000, unique=True, default=None)


# --8<-- [end:key_columns]


# --8<-- [start:composite_index]
class Document(Aggregate, indexes=[Index("tenant", "slug")]):
    tenant: str | None = field(max_length=500, default=None)  # 2000 bytes
    # 2000 bytes, and 4000 together: raises
    slug: str | None = field(max_length=500, default=None)


# --8<-- [end:composite_index]
domain.init()
# --8<-- [end:full]
