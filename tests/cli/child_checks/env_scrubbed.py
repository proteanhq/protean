import os


def test_env_scrubbed():
    assert "VIRTUAL_ENV" not in os.environ
    assert "PROTEAN_DEBUG" not in os.environ
    assert os.environ.get("PROTEAN_ENV") == "memory"
