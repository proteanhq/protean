from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import Identifier, String

d = Domain()
TABLE_NAME = "customers"
DIALECT = "sqlite"
OPTIONS = {"abstract": False}
OTHERS = [Index("email")]
RAW = [Index.from_sql("sqlite", "CREATE INDEX raw ON raw (email)")]


@d.aggregate(schema_name=TABLE_NAME)
class Constant:
    constant = String(referenced_as="constant_name")


@d.aggregate(indexes=RAW)
class Named:
    email = String(max_length=20)


@d.aggregate(
    indexes=[
        *OTHERS,
        Index.from_sql("sqlite", "CREATE INDEX spread ON spread (email)"),
    ]
)
class Spread:
    email = String(max_length=20)


@d.aggregate(
    indexes=[
        Index.from_sql(DIALECT, "CREATE INDEX dialect ON dialect (email)"),
        Index("email"),
    ]
)
class Dialect:
    email = String(max_length=20)


class Unpacked(
    Aggregate,
    schema_name="unpacked",
    **OPTIONS,
):
    email = String(max_length=20)


@d.projection(
    cache="default",
    schema_name="cached",
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX cached ON cached (email)"),
    ],
)
class Cached:
    key = Identifier(identifier=True)


@d.aggregate(
    abstract=True,
    schema_name="base",
)
class Base:
    email = String(max_length=20)


@d.aggregate(
    schema_name="taken",
)
class Taken:
    email = String(max_length=20)


TakenModel = None


@d.aggregate(
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX listed ON listed (email)"),
    ]
)
class Listed:
    email = String(max_length=20)


class ListedSqliteModel(
    DatabaseModel, part_of=Listed, database_type="sqlite", indexes=RAW
):
    pass


def ddl(name):
    @d.aggregate(
        indexes=[
            Index.from_sql("sqlite", f"CREATE INDEX {name} ON local (email)"),
        ]
    )
    class Local:
        email = String(max_length=20)

    return Local
