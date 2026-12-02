"""The projector lookup snippets catch ``ObjectNotFoundError``, the one exception ``repo.get()`` raises for a missing record.

``protean.core.repository`` defines ``get()``. A bare ``except Exception`` also
swallows connection errors and validation failures that should propagate.
``protean`` has no ``NotFoundError`` class. Importing it raises ``ImportError``.
A bare reference to it raises ``NameError`` on the first miss.
``tests/dx/test_plugin.py`` checks only that the render matches the pack. That
test stays green when a pack edit brings back a wrong exception and
``build-plugin`` runs again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from protean import dx
from protean.dx.pack import REFERENCES_DIR as REFERENCES_DIRNAME

# The tests read package data and never touch a Domain, so they skip the autouse
# test_domain fixture and its setup cost.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
REFERENCES_DIR = PACK_ROOT / dx.SKILLS_DIR / "projector" / REFERENCES_DIRNAME

WRONG_EXCEPTIONS = ("except Exception:", "except NotFoundError:")
IMPORT_LINE = "from protean.exceptions import ObjectNotFoundError"


def _assert_snippet_catches_only_object_not_found_error(filename: str) -> None:
    text = (REFERENCES_DIR / filename).read_text()

    for wrong in WRONG_EXCEPTIONS:
        assert wrong not in text, (
            f"{filename} must not catch a lookup miss with {wrong!r}; "
            "repo.get() raises ObjectNotFoundError, and this snippet is the "
            "one users copy for handling a missing projection record"
        )
    assert "except ObjectNotFoundError:" in text, (
        f"{filename} must catch ObjectNotFoundError around the lookup that may miss"
    )
    assert IMPORT_LINE in text, (
        f"{filename} must import ObjectNotFoundError from protean.exceptions "
        "so the snippet is copy-paste runnable"
    )


def test_error_handling_snippet_catches_only_object_not_found_error():
    _assert_snippet_catches_only_object_not_found_error("error-handling.md")


def test_cross_aggregate_snippet_catches_only_object_not_found_error():
    _assert_snippet_catches_only_object_not_found_error("cross-aggregate.md")
