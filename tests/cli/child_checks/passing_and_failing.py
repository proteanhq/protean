import pytest


def test_ok():
    assert True


def test_bad():
    pytest.fail("the check fails")
