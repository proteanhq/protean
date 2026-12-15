"""The conftest of a custom ``--test-dir`` suite written for the old database options.

A test copies it into a temporary folder as ``conftest.py``.
"""


def pytest_addoption(parser):
    parser.addoption("--db", default=None)


def pytest_configure(config):
    config.addinivalue_line("markers", "basic_storage: storage")
