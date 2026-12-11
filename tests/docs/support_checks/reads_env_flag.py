import os


def test_env():
    assert os.environ["DOCS_EXAMPLE_FLAG"] == "on"
