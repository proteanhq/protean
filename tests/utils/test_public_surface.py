import warnings

import pytest

from protean import utils
from protean._deprecation import RemovedInProtean019Warning

KEPT = {
    "Clock",
    "DomainObjects",
    "IdentityStrategy",
    "IdentityType",
    "Processing",
    "SystemClock",
    "get_version",
}

DEPRECATED = {
    "derive_element_class": utils._derive_element_class,
    "generate_identity": utils._generate_identity,
    "fully_qualified_name": utils._fully_qualified_name,
    "convert_str_values_to_list": utils._convert_str_values_to_list,
    "TypeMatcher": utils._TypeMatcher,
    "utcnow_func": utils._utcnow_func,
}


def _star_import():
    namespace: dict[str, object] = {}
    exec("from protean.utils import *", namespace)
    return {name for name in namespace if not name.startswith("__")}


def test_all_is_the_trimmed_surface():
    assert set(utils.__all__) == KEPT


def test_star_import_matches_all():
    # A star import follows ``__all__``, so it pulls in no deprecated name and
    # raises no deprecation warning.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        exported = _star_import()
    assert exported == set(utils.__all__)


@pytest.mark.parametrize("name, impl", sorted(DEPRECATED.items()))
def test_deprecated_plumbing_warns_and_delegates(name, impl):
    with pytest.warns(RemovedInProtean019Warning) as record:
        obj = getattr(utils, name)

    assert obj is impl
    # The code builds the message from ``name``, so a check for ``name`` alone
    # would always pass.
    assert str(record[0].message) == (
        f"`protean.utils.{name}` is deprecated. "
        f"It is internal plumbing with no public replacement. "
        f"Will be removed in v0.19.0."
    )
    # A wrong ``stacklevel`` on the module-level ``__getattr__`` (PEP 562) would
    # attribute the warning to ``utils/__init__.py`` or ``_deprecation.py``.
    assert record[0].filename == __file__


@pytest.mark.parametrize("name, impl", sorted(DEPRECATED.items()))
def test_from_import_of_deprecated_name_warns(name, impl):
    # A ``from`` import also goes through the module ``__getattr__``.
    namespace: dict[str, object] = {}
    with pytest.warns(RemovedInProtean019Warning):
        exec(f"from protean.utils import {name}", namespace)
    assert namespace[name] is impl


@pytest.mark.parametrize("name", sorted(KEPT))
def test_kept_names_do_not_warn(name):
    # Kept names are module globals, so access to them never reaches
    # ``__getattr__``.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert getattr(utils, name) is not None


def test_unknown_attribute_raises_attribute_error():
    with pytest.raises(AttributeError):
        _ = utils.this_name_does_not_exist


def test_underscore_implementations_do_not_warn():
    # Framework code imports the underscore names, so they must resolve as
    # module globals with no warning.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for impl in DEPRECATED.values():
            assert impl is not None
