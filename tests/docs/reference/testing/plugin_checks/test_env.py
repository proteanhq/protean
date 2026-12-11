import os


def test_env():
    assert os.environ["PROTEAN_ENV"] == os.environ["EXPECTED_PROTEAN_ENV"]
