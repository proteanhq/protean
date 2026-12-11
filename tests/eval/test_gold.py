"""Each gold fixture runs the scaffold commands in a subprocess, so it is module-scoped.

The gold comes from ``protean add``. Its IR must therefore score 1.0 against
itself.
"""

from __future__ import annotations

import pytest

from tests.eval.discovery import discover_import_package
from tests.eval.gold import GoldProject, _run_protean, build_gold
from tests.eval.scoring import _context_map, score, score_boundary
from tests.eval.spec import read_spec
from tests.eval.tools import run_verify

pytestmark = pytest.mark.no_test_domain


def test_run_protean_raises_with_the_stderr_tail_on_a_nonzero_exit() -> None:
    with pytest.raises(RuntimeError, match="failed"):
        _run_protean(["definitely-not-a-protean-subcommand"])


@pytest.fixture(scope="module")
def gold(tmp_path_factory: pytest.TempPathFactory) -> GoldProject:
    dest = tmp_path_factory.mktemp("gold")
    return build_gold(read_spec("place_order"), dest)


def test_gold_project_lands_under_the_dest(gold: GoldProject) -> None:
    assert gold.root.is_dir()
    assert (gold.root / "src" / "place_order" / "domain.py").is_file()


def test_gold_ir_carries_the_scored_elements(gold: GoldProject) -> None:
    """The 1.0 in ``test_gold_self_scores_one`` depends on this non-empty gold IR."""
    result = score(gold.ir, gold.ir)
    # The Order aggregate, its id and name fields, and the scaffold's CreateOrder
    # command, OrderCreated event and OrderCommandHandler. A gold that regains the
    # example slice scores more elements and fails here.
    assert result.expected == 6
    assert ("aggregate", "Order") in result.recovered
    assert ("command", "CreateOrder") in result.recovered
    assert ("event", "OrderCreated") in result.recovered
    assert ("handler", "OrderCommandHandler") in result.recovered


def test_gold_self_scores_one(gold: GoldProject) -> None:
    result = score(gold.ir, gold.ir)
    assert result.score == 1.0
    assert result.missing == ()


def test_gold_verifies_green(gold: GoldProject) -> None:
    assert run_verify(gold.root)["ok"] is True


def test_place_order_gold_self_scores_placement_and_context(
    gold: GoldProject,
) -> None:
    result = score_boundary(gold.ir, gold.ir)
    assert result.placement == 1.0
    assert result.placement_expected >= 1
    assert ("command", "CreateOrder") in result.placed
    assert result.context == 1.0
    assert result.context_expected == 1


@pytest.fixture(scope="module")
def two_aggregate_gold(tmp_path_factory: pytest.TempPathFactory) -> GoldProject:
    dest = tmp_path_factory.mktemp("gold_two_aggregate")
    return build_gold(read_spec("order_and_customer"), dest)


@pytest.fixture(scope="module")
def two_context_gold(tmp_path_factory: pytest.TempPathFactory) -> GoldProject:
    dest = tmp_path_factory.mktemp("gold_two_context")
    return build_gold(read_spec("order_and_payment"), dest)


def test_two_aggregate_gold_self_scores_placement(
    two_aggregate_gold: GoldProject,
) -> None:
    result = score_boundary(two_aggregate_gold.ir, two_aggregate_gold.ir)
    assert result.placement == 1.0
    assert result.misplaced == ()
    # Each of the two aggregates places a create command, a created event and a
    # command handler.
    assert result.placement_expected == 6
    assert ("command", "CreateOrder") in result.placed
    assert ("command", "CreateCustomer") in result.placed
    # The spec lists its aggregates with no contexts, so the scorer reads no
    # context expectation from the gold's two slice modules.
    assert read_spec("order_and_customer").contexts == ()


def test_two_aggregate_gold_verifies_green(
    two_aggregate_gold: GoldProject,
) -> None:
    assert run_verify(two_aggregate_gold.root)["ok"] is True


def test_two_context_gold_self_scores_context(
    two_context_gold: GoldProject,
) -> None:
    spec = read_spec("order_and_payment")
    assert spec.contexts == (("order", ("Order",)), ("payment", ("Payment",)))
    # A gold with both aggregates in one context module also scores context 1.0
    # against itself. This check fails when a scaffold layout change merges the
    # two segments.
    package = discover_import_package(two_context_gold.root)
    assert package == "order_and_payment"
    assert len(set().union(*_context_map(two_context_gold.ir, package).values())) == 2
    result = score_boundary(
        two_context_gold.ir,
        two_context_gold.ir,
        contexts=spec.contexts,
        package=package,
    )
    assert result.context == 1.0
    assert result.context_expected == 2
    assert set(result.contexts_matched) == {"Order", "Payment"}
    assert result.placement == 1.0


def test_two_context_gold_verifies_green(
    two_context_gold: GoldProject,
) -> None:
    assert run_verify(two_context_gold.root)["ok"] is True
