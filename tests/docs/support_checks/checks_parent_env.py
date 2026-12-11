import os
import warnings


def test_env():
    warnings.warn("harmless", stacklevel=1)
    assert "PYTEST_ADDOPTS" not in os.environ
    assert os.environ.get("PROTEAN_ENV") != "docs-parent"
