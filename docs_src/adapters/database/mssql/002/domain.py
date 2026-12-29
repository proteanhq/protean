# --8<-- [start:full]
import os

from protean import Aggregate, Domain
from protean.fields import field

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
from enum import Enum


class User(Aggregate):
    # length is required here
    email: str | None = field(max_length=255, unique=True, default=None)
    bio: str | None = field(max_length=None, default=None)  # fine, not a key column


class CouponCode(Enum):
    SPRING = "SPRING"
    SUMMER = "SUMMER"


class Coupon(Aggregate):
    code: CouponCode = field(unique=True)  # raises: a key column with no length


# --8<-- [end:key_columns]


domain.init()
# --8<-- [end:full]
