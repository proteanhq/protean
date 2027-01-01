"""A ``conftest.py`` that records the environment and the tests of a pytest run."""

import json
import os
from pathlib import Path

RECORDED = ("PROTEAN_ENV", "TEST_DB", "DATABASE_URL")


def pytest_collection_finish(session):
    run = {name: os.environ.get(name) for name in RECORDED}
    run["tests"] = [item.nodeid for item in session.items]
    Path("run.json").write_text(json.dumps(run))
