"""A list field spec that names its item type with ``content_type``."""

from typing import Any

from protean.fields import FieldSpec


def list_spec(content_type: Any, **options: Any) -> FieldSpec:
    """Return a spec of a list of ``content_type``: a type, a type's name or a ``FieldSpec``.

    The list defaults to an empty one.
    """
    is_spec = isinstance(content_type, FieldSpec)
    item_type = content_type.resolve_type() if is_spec else content_type
    return FieldSpec(
        list[item_type], content_type=content_type, **{"default": list, **options}
    )
