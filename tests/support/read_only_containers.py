"""In-place changes to a list, dict or set, for the tests of read-only field values.

Each table maps a change's name to a function that applies it to a value built
as ``["a", "b"]``, ``{"a": 1, "b": 2}`` or ``{"a", "b"}``. Every change would
succeed on the built-in.
"""

import copy
from collections.abc import Callable
from typing import Any

import pytest

from protean.exceptions import IncorrectUsageError

LIST_VALUE = ["a", "b"]
DICT_VALUE = {"a": 1, "b": 2}
SET_VALUE = {"a", "b"}


def _setitem(value: Any) -> None:
    value[0] = "x"


def _setslice(value: Any) -> None:
    value[0:1] = ["x"]


def _delitem(value: Any) -> None:
    del value[0]


def _list_iadd(value: Any) -> None:
    value += ["x"]


def _imul(value: Any) -> None:
    value *= 2


LIST_CHANGES: dict[str, Callable[[Any], Any]] = {
    "append": lambda v: v.append("x"),
    "extend": lambda v: v.extend(["x"]),
    "insert": lambda v: v.insert(0, "x"),
    "remove": lambda v: v.remove("a"),
    "pop": lambda v: v.pop(),
    "clear": lambda v: v.clear(),
    "sort": lambda v: v.sort(reverse=True),
    "reverse": lambda v: v.reverse(),
    "item assignment": _setitem,
    "slice assignment": _setslice,
    "item deletion": _delitem,
    "+=": _list_iadd,
    "*=": _imul,
}


def _dict_setitem(value: Any) -> None:
    value["c"] = 3


def _dict_delitem(value: Any) -> None:
    del value["a"]


def _dict_ior(value: Any) -> None:
    value |= {"c": 3}


DICT_CHANGES: dict[str, Callable[[Any], Any]] = {
    "item assignment": _dict_setitem,
    "item deletion": _dict_delitem,
    "update": lambda v: v.update(c=3),
    "setdefault": lambda v: v.setdefault("c", 3),
    "pop": lambda v: v.pop("a"),
    "popitem": lambda v: v.popitem(),
    "clear": lambda v: v.clear(),
    "|=": _dict_ior,
}


def _set_ior(value: Any) -> None:
    value |= {"c"}


def _set_iand(value: Any) -> None:
    value &= {"a"}


def _set_isub(value: Any) -> None:
    value -= {"a"}


def _set_ixor(value: Any) -> None:
    value ^= {"a"}


SET_CHANGES: dict[str, Callable[[Any], Any]] = {
    "add": lambda v: v.add("c"),
    "discard": lambda v: v.discard("a"),
    "remove": lambda v: v.remove("a"),
    "pop": lambda v: v.pop(),
    "clear": lambda v: v.clear(),
    "update": lambda v: v.update({"c"}),
    "intersection_update": lambda v: v.intersection_update({"a"}),
    "difference_update": lambda v: v.difference_update({"a"}),
    "symmetric_difference_update": lambda v: v.symmetric_difference_update({"a"}),
    "|=": _set_ior,
    "&=": _set_iand,
    "-=": _set_isub,
    "^=": _set_ixor,
}

# (field name, change name, change) for a model with ``tags: list[str]``,
# ``attrs: dict[str, Any]`` and ``labels: set[str]`` fields.
FIELD_CHANGES = [
    *(
        pytest.param("tags", name, fn, id=f"list-{name}")
        for name, fn in LIST_CHANGES.items()
    ),
    *(
        pytest.param("attrs", name, fn, id=f"dict-{name}")
        for name, fn in DICT_CHANGES.items()
    ),
    *(
        pytest.param("labels", name, fn, id=f"set-{name}")
        for name, fn in SET_CHANGES.items()
    ),
]

FIELD_VALUES = {"tags": LIST_VALUE, "attrs": DICT_VALUE, "labels": SET_VALUE}


def assignment_error(element: Any, field_name: str) -> IncorrectUsageError:
    """Return the error that assigning ``field_name`` on ``element`` raises."""
    with pytest.raises(IncorrectUsageError) as exc:
        setattr(element, field_name, copy.copy(FIELD_VALUES[field_name]))
    return exc.value


def assert_change_refused(
    element: Any, field_name: str, change: Callable[[Any], Any]
) -> None:
    """Assert ``change`` on the field raises as assignment does and leaves the value as built."""
    expected = assignment_error(element, field_name)
    value = getattr(element, field_name)
    before = copy.deepcopy(value)

    with pytest.raises(type(expected)) as exc:
        change(value)

    assert str(exc.value) == str(expected)
    assert getattr(element, field_name) == before
    assert getattr(element, field_name) == FIELD_VALUES[field_name]
