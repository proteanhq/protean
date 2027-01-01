import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture(autouse=True)
def test_domain():
    domain = initialize_domain(name="PostgreSQL Model Tests", root_path=__file__)

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(name="PostgreSQL Model DB Setup", root_path=__file__)
    with domain.domain_context():
        from .elements import (
            ComplexUser,
            IntegerListUser,
            ListUser,
            Person,
            Provider,
            ProviderCustomModel,
            User,
        )
        from .test_array_datatype import ArrayUser, BytesArrayUser, IntegerArrayUser
        from .test_fieldspec_array_content_type import (
            DictListAggregate,
            FloatListAggregate,
            IntListAggregate,
            PointListAggregate,
            StringListAggregate,
        )
        from .test_json_datatype import Event
        from .test_lookups import GenericPostgres

        domain.register(ArrayUser)
        domain.register(BytesArrayUser)
        domain.register(DictListAggregate)
        domain.register(FloatListAggregate)
        domain.register(GenericPostgres)
        domain.register(ComplexUser)
        domain.register(Event)
        domain.register(IntegerArrayUser)
        domain.register(IntListAggregate)
        domain.register(Person)
        domain.register(PointListAggregate)
        domain.register(Provider)
        domain.register(StringListAggregate)
        domain.register(User)
        domain.register(ListUser)
        domain.register(IntegerListUser)

        domain.register(ProviderCustomModel)
        domain.init(traverse=False)

        domain.repository_for(ArrayUser)._dao
        domain.repository_for(BytesArrayUser)._dao
        domain.repository_for(DictListAggregate)._dao
        domain.repository_for(FloatListAggregate)._dao
        domain.repository_for(GenericPostgres)._dao
        domain.repository_for(ComplexUser)._dao
        domain.repository_for(Event)._dao
        domain.repository_for(IntegerArrayUser)._dao
        domain.repository_for(IntListAggregate)._dao
        domain.repository_for(Person)._dao
        domain.repository_for(PointListAggregate)._dao
        domain.repository_for(Provider)._dao
        domain.repository_for(StringListAggregate)._dao
        domain.repository_for(User)._dao
        domain.repository_for(ListUser)._dao
        domain.repository_for(IntegerListUser)._dao

    return domain


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    # The tests register these classes in their own domains, so the setup
    # domain closes before they run, and a second one drops the schema.
    domain = _setup_domain()
    with domain.domain_context():
        default_provider = provider_adapter(domain, "default")
        default_provider._metadata.create_all(default_provider._engine)
    domain.close()

    yield

    domain = _setup_domain()
    with domain.domain_context():
        default_provider = provider_adapter(domain, "default")
        default_provider._metadata.drop_all(default_provider._engine)
    domain.close()
