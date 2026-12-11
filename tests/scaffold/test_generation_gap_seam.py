"""The generation-gap seam works against the real element model (ADR-0035).

The re-run tests exercise the seam's rule through the local ``_apply`` helper.
``add`` still only previews; the applier that honors ``ownership`` on disk arrives
in a later issue (ADR-0035). ``_apply`` models exactly the rule that applier will
follow, so these tests fix the contract the applier has to meet.

``project_checks/test_generation_gap.py`` exercises the aggregate. It runs with
pytest in a child interpreter inside the project, the way a user's project runs it.
The test process has already imported modules, and those would mix with the
project's module discovery and registration.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from protean.scaffold import (
    OWNERSHIP_HAND_OWNED,
    ChangePlan,
    CreateFileOperation,
    plan_add_slice,
)
from tests.support.project_tests import passed_count, run_tests_in

pytestmark = pytest.mark.no_test_domain

_CHECKS = Path(__file__).parent / "project_checks"

_HAND_EDITED_AGGREGATE = (_CHECKS / "order_aggregate.py").read_text(encoding="utf-8")
SENTINEL = "developer-owned-marker-4c1f"


def _scaffold_project(root: Path) -> Path:
    package = root / "src" / "myproj"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "domain.py").write_text(
        "from protean.domain import Domain\n\nmyproj = Domain(name='myproj')\n",
        encoding="utf-8",
    )
    return root


def _apply(plan: ChangePlan, root: Path) -> None:
    """Write *plan* under *root* by the re-run rule the future applier will follow (ADR-0035)."""
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        target = root / op.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and op.ownership == OWNERSHIP_HAND_OWNED:
            continue
        target.write_text(op.content, encoding="utf-8")


def _run_checks(project: Path) -> None:
    (project / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    result = run_tests_in(project, [_CHECKS / "test_generation_gap.py"])

    assert result.returncode == 0, (
        f"the seam did not compose into a working aggregate:\n"
        f"{result.stdout}\n{result.stderr}"
    )
    assert passed_count(result) == 5, result.stdout


def test_base_and_subclass_compose_into_a_valid_aggregate(tmp_path):
    project = _scaffold_project(tmp_path / "proj")

    plan = plan_add_slice(str(project), "aggregate", "Order")
    _apply(plan, project)
    # This write stands in for the developer's edit of the hand-owned subclass.
    (project / "src/myproj/order/aggregate.py").write_text(
        _HAND_EDITED_AGGREGATE, encoding="utf-8"
    )

    _run_checks(project)


def test_rerun_refreshes_the_base_and_preserves_the_hand_owned_subclass(tmp_path):
    project = _scaffold_project(tmp_path / "proj")
    base_path = project / "src/myproj/order/aggregate_base.py"
    aggregate_path = project / "src/myproj/order/aggregate.py"

    first_plan = plan_add_slice(str(project), "aggregate", "Order")
    _apply(first_plan, project)
    aggregate_path.write_text(_HAND_EDITED_AGGREGATE, encoding="utf-8")

    generated_base = base_path.read_text(encoding="utf-8")
    # The stale content stands in for a generated base that drifted since the first
    # run.
    base_path.write_text("# stale, must be refreshed\n", encoding="utf-8")

    second_plan = plan_add_slice(str(project), "aggregate", "Order")
    _apply(second_plan, project)

    refreshed_base = base_path.read_text(encoding="utf-8")
    assert refreshed_base == generated_base
    assert "stale, must be refreshed" not in refreshed_base

    preserved = aggregate_path.read_text(encoding="utf-8")
    assert preserved == _HAND_EDITED_AGGREGATE
    assert SENTINEL in preserved
    assert "name_must_not_be_blank" in preserved

    _run_checks(project)
