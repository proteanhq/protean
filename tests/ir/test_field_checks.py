"""The comparison of the checks that two IR entries of one field declare."""

from __future__ import annotations

import pytest

from protean.ir.field_checks import compare_field_checks

pytestmark = pytest.mark.no_test_domain

HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64

STRICTER, LOOSER = True, False


def _compare(old: dict, new: dict, type_name: str = "String") -> list:
    return compare_field_checks(
        {"type": type_name, **old}, {"type": type_name, **new}, compare_validators=True
    )


def _outcomes(old: dict, new: dict, type_name: str = "String") -> list[bool]:
    return [check.tightened for check in _compare(old, new, type_name)]


class TestBounds:
    @pytest.mark.parametrize(
        ("type_name", "lower", "higher"),
        [
            ("Integer", 9, 10),
            ("Float", 9, 9.5),
            ("Decimal", "9.75", "10.5"),
            ("Decimal", "9.75", 10),
            ("Date", "2026-01-31", "2026-02-01"),
            ("Time", "09:30:00", "10:00:00"),
            ("DateTime", "2026-01-01T09:00:00", "2026-01-01T10:00:00"),
            ("DateTime", "2026-01-01T09:00:00+00:00", "2026-01-01T06:00:00-04:00"),
        ],
    )
    def test_a_bound_compares_in_the_type_of_the_field(self, type_name, lower, higher):
        low, high = {"min_value": lower}, {"min_value": higher}
        assert _outcomes(low, high, type_name) == [STRICTER]
        assert _outcomes(high, low, type_name) == [LOOSER]

        low, high = {"max_value": lower}, {"max_value": higher}
        assert _outcomes(low, high, type_name) == [LOOSER]
        assert _outcomes(high, low, type_name) == [STRICTER]

    @pytest.mark.parametrize(
        ("inclusive", "exclusive"),
        [("min_value", "greater_than"), ("max_value", "less_than")],
    )
    def test_an_exclusive_bound_is_stricter_at_the_same_value(
        self, inclusive, exclusive
    ):
        (check,) = _compare({inclusive: 0}, {exclusive: 0}, "Integer")
        assert check.tightened
        assert (check.left, check.right) == ({inclusive: 0}, {exclusive: 0})
        assert check.detail == f"changes {inclusive} 0 to {exclusive} 0"
        assert _outcomes({exclusive: 0}, {inclusive: 0}, "Integer") == [LOOSER]

    @pytest.mark.parametrize(
        ("type_name", "old", "new"),
        [
            ("DateTime", "2026-01-01T09:00:00", "2026-01-01T09:00:00+00:00"),
            ("DateTime", "2026-01-01T09:00:00", "2026-01-01T08:00:00+00:00"),
            ("Date", "soon", "2026-01-01"),
            ("Integer", "5", "1"),
            ("Float", float("nan"), 1.0),
            ("Decimal", "sNaN", "1"),
            ("Decimal", "NaN", "1"),
            ("Decimal", "many", "1"),
        ],
    )
    def test_a_changed_bound_with_no_order_is_stricter(self, type_name, old, new):
        assert _outcomes({"min_value": old}, {"min_value": new}, type_name) == [
            STRICTER
        ]

    def test_equal_bounds_give_no_result(self):
        assert _outcomes({"min_value": "soon"}, {"min_value": "soon"}, "Date") == []
        assert _outcomes({"min_value": "1.0"}, {"min_value": "1.00"}, "Decimal") == []
        # Each IR file gives its own NaN object, and NaN never equals NaN.
        left, right = {"min_value": float("nan")}, {"min_value": float("nan")}
        assert _outcomes(left, right, "Float") == []

    def test_a_removed_bound_that_does_not_parse_is_looser(self):
        assert _outcomes({"min_value": "soon"}, {}, "Date") == [LOOSER]
        assert _outcomes({}, {"min_value": "soon"}, "Date") == [STRICTER]

    def test_the_tighter_of_two_bounds_on_one_side_counts(self):
        """A shared type can give one bound and the field the other."""
        both = {"min_value": 5, "greater_than": 0}
        assert _outcomes(both, {"min_value": 5}, "Integer") == []
        (check,) = _compare(both, {"greater_than": 0}, "Integer")
        assert (check.tightened, check.left) == (LOOSER, {"min_value": 5})

        tied = {"max_value": 9, "less_than": 9}
        assert _outcomes(tied, {"less_than": 9}, "Integer") == []
        (check,) = _compare({"max_value": 9}, tied, "Integer")
        assert (check.tightened, check.right) == (STRICTER, {"less_than": 9})

    def test_the_lower_and_the_upper_bound_compare_apart(self):
        old, new = {"min_value": 1, "max_value": 9}, {"min_value": 2, "max_value": 10}
        assert _outcomes(old, new, "Integer") == [STRICTER, LOOSER]


class TestDetail:
    @pytest.mark.parametrize(
        ("option", "shown"),
        [
            ({"max_length": 50}, "max_length 50"),
            ({"greater_than": 0}, "greater_than 0"),
            ({"pattern": "[a-z]+"}, "pattern '[a-z]+'"),
            ({"choices": ["a"]}, "choices ['a']"),
        ],
    )
    def test_an_added_and_a_removed_option_name_the_value(self, option, shown):
        (added,), (removed,) = _compare({}, option), _compare(option, {})
        assert (added.detail, removed.detail) == (f"adds {shown}", f"removes {shown}")
        assert (added.left, added.right) == (None, option)
        assert (removed.left, removed.right) == (option, None)

    def test_an_added_and_a_removed_validator_name_the_arguments(self):
        entry = {"name": "v", "args": {"n": 1}}
        having = {"validators": [entry]}
        (added,), (removed,) = _compare({}, having), _compare(having, {})
        assert added.detail == "adds validator 'v' with args {'n': 1}"
        assert removed.detail == "removes validator 'v' with args {'n': 1}"
        assert (removed.left, removed.right) == (entry, None)


class TestChoices:
    def test_the_order_does_not_matter(self):
        assert _outcomes({"choices": ["a", "b"]}, {"choices": ["b", "a"]}) == []

    def test_a_loss_beside_a_gain_is_one_stricter_result(self):
        assert _outcomes({"choices": ["a", "b"]}, {"choices": ["b", "c"]}) == [STRICTER]

    def test_true_and_1_are_two_values(self):
        assert _outcomes({"choices": [True, 1]}, {"choices": [1]}, "Integer") == [
            STRICTER
        ]

    def test_decimal_choices_compare_by_value(self):
        old, new = {"choices": ["1.0", "NaN"]}, {"choices": ["1.00", "NaN"]}
        assert _outcomes(old, new, "Decimal") == []
        assert _outcomes(old, {"choices": ["1.00", "many"]}, "Decimal") == [STRICTER]


class TestUnique:
    def test_the_message_names_both_values(self):
        (check,) = _compare({}, {"unique": True})
        assert check.detail == "changes unique from False to True"
        assert (check.left, check.right) == (None, {"unique": True})

    def test_an_identifier_is_already_unique(self):
        identifier, unique = {"identifier": True}, {"unique": True}
        assert _outcomes(identifier, unique) == []
        assert _outcomes(unique, identifier) == []

    def test_a_plain_field_that_becomes_an_identifier_gains_uniqueness(self):
        identifier = {"identifier": True}
        (gained,), (lost,) = _compare({}, identifier), _compare(identifier, {})
        assert (gained.tightened, gained.left, gained.right) == (
            STRICTER,
            None,
            identifier,
        )
        assert gained.detail == (
            "changes unique from False to True because it is now an identifier"
        )
        assert (lost.tightened, lost.left, lost.right) == (LOOSER, identifier, None)
        assert lost.detail == (
            "changes unique from True to False because it is no longer an identifier"
        )


def test_other_keys_give_no_result():
    old = {"required": True, "precision": 5, "scale": 2}
    assert _outcomes(old, {"nullable": True}, "Decimal") == []


class TestValidators:
    def test_an_absent_args_equals_an_empty_one(self):
        old = {"validators": [{"name": "v", "hash": HASH_A}]}
        new = {"validators": [{"name": "v", "hash": HASH_A, "args": {}}]}
        assert _compare(old, new) == []

    def test_true_and_1_are_two_arguments(self):
        old = {"validators": [{"name": "v", "args": {"strict": True}}]}
        new = {"validators": [{"name": "v", "args": {"strict": 1}}]}
        assert _outcomes(old, new) == [STRICTER]

    def test_reordered_entries_match_when_one_side_has_no_hash(self):
        a, b = ({"name": "v", "args": {"regex": text}} for text in "ab")
        old = {"validators": [a, b]}
        new = {"validators": [{**b, "hash": HASH_B}, {**a, "hash": HASH_A}]}
        assert _compare(old, new) == []
        assert _compare(new, old) == []

    def test_an_exact_match_wins_over_an_earlier_entry_with_no_hash(self):
        """The entry with no hash would otherwise take the exact match of ``HASH_A``."""
        bare = {"name": "v"}
        old = {"validators": [bare, {"name": "v", "hash": HASH_A}]}
        new = {"validators": [{"name": "v", "hash": h} for h in (HASH_A, HASH_B)]}
        assert _compare(old, new) == []

    def test_entries_with_one_name_pair_in_declared_order(self):
        def entries(*args: str) -> dict:
            return {"validators": [{"name": "v", "args": {"regex": a}} for a in args]}

        checks = _compare(entries("a", "b"), entries("c", "d", "e"))
        assert [(c.left, c.right["args"]["regex"]) for c in checks] == [
            ({"name": "v", "args": {"regex": "a"}}, "c"),
            ({"name": "v", "args": {"regex": "b"}}, "d"),
            (None, "e"),
        ]

    def test_a_changed_hash_and_changed_args_give_one_result(self):
        old = {"validators": [{"name": "v", "hash": HASH_A, "args": {"n": 1}}]}
        new = {"validators": [{"name": "v", "hash": HASH_B, "args": {"n": 2}}]}
        (check,) = _compare(old, new)
        assert check.detail == (
            "changes validator 'v': args from {'n': 1} to {'n': 2} and source hash "
            "from sha256:aaaaaaaaaaaa to sha256:bbbbbbbbbbbb"
        )

    def test_validators_can_be_left_out(self):
        old, new = {"type": "String"}, {"type": "String", "validators": [{"name": "v"}]}
        assert compare_field_checks(old, new, compare_validators=False) == []
