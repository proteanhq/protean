import pytest

from protean import Domain

domain = Domain()


@pytest.mark.parametrize("n", [1, 2])
def test_param(n):
    assert n


class TestB:
    def __init__(self):
        pass

    def test_b(self):
        assert True
