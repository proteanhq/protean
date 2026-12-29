from typing import Any

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

domain = Domain(name="Documents")


# --8<-- [start:aggregate]
class Document(Aggregate):
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


class DocumentModel(
    DatabaseModel,
    part_of=Document,
    indexes=[
        Index.from_sql(
            "postgresql",
            "CREATE INDEX ix_doc_data_gin ON document USING gin (data jsonb_path_ops)",
        ),
    ],
):
    pass


# --8<-- [end:aggregate]

domain.init()
