"""The home page sample repeats the aggregate, event, command and handler of ``examples/reference_app/blog.py``."""

import re

import pytest

from tests.docs.support import DOCS_SRC, REPO_ROOT

_BLOG = REPO_ROOT / "examples" / "reference_app" / "blog.py"
_HOME = DOCS_SRC / "index" / "001" / "domain.py"
# The home page numbers its code annotations with ``# (N)!`` comments.
_ANNOTATION = re.compile(r"  # \(\d+\)!$", re.MULTILINE)


def _region(text: str, name: str) -> str:
    match = re.search(
        rf"# --8<-- \[start:{name}\]\n(.*?)# --8<-- \[end:{name}\]", text, re.DOTALL
    )
    assert match, f"blog.py has no {name!r} region"
    return match.group(1).strip()


@pytest.mark.parametrize("region", ["aggregate", "event", "command"])
def test_the_home_sample_holds_the_blog_region(region: str):
    home = _ANNOTATION.sub("", _HOME.read_text(encoding="utf-8"))

    assert _region(_BLOG.read_text(encoding="utf-8"), region) in home


def test_the_home_sample_imports_elements_from_protean():
    imports = re.findall(
        r"^from (\S+) import", _HOME.read_text(encoding="utf-8"), re.MULTILINE
    )

    assert imports
    assert sorted(set(imports) - {"protean", "protean.fields"}) == []
