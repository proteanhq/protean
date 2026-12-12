import pytest

from tests.shared import initialize_domain, provider_adapter


@pytest.fixture
def test_domain():
    domain = initialize_domain(
        name="SQLAlchemy MSSQL Repository Tests", root_path=__file__
    )

    with domain.domain_context():
        yield domain

    domain.close()


def _setup_domain():
    domain = initialize_domain(
        name="SQLAlchemy MSSQL Repository DB Setup", root_path=__file__
    )
    with domain.domain_context():
        from .elements import MssqlTestEntity, MssqlTimestampedEntity

        domain.register(MssqlTestEntity)
        domain.register(MssqlTimestampedEntity)
        domain.init(traverse=False)

        domain.repository_for(MssqlTestEntity)._dao
        domain.repository_for(MssqlTimestampedEntity)._dao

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
