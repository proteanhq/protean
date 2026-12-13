import pytest

from protean import Domain


@pytest.fixture
def test_domain():
    return Domain(name="Test")
