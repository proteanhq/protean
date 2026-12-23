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
    complete = re.compile(
        r"\*\*What raises it:\*\* \S.*\*\*What to do:\*\* \S", flags=re.DOTALL
    )

    assert [n for n, body in _sections().items() if not complete.search(body)] == []


def test_protean_raises_none_of_the_exceptions_the_page_leaves_to_the_application():
    left_to_application = {
        name
        for name, body in _sections().items()
        if "Protean does not raise it" in " ".join(body.split())
    }
    # The sample applications in `dx/pack` raise these as application code.
    sources = [
        path.read_text(encoding="utf-8")
        for path in (REPO_ROOT / "src" / "protean").rglob("*.py")
        if "pack" not in path.parts
    ]

    assert left_to_application == {"InvalidStateError", "SendError"}
    for name in left_to_application:
        assert not any(re.search(rf"raise {name}\b", source) for source in sources)


def test_every_exception_but_the_warning_subclasses_protean_exception():
    outside = [
        name
        for name in protean.exceptions.__all__
        if not issubclass(
            getattr(protean.exceptions, name), protean.exceptions.ProteanException
        )
    ]

    assert outside == ["ProteanDeprecationWarning"]
