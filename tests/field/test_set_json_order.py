"""``to_dict()`` writes a set as a list ordered by each item's canonical JSON text."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from protean import Aggregate, ValueObject
from protean.fields import field


class Money(ValueObject):
    amount: int
    currency: str


class Reading(ValueObject):
    # Declared out of key order, so the canonical text sorts the keys.
    z: int
    a: int


class Ledger(Aggregate):
    readings: set[float | None] = field(default_factory=set)
    # ``field()`` declares no value object yet, so this one is a bare annotation.
    balances: set[Money] | None = None
    tags: set[str] = field(default_factory=set)
    samples: set[Reading] | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Money)
    test_domain.register(Reading)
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

    @pytest.mark.parametrize(
        ("tags", "written"),
        [
            # The texts are "a" and "a!" with their quotes, and ``!`` sorts
            # before the closing quote.
            pytest.param({"a", "a!"}, ["a!", "a"], id="quote-after-prefix"),
            # The escaped quote starts with a backslash, which sorts after ``#``.
            pytest.param({'a"', "a#"}, ["a#", 'a"'], id="escaped-quote"),
            # The text keeps the character, and does not write ``\u00e9``.
            pytest.param({"\u00e9", "z"}, ["z", "\u00e9"], id="non-ascii"),
        ],
    )
    def test_strings_sort_by_canonical_text(self, tags, written):
        assert Ledger(tags=tags).to_dict()["tags"] == written

    def test_numbers_sort_by_ecmascript_number_text(self):
        # ``1e-06`` writes ``0.000001``, which sorts before ``0.5``.
        assert Ledger(readings={0.5, 1e-06}).to_dict()["readings"] == [1e-06, 0.5]

    def test_value_object_keys_sort_before_the_objects_compare(self):
        ledger = Ledger(samples={Reading(z=1, a=2), Reading(z=2, a=1)})
        assert ledger.to_dict()["samples"] == [{"z": 2, "a": 1}, {"z": 1, "a": 2}]

    @pytest.mark.parametrize("number", [float("nan"), float("inf")])
    def test_nan_or_infinity_in_a_set_raises_on_to_dict(self, number):
        ledger = Ledger(readings={number, 1.0})
        with pytest.raises(ValueError, match="Canonical JSON cannot write"):
            ledger.to_dict()

    def test_empty_set_writes_empty_list(self):
        assert Ledger().to_dict()["tags"] == []

    def test_to_dict_output_rebuilds_the_set(self):
        ledger = Ledger(readings={None, 2.5}, tags={"b", "a"})
        rebuilt = Ledger(**json.loads(json.dumps(ledger.to_dict())))
        assert (rebuilt.readings, rebuilt.tags) == ({None, 2.5}, {"a", "b"})


def _run_with_hash_seed(seed: str) -> tuple[list[str], list[str]]:
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("set_json_order_seed.py"))],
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
