import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture
def test_domain():
    domain = initialize_domain(name="Elasticsearch Model Tests", root_path=__file__)

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(name="Elasticsearch Model DB Setup", root_path=__file__)
    with domain.domain_context():
        from .elements import (
            Alien,
            ComplexUser,
            Person,
            Provider,
            ProviderCustomModel,
            User,
        )

        domain.register(Person)
        domain.register(Alien)
        domain.register(User)
        domain.register(ComplexUser)
        domain.register(Provider)
        domain.register_database_model(
            ProviderCustomModel, part_of=Provider, schema_name="providers"
        )
        domain.init(traverse=False)

    return domain


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    # The tests register these classes in their own domains, so the setup
    # domain closes before they run, and a second one drops the schema.
    domain = _setup_domain()
    with domain.domain_context():
        provider_adapter(domain, "default").create_schema()
    domain.close()

    yield

    domain = _setup_domain()
    with domain.domain_context():
        provider_adapter(domain, "default").drop_schema()
    domain.close()
