from datetime import date, datetime

from protean.adapters.database.memory import _ReverseCompare


class TestReverseCompareInitialization:
    def test_initialization_with_integer(self):
        rc = _ReverseCompare(5)
        assert rc.value == 5

    def test_initialization_with_string(self):
        rc = _ReverseCompare("hello")
        assert rc.value == "hello"

    def test_initialization_with_float(self):
        rc = _ReverseCompare(3.14)
        assert rc.value == 3.14

    def test_initialization_with_datetime(self):
        dt = datetime(2023, 1, 1, 12, 0, 0)
        rc = _ReverseCompare(dt)
        assert rc.value == dt

    def test_initialization_with_date(self):
        d = date(2023, 1, 1)
        rc = _ReverseCompare(d)
        assert rc.value == d

    def test_initialization_with_none(self):
        rc = _ReverseCompare(None)
        assert rc.value is None


class TestReverseCompareBetweenReverseCompareInstances:
    def test_less_than_with_reverse_instances(self):
        rc1 = _ReverseCompare(3)
        rc2 = _ReverseCompare(5)
        assert not (rc1 < rc2)
        assert rc2 < rc1

    def test_less_than_equal_with_reverse_instances(self):
        rc1 = _ReverseCompare(3)
        rc2 = _ReverseCompare(5)
        rc3 = _ReverseCompare(3)

        assert not (rc1 <= rc2)
        assert rc1 <= rc3
        assert rc2 <= rc1

    def test_equal_with_reverse_instances(self):
        rc1 = _ReverseCompare(5)
        rc2 = _ReverseCompare(5)
        rc3 = _ReverseCompare(3)

        assert rc1 == rc2
        assert rc1 != rc3

    def test_not_equal_with_reverse_instances(self):
        rc1 = _ReverseCompare(5)
        rc2 = _ReverseCompare(5)
        rc3 = _ReverseCompare(3)

        assert rc1 == rc2
        assert rc1 != rc3

    def test_greater_than_with_reverse_instances(self):
        rc1 = _ReverseCompare(3)
        rc2 = _ReverseCompare(5)

        assert rc1 > rc2
        assert not (rc2 > rc1)

    def test_greater_than_equal_with_reverse_instances(self):
        rc1 = _ReverseCompare(3)
        rc2 = _ReverseCompare(5)
        rc3 = _ReverseCompare(3)

        assert rc1 >= rc2
        assert rc1 >= rc3
        assert not (rc2 >= rc1)


class TestReverseCompareWithNonReverseValues:
    def test_less_than_with_regular_value(self):
        rc = _ReverseCompare(3)
        assert not (rc < 5)
        rc2 = _ReverseCompare(5)
        assert rc2 < 3

    def test_less_than_equal_with_regular_value(self):
        rc = _ReverseCompare(3)
        assert rc <= 3
        assert not (rc <= 5)

        rc2 = _ReverseCompare(5)
        assert rc2 <= 3

    def test_equal_with_regular_value(self):
        rc = _ReverseCompare(5)
        assert rc == 5
        assert rc != 3

    def test_not_equal_with_regular_value(self):
        rc = _ReverseCompare(5)
        assert rc == 5
        assert rc != 3

    def test_greater_than_with_regular_value(self):
        rc = _ReverseCompare(3)
        assert rc > 5
        assert not (rc > 1)

    def test_greater_than_equal_with_regular_value(self):
        rc = _ReverseCompare(3)
        assert rc >= 3
        assert not (rc >= 1)
        assert rc >= 5


class TestReverseCompareWithDifferentDataTypes:
    def test_string_comparisons(self):
        rc1 = _ReverseCompare("apple")
        rc2 = _ReverseCompare("banana")

        assert not (rc1 < rc2)
        assert rc2 < rc1

    def test_datetime_comparisons(self):
        dt1 = datetime(2023, 1, 1)
        dt2 = datetime(2023, 1, 2)

        rc1 = _ReverseCompare(dt1)
        rc2 = _ReverseCompare(dt2)

        assert not (rc1 < rc2)
        assert rc2 < rc1

    def test_date_comparisons(self):
        d1 = date(2023, 1, 1)
        d2 = date(2023, 1, 2)

        rc1 = _ReverseCompare(d1)
        rc2 = _ReverseCompare(d2)

        assert not (rc1 < rc2)
        assert rc2 < rc1

    def test_float_comparisons(self):
        rc1 = _ReverseCompare(3.14)
        rc2 = _ReverseCompare(2.71)

        assert rc1 < rc2
        assert not (rc2 < rc1)

    def test_mixed_numeric_comparisons(self):
        rc_int = _ReverseCompare(3)
        rc_float = _ReverseCompare(3.5)

        assert not (rc_int < rc_float)
        assert rc_float < rc_int


class TestReverseCompareRepr:
    def test_repr_with_integer(self):
        rc = _ReverseCompare(5)
        assert repr(rc) == "_ReverseCompare(5)"

    def test_repr_with_string(self):
        rc = _ReverseCompare("hello")
        assert repr(rc) == "_ReverseCompare('hello')"

    def test_repr_with_float(self):
        rc = _ReverseCompare(3.14)
        assert repr(rc) == "_ReverseCompare(3.14)"

    def test_repr_with_none(self):
        rc = _ReverseCompare(None)
        assert repr(rc) == "_ReverseCompare(None)"

    def test_repr_with_datetime(self):
        dt = datetime(2023, 1, 1, 12, 0, 0)
        rc = _ReverseCompare(dt)
        expected = f"_ReverseCompare({dt!r})"
        assert repr(rc) == expected


class TestReverseCompareSorting:
    def test_sorting_integers_descending(self):
        values = [1, 3, 2, 5, 4]
        reverse_values = [_ReverseCompare(v) for v in values]
        sorted_reverse = sorted(reverse_values)

        expected = [5, 4, 3, 2, 1]
        actual = [rc.value for rc in sorted_reverse]
        assert actual == expected

    def test_sorting_strings_descending(self):
        values = ["apple", "cherry", "banana", "date"]
        reverse_values = [_ReverseCompare(v) for v in values]
        sorted_reverse = sorted(reverse_values)

        expected = ["date", "cherry", "banana", "apple"]
        actual = [rc.value for rc in sorted_reverse]
        assert actual == expected

    def test_sorting_mixed_reverse_and_regular(self):
        rc1 = _ReverseCompare(3)
        rc2 = _ReverseCompare(1)

        sorted_values = sorted([rc1, rc2])
        assert sorted_values[0].value == 3
        assert sorted_values[1].value == 1


class TestReverseCompareEdgeCases:
    def test_comparison_with_none_values(self):
        rc1 = _ReverseCompare(None)
        rc2 = _ReverseCompare(None)
        rc3 = _ReverseCompare(5)

        assert rc1 == rc2
        assert rc1 == rc2

        assert rc1 != rc3
        assert rc1 != rc3

    def test_chained_comparisons(self):
        rc1 = _ReverseCompare(1)
        rc2 = _ReverseCompare(2)
        rc3 = _ReverseCompare(3)

        assert rc3 < rc2 < rc1
        assert rc1 > rc2 > rc3

    def test_equality_transitivity(self):
        rc1 = _ReverseCompare(5)
        rc2 = _ReverseCompare(5)
        rc3 = _ReverseCompare(5)

        assert rc1 == rc2
        assert rc2 == rc3
        assert rc1 == rc3
