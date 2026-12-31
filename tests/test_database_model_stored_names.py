"""`stored_names()` on a database model, and the checks registration runs on its renames."""

from collections.abc import Iterator
from typing import Optional

import pytest
import sqlalchemy as sa
from elasticsearch.dsl import Text as ESText
from sqlalchemy import orm

from protean import (
    Aggregate,
    DatabaseModel,
    Domain,
    Entity,
    Index,
    Projection,
    ValueObject,
)
from protean.adapters.database.elasticsearch import ElasticsearchModel
from protean.adapters.database.memory import MemoryModel
from protean.adapters.database.sqlalchemy import SqlalchemyModel
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import HasMany, HasOne, Reference, field
from protean.infra.registry import databases


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    shipping_address: Address | None = None
    items: list["OrderItem"] = field(default_factory=list)
    invoice: "Invoice | None" = None


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)


class Invoice(Entity, part_of=Order):
    number: str | None = field(max_length=20, default=None)


class Parcel(Aggregate):
    lines: list["ParcelLine"] = field(via="parent_order_id", default_factory=list)


class ParcelLine(Entity, part_of=Parcel):
    sku: str | None = field(max_length=20, default=None)


class Contact(Aggregate):
    name: str | None = field(max_length=50, default=None)
    email: str | None = field(max_length=100, default=None)


class Account(Aggregate):
    shipping_address: Address | None = None
    billing_city: str | None = field(max_length=50, default=None)


class Courier(Aggregate):
    drop_address: "DropAddress | None" = None


class DropAddress(ValueObject):
    city: str | None = field(max_length=50, default=None)


def _register_order(domain: Domain) -> None:
    domain.register(Order)
    domain.register(OrderItem)
    domain.register(Invoice)


class TestTheDefaultMap:
    def test_a_field_stores_under_its_name(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer):
            pass

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "name"}

    def test_a_value_object_attribute_is_keyed_with_two_underscores(self, test_domain):
        class OrderModel(DatabaseModel, part_of=Order):
            pass

        _register_order(test_domain)
        test_domain.register(OrderModel)
        test_domain.init(traverse=False)

        names = OrderModel.stored_names()
        assert names["shipping_address__city"] == "shipping_address_city"

    def test_has_many_has_one_and_version_have_no_entry(self, test_domain):
        class OrderModel(DatabaseModel, part_of=Order):
            pass

        _register_order(test_domain)
        test_domain.register(OrderModel)
        test_domain.init(traverse=False)

        assert OrderModel.stored_names() == {
            "id": "id",
            "shipping_address__city": "shipping_address_city",
        }

    def test_a_link_stores_under_its_attribute(self, test_domain):
        class OrderItemModel(DatabaseModel, part_of=OrderItem):
            pass

        _register_order(test_domain)
        test_domain.register(OrderItemModel)
        test_domain.init(traverse=False)

        assert OrderItemModel.stored_names() == {
            "id": "id",
            "sku": "sku",
            "order_id": "order_id",
        }

    def test_an_extra_link_stores_under_its_own_name(self, test_domain):
        class Person(Aggregate):
            employees: list["Worker"] = field(default_factory=list, via="employer_id")
            lead: "Worker | None" = field(default=None, via="lead_id")
            backup: "Worker | None" = field(default=None, via="backup_id")

        test_domain.register(Person)

        class Worker(Entity, part_of=Person):
            name: str

        test_domain.register(Worker)

        class WorkerModel(DatabaseModel, part_of=Worker):
            pass

        test_domain.register(WorkerModel)

        test_domain.init(traverse=False)

        assert WorkerModel.stored_names() == {
            "id": "id",
            "name": "name",
            "employer_id": "employer_id",
            "lead_id": "lead_id",
            "backup_id": "backup_id",
        }

    def test_a_link_that_via_names_is_keyed_by_the_parent_and_its_identifier(
        self, test_domain
    ):
        class ParcelLineModel(DatabaseModel, part_of=ParcelLine):
            pass

        test_domain.register(Parcel)
        test_domain.register(ParcelLine)
        test_domain.register(ParcelLineModel)
        test_domain.init(traverse=False)

        names = ParcelLineModel.stored_names()
        assert names["parcel_id"] == "parent_order_id"
        assert "parent_order_id" not in names


class TestRenameForms:
    def test_a_memory_model_renames_with_a_string(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
            name = "full_name"

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    def test_a_saved_aggregate_loads_its_renamed_field(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
            name = "full_name"

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        test_domain.init(traverse=False)

        customer = Customer(name="Jane")
        test_domain.repository_for(Customer).add(customer)

        assert test_domain.repository_for(Customer).get(customer.id).name == "Jane"

    @pytest.mark.parametrize(
        "database_type", ["memory", "elasticsearch"], ids=["memory", "search"]
    )
    def test_a_second_registration_keeps_the_renames(self, test_domain, database_type):
        class CustomerModel(
            DatabaseModel, part_of=Customer, database_type=database_type
        ):
            name = "full_name"

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        test_domain.register(
            CustomerModel, part_of=Customer, database_type=database_type
        )

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    def test_a_mapped_column_renames_its_column(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
            name = orm.mapped_column("full_name", sa.String(50))

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    def test_an_elasticsearch_model_renames_with_a_string(self, test_domain):
        class CustomerModel(
            DatabaseModel, part_of=Customer, database_type="elasticsearch"
        ):
            name = "full_name"

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    def test_a_sqlalchemy_model_renames_with_a_named_column(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
            name = sa.Column("full_name")

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    # A test id that holds ``elasticsearch`` would need a running server.
    @pytest.mark.parametrize(
        "database_type", ["memory", "elasticsearch"], ids=["memory", "search"]
    )
    def test_a_string_renames_a_value_object_attribute_and_a_link(
        self, test_domain, database_type
    ):
        class OrderModel(DatabaseModel, part_of=Order, database_type=database_type):
            shipping_address_city = "town"

        class OrderItemModel(
            DatabaseModel, part_of=OrderItem, database_type=database_type
        ):
            order_id = "order_ref"

        _register_order(test_domain)
        test_domain.register(OrderModel)
        test_domain.register(OrderItemModel)
        test_domain.init(traverse=False)

        assert OrderModel.stored_names()["shipping_address__city"] == "town"
        assert OrderItemModel.stored_names()["order_id"] == "order_ref"

    def test_a_column_renames_a_value_object_attribute_and_a_link(self, test_domain):
        class OrderModel(DatabaseModel, part_of=Order, database_type="sqlite"):
            shipping_address_city = sa.Column("town")

        class OrderItemModel(DatabaseModel, part_of=OrderItem, database_type="sqlite"):
            order_id = sa.Column("order_ref")

        _register_order(test_domain)
        test_domain.register(OrderModel)
        test_domain.register(OrderItemModel)
        test_domain.init(traverse=False)

        assert OrderModel.stored_names()["shipping_address__city"] == "town"
        assert OrderItemModel.stored_names()["order_id"] == "order_ref"

    def test_each_adapter_model_reads_only_its_own_form(self):
        class CustomerModel(DatabaseModel, part_of=Customer):
            name = sa.Column("full_name")
            about = "about_text"

        assert SqlalchemyModel._declared_renames(CustomerModel) == {"name": "full_name"}
        assert MemoryModel._declared_renames(CustomerModel) == {"about": "about_text"}
        assert ElasticsearchModel._declared_renames(CustomerModel) == {
            "about": "about_text"
        }


@pytest.mark.no_test_domain
class TestClose:
    def test_close_gives_the_model_back_its_rename_string(self):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
            name = "full_name"

        attributes_before = set(vars(CustomerModel))
        domain = Domain(name="Closing")
        try:
            domain.register(Customer)
            domain.register(CustomerModel)
            assert "name" not in vars(CustomerModel)
        finally:
            domain.close()

        assert vars(CustomerModel)["name"] == "full_name"
        assert set(vars(CustomerModel)) == attributes_before


@pytest.fixture
def fresh_domain() -> Iterator[Domain]:
    """Yield an uninitialized domain, and close it after the test."""
    domain = Domain(name="Uninitialized")
    yield domain
    domain.close()


@pytest.mark.no_test_domain
class TestBeforeInit:
    def test_the_map_is_read_with_no_database_connected(self, fresh_domain):
        fresh_domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://nobody@unreachable.invalid:1/none",
        }

        class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
            name = sa.Column("full_name")

        fresh_domain.register(Customer)
        fresh_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}

    def test_a_string_part_of_raises_until_init(self, fresh_domain):
        class CustomerModel(DatabaseModel, part_of="Customer"):
            pass

        fresh_domain.register(CustomerModel)

        with pytest.raises(IncorrectUsageError) as exc:
            CustomerModel.stored_names()
        assert "`CustomerModel`" in str(exc.value)
        assert "`Customer`" in str(exc.value)

    def test_a_string_part_of_model_is_registered_at_init(self, fresh_domain):
        class CustomerModel(DatabaseModel, part_of="Customer", database_type="memory"):
            name = "full_name"

        fresh_domain.register(Customer)
        fresh_domain.register(CustomerModel)
        fresh_domain.init(traverse=False)

        assert CustomerModel.stored_names() == {"id": "id", "name": "full_name"}
        with fresh_domain.domain_context():
            customer = Customer(name="Jane")
            fresh_domain.repository_for(Customer).add(customer)
            loaded = fresh_domain.repository_for(Customer).get(customer.id)
        assert loaded.name == "Jane"

    def test_a_rename_in_a_value_object_named_by_a_string_raises_until_init(
        self, fresh_domain
    ):
        class CourierModel(DatabaseModel, part_of=Courier, database_type="memory"):
            drop_address_city = "town"

        fresh_domain.register(Courier)
        fresh_domain.register(CourierModel)

        with pytest.raises(IncorrectUsageError) as exc:
            CourierModel.stored_names()
        message = str(exc.value)
        assert "`CourierModel`" in message
        assert "`Courier.drop_address`" in message
        assert "Call `stored_names()` after `domain.init()`" in message

    @pytest.mark.parametrize(
        "annotation",
        ["DropAddress | None", Optional["DropAddress"], "list[DropAddress]"],
        ids=["quoted", "typing-optional", "quoted-list"],
    )
    @pytest.mark.parametrize("options", [{}, {"database_type": "memory"}])
    def test_the_map_with_no_rename_raises_until_init(
        self, fresh_domain, annotation, options
    ):
        Van = type(
            "Van",
            (Aggregate,),
            {"__annotations__": {"drop": annotation}, "__module__": "vans"},
        )

        class VanModel(DatabaseModel, part_of=Van, **options):
            pass

        for element in (Van, DropAddress, VanModel):
            fresh_domain.register(element)

        with pytest.raises(IncorrectUsageError) as exc:
            VanModel.stored_names()
        assert str(exc.value) == (
            "Database Model `VanModel` stores `Van.drop`, whose annotation names a "
            "class that `domain.init()` resolves. Call `stored_names()` after "
            "`domain.init()`."
        )

        fresh_domain.init(traverse=False)
        expected = (
            {"id": "id", "drop": "drop"}
            if annotation == "list[DropAddress]"
            else {"id": "id", "drop__city": "drop_city"}
        )
        assert VanModel.stored_names() == expected

    def test_a_name_no_later_value_object_can_add_is_refused_at_registration(
        self, fresh_domain
    ):
        class CourierModel(DatabaseModel, part_of=Courier, database_type="memory"):
            nickname = "nick"

        fresh_domain.register(Courier)

        with pytest.raises(IncorrectUsageError, match="nickname"):
            fresh_domain.register(CourierModel)

    def test_an_unknown_name_beside_a_known_value_object_is_refused_at_registration(
        self, fresh_domain
    ):
        class ContactModel(DatabaseModel, part_of=Contact, database_type="memory"):
            nickname = "nick"

        fresh_domain.register(Contact)

        with pytest.raises(IncorrectUsageError, match="nickname"):
            fresh_domain.register(ContactModel)

    def test_a_rename_under_typing_optional_is_read_at_init(self, fresh_domain):
        # Python resolves the name at once in a class body of this module.
        Van = type(
            "Van",
            (Aggregate,),
            {
                "__annotations__": {"drop": Optional["DropAddress"]},
                "__module__": "vans",
                "drop": None,
            },
        )

        class VanModel(DatabaseModel, part_of=Van, database_type="memory"):
            drop_city = "town"

        fresh_domain.register(Van)
        fresh_domain.register(VanModel)
        fresh_domain.register(DropAddress)
        fresh_domain.init(traverse=False)

        assert VanModel.stored_names() == {"id": "id", "drop__city": "town"}

    def test_a_column_of_a_later_value_object_waits_for_init(self, fresh_domain):
        class Van(Aggregate):
            drop: "Depot | None" = None

        class Depot(ValueObject):
            zip: str | None = field(max_length=10, default=None)

        class VanModel(DatabaseModel, part_of=Van, database_type="sqlite"):
            drop_zip = sa.Column("postal", sa.String(10))

        fresh_domain.register(Van)
        fresh_domain.register(VanModel)
        fresh_domain.register(Depot)
        fresh_domain.init(traverse=False)

        assert VanModel.stored_names() == {"id": "id", "drop__zip": "postal"}

    def test_a_name_the_value_object_does_not_have_is_refused_at_init(
        self, fresh_domain
    ):
        class CourierModel(DatabaseModel, part_of=Courier, database_type="memory"):
            drop_address_town = "town"

        fresh_domain.register(Courier)
        fresh_domain.register(DropAddress)
        fresh_domain.register(CourierModel)

        with pytest.raises(IncorrectUsageError, match="drop_address_town"):
            fresh_domain.init(traverse=False)

    def test_a_value_object_named_by_a_string_is_renamed_at_init(self, fresh_domain):
        class CourierModel(DatabaseModel, part_of=Courier, database_type="memory"):
            drop_address_city = "town"

        fresh_domain.register(Courier)
        fresh_domain.register(DropAddress)
        fresh_domain.register(CourierModel)
        fresh_domain.init(traverse=False)

        assert CourierModel.stored_names() == {
            "id": "id",
            "drop_address__city": "town",
        }


class TestTheFieldRule:
    def test_a_name_attributes_does_not_return_is_refused(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="memory"):
            nickname = "nick"

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        assert "nickname" in str(exc.value)

    @pytest.mark.parametrize(
        "name, cause",
        [
            ("items", "`domain.init()` gave the links of `Order` other names"),
            ("shipping_address", "`shipping_address_city`"),
        ],
    )
    def test_a_rename_of_a_field_that_stores_no_attribute_is_refused(
        self, test_domain, name, cause
    ):
        OrderModel = type(
            "OrderModel",
            (DatabaseModel,),
            {name: "renamed"},
            part_of=Order,
            database_type="memory",
        )
        _register_order(test_domain)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderModel)
            test_domain.init(traverse=False)
        message = str(exc.value)
        assert f"`{name}`" in message
        assert "`renamed`" in message
        assert cause in message

    def test_a_rename_of_a_reference_names_its_link(self, test_domain):
        class OrderItemModel(DatabaseModel, part_of=OrderItem, database_type="sqlite"):
            order = sa.Column("order_ref")

        _register_order(test_domain)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderItemModel)
        assert "`order`" in str(exc.value)
        assert "`order_id`" in str(exc.value)


class TestTheDeclaredForm:
    def test_a_string_on_a_sqlalchemy_model_is_refused(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
            name = "full_name"

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        message = str(exc.value)
        assert "`CustomerModel`" in message
        assert 'sa.Column("full_name")' in message

    def test_a_rename_string_on_a_base_model_is_refused(self, test_domain):
        class BaseCustomerModel(DatabaseModel, part_of=Customer, abstract=True):
            name = "full_name"

        class CustomerModel(
            BaseCustomerModel, part_of=Customer, database_type="memory"
        ):
            pass

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        message = str(exc.value)
        assert "`CustomerModel`" in message
        assert "`BaseCustomerModel`" in message
        assert "`name`" in message


# A test id that holds ``elasticsearch`` would need a running server.
@pytest.mark.parametrize(
    "database_type", ["memory", "elasticsearch"], ids=["memory", "search"]
)
@pytest.mark.parametrize(
    "base_is_registered", [False, True], ids=["unregistered", "registered"]
)
class TestAModelThatSubclassesARenamingModel:
    @staticmethod
    def _model(domain, database_type, base_is_registered, **declared):
        class BaseContactModel(
            DatabaseModel, part_of=Customer, database_type=database_type
        ):
            name = "full_name"

        domain.register(Customer)
        domain.register(Contact)
        if base_is_registered:
            domain.register(BaseContactModel)
        return type(
            "ContactModel",
            (BaseContactModel,),
            declared,
            part_of=Contact,
            database_type=database_type,
        )

    @pytest.mark.parametrize("declared", [{}, {"email": "mail"}], ids=["none", "other"])
    def test_an_inherited_rename_is_refused(
        self, test_domain, database_type, base_is_registered, declared
    ):
        model = self._model(test_domain, database_type, base_is_registered, **declared)

        for call in (model.stored_names, lambda: test_domain.register(model)):
            with pytest.raises(IncorrectUsageError) as exc:
                call()
            assert str(exc.value) == (
                "Database Model `ContactModel` inherits the rename `name` from "
                "`BaseContactModel`. Declare the rename on `ContactModel`, the "
                "class the domain registers."
            )

    @pytest.mark.parametrize(
        "declared, stored",
        [("label", "label"), (ESText(), "name")],
        ids=["str", "type"],
    )
    def test_an_attribute_declared_again_replaces_the_rename(
        self, test_domain, database_type, base_is_registered, declared, stored
    ):
        model = self._model(
            test_domain, database_type, base_is_registered, name=declared
        )
        expected = {"id": "id", "name": stored, "email": "email"}

        assert model.stored_names() == expected
        test_domain.register(model)
        assert model.stored_names() == expected

    def test_a_class_between_the_two_replaces_the_rename(
        self, test_domain, database_type, base_is_registered
    ):
        middle = self._model(
            test_domain, database_type, base_is_registered, name=ESText()
        )
        model = type(
            "LeafModel", (middle,), {}, part_of=Contact, database_type=database_type
        )
        test_domain.register(model)

        assert model.stored_names() == {"id": "id", "name": "name", "email": "email"}

    @pytest.mark.parametrize(
        "declared, attribute",
        [({"name": "name"}, "name"), ({"name": "label", "email": "name"}, "email")],
        ids=["itself", "another"],
    )
    def test_storing_under_the_name_of_the_bases_string_is_refused(
        self, test_domain, database_type, base_is_registered, declared, attribute
    ):
        model = self._model(test_domain, database_type, base_is_registered, **declared)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(model)
        message = str(exc.value)
        assert f"stores `{attribute}` under `name`" in message
        assert "`BaseContactModel`" in message


class TestRenameWithoutDatabaseType:
    def test_a_named_column_is_refused(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer):
            name = sa.Column("full_name")

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        message = str(exc.value)
        assert "`CustomerModel`" in message
        assert "`name`" in message
        assert "`database_type`" in message

    def test_a_string_is_refused(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer):
            name = "full_name"

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        message = str(exc.value)
        assert "`CustomerModel`" in message
        assert "`name`" in message
        assert "`database_type`" in message

    def test_a_type_only_column_is_accepted(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer):
            name = sa.Column(sa.Text)

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "name"}

    def test_an_elasticsearch_field_is_accepted(self, test_domain):
        class CustomerModel(DatabaseModel, part_of=Customer):
            name = ESText()

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "name"}


class TestRenameConflicts:
    def test_a_rename_to_another_fields_name_is_refused(self, test_domain):
        class ContactModel(DatabaseModel, part_of=Contact, database_type="sqlite"):
            name = sa.Column("email")

        test_domain.register(Contact)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(ContactModel)
        assert str(exc.value) == (
            "Database Model `ContactModel` stores `name` and `email` under the "
            "same name `email`. Give each attribute its own stored name."
        )

    def test_two_renames_to_one_name_are_refused(self, test_domain):
        class AccountModel(DatabaseModel, part_of=Account, database_type="memory"):
            shipping_address_city = "town"
            billing_city = "town"

        test_domain.register(Account)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(AccountModel)
        message = str(exc.value)
        assert "`billing_city`" in message
        assert "`shipping_address__city`" in message
        assert "`town`" in message

    @pytest.mark.parametrize(
        "database_type, declared",
        [
            ("memory", "_version"),
            ("elasticsearch", "entity_version"),
            ("sqlite", sa.Column("_version")),
        ],
        ids=["memory", "search", "sqlite"],
    )
    def test_a_rename_to_the_version_name_is_refused(
        self, test_domain, database_type, declared
    ):
        CustomerModel = type(
            "CustomerModel",
            (DatabaseModel,),
            {"name": declared},
            part_of=Customer,
            database_type=database_type,
        )
        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        message = str(exc.value)
        assert "`name`" in message
        assert "`_version`" in message

    @pytest.mark.parametrize(
        "database_type, declared",
        [
            ("memory", ""),
            ("elasticsearch", ""),
            ("sqlite", sa.Column("")),
            ("sqlite", orm.mapped_column("")),
        ],
        ids=["memory", "search", "column", "mapped-column"],
    )
    def test_an_empty_stored_name_is_refused(
        self, test_domain, database_type, declared
    ):
        CustomerModel = type(
            "CustomerModel",
            (DatabaseModel,),
            {"name": declared},
            part_of=Customer,
            database_type=database_type,
        )
        with pytest.raises(IncorrectUsageError) as exc:
            CustomerModel.stored_names()
        assert "empty name" in str(exc.value)

        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        assert str(exc.value) == (
            "Database Model `CustomerModel` renames `name` to an empty name. "
            "Give `name` a stored name of at least one character."
        )

    @pytest.mark.parametrize(
        "database_type, declared",
        [
            ("memory", "-full"),
            ("elasticsearch", "-full"),
            ("sqlite", sa.Column("-full")),
        ],
        ids=["memory", "search", "column"],
    )
    def test_a_stored_name_with_a_leading_dash_is_refused(
        self, test_domain, database_type, declared
    ):
        CustomerModel = type(
            "CustomerModel",
            (DatabaseModel,),
            {"name": declared},
            part_of=Customer,
            database_type=database_type,
        )
        test_domain.register(Customer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(CustomerModel)
        assert str(exc.value) == (
            "Database Model `CustomerModel` renames `name` to `-full`. A leading "
            "`-` in a sort key means descending order, so give `name` a stored name "
            "that starts with another character."
        )


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
class TestRenamesOfAChildAreCheckedOnceItsLinksAreWired:
    """``domain.init()`` names a child's links after its model registers."""

    @staticmethod
    def _register(domain, database_type, **declared):
        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="lead_id")
            backup: Worker | None = field(default=None, via="backup_id")

        WorkerModel = type(
            "WorkerModel",
            (DatabaseModel,),
            declared,
            part_of=Worker,
            database_type=database_type,
        )
        domain.register(Person)
        domain.register(Worker, part_of=Person)
        domain.register(WorkerModel)
        return WorkerModel

    def test_a_rename_to_the_name_of_an_added_link_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(fresh_domain, database_type, name=rename("backup_id"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` stores `name` and `backup_id` under the "
            "same name `backup_id`. Give each attribute its own stored name."
        )

    def test_a_rename_of_a_link_that_via_names_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(fresh_domain, database_type, person_id=rename("person_ref"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` renames `person_id` to `person_ref`, and "
            "`domain.init()` gave the links of `Worker` other names: `lead_id`, "
            "`backup_id`. Remove the rename, or name the link with `via` on the "
            "parent's field."
        )

    def test_a_rename_with_no_conflict_is_kept(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type, name=rename("full_name"))

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "full_name",
            "lead_id": "lead_id",
            "backup_id": "backup_id",
        }


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
class TestALinkThatInitAdds:
    """A model declares a link that ``domain.init()`` adds, or a name that the checks refuse."""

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
            part_of=Worker,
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
            "`person_id` already stores as `chief_id` through `via`. "
            "Keep one of the two names."
        )

    def test_the_default_name_is_renamed_when_another_field_links_through_it(
        self, fresh_domain, database_type, rename
    ):
        class Post(Entity):
            title: str

        class Author(Aggregate):
            main: Post | None = None
            draft: Post | None = field(default=None, via="writer_uuid")

        PostModel = type(
            "PostModel",
            (DatabaseModel,),
            {"author_id": rename("author_ref")},
            part_of=Post,
            database_type=database_type,
        )
        fresh_domain.register(Author)
        fresh_domain.register(Post, part_of=Author)
        fresh_domain.register(PostModel)

        fresh_domain.init(traverse=False)

        assert PostModel.stored_names() == {
            "id": "id",
            "title": "title",
            "author_id": "author_ref",
            "writer_uuid": "writer_uuid",
        }

    @staticmethod
    def _register_with_undeclared_via(domain, database_type, association, **declared):
        class Author(Aggregate):
            posts = association("Post", via="writer_uuid")

        class Post(Entity, part_of=Author):
            title: str | None = None

        PostModel = type(
            "PostModel",
            (DatabaseModel,),
            declared,
            part_of=Post,
            database_type=database_type,
        )
        for element in (Author, Post, PostModel):
            domain.register(element)
        return PostModel

    @pytest.mark.parametrize("association", [HasMany, HasOne])
    def test_a_descriptor_via_the_child_does_not_declare_keeps_the_default_name(
        self, fresh_domain, database_type, rename, association
    ):
        model = self._register_with_undeclared_via(
            fresh_domain, database_type, association, author_id=rename("author_ref")
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "title": "title",
            "author_id": "author_ref",
        }

    @pytest.mark.parametrize("association", [HasMany, HasOne])
    def test_a_descriptor_via_the_child_does_not_declare_is_no_link_name(
        self, fresh_domain, database_type, rename, association
    ):
        self._register_with_undeclared_via(
            fresh_domain, database_type, association, writer_uuid=rename("author_ref")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `PostModel` has field(s) {'writer_uuid'} not declared "
            "in `Post`"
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
            part_of=Part,
            database_type=database_type,
        )
        for element in (Product, Part, PartModel):
            fresh_domain.register(element)

        fresh_domain.init(traverse=False)

        assert PartModel.stored_names()["product_sku"] == "ref"

    def test_the_map_of_a_waiting_rename_raises_until_init(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type, lead_id=rename("lead_ref"))

        with pytest.raises(IncorrectUsageError) as exc:
            model.stored_names()
        assert str(exc.value) == (
            "Database Model `WorkerModel` renames `lead_id`, which `Worker` does "
            "not have. `domain.init()` adds the links of a child entity. Call "
            "`stored_names()` after `domain.init()`."
        )

    def test_a_model_registered_after_init_is_checked_by_the_next_init(
        self, fresh_domain, database_type, rename
    ):
        fresh_domain.init(traverse=False)
        self._register(fresh_domain, database_type, nmae=rename("x"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert "{'nmae'} not declared in `Worker`" in str(exc.value)

    @staticmethod
    def _late_model(domain, database_type, **declared):
        """Initialize a domain, and return a model of its child entity to register."""

        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")
            backup: Worker | None = field(default=None, via="lead_id")

        domain.register(Person)
        domain.register(Worker, part_of=Person)
        domain.init(traverse=False)
        return type(
            "WorkerModel",
            (DatabaseModel,),
            declared,
            part_of=Worker,
            database_type=database_type,
        )

    def test_a_misspelled_name_is_refused_at_registration_once_links_are_added(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(
            fresh_domain, database_type, lead_id=rename("lead_ref"), nmae=rename("x")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.register(model)
        assert str(exc.value) == (
            "Database Model `WorkerModel` has field(s) {'nmae'} not declared in "
            "`Worker`"
        )

    def test_check_adds_the_links_that_end_the_wait(
        self, fresh_domain, database_type, rename
    ):
        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")

        WorkerModel = type(
            "WorkerModel",
            (DatabaseModel,),
            {"nmae": rename("x")},
            part_of=Worker,
            database_type=database_type,
        )
        fresh_domain.register(Person)
        fresh_domain.register(Worker, part_of=Person)
        fresh_domain.check(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.register(WorkerModel)
        assert "{'nmae'} not declared in `Worker`" in str(exc.value)

    def test_a_misspelled_name_registered_after_close_is_refused_at_init(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(fresh_domain, database_type, nmae=rename("x"))
        fresh_domain.close()

        fresh_domain.register(model)

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert "{'nmae'} not declared in `Worker`" in str(exc.value)

    def test_a_rename_is_read_at_registration_once_links_are_added(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(
            fresh_domain, database_type, lead_id=rename("lead_ref")
        )

        fresh_domain.register(model)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "chief_id": "chief_id",
            "lead_id": "lead_ref",
        }

    def test_a_model_waits_for_the_links_of_an_entity_registered_after_init(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(
            fresh_domain, database_type, crew_id=rename("crew_ref")
        )
        Worker = model.meta_.part_of

        class Crew(Entity, part_of=Worker.meta_.part_of):
            head: Worker | None = None

        fresh_domain.register(Crew)
        fresh_domain.register(model)
        fresh_domain.init(traverse=False)

        assert model.stored_names()["crew_id"] == "crew_ref"

    def test_a_model_registered_after_close_waits_for_the_links(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(
            fresh_domain, database_type, lead_id=rename("lead_ref")
        )
        fresh_domain.close()

        fresh_domain.register(model)
        fresh_domain.init(traverse=False)

        assert model.stored_names()["lead_id"] == "lead_ref"

    def test_check_after_close_adds_the_links_again(
        self, fresh_domain, database_type, rename
    ):
        model = self._late_model(
            fresh_domain, database_type, lead_id=rename("lead_ref")
        )
        fresh_domain.close()
        fresh_domain.register(model)

        fresh_domain.check(traverse=False)

        assert model.stored_names()["lead_id"] == "lead_ref"

    def test_a_model_registered_before_its_entity_waits_again_after_close(
        self, fresh_domain, database_type, rename
    ):
        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")
            backup: Worker | None = field(default=None, via="lead_id")

        WorkerModel = type(
            "WorkerModel",
            (DatabaseModel,),
            {"lead_id": rename("lead_ref")},
            part_of=Worker,
            database_type=database_type,
        )
        fresh_domain.register(WorkerModel)
        fresh_domain.register(Person)
        fresh_domain.register(Worker, part_of=Person)
        fresh_domain.init(traverse=False)
        first = WorkerModel.stored_names()
        fresh_domain.close()

        fresh_domain.init(traverse=False)

        assert first["lead_id"] == "lead_ref"
        assert WorkerModel.stored_names() == first

    def test_an_added_link_is_renamed_beside_a_known_field(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(
            fresh_domain,
            database_type,
            name=rename("full_name"),
            lead_id=rename("lead_ref"),
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "full_name",
            "chief_id": "chief_id",
            "lead_id": "lead_ref",
        }

    @staticmethod
    def _register_with_code_identifier(domain, database_type, **declared):
        class Post(Entity):
            title: str

        class Author(Aggregate):
            code: str = field(identifier=True, max_length=255)
            posts: list[Post] = field(default_factory=list)

        PostModel = type(
            "PostModel",
            (DatabaseModel,),
            declared,
            part_of=Post,
            database_type=database_type,
        )
        domain.register(Author)
        domain.register(Post, part_of=Author)
        domain.register(PostModel)
        return PostModel

    def test_the_link_of_an_annotated_field_is_renamed_under_its_own_name(
        self, fresh_domain, database_type, rename
    ):
        model = self._register_with_code_identifier(
            fresh_domain, database_type, author_id=rename("author_ref")
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "title": "title",
            "author_id": "author_ref",
        }

    def test_the_link_of_an_annotated_field_is_not_renamed_under_the_identifier_name(
        self, fresh_domain, database_type, rename
    ):
        self._register_with_code_identifier(
            fresh_domain, database_type, author_code=rename("author_ref")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `PostModel` has field(s) {'author_code'} not declared in "
            "`Post`"
        )

    def test_a_known_name_is_checked_at_registration(
        self, fresh_domain, database_type, rename
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            self._register(fresh_domain, database_type, name=rename(""))
        assert "renames `name` to an empty name" in str(exc.value)

    @pytest.mark.parametrize("kind", [Aggregate, Projection])
    def test_an_unknown_name_on_another_target_is_refused_at_registration(
        self, fresh_domain, database_type, rename, kind
    ):
        class Report(kind):
            report_id: str = field(identifier=True, max_length=255)

        model = type(
            "ReportModel",
            (DatabaseModel,),
            {"titel": rename("x")},
            part_of=Report,
            database_type=database_type,
        )
        fresh_domain.register(Report)

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.register(model)
        assert str(exc.value) == (
            "Database Model `ReportModel` has field(s) {'titel'} not declared in "
            "`Report`"
        )


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
@pytest.mark.parametrize("child_by_name", [False, True], ids=["part", "part_name"])
@pytest.mark.parametrize(
    "parent_by_name", [False, True], ids=["product", "product_name"]
)
class TestTheLinkToAParentWithAnotherIdentifier:
    """The parent's identifier is ``sku``, and an annotated field with no ``via`` holds the child."""

    @pytest.fixture
    def register(
        self, fresh_domain, database_type, rename, parent_by_name, child_by_name
    ):
        """Return a function that registers the classes and a model with the given renames."""

        def _register(**renames):
            class Part(Entity, **({"part_of": "Product"} if parent_by_name else {})):
                name: str

            class Product(Aggregate):
                sku: str = field(identifier=True, max_length=20)
                parts: list[Part] = field(default_factory=list)

            model = type(
                "PartModel",
                (DatabaseModel,),
                {name: rename(stored) for name, stored in renames.items()},
                part_of="Part" if child_by_name else Part,
                database_type=database_type,
            )
            fresh_domain.register(Product)
            if parent_by_name:
                fresh_domain.register(Part)
            else:
                fresh_domain.register(Part, part_of=Product)
            fresh_domain.register(model)
            return model

        return _register

    def test_the_link_is_renamed_by_every_init(self, fresh_domain, register):
        model = register(product_id="ref")
        expected = {"id": "id", "name": "name", "product_id": "ref"}

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

        fresh_domain.init(traverse=False)
        assert model.stored_names() == expected

    def test_the_link_is_renamed_by_an_init_after_close(self, fresh_domain, register):
        model = register(product_id="ref")
        fresh_domain.init(traverse=False)
        fresh_domain.close()

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {"id": "id", "name": "name", "product_id": "ref"}

    def test_the_link_keeps_its_own_name_with_no_rename(self, fresh_domain, register):
        model = register()

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "product_id": "product_id",
        }

    def test_a_rename_of_the_identifier_name_is_refused(self, fresh_domain, register):
        register(product_sku="ref")

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `PartModel` has field(s) {'product_sku'} not declared in "
            "`Part`"
        )


@pytest.mark.no_test_domain
class TestTheLinkNameOfAnAnnotatedField:
    @staticmethod
    def _part_model(domain, part, product, database_type="memory", **declared):
        model = type(
            "PartModel",
            (DatabaseModel,),
            declared,
            part_of=part,
            database_type=database_type,
        )
        domain.register(product)
        domain.register(part, part_of=product)
        domain.register(model)
        return model

    @pytest.mark.parametrize("child_by_name", [False, True])
    @pytest.mark.parametrize("parent_by_name", [False, True])
    def test_a_typed_column_under_the_identifier_name_is_refused(
        self, fresh_domain, parent_by_name, child_by_name
    ):
        class Part(Entity, **({"part_of": "Product"} if parent_by_name else {})):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        class PartModel(
            DatabaseModel,
            part_of="Part" if child_by_name else Part,
            database_type="sqlite",
        ):
            product_sku = sa.Column(sa.String(40))

        fresh_domain.register(Product)
        if parent_by_name:
            fresh_domain.register(Part)
        else:
            fresh_domain.register(Part, part_of=Product)
        fresh_domain.register(PartModel)

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `PartModel` has field(s) {'product_sku'} not declared in "
            "`Part`"
        )

    def test_a_field_of_the_child_with_the_identifier_name_is_renamed(
        self, fresh_domain
    ):
        class Part(Entity):
            product_sku: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        model = self._part_model(fresh_domain, Part, Product, product_sku="label")

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "product_sku": "label",
            "product_id": "product_id",
        }

    def test_a_field_of_the_child_with_the_identifier_name_takes_a_named_typed_column(
        self, fresh_domain
    ):
        class Part(Entity):
            product_sku: str = field(max_length=20)

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        model = self._part_model(
            fresh_domain,
            Part,
            Product,
            database_type="sqlite",
            product_sku=sa.Column("psk", sa.String(40)),
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "product_sku": "psk",
            "product_id": "product_id",
        }

    def test_a_via_with_the_name_of_the_link_keeps_the_identifier_key(
        self, fresh_domain
    ):
        class Part(Entity):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list, via="product_id")

        model = self._part_model(fresh_domain, Part, Product)

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "product_sku": "product_id",
        }

    @pytest.mark.parametrize("via_first", [False, True])
    def test_a_via_field_beside_it_leaves_each_link_its_own_name(
        self, fresh_domain, via_first
    ):
        class Part(Entity):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            if via_first:
                spare: Part | None = field(default=None, via="spare_ref")
            parts: list[Part] = field(default_factory=list)
            if not via_first:
                spare: Part | None = field(default=None, via="spare_ref")

        model = self._part_model(fresh_domain, Part, Product, product_id="ref")

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "product_id": "ref",
            "spare_ref": "spare_ref",
        }

    @pytest.mark.parametrize(
        "renames",
        [
            {"product_id": "ref", "product_sku": "spare_ref"},
            {"product_id": "ref"},
            {"product_sku": "spare_ref"},
        ],
    )
    def test_a_has_many_beside_it_keeps_the_identifier_link(
        self, fresh_domain, renames
    ):
        class Part(Entity):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)
            spares = HasMany(Part)

        model = self._part_model(fresh_domain, Part, Product, **renames)

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "product_id": "product_id",
            "product_sku": "product_sku",
            **renames,
        }

    def test_a_model_registered_after_init_follows_the_same_names(self, fresh_domain):
        class Part(Entity):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        class PartModel(DatabaseModel, part_of=Part, database_type="memory"):
            product_id = "ref"

        class WrongModel(DatabaseModel, part_of=Part, database_type="elasticsearch"):
            product_sku = "ref"

        fresh_domain.register(Product)
        fresh_domain.register(Part, part_of=Product)
        fresh_domain.init(traverse=False)

        fresh_domain.register(PartModel)

        assert PartModel.stored_names()["product_id"] == "ref"
        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.register(WrongModel)
        assert "{'product_sku'} not declared in `Part`" in str(exc.value)

    def test_a_query_names_the_link(self, fresh_domain):
        class Part(Entity):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        self._part_model(fresh_domain, Part, Product, product_id="ref")
        fresh_domain.init(traverse=False)

        with fresh_domain.domain_context():
            products = fresh_domain.repository_for(Product)
            products.add(Product(sku="A1", parts=[Part(name="bolt")]))
            products.add(Product(sku="B2", parts=[Part(name="nut")]))
            parts = fresh_domain.repository_for(Part)._dao

            found = parts.query.filter(product_id="B2").all().items
            assert [part.name for part in found] == ["nut"]
            assert [part.name for part in products.get("A1").parts] == ["bolt"]
            with pytest.raises(KeyError, match="`product_sku`"):
                parts.query.filter(product_sku="B2")


def _worker_model(domain, Person, Worker, database_type, part_of=None, **declared):
    """Register the elements, and return a model of ``Worker`` with *declared*."""
    WorkerModel = type(
        "WorkerModel",
        (DatabaseModel,),
        declared,
        part_of=part_of or Worker,
        database_type=database_type,
    )
    domain.register(Person)
    domain.register(Worker, part_of=Person)
    domain.register(WorkerModel)
    return WorkerModel


OWN_NAMES = {
    "id": "id",
    "name": "name",
    "person_id": "person_id",
    "chief_id": "chief_id",
}


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
class TestAChildFieldUnderTheDefaultNameOfAViaLink:
    """``Worker`` declares ``person_id``, and ``via`` names its link ``chief_id``."""

    @staticmethod
    def _register(domain, database_type, **declared):
        class Worker(Entity):
            name: str
            person_id: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")

        return _worker_model(domain, Person, Worker, database_type, **declared)

    def test_every_init_keys_the_link_by_its_own_name(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type)

        fresh_domain.init(traverse=False)
        assert model.stored_names() == OWN_NAMES

        fresh_domain.init(traverse=False)
        assert model.stored_names() == OWN_NAMES

    def test_an_init_after_close_gives_the_same_map(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type)
        fresh_domain.init(traverse=False)
        fresh_domain.close()

        fresh_domain.init(traverse=False)

        assert model.stored_names() == OWN_NAMES

    def test_the_field_stored_under_the_link_name_is_refused(
        self, fresh_domain, database_type, rename
    ):
        self._register(fresh_domain, database_type, person_id=rename("chief_id"))

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` stores `person_id` and `chief_id` under "
            "the same name `chief_id`. Give each attribute its own stored name."
        )

    def test_a_rename_of_the_link_leaves_the_field(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(
            fresh_domain, database_type, chief_id=rename("chief_ref")
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {**OWN_NAMES, "chief_id": "chief_ref"}

    def test_a_rename_of_the_default_name_applies_to_the_field(
        self, fresh_domain, database_type, rename
    ):
        model = self._register(fresh_domain, database_type, person_id=rename("badge"))

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {**OWN_NAMES, "person_id": "badge"}


@pytest.mark.no_test_domain
class TestTheOwnNameOfAViaLink:
    @staticmethod
    def _person(Worker):
        class Person(Aggregate):
            name: str | None = None
            lead: Worker | None = field(default=None, via="chief_id")

        return Person

    def test_a_query_finds_a_child_by_the_link_and_by_the_field(self, fresh_domain):
        class Worker(Entity):
            name: str
            person_id: str

        Person = self._person(Worker)
        _worker_model(fresh_domain, Person, Worker, "memory")
        fresh_domain.init(traverse=False)

        with fresh_domain.domain_context():
            people = fresh_domain.repository_for(Person)
            ann = Person(name="Ann", lead=Worker(name="Lee", person_id="HR-7"))
            bob = Person(name="Bob", lead=Worker(name="Max", person_id="HR-8"))
            people.add(ann)
            people.add(bob)

            lead = people.get(ann.id).lead
            assert lead.person_id == "HR-7"
            assert lead.chief_id == ann.id

            workers = fresh_domain.repository_for(Worker)._dao
            by_link = workers.query.filter(chief_id=bob.id).all().items
            assert [worker.name for worker in by_link] == ["Max"]
            by_field = workers.query.filter(person_id="HR-7").all().items
            assert [worker.name for worker in by_field] == ["Lee"]

    def test_an_index_names_the_link(self, fresh_domain):
        class Worker(Entity):
            name: str
            person_id: str

        Person = self._person(Worker)
        fresh_domain.register(Person)
        fresh_domain.register(Worker, part_of=Person, indexes=[Index("chief_id")])

        fresh_domain.init(traverse=False)

        assert [index.fields for index in Worker.meta_.indexes] == [("chief_id",)]

    def test_a_typed_column_under_the_default_name_applies_to_the_field(
        self, fresh_domain
    ):
        class Worker(Entity):
            name: str
            person_id: str

        fresh_domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite:///:memory:",
        }
        model = _worker_model(
            fresh_domain,
            self._person(Worker),
            Worker,
            "sqlite",
            person_id=sa.Column(sa.String(40)),
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == OWN_NAMES
        with fresh_domain.domain_context():
            table = fresh_domain.repository_for(Worker)._database_model.__table__
        assert table.c.person_id.type.length == 40
        assert table.c.chief_id.type.length is None

    def test_an_attribute_stored_under_the_default_name_frees_it(self, fresh_domain):
        class Badge(ValueObject):
            code: str | None = None

        class Worker(Entity):
            name: str
            person_staff: Badge | None = None

        class Person(Aggregate):
            staff_code: str = field(identifier=True, max_length=20)
            lead: Worker | None = field(default=None, via="chief_id")

        model = _worker_model(fresh_domain, Person, Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "person_staff__code": "person_staff_code",
            "chief_id": "chief_id",
        }

    def test_a_reference_that_links_through_the_default_name_frees_it(
        self, fresh_domain
    ):
        class Boss(Aggregate):
            code: str = field(identifier=True, max_length=20)

        class Worker(Entity):
            name: str
            person_staff = Reference(Boss)

        class Person(Aggregate):
            staff_code: str = field(identifier=True, max_length=20)
            lead: Worker | None = field(default=None, via="chief_id")

        fresh_domain.register(Boss)
        model = _worker_model(fresh_domain, Person, Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "person_staff_code": "person_staff_code",
            "chief_id": "chief_id",
        }

    def test_a_value_object_field_with_the_default_name_frees_it(self, fresh_domain):
        class Worker(Entity):
            name: str
            person_id: Address | None = None

        model = _worker_model(fresh_domain, self._person(Worker), Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "person_id__city": "person_id_city",
            "chief_id": "chief_id",
        }

    def test_a_reference_with_the_default_name_frees_it(self, fresh_domain):
        class Boss(Aggregate):
            name: str

        class Worker(Entity):
            name: str
            person_id = Reference(Boss)

        fresh_domain.register(Boss)
        model = _worker_model(fresh_domain, self._person(Worker), Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "person_id_id": "person_id_id",
            "chief_id": "chief_id",
        }

    def test_a_list_of_children_with_the_default_name_frees_it(self, fresh_domain):
        class Leaf(Entity):
            name: str

        class Worker(Entity):
            name: str
            person_id: list[Leaf] = field(default_factory=list)

        fresh_domain.register(Leaf, part_of=Worker)
        model = _worker_model(fresh_domain, self._person(Worker), Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "chief_id": "chief_id",
        }

    def test_a_link_of_another_parent_with_the_default_name_frees_it(
        self, fresh_domain
    ):
        class Worker(Entity):
            name: str

        class Team(Entity):
            cap: Worker | None = field(default=None, via="person_id")

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="team_id")
            team: Team | None = None

        fresh_domain.register(Team, part_of=Person)
        model = _worker_model(fresh_domain, Person, Worker, "memory")
        fresh_domain.init(traverse=False)

        assert model.stored_names() == {
            "id": "id",
            "name": "name",
            "team_id": "team_id",
            "person_id": "person_id",
        }
        with fresh_domain.domain_context():
            people = fresh_domain.repository_for(Person)
            person = Person(lead=Worker(name="Lee"), team=Team(cap=Worker(name="Max")))
            people.add(person)

            workers = fresh_domain.repository_for(Worker)._dao.query
            by_lead = workers.filter(team_id=person.id).all().items
            assert [worker.name for worker in by_lead] == ["Lee"]
            by_cap = workers.filter(person_id=person.team.id).all().items
            assert [worker.name for worker in by_cap] == ["Max"]

    def test_a_rename_of_the_default_name_points_to_the_link(self, fresh_domain):
        class Worker(Entity):
            person_id: Address | None = None

        _worker_model(
            fresh_domain, self._person(Worker), Worker, "memory", person_id="x"
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` renames `person_id` to `x`, and "
            "`domain.init()` gave the links of `Worker` other names: `chief_id`. "
            "Remove the rename, or rename `chief_id` instead."
        )

    def test_a_forward_reference_with_no_via_is_refused_by_init(self, fresh_domain):
        class Person(Aggregate):
            lead: "Worker | None" = None

        class Worker(Entity):
            name: str
            person_id: str

        fresh_domain.register(Person)
        fresh_domain.register(Worker, part_of=Person)

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Field `lead` of `Person` links each `Worker` to its person through "
            "`Worker.person_id`, and `Worker` declares `person_id` itself. Remove "
            "`Worker.person_id`, or name another link with `via`."
        )

    def test_a_field_with_the_default_name_and_no_via_is_refused(self):
        class Worker(Entity):
            name: str
            person_id: str

        with pytest.raises(IncorrectUsageError) as exc:

            class Person(Aggregate):
                lead: Worker | None = None

        assert str(exc.value) == (
            "Field `lead` of `Person` links each `Worker` to its person through "
            "`Worker.person_id`, and `Worker` declares `person_id` itself. Remove "
            "`Worker.person_id`, or name another link with `via`."
        )


@pytest.mark.no_test_domain
@pytest.mark.parametrize("via_first", [True, False], ids=["via_first", "via_last"])
@pytest.mark.parametrize(
    "database_type, rename",
    [("memory", str), ("elasticsearch", str), ("sqlite", sa.Column)],
    ids=["memory", "search", "sqlite"],
)
class TestAViaLinkBesideADefaultLink:
    """Two fields of ``Person`` hold ``Worker``, one through ``chief_id`` and one through ``person_id``."""

    @staticmethod
    def _register(domain, database_type, via_first, by_name=False, **declared):
        class Worker(Entity):
            name: str

        if via_first:

            class Person(Aggregate):
                lead: Worker | None = field(default=None, via="chief_id")
                backup: Worker | None = None

        else:

            class Person(Aggregate):
                backup: Worker | None = None
                lead: Worker | None = field(default=None, via="chief_id")

        part_of = "Worker" if by_name else Worker
        return _worker_model(domain, Person, Worker, database_type, part_of, **declared)

    def test_each_link_is_keyed_by_its_own_name(
        self, fresh_domain, database_type, rename, via_first
    ):
        model = self._register(fresh_domain, database_type, via_first)

        fresh_domain.init(traverse=False)

        assert model.stored_names() == OWN_NAMES

    def test_two_links_under_one_stored_name_are_refused(
        self, fresh_domain, database_type, rename, via_first
    ):
        self._register(
            fresh_domain, database_type, via_first, person_id=rename("chief_id")
        )

        with pytest.raises(IncorrectUsageError) as exc:
            fresh_domain.init(traverse=False)
        assert str(exc.value) == (
            "Database Model `WorkerModel` stores `person_id` and `chief_id` under "
            "the same name `chief_id`. Give each attribute its own stored name."
        )

    @pytest.mark.parametrize("by_name", [False, True], ids=["class", "name"])
    def test_a_rename_of_the_via_link_leaves_the_default_link(
        self, fresh_domain, database_type, rename, via_first, by_name
    ):
        model = self._register(
            fresh_domain,
            database_type,
            via_first,
            by_name,
            chief_id=rename("chief_ref"),
        )

        fresh_domain.init(traverse=False)

        assert model.stored_names() == {**OWN_NAMES, "chief_id": "chief_ref"}


@pytest.mark.no_test_domain
class TestCloseAfterAWaitingRename:
    def test_the_model_gets_its_rename_string_back_and_serves_a_second_domain(self):
        class Worker(Entity):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")

        class WorkerModel(DatabaseModel, part_of=Worker, database_type="memory"):
            chief_id = "chief_ref"

        for domain_name in ("First", "Second"):
            domain = Domain(name=domain_name)
            try:
                domain.register(Person)
                domain.register(Worker, part_of=Person)
                domain.register(WorkerModel)
                domain.init(traverse=False)
                assert "chief_id" not in vars(WorkerModel)
                assert WorkerModel.stored_names()["person_id"] == "chief_ref"
            finally:
                domain.close()
            assert vars(WorkerModel)["chief_id"] == "chief_ref"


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

    class WorkerModel(DatabaseModel, part_of=Worker, database_type=database_type):
        lead_id = sa.Column(sa.String(40))

    fresh_domain.register(Person)
    fresh_domain.register(Worker, part_of=Person)
    fresh_domain.register(WorkerModel)
    # The column renames nothing, so the map answers with the link the child
    # has before ``init()``.
    assert WorkerModel.stored_names() == {
        "id": "id",
        "name": "name",
        "person_id": "person_id",
    }

    fresh_domain.init(traverse=False)

    assert WorkerModel.stored_names()["lead_id"] == "lead_id"


@pytest.fixture
def uninstalled_adapter() -> Iterator[None]:
    """Register an adapter whose class path fails to import."""
    databases._discover_plugins()
    databases.register("uninstalled", "tests.no_such_module.UninstalledDatabase")
    yield
    del databases._paths["uninstalled"]


@pytest.mark.usefixtures("uninstalled_adapter")
class TestAnAdapterThatFailsToLoad:
    def test_a_model_with_a_declared_attribute_raises(self, test_domain):
        class CustomerModel(
            DatabaseModel, part_of=Customer, database_type="uninstalled"
        ):
            name = "full_name"

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        with pytest.raises(ConfigurationError) as exc:
            CustomerModel.stored_names()
        message = str(exc.value)
        assert "`CustomerModel`" in message
        assert "`uninstalled`" in message
        assert "No module named 'tests.no_such_module'" in message

    def test_a_model_with_no_declared_attribute_gives_the_defaults(self, test_domain):
        class CustomerModel(
            DatabaseModel, part_of=Customer, database_type="uninstalled"
        ):
            pass

        test_domain.register(Customer)
        test_domain.register(CustomerModel)

        assert CustomerModel.stored_names() == {"id": "id", "name": "name"}
