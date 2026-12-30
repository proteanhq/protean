"""A SQLAlchemy database model that renames a column with ``sa.Column("<stored name>")``."""

import pytest
import sqlalchemy as sa
from sqlalchemy import orm

from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import HasMany, Reference, auto, field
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


def _worker_model(part_of, database_type="sqlite", **declared):
    return type(
        "WorkerModel",
        (DatabaseModel,),
        declared,
        part_of=part_of,
        database_type=database_type,
        schema_name="typed_workers",
    )


def _part_model(part_of, **declared):
    return type(
        "PartModel",
        (DatabaseModel,),
        declared,
        part_of=part_of,
        database_type="sqlite",
        schema_name="typed_parts",
    )


def _person_and_worker(*, entity_by_name=True, second=None):
    """Return ``Person``, whose ``lead`` links through ``chief_id``, and its child ``Worker``.

    ``second`` holds the options of a second field, ``backup``, or ``None`` for no second field.
    """

    class Person(Aggregate):
        lead: "Worker | None" = field(default=None, via="chief_id")
        if second is not None:
            backup: "Worker | None" = field(default=None, **second)

    class Worker(Entity, part_of="Person" if entity_by_name else Person):
        name: str

    return Person, Worker


def _product_and_part(*, entity_by_name=True):
    class Product(Aggregate):
        sku: str = field(identifier=True, max_length=20)
        parts: list["Part"] = field(default_factory=list, via="ref_code")

    class Part(Entity, part_of="Product" if entity_by_name else Product):
        name: str

    return Product, Part


@pytest.mark.sqlite
@pytest.mark.parametrize("entity_by_name", [False, True], ids=["class", "string"])
@pytest.mark.parametrize("by_name", [False, True], ids=["model-class", "model-string"])
class TestATypedColumnForALinkThatViaNames:
    """The model declares a column type, with no new name, under the default or the ``via`` name of a link."""

    @staticmethod
    def _create(domain, by_name, entity_by_name, *, second=None, **declared):
        Person, Worker = _person_and_worker(
            entity_by_name=entity_by_name, second=second
        )
        domain.register(Person)
        domain.register(Worker)
        domain.register(_worker_model("Worker" if by_name else Worker, **declared))
        return _columns(_create_tables(domain, Person, Worker), "typed_workers")

    def test_the_default_name_is_refused(self, test_domain, by_name, entity_by_name):
        with pytest.raises(IncorrectUsageError) as exc:
            self._create(
                test_domain,
                by_name,
                entity_by_name,
                person_id=sa.Column(sa.String(40)),
            )

        assert str(exc.value) == (
            "Database Model `WorkerModel` declares `person_id`, and `via` on "
            "`Person` gives `Worker` no link of that name. `Worker` links to "
            "`Person` through: `chief_id`. Declare the column under the name of "
            "its link."
        )

    def test_the_via_name_sets_the_type(self, test_domain, by_name, entity_by_name):
        columns = self._create(
            test_domain, by_name, entity_by_name, chief_id=sa.Column(sa.String(40))
        )

        assert str(columns["chief_id"]["type"]) == "VARCHAR(40)"
        assert "person_id" not in columns

    def test_the_default_name_sets_the_type_when_another_field_links_through_it(
        self, test_domain, by_name, entity_by_name
    ):
        columns = self._create(
            test_domain,
            by_name,
            entity_by_name,
            second={},
            person_id=sa.Column(sa.String(40)),
        )

        assert str(columns["person_id"]["type"]) == "VARCHAR(40)"
        assert "chief_id" in columns

    def test_the_message_names_every_link(self, test_domain, by_name, entity_by_name):
        with pytest.raises(IncorrectUsageError) as exc:
            self._create(
                test_domain,
                by_name,
                entity_by_name,
                second={"via": "backup_id"},
                person_id=sa.Column(sa.String(40)),
            )

        assert "declares `person_id`" in str(exc.value)
        assert "through: `backup_id`, `chief_id`." in str(exc.value)

    @pytest.mark.parametrize("name", ["product_id", "product_sku"])
    def test_both_default_names_are_refused_when_the_identifier_is_not_id(
        self, test_domain, by_name, entity_by_name, name
    ):
        Product, Part = _product_and_part(entity_by_name=entity_by_name)
        test_domain.register(Product)
        test_domain.register(Part)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(
                _part_model(
                    "Part" if by_name else Part, **{name: sa.Column(sa.String(40))}
                )
            )
            test_domain.init(traverse=False)

        assert "`PartModel`" in str(exc.value)
        assert f"declares `{name}`" in str(exc.value)
        assert "through: `ref_code`." in str(exc.value)


@pytest.mark.sqlite
class TestWhenATypedColumnForALinkIsChecked:
    def test_a_model_registered_before_its_entity_is_refused_at_init(self, test_domain):
        Person, Worker = _person_and_worker()
        test_domain.register(
            _worker_model("Worker", person_id=sa.Column(sa.String(40)))
        )
        test_domain.register(Person)
        test_domain.register(Worker)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "through: `chief_id`." in str(exc.value)

    def test_a_model_registered_after_init_is_refused_at_registration(
        self, test_domain
    ):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(
                _worker_model(Worker, person_id=sa.Column(sa.String(40)))
            )

        assert "through: `chief_id`." in str(exc.value)

    def test_domain_check_refuses_the_default_name(self, test_domain):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.register(_worker_model(Worker, person_id=sa.Column(sa.String(40))))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.check(traverse=False)

        assert "through: `chief_id`." in str(exc.value)

    def test_the_default_name_is_refused_when_the_child_declares_another_reference(
        self, test_domain
    ):
        class Office(Aggregate):
            city: str

        class Person(Aggregate):
            lead: "Worker | None" = field(default=None, via="chief_id")

        class Worker(Entity, part_of=Person):
            office = Reference(Office)

        test_domain.register(Office)
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.register(_worker_model(Worker, person_id=sa.Column(sa.String(40))))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "declares `person_id`" in str(exc.value)
        assert "through: `chief_id`." in str(exc.value)

    def test_the_via_of_a_field_that_holds_another_child_is_ignored(self, test_domain):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list["Part"] = field(default_factory=list)
            gadget: "Gadget | None" = field(default=None, via="gadget_code")

        class Part(Entity, part_of=Product):
            name: str

        class Gadget(Entity, part_of=Product):
            name: str

        test_domain.register(Product)
        test_domain.register(Part)
        test_domain.register(Gadget)
        test_domain.register(_part_model(Part, product_sku=sa.Column(sa.String(40))))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "has field(s) {'product_sku'} not declared in `Part`" in str(exc.value)

    def test_a_rename_registered_after_init_keeps_its_message(self, test_domain):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(
                _worker_model(Worker, person_id=sa.Column("person_ref"))
            )

        assert "has field(s) {'person_id'} not declared in `Worker`" in str(exc.value)

    @pytest.mark.parametrize("by_name", [False, True], ids=["class", "string"])
    def test_a_model_with_no_database_type_is_refused(self, test_domain, by_name):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.register(
            _worker_model(
                "Worker" if by_name else Worker,
                database_type=None,
                person_id=sa.Column(sa.String(40)),
            )
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "through: `chief_id`." in str(exc.value)

    def test_a_rename_with_no_database_type_is_refused_for_the_missing_type_before_init(
        self, test_domain
    ):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(
                _worker_model(
                    Worker, database_type=None, person_id=sa.Column("person_ref")
                )
            )
            test_domain.init(traverse=False)

        assert "leaves `database_type` unset" in str(exc.value)

    def test_a_rename_with_no_database_type_is_refused_for_its_name_after_init(
        self, test_domain
    ):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(
                _worker_model(
                    Worker, database_type=None, person_id=sa.Column("person_ref")
                )
            )

        assert "declares `person_id`" in str(exc.value)
        assert "through: `chief_id`." in str(exc.value)

    def test_a_model_whose_adapter_fails_to_load_is_refused(self, test_domain):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.register(
            _worker_model(
                Worker,
                database_type="no_such_database",
                person_id=sa.Column(sa.String(40)),
            )
        )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "through: `chief_id`." in str(exc.value)

    def test_a_misspelled_name_keeps_its_message(self, test_domain):
        Person, Worker = _person_and_worker()
        test_domain.register(Person)
        test_domain.register(Worker)
        test_domain.register(_worker_model(Worker, chef_id=sa.Column(sa.String(40))))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "has field(s) {'chef_id'} not declared in `Worker`" in str(exc.value)

    def test_the_via_of_a_descriptor_leaves_the_default_name_accepted(
        self, test_domain
    ):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts = HasMany("Part", via="ref_code")

        class Part(Entity, part_of=Product):
            ref_code: str | None = field(max_length=20, default=None)

        test_domain.register(Product)
        test_domain.register(Part)
        test_domain.register(_part_model(Part, product_sku=sa.Column(sa.String(40))))
        columns = _columns(_create_tables(test_domain, Product, Part), "typed_parts")

        assert "ref_code" in columns
        assert "product_sku" in columns

    @pytest.mark.parametrize("name", ["product_id", "product_sku"])
    def test_an_annotated_via_beside_a_descriptor_refuses_the_default_names(
        self, test_domain, name
    ):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts = HasMany("Part", via="ref_code")
            spare: "Part | None" = field(default=None, via="spare_code")

        class Part(Entity, part_of=Product):
            ref_code: str | None = field(max_length=20, default=None)

        test_domain.register(Product)
        test_domain.register(Part)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(_part_model(Part, **{name: sa.Column(sa.String(40))}))
            test_domain.init(traverse=False)

        assert f"declares `{name}`" in str(exc.value)
        assert "through: `ref_code`, `spare_code`." in str(exc.value)

    @pytest.mark.no_test_domain
    def test_a_valid_model_passes_a_second_init_and_a_second_domain(self):
        Person, Worker = _person_and_worker(second={})
        WorkerModel = _worker_model(Worker, person_id=sa.Column(sa.String(40)))

        for domain_name in ("First", "Second"):
            domain = Domain(name=domain_name, config=SQLITE_CONFIG)
            try:
                domain.register(Person)
                domain.register(Worker)
                domain.register(WorkerModel)
                domain.init(traverse=False)
                domain.init(traverse=False)
                with domain.domain_context():
                    table = domain.repository_for(Worker)._database_model.__table__
                assert str(table.c.person_id.type) == "VARCHAR(40)"
                assert "chief_id" in table.c
            finally:
                domain.close()


@pytest.mark.sqlite
@pytest.mark.parametrize("parent_by_name", [False, True], ids=["class", "string"])
class TestALinkToAParentWithAnotherIdentifier:
    """The parent's identifier is ``sku``, and the link of its child is ``product_id``."""

    @staticmethod
    def _create(domain, parent_by_name, **declared):
        class Part(Entity, **({"part_of": "Product"} if parent_by_name else {})):
            name: str

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts: list[Part] = field(default_factory=list)

        PartModel = type(
            "PartModel",
            (DatabaseModel,),
            declared,
            part_of=Part,
            database_type="sqlite",
            schema_name="linked_parts",
        )
        domain.register(Product)
        if parent_by_name:
            domain.register(Part)
        else:
            domain.register(Part, part_of=Product)
        domain.register(PartModel)
        inspector = _create_tables(domain, Product, Part)
        return Product, Part, _columns(inspector, "linked_parts")

    @staticmethod
    def _save_and_load(domain, product_cls, part_cls):
        repo = domain.repository_for(product_cls)
        repo.add(product_cls(sku="A1", parts=[part_cls(name="bolt")]))
        return repo.get("A1")

    def test_a_renamed_link_is_saved_and_loaded(self, test_domain, parent_by_name):
        Product, Part, columns = self._create(
            test_domain, parent_by_name, product_id=sa.Column("ref")
        )

        assert set(columns) == {"id", "name", "ref"}
        loaded = self._save_and_load(test_domain, Product, Part)
        assert [(p.name, p.product_id) for p in loaded.parts] == [("bolt", "A1")]

    def test_a_typed_link_column_is_the_only_link(self, test_domain, parent_by_name):
        Product, Part, columns = self._create(
            test_domain, parent_by_name, product_id=sa.Column(sa.String(40))
        )

        assert set(columns) == {"id", "name", "product_id"}
        assert str(columns["product_id"]["type"]) == "VARCHAR(40)"
        loaded = self._save_and_load(test_domain, Product, Part)
        assert [(p.name, p.product_id) for p in loaded.parts] == [("bolt", "A1")]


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
