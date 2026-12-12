import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture
def test_domain():
    domain = initialize_domain(
        name="SQLAlchemy Postgres Repository Tests", root_path=__file__
    )

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(
        name="SQLAlchemy Postgres Repository DB Setup", root_path=__file__
    )
    with domain.domain_context():
        from .elements import Alien, ComplexUser, Person, User
        from .test_postgresql_associations import Audit, Comment, Directory, Post
        from .test_postgresql_lifecycle_audit import Ledger
        from .test_postgresql_persistence import Event
        from .test_postgresql_persisting_list_of_value_objects import Customer, Order

        domain.register(Alien)
        domain.register(ComplexUser)
        domain.register(Event)
        domain.register(Person)
        domain.register(User)
        domain.register(Post)
        domain.register(Comment, part_of=Post)
        domain.register(Audit)
        domain.register(Directory)
        domain.register(Ledger)
        domain.register(Order)
        domain.register(Customer, part_of=Order)
        domain.init(traverse=False)

        domain.repository_for(Alien)._dao
        domain.repository_for(ComplexUser)._dao
        domain.repository_for(Event)._dao
        domain.repository_for(Person)._dao
        domain.repository_for(User)._dao
        domain.repository_for(Post)._dao
        domain.repository_for(Comment)._dao
        domain.repository_for(Audit)._dao
        domain.repository_for(Directory)._dao
        domain.repository_for(Ledger)._dao
        domain.repository_for(Customer)._dao
        domain.repository_for(Order)._dao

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
