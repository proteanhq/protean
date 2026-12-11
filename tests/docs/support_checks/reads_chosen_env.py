import os


def test_env():
    assert os.environ["PROTEAN_ENV"] == "chosen"
