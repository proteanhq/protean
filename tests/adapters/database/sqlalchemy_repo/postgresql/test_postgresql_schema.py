import pytest
from sqlalchemy import inspect

from protean import Domain
from protean.adapters.database.sqlalchemy import PostgresqlDatabase
from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.fields import Integer, String
from tests.shared import POSTGRES_URI, provider_adapter


@pytest.mark.postgresql
class TestPostgreSQLSchemaHandling:
    def test_default_schema_is_public(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        assert isinstance(provider, PostgresqlDatabase)
        assert provider._metadata.schema == "public"

    def test_custom_schema_configuration_via_config(self):
        domain = Domain("Test Custom Schema")
        domain.config["databases"]["custom_schema"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
            "schema": "test_schema",
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "custom_schema")
            assert provider._metadata.schema == "test_schema"
        finally:
            for name in domain.databases:
                provider = provider_adapter(domain, name)
                provider.close()

    def test_schema_none_defaults_to_public(self):
        domain = Domain("Test Default Schema")
        domain.config["databases"]["default_schema"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "default_schema")
            assert provider._metadata.schema == "public"
        finally:
            for name in domain.databases:
                provider = provider_adapter(domain, name)
                provider.close()

    def test_existing_tables_are_in_configured_schema(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        inspector = inspect(provider._engine)
        schema_name = provider._metadata.schema

        tables = inspector.get_table_names(schema=schema_name)
        # The conftest setup creates these tables.
        assert "person" in tables
        assert "alien" in tables

    @pytest.mark.no_test_domain
    def test_table_inspection_works_with_schema(self):
        domain = Domain("Schema Test Domain")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }

        # A unique name keeps this table apart from the tables of other tests.
        class UniqueSchemaTestEntity(BaseAggregate):
            name: String(max_length=100, required=True)
            count: Integer(default=0)

        domain.register(UniqueSchemaTestEntity)
        domain.init(traverse=False)

        with domain.domain_context():
            try:
                dao = domain.repository_for(UniqueSchemaTestEntity)._dao

                assert not dao.has_table()

                provider = provider_adapter(domain, "default")
                provider.create_schema()

                assert dao.has_table()

                provider.drop_schema()
            finally:
                provider_adapter(domain, "default").close()

    @pytest.mark.no_test_domain
    def test_custom_schema_name_in_entity_meta(self):
        domain = Domain("Custom Schema Test Domain")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }

        class UniqueCustomSchemaEntity(BaseAggregate):
            title: String(max_length=200, required=True)

        class UniqueCustomSchemaEntityModel(BaseDatabaseModel):
            pass

        domain.register(UniqueCustomSchemaEntity)
        domain.register(
            UniqueCustomSchemaEntityModel,
            part_of=UniqueCustomSchemaEntity,
            schema_name="unique_custom_table_name",
        )
        domain.init(traverse=False)

        with domain.domain_context():
            try:
                provider = provider_adapter(domain, "default")
                provider.create_schema()

                inspector = inspect(provider._engine)
                schema_name = provider._metadata.schema
                tables = inspector.get_table_names(schema=schema_name)
                assert "unique_custom_table_name" in tables

                provider.drop_schema()
            finally:
                provider_adapter(domain, "default").close()

    def test_schema_isolation_between_providers(self):
        domain = Domain("Test Schema Isolation")

        domain.config["databases"]["schema1"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
            "schema": "schema_one",
        }
        domain.config["databases"]["schema2"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
            "schema": "schema_two",
        }
        domain.init(traverse=False)

        try:
            provider1 = provider_adapter(domain, "schema1")
            provider2 = provider_adapter(domain, "schema2")

            assert provider1._metadata.schema == "schema_one"
            assert provider2._metadata.schema == "schema_two"
        finally:
            for name in domain.databases:
                provider = provider_adapter(domain, name)
                provider.close()

    def test_raw_sql_respects_schema_context(self, test_domain):
        from .elements import Person

        test_domain.register(Person)
        test_domain.init(traverse=False)

        provider = provider_adapter(test_domain, "default")

        person = Person(first_name="John", last_name="Doe", age=30)
        test_domain.repository_for(Person).add(person)

        schema_name = provider._metadata.schema
        table_name = "person"

        query = f'SELECT first_name, age FROM "{schema_name}"."{table_name}" WHERE first_name = :name'
        result = provider.raw(query, {"name": "John"})

        rows = list(result)
        assert len(rows) >= 1
        john_record = next((row for row in rows if row.first_name == "John"), None)
        assert john_record is not None
        assert john_record.age == 30

    @pytest.mark.no_test_domain
    def test_drop_schema_artifacts_cleans_up_properly(self):
        domain = Domain("Drop Test Domain")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }

        class DropTestEntity(BaseAggregate):
            name: String(max_length=100, required=True)

        domain.register(DropTestEntity)
        domain.init(traverse=False)

        with domain.domain_context():
            try:
                provider = provider_adapter(domain, "default")

                provider.create_schema()

                dao = domain.repository_for(DropTestEntity)._dao
                assert dao.has_table()

                provider.drop_schema()

                assert not dao.has_table()
            finally:
                provider_adapter(domain, "default").close()

    def test_concurrent_schema_operations(self, test_domain):
        from .elements import Alien, Person

        test_domain.register(Alien)
        test_domain.register(Person)
        test_domain.init(traverse=False)

        # The conftest creates both tables.
        person_dao = test_domain.repository_for(Person)._dao
        alien_dao = test_domain.repository_for(Alien)._dao

        assert person_dao.has_table()
        assert alien_dao.has_table()

        person = Person(first_name="Jane", last_name="Smith", age=25)
        alien = Alien(first_name="Zyx", last_name="Alien", age=100)

        test_domain.repository_for(Person).add(person)
        test_domain.repository_for(Alien).add(alien)

        retrieved_person = test_domain.repository_for(Person).get(person.id)
        retrieved_alien = test_domain.repository_for(Alien).get(alien.id)

        assert retrieved_person.first_name == "Jane"
        assert retrieved_alien.first_name == "Zyx"

    def test_schema_metadata_consistency(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        initial_schema = provider._metadata.schema
        assert initial_schema == "public"

        from .elements import Person

        test_domain.register(Person)
        test_domain.init(traverse=False)

        person = Person(first_name="Meta", last_name="Test", age=35)
        test_domain.repository_for(Person).add(person)

        assert provider._metadata.schema == initial_schema

        for table in provider._metadata.tables.values():
            assert table.schema == initial_schema
