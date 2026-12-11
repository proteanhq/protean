"""An entity has no ``database`` option and uses its aggregate's database."""

import pytest

from protean import Entity
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, HasOne, Integer, String
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from protean.utils.class_form import public_options


class Department(BaseAggregate):
    name: String(max_length=50)
    dean = HasOne("Dean")


class Dean(BaseEntity):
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

        @test_domain.aggregate(database="other")
        class Order:
            items = HasMany("Item")

        @test_domain.entity(part_of=Order)
        class Item:
            name: String()

        test_domain.init(traverse=False)

        assert Order.meta_.database == "other"
        assert Item.meta_.database == "other"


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

    def test_class_statement_refuses_the_keyword(self, test_domain):
        with pytest.raises(ConfigurationError, match="database"):

            class Item(
                Entity, domain=test_domain, part_of=Department, database="other"
            ):
                name: String()

    def test_database_is_not_a_public_entity_option(self):
        assert "database" not in public_options(BaseEntity)


class TestAbstractEntity:
    def test_abstract_entity_has_no_database(self, test_domain):
        @test_domain.entity(abstract=True)
        class Named:
            name: String()

        @test_domain.aggregate
        class Shelf:
            label: String()
            books = HasMany("Book")

        @test_domain.entity(part_of=Shelf)
        class Book(Named):
            pass

        test_domain.init(traverse=False)
        ir = IRBuilder(test_domain).build()

        assert not hasattr(Named.meta_, "database")
        assert Book.meta_.database == "default"
        entities = ir["clusters"][fqn(Shelf)]["entities"]
        assert entities[fqn(Book)]["options"]["provider"] == "default"
