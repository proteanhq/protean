# --8<-- [start:full]
import os

from protean import Aggregate, Domain
from protean.fields import String, field

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "mssql",
    "database_uri": os.environ.get(
        "MSSQL_URL",
        "mssql+pyodbc://sa:Protean123!@localhost:1433/master"
        "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes",
    ),
}


# --8<-- [start:key_columns]
class User(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)  # length is required here
    bio: str | None = field(max_length=None, default=None)  # fine, not a key column


class Coupon(Aggregate):
    code: String(max_length=None, unique=True)  # raises: a key column with no length


# --8<-- [end:key_columns]


domain.init()
# --8<-- [end:full]
