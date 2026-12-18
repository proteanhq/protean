"""``to_dict()`` writes a set as a list ordered by each item's canonical JSON text."""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from protean import Aggregate, ValueObject
from protean.fields import field


class Money(ValueObject):
    amount: int
    currency: str


class Ledger(Aggregate):
    readings: set[float | None] = field(default_factory=set)
    # ``field()`` declares no value object yet, so this one is a bare annotation.
    balances: set[Money] | None = None
    tags: set[str] = field(default_factory=set)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Money)
    test_domain.register(Ledger)
    test_domain.init(traverse=False)


class TestSetOrder:
    def test_numbers_and_none_sort_by_canonical_text(self):
        ledger = Ledger(readings={None, 10.0, 9.0, 2.5})
        assert ledger.to_dict()["readings"] == [10.0, 2.5, 9.0, None]

    def test_value_objects_sort_by_canonical_object_text(self):
        # The canonical texts start {"amount":10 and {"amount":9, and "1"
        # sorts before "9".
        ledger = Ledger(
            balances={
                Money(amount=9, currency="EUR"),
                Money(amount=10, currency="USD"),
            }
        )
        assert ledger.to_dict()["balances"] == [
            {"amount": 10, "currency": "USD"},
            {"amount": 9, "currency": "EUR"},
        ]

    def test_empty_set_writes_empty_list(self):
        assert Ledger().to_dict()["tags"] == []

    def test_to_dict_output_rebuilds_the_set(self):
        ledger = Ledger(readings={None, 2.5}, tags={"b", "a"})
        rebuilt = Ledger(**json.loads(json.dumps(ledger.to_dict())))
        assert (rebuilt.readings, rebuilt.tags) == ({None, 2.5}, {"a", "b"})


_SEEDED_SCRIPT = textwrap.dedent(
    """
    import json

    from protean import Aggregate, Domain
    from protean.fields import field

    domain = Domain(name="Seeded")


    @domain.aggregate
    class Tagged(Aggregate):
        tags: set[str] = field(default_factory=set)


    domain.init(traverse=False)
    with domain.domain_context():
        tags = {f"tag-{n}" for n in range(20)}
        print(json.dumps([list(tags), Tagged(tags=tags).to_dict()["tags"]]))
    """
)


def _run_with_hash_seed(seed: str) -> tuple[list[str], list[str]]:
    result = subprocess.run(
        [sys.executable, "-c", _SEEDED_SCRIPT],
        env={**os.environ, "PYTHONHASHSEED": seed},
        capture_output=True,
        text=True,
        check=True,
    )
    iteration_order, written = json.loads(result.stdout.strip().splitlines()[-1])
    return iteration_order, written


def test_set_order_is_the_same_under_different_hash_seeds():
    first_iteration, first_written = _run_with_hash_seed("1")
    second_iteration, second_written = _run_with_hash_seed("2")

    # The two seeds iterate the set in different orders, so equal output
    # comes from the sort.
    assert first_iteration != second_iteration
    assert len(first_written) == 20
    assert first_written == second_written == sorted(first_written)
