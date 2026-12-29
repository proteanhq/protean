# isort: skip_file
from protean import Aggregate, Domain, Index
from protean.fields import String

d = Domain()
raw = Index.from_sql
ONE = Index.from_sql("sqlite", "CREATE INDEX one ON one (email)")
RAW = [Index.from_sql("sqlite", "CREATE INDEX many ON many (email)")]
EMAIL = Index("email")
PORTABLE = [EMAIL]


def build():
    return Index.from_sql("sqlite", "CREATE INDEX built ON built (email)")


class One(Aggregate, indexes=[ONE]):
    email = String(max_length=20)


class Many(
    Aggregate,
    indexes=[*RAW],
):
    email = String(max_length=20)


class Called(
    Aggregate,
    indexes=[
        raw("sqlite", "CREATE INDEX called ON called (email)"),
        build(),
        ONE if RAW else EMAIL,
        EMAIL,
    ],
):
    email = String(max_length=20)


class Portable(Aggregate, indexes=PORTABLE):
    email = String(max_length=20)


class Spread(Aggregate, indexes=[*PORTABLE, Index("email")]):
    email = String(max_length=20)
