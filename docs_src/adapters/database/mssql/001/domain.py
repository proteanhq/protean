# --8<-- [start:full]
import os

import sqlalchemy as sa
from sqlalchemy.dialects import mssql

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

domain = Domain(name="Accounts")
domain.config["databases"]["default"] = {
    "provider": "mssql",
    "database_uri": os.environ.get(
        "MSSQL_URL",
        "mssql+pyodbc://sa:Protean123!@localhost:1433/master"
        "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes",
    ),
}


class User(Aggregate):
    name: String(max_length=100)
    email: String(max_length=255)


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(mssql.NVARCHAR(100))
    email = sa.Column(mssql.NVARCHAR(255), unique=True)


domain.init()
# --8<-- [end:full]
