"""The class namespace of a field, for a test that builds its class with ``type()``."""

from collections.abc import Mapping
from typing import Any


def field_namespace(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Return the namespace of a class statement that declares ``fields``.

    Each value is the annotation of a field, or an ``(annotation, value)`` pair.
    """
    annotations: dict[str, Any] = {}
    values: dict[str, Any] = {}
    for name, declared in fields.items():
        if isinstance(declared, tuple):
            annotations[name], values[name] = declared
        else:
            annotations[name] = declared
    return {"__annotations__": annotations, **values}
