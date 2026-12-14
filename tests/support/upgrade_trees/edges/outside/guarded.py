from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from protean.core.value_object import BaseValueObject


def describe(value: BaseValueObject) -> str:
    return str(value)
