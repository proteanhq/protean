from collections.abc import Iterator

import pytest
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain, Entity, Projection
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import auto, field
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import fqn


class Order(Aggregate):
    name: str | None = None
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of="Order"):
    sku: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = None


class OrderModelWithStringTarget(DatabaseModel, part_of="Order"):
    name: str | None = None


class OrderModelWithClassTarget(DatabaseModel, part_of=Order):
    name: str | None = None


class OrderSummaryModel(DatabaseModel, part_of="OrderSummary"):
    name: str | None = None


class OrderModel(DatabaseModel, part_of="Ordr"):
    name: str | None = None


class SqliteOrderModelWithClassTarget(
    DatabaseModel, part_of=Order, database_type="sqlite"
):
    name: str | None = None


class SqliteOrderModelWithStringTarget(
    DatabaseModel, part_of="Order", database_type="sqlite"
):
    name: str | None = None


class OtherOrderModel(DatabaseModel, part_of="Order"):
    name: str | None = None


class SqliteOtherOrderModel(DatabaseModel, part_of="Order", database_type="sqlite"):
    name: str | None = None


class PostgresqlOtherOrderModel(
    DatabaseModel, part_of="Order", database_type="postgresql"
):
    name: str | None = None


class BogusOrderModel(DatabaseModel, part_of="Order"):
    name: str | None = None
    bogus: str | None = None


class BogusOrderModelWithClassTarget(DatabaseModel, part_of=Order):
    name: str | None = None
    bogus: str | None = None


class ItemModel(DatabaseModel, part_of="LineItem"):
    sku: str | None = None


class TestStringTargetResolves:
    def test_model_registered_before_its_aggregate_resolves_at_init(self, test_domain):
        test_domain.register(OrderModelWithStringTarget)
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.init(traverse=False)

        assert OrderModelWithStringTarget.meta_.part_of is Order
        assert (
            test_domain._database_models[fqn(Order)][None] is OrderModelWithStringTarget
        )

    def test_string_naming_a_projection_files_the_model_under_it(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(OrderSummaryModel)
        test_domain.init(traverse=False)

        assert OrderSummaryModel.meta_.part_of is OrderSummary
        assert (
            test_domain._database_models[fqn(OrderSummary)][None] is OrderSummaryModel
        )

    def test_string_naming_an_entity_with_a_string_part_of(self, test_domain):
        test_domain.register(ItemModel)
        test_domain.register(LineItem)
        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert ItemModel.meta_.part_of is LineItem
        assert test_domain._database_models[fqn(LineItem)][None] is ItemModel

    def test_a_string_model_is_not_filed_before_init(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)

        assert None not in test_domain._database_models[fqn(Order)]

    def test_a_second_init_does_not_file_the_model_again(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)
        test_domain.init(traverse=False)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)] == {
            None: OrderModelWithStringTarget
        }


class TestStringTargetErrors:
    def test_an_unknown_name_fails_init_naming_model_and_target(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModel)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "`OrderModel` references `Ordr` via part_of" in str(exc.value)
        assert "Ordr" not in test_domain._database_models

    def test_an_extra_field_fails_at_init_with_the_class_form_message(
        self, test_domain
    ):
        # The target is not known yet, so registration succeeds.
        test_domain.register(BogusOrderModel)
        test_domain.register(Order)
        test_domain.register(LineItem)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Database Model `BogusOrderModel` has field(s) {'bogus'} "
            "not declared in `Order`"
        )

    def test_two_string_models_for_one_target_and_database_fail_init(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(OrderModelWithStringTarget)
        test_domain.register(OtherOrderModel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL
        assert str(exc.value) == (
            "A database model for `Order` targeting database `None` "
            "is already registered"
        )

    def test_a_class_model_and_a_string_model_for_one_target_fail_init(
        self, test_domain
    ):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(SqliteOrderModelWithClassTarget)
        test_domain.register(SqliteOtherOrderModel)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.code == DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL

    def test_string_models_for_different_databases_both_file(self, test_domain):
        test_domain.register(Order)
        test_domain.register(LineItem)
        test_domain.register(SqliteOrderModelWithStringTarget)
        test_domain.register(PostgresqlOtherOrderModel)
        test_domain.init(traverse=False)

        assert test_domain._database_models[fqn(Order)] == {
            "sqlite": SqliteOrderModelWithStringTarget,
            "postgresql": PostgresqlOtherOrderModel,
        }


class TestClassTargetIsUnchanged:
    def test_an_extra_field_still_fails_at_registration(self, test_domain):
        test_domain.register(Order)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(BogusOrderModelWithClassTarget)

        assert "bogus" in str(exc.value)

    def test_a_class_model_is_filed_at_registration(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModelWithClassTarget)

        assert (
            test_domain._database_models[fqn(Order)][None] is OrderModelWithClassTarget
        )


@pytest.fixture
def fresh_domain() -> Iterator[Domain]:
    """Yield an uninitialized domain, and close it after the test."""
    domain = Domain(name="Uninitialized")
    yield domain
    domain.close()


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
class TestALinkThatInitAddsWithAStringTarget:
    """A model that names its entity by a string declares a link that ``domain.init()`` adds, or a name that the checks refuse."""

    @staticmethod
    def _register(domain, database_type, *, with_backup=True, **declared):
        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")
            if with_backup:
                backup: Worker | None = field(default=None, via="lead_id")

        WorkerModel = type(
            "WorkerModel",
            (DatabaseModel,),
            declared,
            part_of="Worker",
            database_type=database_type,
        )
        domain.register(Person)
        domain.register(Worker, part_of=Person)
        domain.register(WorkerModel)
        return WorkerModel

    def test_a_rename_of_an_added_link_is_kept_by_every_init(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type, lead_id=rename("lead_ref"))
        expected = {
            "id": "id",
            "name": "name",
            "chief_id": "chief_id",
            "lead_id": "lead_ref",
        }

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

    def test_a_rename_of_the_only_link_under_its_via_name_is_kept_by_every_init(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(
            fresh_domain,
            database_type,
            with_backup=False,
            chief_id=rename("chief_ref"),
        )
        expected = {"id": "id", "name": "name", "person_id": "chief_ref"}

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

    def test_a_rename_of_the_only_link_under_its_default_name_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(
            fresh_domain, database_type, with_backup=False, person_id=rename("x")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` renames `person_id` to `x`, and "
            "`person_id` already stores as `chief_id` through `referenced_as` or "
            "`via`. Keep one of the two names."
        )

    def test_a_rename_of_the_default_name_with_two_links_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(fresh_domain, database_type, person_id=rename("x"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` renames `person_id` to `x`, and "
            "`domain.init()` gave the links of `Worker` other names: `chief_id`, "
            "`lead_id`. Remove the rename, or name the link with `via` on the "
            "parent's field."
        )

    def test_a_link_declared_under_both_names_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(
            fresh_domain,
            database_type,
            with_backup=False,
            chief_id=rename("chief_ref"),
            person_id=rename("person_ref"),
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` has field(s) {'person_id'} not declared "
            "in `Worker`"
        )

    def test_a_link_renamed_to_a_stored_name_in_use_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(
            fresh_domain, database_type, with_backup=False, chief_id=rename("name")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` stores `person_id` and `name` under the "
            "same name `name`. Give each attribute its own stored name."
        )

    def test_a_misspelled_name_is_refused_at_init(
        self, fresh_domain, database_type, rename
    ):
        self._register(fresh_domain, database_type, nmae=rename("x"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` has field(s) {'nmae'} not declared in "
            "`Worker`"
        )

    def test_a_link_named_for_the_parents_identifier_is_renamed(
        self, fresh_domain, database_type, rename
    ):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=255)
            parts: list["Part"] = field(via="product_sku", default_factory=list)

        class Part(Entity, part_of="Product"):
            name: str | None = None

        PartModel = type(
            "PartModel",
            (DatabaseModel,),
            {"product_sku": rename("ref")},
            part_of="Part",
            database_type=database_type,
        )
        for element in (Product, Part, PartModel):
            fresh_domain.register(element)

        fresh_domain.init(traverse=False)

        assert PartModel.stored_names()["product_sku"] == "ref"


@pytest.mark.no_test_domain
@pytest.mark.parametrize("database_type", ["sqlite", None])
def test_a_type_only_column_on_an_added_link_keeps_its_name(
    fresh_domain, database_type
):
    class Worker(Entity):
        name: str

    class Person(Aggregate):
        lead: Worker | None = field(default=None, via="chief_id")
        backup: Worker | None = field(default=None, via="lead_id")

    class WorkerModel(DatabaseModel, part_of="Worker", database_type=database_type):
        lead_id = sa.Column(sa.String(40))

    fresh_domain.register(Person)
    fresh_domain.register(Worker, part_of=Person)
    fresh_domain.register(WorkerModel)
    fresh_domain.init(traverse=False)

    assert WorkerModel.stored_names()["lead_id"] == "lead_id"
