import warnings

import pytest

from protean import utils

KEPT = {
    "Clock",
    "DomainObjects",
    "IdentityStrategy",
    "IdentityType",
    "Processing",
    "SystemClock",
    "get_version",
}

# Removed in 0.19.0. Each name maps to the underscore implementation that stays.
REMOVED = {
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
    # A star import follows ``__all__``, so it pulls in no internal name and
    # raises no warning.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        exported = _star_import()
    assert exported == set(utils.__all__)


@pytest.mark.parametrize("name", sorted(REMOVED))
def test_removed_plumbing_is_not_an_attribute(name):
    with pytest.raises(AttributeError):
        getattr(utils, name)


@pytest.mark.parametrize("name", sorted(REMOVED))
def test_from_import_of_removed_name_fails(name):
    with pytest.raises(ImportError):
        exec(f"from protean.utils import {name}", {})


@pytest.mark.parametrize("name", sorted(KEPT))
def test_kept_names_do_not_warn(name):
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
        for impl in REMOVED.values():
            assert impl is not None
