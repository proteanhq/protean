import pytest

from protean.domain import Domain
from tests.shared import provider_adapter


def _sqlite_domain(name, database_uri):
    domain = Domain(name=name, root_path=__file__)
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": database_uri,
    }
    domain._initialize()
    return domain


@pytest.fixture(scope="module")
def database_uri(tmp_path_factory):
    return f"sqlite:///{tmp_path_factory.mktemp('sqlite') / 'test.db'}"


@pytest.fixture(autouse=True)
def test_domain(request, database_uri):
    if "no_test_domain" in request.keywords:
        yield
        return

    domain = _sqlite_domain("SQLAlchemy SQLite Repository Tests", database_uri)

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain(database_uri):
    domain = _sqlite_domain("SQLAlchemy SQLite Repository DB Setup", database_uri)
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
def setup_db(database_uri):
    # The tests register these classes in their own domains, so the setup
    # domain closes before they run.
    domain = _setup_domain(database_uri)
    with domain.domain_context():
        default_provider = provider_adapter(domain, "default")
        default_provider._metadata.create_all(default_provider._engine)
    domain.close()
