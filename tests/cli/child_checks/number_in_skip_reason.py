import pytest


def test_ok():
    assert True


@pytest.mark.skip(reason="0 passed on this platform")
def test_skipped():
    pass
