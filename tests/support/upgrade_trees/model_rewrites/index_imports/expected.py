# isort: skip_file
import protean
import protean.core.index as core
from protean import Aggregate, DatabaseModel, Domain, Index as Idx
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    email: str | None = field(max_length=50, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    indexes=[
        Idx.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
        protean.Index.from_sql("sqlite", "CREATE INDEX b ON customer (email)"),
        core.Index.from_sql("sqlite", "CREATE INDEX c ON customer (email)"),
    ],
):
    pass
