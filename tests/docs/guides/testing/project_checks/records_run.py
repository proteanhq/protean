"""A ``conftest.py`` that records the environment and the tests of a pytest run."""

import json
import os
from pathlib import Path


def pytest_collection_finish(session):
    Path("run.json").write_text(
        json.dumps([os.environ["PROTEAN_ENV"], [i.nodeid for i in session.items]])
    )
