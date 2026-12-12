import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture(autouse=True)
def test_domain(request):
    if "no_test_domain" in request.keywords:
        yield
        return

    domain = initialize_domain(
        name="SQLAlchemy SQLite Repository Tests", root_path=__file__
    )

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(
        name="SQLAlchemy SQLite Repository DB Setup", root_path=__file__
    )
    with domain.domain_context():
        from .elements import Alien, ComplexUser, Person, User

        domain.register(Person)
        domain.register(Alien)
        domain.register(User)
        domain.register(ComplexUser)
        domain.init(traverse=False)

        domain.repository_for(Person)._dao
        domain.repository_for(Alien)._dao
        domain.repository_for(User)._dao
        domain.repository_for(ComplexUser)._dao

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
