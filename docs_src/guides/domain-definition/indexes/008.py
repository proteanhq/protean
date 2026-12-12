from protean import Domain, Index
from protean.fields import Dict

domain = Domain(name="Documents")


# --8<-- [start:aggregate]
@domain.aggregate
class Document:
    data = Dict()


@domain.database_model(
    part_of=Document,
    indexes=[
        Index.from_sql(
            "postgresql",
            "CREATE INDEX ix_doc_data_gin ON document USING gin (data jsonb_path_ops)",
        ),
    ],
)
class DocumentModel:
    pass


# --8<-- [end:aggregate]
