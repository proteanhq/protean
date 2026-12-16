"""Tests for the loader that runs the skill assets in the test process."""

import shutil
import sys

import pytest

from protean.domain import Domain
from tests.dx.support import SKILLS_ROOT, close_added_assets, load_asset
from tests.dx.test_examples import LOADER_ASSETS, write_asset

pytestmark = pytest.mark.no_test_domain

PROJECTION_CASES = SKILLS_ROOT / "projection/assets/projection_field_validation"


def test_loading_an_asset_runs_it_once(tmp_path):
    path = write_asset(tmp_path, "counted")

    module = load_asset(path, tmp_path)

    assert (path.parent / "runs.log").read_text(encoding="utf-8") == "run\n"
    assert [cls.__name__ for cls in module.domain.registry.elements["aggregates"]] == [
        "Thing"
    ]


def test_closing_frees_the_asset_for_the_next_load():
    path = SKILLS_ROOT / "aggregate/assets/aggregate_simple/domain.py"
    before = set(sys.modules)
    first = load_asset(path)

    close_added_assets(before)

    assert first.domain._closed
    assert first.__name__ not in sys.modules
    second = load_asset(path)
    assert second.domain is not first.domain
    assert not second.domain._closed


# The domains each case of the test below bound, in the order the cases ran.
LOADED_DOMAINS: list[Domain] = []


@pytest.mark.parametrize("case", ["first", "second"])
def test_an_asset_loads_in_two_tests_in_a_row(case):
    # The autouse fixture in conftest.py closes the domains after each test, so
    # the case that runs second finds the first case's domain closed.
    assert all(domain._closed for domain in LOADED_DOMAINS)

    module = load_asset(SKILLS_ROOT / "aggregate/assets/aggregate_simple/domain.py")

    LOADED_DOMAINS.extend(
        value for value in vars(module).values() if isinstance(value, Domain)
    )
    assert not module.domain._closed


def test_a_failed_load_leaves_no_module_or_domain(tmp_path):
    path = tmp_path / "skill/assets/broken/domain.py"
    path.parent.mkdir(parents=True)
    shutil.copyfile(LOADER_ASSETS / "broken.py", path)
    before = set(sys.modules)

    with pytest.raises(RuntimeError, match="broken asset") as info:
        load_asset(path, tmp_path)

    assert set(sys.modules) - before == set()
    domain = info.value.args[1]
    assert isinstance(domain, Domain)
    assert domain._closed


@pytest.mark.parametrize(
    ("case", "words"),
    [
        (
            "reference_field",
            ["Projections can only contain basic field types", "Reference"],
        ),
        ("has_one_field", ["Projections can only contain basic field types", "HasOne"]),
        ("missing_identifier", ["needs to have at least one identifier"]),
    ],
)
def test_each_projection_error_case_keeps_its_error(case, words):
    module = load_asset(PROJECTION_CASES / case / "domain.py")

    assert all(word in module.error for word in words), module.error
    assert not module.domain.registry.elements.get("projections")


def test_the_value_object_case_registers_both_projections():
    module = load_asset(PROJECTION_CASES / "value_object_field/domain.py")

    assert sorted(
        cls.__name__ for cls in module.domain.registry.elements["projections"]
    ) == ["OrderView", "UserView"]
