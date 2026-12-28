# isort: skip_file
import protean
import protean.core.index as core
from protean import Domain, Index as Idx
from protean.fields import String

d = Domain()


@d.aggregate(
    indexes=[
        Idx.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
        protean.Index.from_sql("sqlite", "CREATE INDEX b ON customer (email)"),
        core.Index.from_sql("sqlite", "CREATE INDEX c ON customer (email)"),
    ],
)
class Customer:
    email = String(max_length=50)
