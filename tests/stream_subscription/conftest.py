import pytest

from tests.shared import initialize_domain


@pytest.fixture(autouse=True)
def test_domain():
    """Load the domain from the ``domain.toml`` beside this file."""
    domain = initialize_domain(name="Stream Subscription Tests", root_path=__file__)
    domain.init(traverse=False)

    with domain.domain_context():
        yield domain

    domain.close()
