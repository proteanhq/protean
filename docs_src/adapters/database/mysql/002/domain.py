# --8<-- [start:full]
import os

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import Dict, String

domain = Domain(name="Preferences")
domain.config["databases"]["default"] = {
    "provider": "mysql",
    "database_uri": os.environ.get(
        "MYSQL_URL", "mysql+pymysql://root:protean@localhost:3306/protean"
    ),
}


class User(Aggregate):
    name: String(max_length=100)
    preferences: Dict()


class UserModel(DatabaseModel, part_of=User):
    name = sa.Column(mysql.VARCHAR(100))
    preferences = sa.Column(mysql.JSON)


domain.init()
# --8<-- [end:full]
