import pytest


@pytest.fixture
def domain():
    from shop import d

    d.config["databases"]["default"] = {"provider": "memory"}
    return d
