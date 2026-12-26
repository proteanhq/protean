"""Compare the checks that two IR entries of one field declare.

A check is an option or a validator that refuses a value. A stricter check can
refuse a value that is already stored.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class FieldCheck:
    """One check that differs between the old and the new entry of a field."""

    # Whether the change counts as stricter.
    tightened: bool
    is_validator: bool
    # What changed. The text follows the field's name in a message.
    detail: str
    # The validator's entry, or a mapping of the option to its value. ``None`` on
    # the side that has no such check.
    left: dict[str, Any] | None
    right: dict[str, Any] | None


def compare_field_checks(
    old: Mapping[str, Any], new: Mapping[str, Any], *, compare_validators: bool
) -> list[FieldCheck]:
    """Return each check that is stricter or looser in *new* than in *old*.

    Both entries have the same ``type``, and each one also carries the options of
    its shared type. ``required``, ``nullable``, ``precision`` and ``scale`` give
    no result.
    """
    found = [
        _compare_length(old, new, "max_length", lower=False),
        _compare_length(old, new, "min_length", lower=True),
        _compare_bound(old, new, _LOWER_BOUND),
        _compare_bound(old, new, _UPPER_BOUND),
        _compare_pattern(old, new),
        _compare_choices(old, new),
        _compare_unique(old, new),
    ]
    checks = [check for check in found if check is not None]
    if compare_validators:
        checks.extend(_compare_validators(old, new))
    return checks


def _option_check(
    tightened: bool, left: dict[str, Any], right: dict[str, Any]
) -> FieldCheck:
    """Return the check of an option. A side without the option is empty."""
    return FieldCheck(
        tightened=tightened,
        is_validator=False,
        detail=_option_detail(left, right),
        left=left or None,
        right=right or None,
    )


def _option_detail(left: dict[str, Any], right: dict[str, Any]) -> str:
    if not left:
        return f"adds {_shown_options(right)}"
    if not right:
        return f"removes {_shown_options(left)}"
    if len(left) == 1 and left.keys() == right.keys():
        (key,) = left
        return f"changes {key} from {_shown(left[key])} to {_shown(right[key])}"
    return f"changes {_shown_options(left)} to {_shown_options(right)}"


def _shown_options(options: dict[str, Any]) -> str:
    return " and ".join(f"{key} {_shown(value)}" for key, value in options.items())


def _shown(value: Any) -> str:
    return f"'{value}'" if isinstance(value, str) else str(value)


def _options(field: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    return {key: field[key] for key in keys if field.get(key) is not None}


def _compare_length(
    old: Mapping[str, Any], new: Mapping[str, Any], key: str, *, lower: bool
) -> FieldCheck | None:
    left, right = _options(old, key), _options(new, key)
    if left == right:
        return None
    if left and right:
        raised = right[key] > left[key]
        return _option_check(raised == lower, left, right)
    return _option_check(bool(right), left, right)


@dataclass(frozen=True)
class _Side:
    """The two options that bound a value on one side."""

    inclusive: str
    exclusive: str
    lower: bool


_LOWER_BOUND = _Side("min_value", "greater_than", lower=True)
_UPPER_BOUND = _Side("max_value", "less_than", lower=False)


@dataclass(frozen=True)
class _Bound:
    option: dict[str, Any]
    value: Any
    exclusive: bool


def _compare_bound(
    old: Mapping[str, Any], new: Mapping[str, Any], side: _Side
) -> FieldCheck | None:
    left = _options(old, side.inclusive, side.exclusive)
    right = _options(new, side.inclusive, side.exclusive)
    # The text also matches two NaN bounds, which never equal each other.
    if repr(left) == repr(right):
        return None
    try:
        left_bound = _effective_bound(left, old.get("type"), side)
        right_bound = _effective_bound(right, new.get("type"), side)
        if left_bound is None or right_bound is None:
            tightened = left_bound is None
        else:
            tightened = _is_tighter(right_bound, left_bound, side)
            if not tightened and not _is_tighter(left_bound, right_bound, side):
                return None
    except (ArithmeticError, TypeError, ValueError):
        # No order exists between the two, as when one is no number or only one
        # datetime has a time zone. A break could go unreported, so it counts as
        # stricter.
        return _option_check(bool(right), left, right)
    return _option_check(
        tightened,
        left_bound.option if left_bound else {},
        right_bound.option if right_bound else {},
    )


def _effective_bound(
    options: dict[str, Any], type_name: Any, side: _Side
) -> _Bound | None:
    """Return the tighter of the bounds in *options*, or ``None`` when there is none."""
    bounds = [
        _Bound({key: raw}, _parse_bound(raw, type_name), key == side.exclusive)
        for key, raw in options.items()
    ]
    if len(bounds) == 2 and _is_tighter(bounds[1], bounds[0], side):
        return bounds[1]
    return bounds[0] if bounds else None


def _is_tighter(bound: _Bound, other: _Bound, side: _Side) -> bool:
    if bound.value == other.value:
        return bound.exclusive and not other.exclusive
    if side.lower:
        return bool(bound.value > other.value)
    return bool(bound.value < other.value)


_ISO_PARSERS: dict[str, Callable[[str], Any]] = {
    "Date": date.fromisoformat,
    "DateTime": datetime.fromisoformat,
    "Time": time.fromisoformat,
}


def _parse_bound(raw: Any, type_name: Any) -> Any:
    """Return a bound as a value that orders by the field's type.

    Raises:
        ArithmeticError: A Decimal bound is no number.
        ValueError: Any other bound is text the field's type cannot read, or NaN.
    """
    value = raw
    if type_name == "Decimal":
        value = Decimal(str(raw))
    elif isinstance(raw, str):
        if type_name not in _ISO_PARSERS:
            raise ValueError(f"The bound {raw!r} is no number.")
        value = _ISO_PARSERS[type_name](raw)
    if isinstance(value, float | Decimal) and math.isnan(value):
        raise ValueError(f"The bound {raw!r} has no order.")
    return value


def _compare_pattern(
    old: Mapping[str, Any], new: Mapping[str, Any]
) -> FieldCheck | None:
    left, right = _options(old, "pattern"), _options(new, "pattern")
    # Nothing shows whether one expression accepts every value another accepts.
    return None if left == right else _option_check(bool(right), left, right)


def _compare_choices(
    old: Mapping[str, Any], new: Mapping[str, Any]
) -> FieldCheck | None:
    left, right = _options(old, "choices"), _options(new, "choices")
    if not left and not right:
        return None
    if not left or not right:
        return _option_check(bool(right), left, right)
    old_values = {_choice_key(c, old.get("type")) for c in left["choices"]}
    new_values = {_choice_key(c, new.get("type")) for c in right["choices"]}
    if old_values == new_values:
        return None
    return _option_check(bool(old_values - new_values), left, right)


def _choice_key(choice: Any, type_name: Any) -> tuple[bool, Any]:
    """Return a key that is equal for two choices only when a field reads them as one."""
    if type_name == "Decimal":
        try:
            number = Decimal(str(choice))
        except ArithmeticError:
            return False, choice
        return False, number if number.is_finite() else str(choice)
    # ``True == 1`` in Python.
    return isinstance(choice, bool), choice


def _compare_unique(
    old: Mapping[str, Any], new: Mapping[str, Any]
) -> FieldCheck | None:
    left, right = _uniqueness(old), _uniqueness(new)
    was, now = bool(left), bool(right)
    if was == now:
        return None
    detail = f"changes unique from {was} to {now}"
    if "identifier" in (left or right):
        detail += f" because it is {'now' if now else 'no longer'} an identifier"
    return FieldCheck(
        tightened=now,
        is_validator=False,
        detail=detail,
        left=left or None,
        right=right or None,
    )


def _uniqueness(field: Mapping[str, Any]) -> dict[str, Any]:
    """Return the option that makes the field unique, or an empty dict."""
    # The IR leaves ``unique`` out on an identifier, which is always unique.
    return next(({key: True} for key in ("identifier", "unique") if field.get(key)), {})


type _Entry = dict[str, Any]


def _compare_validators(
    old: Mapping[str, Any], new: Mapping[str, Any]
) -> list[FieldCheck]:
    left: list[_Entry] = list(old.get("validators") or [])
    right: list[_Entry] = list(new.get("validators") or [])
    # The exact matches come first. A match without a hash could otherwise take an
    # entry that has an exact match further on.
    _, left, right = _match(left, right, _is_same)
    _, left, right = _match(left, right, _is_same_as_far_as_recorded)
    changed, left, right = _match(left, right, _has_same_name)
    return [
        *(FieldCheck(True, True, _validator_delta(o, n), o, n) for o, n in changed),
        *(
            FieldCheck(True, True, f"adds {_shown_validator(n)}", None, n)
            for n in right
        ),
        *(
            FieldCheck(False, True, f"removes {_shown_validator(o)}", o, None)
            for o in left
        ),
    ]


def _match(
    left: list[_Entry], right: list[_Entry], matches: Callable[[_Entry, _Entry], bool]
) -> tuple[list[tuple[_Entry, _Entry]], list[_Entry], list[_Entry]]:
    """Pair each left entry with the first free right entry that *matches* it.

    Returns the pairs, then the left and the right entries with no pair.
    """
    pairs: list[tuple[_Entry, _Entry]] = []
    unpaired: list[_Entry] = []
    free = list(right)
    for entry in left:
        index = next((i for i, other in enumerate(free) if matches(entry, other)), None)
        if index is None:
            unpaired.append(entry)
        else:
            pairs.append((entry, free.pop(index)))
    return pairs, unpaired, free


def _has_same_name(old: _Entry, new: _Entry) -> bool:
    return bool(old["name"] == new["name"])


def _has_same_args(old: _Entry, new: _Entry) -> bool:
    # JSON text keeps ``True`` and ``1`` apart.
    old_text, new_text = (
        json.dumps(entry.get("args") or {}, sort_keys=True) for entry in (old, new)
    )
    return old_text == new_text


def _is_same(old: _Entry, new: _Entry) -> bool:
    return (
        _has_same_name(old, new)
        and old.get("hash") == new.get("hash")
        and _has_same_args(old, new)
    )


def _is_same_as_far_as_recorded(old: _Entry, new: _Entry) -> bool:
    return (
        _has_same_name(old, new)
        and None in (old.get("hash"), new.get("hash"))
        and _has_same_args(old, new)
    )


def _shown_validator(entry: _Entry) -> str:
    args = entry.get("args")
    return f"validator '{entry['name']}'" + (f" with args {args}" if args else "")


def _validator_delta(old: _Entry, new: _Entry) -> str:
    changes: list[str] = []
    if not _has_same_args(old, new):
        changes.append(f"args from {old.get('args') or {}} to {new.get('args') or {}}")
    old_hash, new_hash = old.get("hash"), new.get("hash")
    if old_hash and new_hash and old_hash != new_hash:
        changes.append(
            f"source hash from {_short_hash(old_hash)} to {_short_hash(new_hash)}"
        )
    return f"changes validator '{old['name']}': {' and '.join(changes)}"


def _short_hash(digest: str) -> str:
    algorithm, _, value = digest.rpartition(":")
    return f"{algorithm}:{value[:12]}" if algorithm else value[:12]
