"""A SQLAlchemy database model that renames a column with ``sa.Column("<stored name>")``."""

import pytest
import sqlalchemy as sa
from sqlalchemy import orm

from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.exceptions import ConfigurationError
from protean.fields import auto, field
from tests.shared import provider_adapter

SQLITE_CONFIG = {
    "databases": {
        "default": {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
    }
}


class Customer(Aggregate):
    name: str = field(max_length=50, unique=True)


class Note(Aggregate):
    name: str = field(max_length=50)


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    shipping_address: Address | None = None
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    sku: str | None = field(max_length=20, default=None)


def _create_tables(domain, *aggregates):
    domain.init(traverse=False)
    provider = provider_adapter(domain, "default")
    tables = [
        domain.repository_for(cls)._dao.database_model_cls.__table__
        for cls in aggregates
    ]
    # The tables live in a file database. A table left by an earlier run
    # keeps that run's columns, so the tables are rebuilt here.
    provider._metadata.drop_all(provider._engine, tables=tables)
    provider._metadata.create_all(provider._engine, tables=tables)
    return sa.inspect(provider._engine)


def _columns(inspector, table_name):
    return {column["name"]: column for column in inspector.get_columns(table_name)}


@pytest.mark.sqlite
class TestARenamedField:
    def test_the_table_holds_the_stored_name(self, test_domain):
        class CustomerModel(
            DatabaseModel,
            part_of=Customer,
            database_type="sqlite",
            schema_name="renamed_customers",
        ):
            name = sa.Column("full_name")

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        inspector = _create_tables(test_domain, Customer)

        columns = _columns(inspector, "renamed_customers")
        assert "full_name" in columns
        assert "name" not in columns

    def test_a_saved_aggregate_loads_by_its_identity(self, test_domain):
        class CustomerModel(
            DatabaseModel,
            part_of=Customer,
            database_type="sqlite",
            schema_name="renamed_customers",
        ):
            name = sa.Column("full_name")

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        _create_tables(test_domain, Customer)

        customer = Customer(name="Jane")
        test_domain.repository_for(Customer).add(customer)
        loaded = test_domain.repository_for(Customer).get(customer.id)

        assert loaded.name == "Jane"

    def test_the_column_takes_the_traits_of_the_field(self, test_domain):
        class CustomerModel(
            DatabaseModel,
            part_of=Customer,
            database_type="sqlite",
            schema_name="renamed_customers",
        ):
            name = sa.Column("full_name")

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        inspector = _create_tables(test_domain, Customer)

        column = _columns(inspector, "renamed_customers")["full_name"]
        assert str(column["type"]) == "VARCHAR(50)"
        assert column["nullable"] is False
        unique_columns = [
            constraint["column_names"]
            for constraint in inspector.get_unique_constraints("renamed_customers")
        ]
        assert ["full_name"] in unique_columns

    @pytest.mark.parametrize(
        "stated, nullable, unique",
        [({}, False, True), ({"nullable": True, "unique": False}, True, False)],
        ids=["unstated", "stated"],
    )
    def test_a_typed_column_takes_only_the_constraints_it_leaves_out(
        self, test_domain, stated, nullable, unique
    ):
        class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
            name = sa.Column("full_name", sa.String(50), **stated)

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        inspector = _create_tables(test_domain, Customer)

        assert _columns(inspector, "customer")["full_name"]["nullable"] is nullable
        constraints = inspector.get_unique_constraints("customer")
        assert (["full_name"] in [c["column_names"] for c in constraints]) is unique

    def test_a_trait_the_column_states_wins(self, test_domain):
        class NoteModel(
            DatabaseModel,
            part_of=Note,
            database_type="sqlite",
            schema_name="renamed_notes",
        ):
            name = sa.Column("full_name", sa.Text, nullable=True)

        test_domain.register(Note)
        test_domain.register(NoteModel)
        inspector = _create_tables(test_domain, Note)

        column = _columns(inspector, "renamed_notes")["full_name"]
        assert str(column["type"]) == "TEXT"
        assert column["nullable"] is True


@pytest.mark.sqlite
class TestARenamedValueObjectAttributeAndLink:
    @pytest.fixture
    def order_domain(self, test_domain):
        class OrderModel(
            DatabaseModel,
            part_of=Order,
            database_type="sqlite",
            schema_name="renamed_orders",
        ):
            shipping_address_city = sa.Column("town")

        class OrderItemModel(
            DatabaseModel,
            part_of=OrderItem,
            database_type="sqlite",
            schema_name="renamed_order_items",
        ):
            order_id = sa.Column("order_ref")

        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.register(OrderModel)
        test_domain.register(OrderItemModel)
        inspector = _create_tables(test_domain, Order, OrderItem)
        return test_domain, inspector

    def test_the_tables_hold_the_stored_names(self, order_domain):
        _, inspector = order_domain

        order_columns = _columns(inspector, "renamed_orders")
        assert "town" in order_columns
        assert "shipping_address_city" not in order_columns
        item_columns = _columns(inspector, "renamed_order_items")
        assert "order_ref" in item_columns
        assert "order_id" not in item_columns

    def test_a_saved_aggregate_loads_with_its_value_object_and_items(
        self, order_domain
    ):
        domain, _ = order_domain

        order = Order(
            shipping_address=Address(city="Pune"),
            items=[OrderItem(sku="A1")],
        )
        domain.repository_for(Order).add(order)
        loaded = domain.repository_for(Order).get(order.id)

        assert loaded.shipping_address == Address(city="Pune")
        assert [item.sku for item in loaded.items] == ["A1"]
        assert loaded.items[0].order_id == order.id


@pytest.mark.sqlite
@pytest.mark.parametrize("by_name", [False, True], ids=["class", "string"])
class TestALinkThatInitAdds:
    """The model declares a link that ``domain.init()`` gives the child."""

    @staticmethod
    def _create(domain, by_name, *, with_backup=True, **declared):
        class Worker(Entity, part_of="Person"):
            name: str

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="chief_id")
            if with_backup:
                backup: Worker | None = field(default=None, via="lead_id")

        WorkerModel = type(
            "WorkerModel",
            (DatabaseModel,),
            declared,
            part_of="Worker" if by_name else Worker,
            database_type="sqlite",
            schema_name="linked_workers",
        )
        domain.register(Person)
        domain.register(Worker)
        domain.register(WorkerModel)
        inspector = _create_tables(domain, Person, Worker)
        return Person, Worker, _columns(inspector, "linked_workers")

    def test_each_child_loads_in_its_own_field(self, test_domain, by_name):
        Person, Worker, columns = self._create(
            test_domain, by_name, lead_id=sa.Column("lead_ref")
        )
        assert "lead_ref" in columns
        assert "lead_id" not in columns

        person = Person(lead=Worker(name="Ann"), backup=Worker(name="Bo"))
        test_domain.repository_for(Person).add(person)
        loaded = test_domain.repository_for(Person).get(person.id)

        assert loaded.lead.name == "Ann"
        assert loaded.backup.name == "Bo"

    def test_a_renamed_only_link_loads_its_child(self, test_domain, by_name):
        Person, Worker, columns = self._create(
            test_domain, by_name, with_backup=False, chief_id=sa.Column("chief_ref")
        )
        assert "chief_ref" in columns
        assert "chief_id" not in columns

        person = Person(lead=Worker(name="Ann"))
        test_domain.repository_for(Person).add(person)

        assert test_domain.repository_for(Person).get(person.id).lead.name == "Ann"

    def test_a_type_only_column_sets_the_type_of_the_link(self, test_domain, by_name):
        _, _, columns = self._create(
            test_domain, by_name, lead_id=sa.Column(sa.String(40))
        )

        assert str(columns["lead_id"]["type"]) == "VARCHAR(40)"


@pytest.mark.sqlite
class TestARenamedIdentifier:
    @pytest.fixture
    def inspector(self, test_domain):
        class CustomerModel(
            DatabaseModel,
            part_of=Customer,
            database_type="sqlite",
            schema_name="renamed_customer_ids",
        ):
            id = sa.Column("cust_id")

        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        return _create_tables(test_domain, Customer)

    def test_the_stored_name_is_the_primary_key(self, inspector):
        primary_key = inspector.get_pk_constraint("renamed_customer_ids")

        assert primary_key["constrained_columns"] == ["cust_id"]
        assert "id" not in _columns(inspector, "renamed_customer_ids")

    def test_a_saved_aggregate_loads_by_its_identity(self, test_domain, inspector):
        customer = Customer(name="Jane")
        test_domain.repository_for(Customer).add(customer)
        loaded = test_domain.repository_for(Customer).get(customer.id)

        assert loaded.id == customer.id
        assert loaded.name == "Jane"


@pytest.mark.sqlite
class TestAMappedColumn:
    def test_a_mapped_column_renames_and_loads(self, test_domain):
        class NoteModel(
            DatabaseModel,
            part_of=Note,
            database_type="sqlite",
            schema_name="mapped_notes",
        ):
            name = orm.mapped_column("full_name", sa.String(50))

        test_domain.register(Note)
        test_domain.register(NoteModel)
        inspector = _create_tables(test_domain, Note)

        columns = _columns(inspector, "mapped_notes")
        assert "full_name" in columns
        assert "name" not in columns
        assert columns["full_name"]["nullable"] is False

        note = Note(name="Kit")
        test_domain.repository_for(Note).add(note)
        assert test_domain.repository_for(Note).get(note.id).name == "Kit"

    @pytest.mark.no_test_domain
    @pytest.mark.parametrize("stored_name", ["full_name", None])
    def test_a_mapped_column_model_serves_a_second_domain(self, stored_name):
        names = [stored_name] if stored_name else []

        class NoteModel(DatabaseModel, part_of=Note, database_type="sqlite"):
            name = orm.mapped_column(*names, sa.String(50))

        tables = []
        for domain_name in ("First", "Second"):
            domain = Domain(name=domain_name, config=SQLITE_CONFIG)
            try:
                domain.register(Note)
                domain.register(NoteModel)
                domain.init(traverse=False)
                with domain.domain_context():
                    model = domain.repository_for(Note)._database_model
                    tables.append(model.__table__)
            finally:
                domain.close()

        first, second = tables
        assert first is not second
        assert (stored_name or "name") in first.c
        assert (stored_name or "name") in second.c


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestTheIdentityCheck:
    """A SQL integer column cannot hold an integer the ``uuid`` strategy generates."""

    @staticmethod
    def _init(declared):
        class Ticket(Aggregate):
            number: int = auto(identifier=True)

        class TicketModel(DatabaseModel, part_of=Ticket, database_type="sqlite"):
            number = declared

        domain = Domain(
            name="Tickets",
            config={
                **SQLITE_CONFIG,
                "identity_type": "integer",
                "identity_strategy": "uuid",
            },
        )
        try:
            domain.register(Ticket)
            domain.register(TicketModel)
            domain.init(traverse=False)
        finally:
            domain.close()

    @pytest.mark.parametrize("column", [sa.Column, orm.mapped_column])
    def test_a_column_that_states_its_type_is_not_checked(self, column):
        self._init(column("ticket_no", sa.Numeric(40)))

    @pytest.mark.parametrize("column", [sa.Column, orm.mapped_column])
    def test_a_column_that_takes_the_fields_type_is_checked(self, column):
        with pytest.raises(ConfigurationError) as exc:
            self._init(column("ticket_no"))

        assert "`Ticket`" in str(exc.value)
        assert "integer identity under the `uuid`" in str(exc.value)
