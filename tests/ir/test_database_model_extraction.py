import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, DatabaseModel, Domain, Entity, Projection
from protean.fields import auto, field
from protean.ir import load_schema
from protean.ir.builder import IRBuilder

from .elements import build_database_model_domain


@pytest.fixture
def db_model_ir():
    domain = build_database_model_domain()
    builder = IRBuilder(domain)
    return builder.build()


@pytest.fixture
def customer_cluster(db_model_ir):
    clusters = db_model_ir["clusters"]
    for cluster in clusters.values():
        if cluster["aggregate"]["name"] == "Customer":
            return cluster
    pytest.fail("Customer cluster not found in IR")


@pytest.fixture
def database_models(customer_cluster):
    return customer_cluster["database_models"]


@pytest.mark.no_test_domain
class TestDatabaseModelExtraction:
    def test_database_models_present(self, database_models):
        assert len(database_models) == 2

    def test_customer_model_element_type(self, database_models):
        model = self._find_model(database_models, "CustomerModel")
        assert model["element_type"] == "DATABASE_MODEL"

    def test_customer_model_name(self, database_models):
        model = self._find_model(database_models, "CustomerModel")
        assert model["name"] == "CustomerModel"

    def test_customer_model_fqn(self, database_models):
        model = self._find_model(database_models, "CustomerModel")
        assert "CustomerModel" in model["fqn"]

    def test_customer_model_part_of(self, database_models, customer_cluster):
        model = self._find_model(database_models, "CustomerModel")
        assert model["part_of"] == customer_cluster["aggregate"]["fqn"]

    def test_customer_model_schema_name(self, database_models):
        model = self._find_model(database_models, "CustomerModel")
        assert model["schema_name"] == "customers"

    def test_customer_model_database_default(self, database_models):
        model = self._find_model(database_models, "CustomerModel")
        assert "database" not in model

    def test_report_model_database_custom(self, database_models):
        model = self._find_model(database_models, "CustomerReportModel")
        assert model["database"] == "elasticsearch"

    def test_report_model_schema_name(self, database_models):
        model = self._find_model(database_models, "CustomerReportModel")
        assert model["schema_name"] == "customer_reports"

    def test_report_model_part_of(self, database_models, customer_cluster):
        model = self._find_model(database_models, "CustomerReportModel")
        assert model["part_of"] == customer_cluster["aggregate"]["fqn"]

    def test_keys_sorted(self, database_models):
        for model_fqn, model in database_models.items():
            keys = list(model.keys())
            assert keys == sorted(keys), (
                f"Keys not sorted for model '{model_fqn}': {keys}"
            )

    @staticmethod
    def _find_model(database_models: dict, name: str) -> dict:
        for model in database_models.values():
            if model["name"] == name:
                return model
        pytest.fail(f"Database model '{name}' not found")


@pytest.mark.no_test_domain
class TestTheElementAModelServes:
    @pytest.fixture
    def ir(self):
        domain = Domain(name="Served", root_path=".")

        class OrderItem(Entity, domain=domain, part_of="Order"):
            sku: str | None = field(max_length=50, default=None)

        class Order(Aggregate, domain=domain):
            items: list[OrderItem] = field(default_factory=list)

        class OrderItemModel(DatabaseModel, part_of=OrderItem, domain=domain):
            pass

        class OrderSummary(Projection, domain=domain):
            order_id: str = auto(identifier=True)

        class OrderSummaryModel(DatabaseModel, part_of=OrderSummary, domain=domain):
            pass

        domain.init(traverse=False)
        return IRBuilder(domain).build()

    def test_an_entity_model_names_the_entity_and_the_aggregate(self, ir):
        ((order_fqn, cluster),) = ir["clusters"].items()
        (item_fqn,) = cluster["entities"]
        (model,) = cluster["database_models"].values()

        assert model["name"] == "OrderItemModel"
        assert model["element"] == item_fqn
        assert model["part_of"] == order_fqn

    def test_a_projection_lists_its_models(self, ir):
        ((projection_fqn, group),) = ir["projections"].items()
        (model,) = group["database_models"].values()

        assert model["name"] == "OrderSummaryModel"
        assert model["element"] == projection_fqn

    def test_the_schema_accepts_the_key(self, ir):
        validate(instance=ir, schema=load_schema())

        model = next(iter(ir["projections"].values()))["database_models"]
        next(iter(model.values()))["element"] = ""
        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())
