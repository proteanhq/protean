"""An entity has no ``database`` option and uses its aggregate's database."""

import pytest

from protean import Aggregate, Entity, Event
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, HasOne, Integer, String
from protean.ir.builder import IRBuilder
from protean.port.database import element_database
from protean.utils import fqn
from protean.utils.class_form import public_options


class Department(Aggregate):
    name: String(max_length=50)
    dean = HasOne("Dean")


class Dean(Entity):
    name: String(max_length=50)
    age: Integer(min_value=21)


class TestEntityUsesTheAggregateDatabase:
    def test_entity_uses_the_default_database(self, test_domain):
        test_domain.register(Department)
        test_domain.register(Dean, part_of=Department)
        test_domain.init(traverse=False)

        assert Department.meta_.database == "default"
        assert Dean.meta_.database == "default"

    def test_entity_under_an_aggregate_on_another_database(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}

        class Order(Aggregate, database="other"):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            name: String()

        test_domain.register(Item)

        test_domain.init(traverse=False)

        assert Order.meta_.database == "other"
        assert Item.meta_.database == "other"

    def test_a_second_init_follows_the_aggregate_database(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        test_domain.register(Department)
        test_domain.register(Dean, part_of=Department)
        test_domain.init(traverse=False)

        Department.meta_.database = "other"
        test_domain.init(traverse=False)

        assert Dean.meta_.database == "other"

    def test_init_overwrites_a_database_set_on_the_entity(self, test_domain):
        test_domain.register(Department)
        test_domain.register(Dean, part_of=Department)
        Dean.meta_.database = "stale"

        test_domain.init(traverse=False)

        assert Dean.meta_.database == "default"

    def test_repository_before_init_uses_the_aggregate_database(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}

        class Order(Aggregate, database="other"):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            name: String()

        test_domain.register(Item)

        test_domain.databases._initialize()
        repository = test_domain.repository_for(Item)

        assert repository._provider.name == "other"

    def test_repository_before_init_walks_a_nested_entity_chain(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}

        class Order(Aggregate, database="other"):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            notes = HasMany("Note")

        test_domain.register(Item)

        class Note(Entity, part_of=Item):
            text: String()

        test_domain.register(Note)

        test_domain.databases._initialize()
        repository = test_domain.repository_for(Note)

        assert repository._provider.name == "other"

    def test_repository_before_init_refuses_a_part_of_loop(self, test_domain):
        class First(Entity, part_of="Second"):
            name: String()

        test_domain.register(First)

        class Second(Entity, part_of=First):
            name: String()

        test_domain.register(Second)

        First.meta_.part_of = Second

        with pytest.raises(ConfigurationError) as exc:
            test_domain.repository_for(First)

        assert exc.value.args[0] == (
            "The `part_of` chain of `First` loops back on itself; "
            "an entity chain must end at an aggregate"
        )


class TestProviderOwnsAnEntityBeforeInit:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        test_domain.databases._initialize()

        class Order(Aggregate, database="other"):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            name: String()

        test_domain.register(Item)

        self.order_cls = Order
        self.item_cls = Item

    def test_the_aggregate_provider_owns_the_entity(self, test_domain):
        assert test_domain.databases["other"]._owns(self.item_cls) is True

    def test_another_provider_does_not_own_the_entity(self, test_domain):
        assert test_domain.databases["default"]._owns(self.item_cls) is False

    def test_an_unresolved_part_of_is_refused(self, test_domain):
        class Orphan(Entity, part_of="Missing"):
            name: String()

        test_domain.register(Orphan)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.databases["default"]._owns(Orphan)

        assert exc.value.args[0] == (
            "`Orphan` takes its database from `Missing`, which is not resolved "
            "to a class yet; call `domain.init()` first"
        )

    def test_repository_before_init_refuses_an_unresolved_part_of(self, test_domain):
        class Orphan(Entity, part_of="Missing"):
            name: String()

        test_domain.register(Orphan)

        with pytest.raises(ConfigurationError, match="`Orphan` takes its database"):
            test_domain.repository_for(Orphan)

    def test_no_provider_owns_an_event(self, test_domain):
        class Placed(Event, part_of=self.order_cls):
            name: String()

        test_domain.register(Placed)

        assert test_domain.databases["other"]._owns(Placed) is False
        assert test_domain.databases["default"]._owns(Placed) is False


class TestEntityRefusesTheDatabaseOption:
    @pytest.fixture(autouse=True)
    def register_aggregate(self, test_domain):
        test_domain.register(Department)

    @pytest.mark.parametrize("option", ["database", "provider"])
    def test_decorator_refuses_the_option(self, test_domain, option):
        with pytest.raises(ConfigurationError) as exc:

            @test_domain.entity(part_of=Department, **{option: "other"})
            class Item:
                name: String()

        assert exc.value.args[0] == f"Unknown option(s) {{'{option}'}}"

    @pytest.mark.parametrize("option", ["database", "provider"])
    def test_register_refuses_the_option(self, test_domain, option):
        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(Dean, part_of=Department, **{option: "other"})

        assert exc.value.args[0] == f"Unknown option(s) {{'{option}'}}"

    @pytest.mark.parametrize("option", ["database", "provider"])
    def test_class_statement_refuses_the_keyword(self, test_domain, option):
        with pytest.raises(ConfigurationError) as exc:

            class Item(
                Entity, domain=test_domain, part_of=Department, **{option: "other"}
            ):
                name: String()

        assert exc.value.args[0].startswith(
            f"Unknown class keyword(s) on `Item`: `{option}`."
        )

    def test_database_is_not_a_public_entity_option(self):
        assert "database" not in public_options(Entity)


class TestAbstractEntity:
    def test_abstract_entity_has_no_database(self, test_domain):
        class Named(Entity, abstract=True):
            name: String()

        class Shelf(Aggregate):
            label: String()
            books = HasMany("Book")

        test_domain.register(Shelf)

        class Book(Named, Entity, part_of=Shelf):
            pass

        test_domain.register(Book)

        test_domain.init(traverse=False)
        ir = IRBuilder(test_domain).build()

        assert not hasattr(Named.meta_, "database")
        assert Book.meta_.database == "default"
        entities = ir["clusters"][fqn(Shelf)]["entities"]
        assert entities[fqn(Book)]["options"]["provider"] == "default"

    def test_abstract_entity_names_no_database(self, test_domain):
        class Named(Entity, abstract=True):
            name: String()

        assert element_database(Named) is None


class TestIRProvider:
    def test_entity_reports_the_aggregate_database(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}

        class Order(Aggregate, database="other"):
            items = HasMany("Item")

        test_domain.register(Order)

        class Item(Entity, part_of=Order):
            name: String()

        test_domain.register(Item)

        test_domain.init(traverse=False)
        ir = IRBuilder(test_domain).build()

        entities = ir["clusters"][fqn(Order)]["entities"]
        assert entities[fqn(Item)]["options"]["provider"] == "other"

    def test_entity_registered_after_init(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}

        class Order(Aggregate, database="other"):
            name: String()

        test_domain.register(Order)

        test_domain.init(traverse=False)

        class Item(Entity, part_of=Order):
            name: String()

        test_domain.register(Item)

        ir = IRBuilder(test_domain).build()

        entities = ir["clusters"][fqn(Order)]["entities"]
        assert entities[fqn(Item)]["options"]["provider"] == "other"
