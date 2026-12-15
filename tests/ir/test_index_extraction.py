import pytest
from jsonschema import validate

from protean import Index, Q
from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.entity import BaseEntity
from protean.core.projection import BaseProjection
from protean.domain import Domain
from protean.fields import Identifier, Integer, String
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.ir.diff import diff_ir
from protean.ir.generators.schema import generate_element_schema


def _indexed_domain():
    domain = Domain(name="IRIndexes")

    @domain.aggregate(
        indexes=[
            Index(
                "status",
                "priority",
                desc=("priority",),
                where=Q(status="active"),
                name="ix_active",
            ),
            Index("sku", unique=True),
        ]
    )
    class Product(BaseAggregate):
        status = String(max_length=32)
        priority = Integer()
        sku = String(max_length=64)

    @domain.database_model(
        part_of=Product,
        indexes=[
            Index.from_sql("postgresql", "CREATE INDEX gx ON product (status)"),
        ],
    )
    class ProductModel(BaseDatabaseModel):
        pass

    domain.init(traverse=False)
    return domain, Product


@pytest.mark.no_test_domain
class TestIndexExtraction:
    def test_extracts_index_summaries(self):
        domain, product_cls = _indexed_domain()
        builder = IRBuilder(domain)
        indexes = builder._extract_indexes(product_cls)

        assert len(indexes) == 2
        partial = next(i for i in indexes if i.get("name") == "ix_active")
        assert partial["fields"] == ["status", "priority"]
        assert partial["desc"] == ["priority"]
        assert partial["partial"] is True

        unique = next(i for i in indexes if i.get("unique"))
        assert unique["fields"] == ["sku"]
        assert all("raw" not in i for i in indexes)

    def test_no_indexes_returns_empty(self):
        domain = Domain(name="NoIdx")

        @domain.aggregate
        class Plain(BaseAggregate):
            name = String(max_length=32)

        domain.init(traverse=False)
        builder = IRBuilder(domain)
        assert builder._extract_indexes(Plain) == []

    def test_schema_includes_x_protean_indexes(self):
        domain, _product_cls = _indexed_domain()
        ir = domain.to_ir()

        agg_ir = None
        for cluster in ir["clusters"].values():
            if cluster.get("aggregate", {}).get("name") == "Product":
                agg_ir = cluster["aggregate"]
                break
        assert agg_ir is not None

        schema = generate_element_schema(agg_ir)
        assert "x-protean-indexes" in schema
        assert len(schema["x-protean-indexes"]) == 2

    def test_an_entity_carries_its_indexes_in_its_cluster_entry(self):
        domain = Domain(name="IREntityIndexes")

        @domain.aggregate
        class Order(BaseAggregate):
            reference = String(max_length=32)

        @domain.entity(part_of=Order, indexes=[Index("sku", name="ix_line_sku")])
        class LineItem(BaseEntity):
            sku = String(max_length=64)

        domain.init(traverse=False)
        ir = domain.to_ir()

        (cluster,) = ir["clusters"].values()
        (line_item,) = cluster["entities"].values()

        assert line_item["indexes"] == [
            {"fields": ["sku"], "unique": False, "name": "ix_line_sku"}
        ]


def _database_model_entries(ir):
    (cluster,) = ir["clusters"].values()
    return list(cluster["database_models"].values())


@pytest.mark.no_test_domain
class TestRawIndexesOnTheDatabaseModelEntry:
    def test_raw_index_appears_on_the_database_model_entry(self):
        domain, _product_cls = _indexed_domain()

        (model_entry,) = _database_model_entries(domain.to_ir())

        assert model_entry["indexes"] == [
            {
                "ddl": "CREATE INDEX gx ON product (status)",
                "dialect": "postgresql",
                "raw": True,
            }
        ]

    def test_model_without_raw_indexes_has_no_indexes_key(self):
        domain = Domain(name="IRModelNoIdx")

        @domain.aggregate
        class Plain(BaseAggregate):
            name = String(max_length=32)

        @domain.database_model(part_of=Plain)
        class PlainModel(BaseDatabaseModel):
            pass

        domain.init(traverse=False)

        (model_entry,) = _database_model_entries(domain.to_ir())

        assert model_entry["name"] == "PlainModel"
        assert "indexes" not in model_entry


def _projection_domain(ddl):
    domain = Domain(name="IRProjectionModel")

    @domain.projection
    class Summary(BaseProjection):
        id = Identifier(identifier=True)
        status = String(max_length=32)

    @domain.database_model(
        part_of=Summary,
        schema_name="summaries",
        indexes=[Index.from_sql("postgresql", ddl)],
    )
    class SummaryModel(BaseDatabaseModel):
        pass

    domain.init(traverse=False)
    return domain


@pytest.mark.no_test_domain
class TestProjectionDatabaseModelEntry:
    def test_projection_group_carries_its_database_model(self):
        ir = _projection_domain("CREATE INDEX c ON summaries (status)").to_ir()

        (group,) = ir["projections"].values()
        (model_entry,) = group["database_models"].values()

        assert model_entry["name"] == "SummaryModel"
        assert model_entry["part_of"] == group["projection"]["fqn"]
        assert model_entry["schema_name"] == "summaries"
        assert model_entry["indexes"] == [
            {
                "ddl": "CREATE INDEX c ON summaries (status)",
                "dialect": "postgresql",
                "raw": True,
            }
        ]
        assert "indexes" not in group["projection"]
        validate(instance=ir, schema=load_schema())

    def test_projection_without_a_database_model_has_no_section(self):
        domain = Domain(name="IRProjectionNoModel")

        @domain.projection
        class Summary(BaseProjection):
            id = Identifier(identifier=True)

        domain.init(traverse=False)

        (group,) = domain.to_ir()["projections"].values()

        assert "database_models" not in group

    def test_diff_reports_a_raw_index_change_on_a_projection_model(self):
        left = _projection_domain("CREATE INDEX c ON summaries (status)").to_ir()
        right = _projection_domain("CREATE INDEX d ON summaries (status)").to_ir()

        (group_delta,) = diff_ir(left, right)["projections"]["changed"].values()

        (model_delta,) = group_delta["database_models"]["changed"].values()
        indexes = model_delta["attributes"]["changed"]["indexes"]
        assert indexes["left"][0]["ddl"] == "CREATE INDEX c ON summaries (status)"
        assert indexes["right"][0]["ddl"] == "CREATE INDEX d ON summaries (status)"
