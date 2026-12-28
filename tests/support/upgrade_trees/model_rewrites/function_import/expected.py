# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

d = Domain()


def count():
    import sqlalchemy as sa

    return sa.func.count()


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("full_name")
