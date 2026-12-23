"""The exceptions page has one complete section for each public exception."""

import re

import pytest

import protean.exceptions
from tests.docs.support import REPO_ROOT

pytestmark = pytest.mark.no_test_domain

PAGE = REPO_ROOT / "docs" / "reference" / "exceptions.md"


def _sections() -> dict[str, str]:
    parts = re.split(
        r"^### `(\w+)`$", PAGE.read_text(encoding="utf-8"), flags=re.MULTILINE
    )
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_the_page_lists_every_public_exception():
    assert sorted(_sections()) == sorted(protean.exceptions.__all__)


def test_each_section_says_what_raises_it_and_what_to_do():
    incomplete = [
        name
        for name, body in _sections().items()
        if "**What raises it:**" not in body or "**What to do:**" not in body
    ]

    assert incomplete == []


def test_every_exception_but_the_warning_subclasses_protean_exception():
    outside = [
        name
        for name in protean.exceptions.__all__
        if not issubclass(
            getattr(protean.exceptions, name), protean.exceptions.ProteanException
        )
    ]

    assert outside == ["ProteanDeprecationWarning"]
