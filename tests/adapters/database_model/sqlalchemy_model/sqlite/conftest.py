import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture(autouse=True)
def test_domain():
    domain = initialize_domain(name="SQLAlchemy Model Tests", root_path=__file__)

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(name="SQLAlchemy Model DB Setup", root_path=__file__)
    with domain.domain_context():
        from .elements import ComplexUser, Person, Provider, ProviderCustomModel, User
        from .test_array_datatype import ArrayUser, IntegerArrayUser
        from .test_json_datatype import Event

        domain.register(ArrayUser)
        domain.register(ComplexUser)
        domain.register(Event)
        domain.register(IntegerArrayUser)
        domain.register(Person)
        domain.register(Provider)
        domain.register(User)
        domain.register_database_model(
            ProviderCustomModel, part_of=Provider, schema_name="adults"
        )
        domain.init(traverse=False)

        domain.repository_for(ArrayUser)._dao
        domain.repository_for(ComplexUser)._dao
        domain.repository_for(Event)._dao
        domain.repository_for(IntegerArrayUser)._dao
        domain.repository_for(Person)._dao
        domain.repository_for(Provider)._dao
        domain.repository_for(User)._dao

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
