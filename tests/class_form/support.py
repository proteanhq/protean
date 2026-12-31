"""Read the ``meta_`` of a class in a form that a test can write as a literal."""

from typing import Any


def normalised(value: Any) -> Any:
    """Return *value* with each class replaced by its name, for comparison."""
    if isinstance(value, type):
        return value.__name__
    if isinstance(value, dict):
        return {key: normalised(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(normalised(item) for item in value)
    return value


def meta_of(cls: type) -> dict[str, Any]:
    return normalised(dict(cls.meta_))
