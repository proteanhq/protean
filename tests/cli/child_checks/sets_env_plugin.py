"""Set ``PROTEAN_ENV`` in the hook, and with the ordering, that pytest-env uses."""

import os

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests():
    os.environ["PROTEAN_ENV"] = "memory"
