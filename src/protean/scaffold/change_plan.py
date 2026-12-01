"""The change plan: an ordered, serializable list of file and config operations.

Plans are frozen dataclasses with explicit ``to_dict`` and ``from_dict``,
because Protean keeps pydantic for domain elements.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "OWNERSHIP_GENERATED",
    "OWNERSHIP_HAND_OWNED",
    "PLAN_VERSION",
    "ChangePlan",
    "ConfigOperation",
    "CreateFileOperation",
    "EditFileOperation",
    "Operation",
]

# When the serialized shape changes incompatibly, raise the plan version. Add
# the matching JSON Schema under ``schema/v<PLAN_VERSION>/`` in the same change.
# ``from_dict`` rejects any other version.
PLAN_VERSION = "0.1.0"

_KIND_CREATE = "create"
_KIND_EDIT = "edit"
_KIND_CONFIG = "config"

_CONFIG_OPERATIONS = frozenset({"set", "merge"})

OWNERSHIP_GENERATED = "generated"
OWNERSHIP_HAND_OWNED = "hand_owned"
_OWNERSHIP_VALUES = frozenset({OWNERSHIP_GENERATED, OWNERSHIP_HAND_OWNED})


@dataclass(frozen=True)
class CreateFileOperation:
    """An operation that creates a file at *path* with the whole *content*.

    *ownership* names the owner of the file, as ADR-0035 sets out. The
    generator owns a ``"generated"`` file, and a re-run of ``add`` may
    overwrite it. The developer owns a ``"hand_owned"`` file, and a re-run
    never touches it.
    """

    path: str
    content: str
    # The default keeps the file: a wrongly kept file goes stale, and a wrongly
    # overwritten one loses a developer's work.
    ownership: str = OWNERSHIP_HAND_OWNED
    kind: str = field(default=_KIND_CREATE, init=False)

    def __post_init__(self) -> None:
        if self.ownership not in _OWNERSHIP_VALUES:
            raise ValueError(
                f"Invalid ownership: {self.ownership!r}. "
                f"Must be one of: {', '.join(sorted(_OWNERSHIP_VALUES))}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dict, tagged with ``kind``."""
        return {
            "kind": _KIND_CREATE,
            "path": self.path,
            "content": self.content,
            "ownership": self.ownership,
        }


@dataclass(frozen=True)
class EditFileOperation:
    """An operation that edits the existing file at *path* with a unified *diff*."""

    path: str
    diff: str
    kind: str = field(default=_KIND_EDIT, init=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dict, tagged with ``kind``."""
        return {"kind": _KIND_EDIT, "path": self.path, "diff": self.diff}


@dataclass(frozen=True)
class ConfigOperation:
    """An operation that sets or merges a value at a key path in ``domain.toml``.

    Args:
        key_path: The key segments in order, such as
            ``("databases", "default", "provider")``.
        value: The JSON value to set or merge.
        operation: ``"set"`` or ``"merge"``.
    """

    key_path: tuple[str, ...]
    value: Any
    operation: str = "set"
    kind: str = field(default=_KIND_CONFIG, init=False)

    def __post_init__(self) -> None:
        if self.operation not in _CONFIG_OPERATIONS:
            raise ValueError(
                f"Invalid config operation: {self.operation!r}. "
                f"Must be one of: {', '.join(sorted(_CONFIG_OPERATIONS))}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dict, tagged with ``kind``.

        ``key_path`` becomes a JSON array, and :meth:`ChangePlan.from_dict` turns
        it back into a tuple.
        """
        return {
            "kind": _KIND_CONFIG,
            "key_path": list(self.key_path),
            "value": self.value,
            "operation": self.operation,
        }


Operation = CreateFileOperation | EditFileOperation | ConfigOperation
"""One step of a plan, tagged by ``kind`` when serialized."""


def _operation_from_dict(data: Any) -> Operation:
    """Build one operation from its serialized dict, by its ``kind``.

    *data* is typed ``Any`` because it comes straight from ``json.loads``.

    Raises:
        ValueError: The entry is not an object, its ``kind`` is unknown, or a
            required field is missing.
    """
    if not isinstance(data, dict):
        raise ValueError(
            f"Each entry in 'operations' must be an object, got {type(data).__name__}"
        )
    if "kind" not in data:
        raise ValueError("Operation is missing its 'kind' discriminator")
    kind = data["kind"]

    if kind == _KIND_CREATE:
        # A plan written before ``ownership`` existed carries none, so the field
        # is optional.
        return CreateFileOperation(
            path=_require_str(data, "path", kind),
            content=_require_str(data, "content", kind),
            ownership=_optional_str(data, "ownership", kind, OWNERSHIP_HAND_OWNED),
        )
    if kind == _KIND_EDIT:
        return EditFileOperation(
            path=_require_str(data, "path", kind),
            diff=_require_str(data, "diff", kind),
        )
    if kind == _KIND_CONFIG:
        if "key_path" not in data:
            raise ValueError("config operation is missing required field 'key_path'")
        key_path = data["key_path"]
        if not isinstance(key_path, list) or not all(
            isinstance(seg, str) for seg in key_path
        ):
            raise ValueError(
                "config operation 'key_path' must be a list of string segments"
            )
        # ``value`` can be null, false or 0, so the check is for presence.
        if "value" not in data:
            raise ValueError("config operation is missing required field 'value'")
        return ConfigOperation(
            key_path=tuple(key_path),
            value=data["value"],
            operation=data.get("operation", "set"),
        )

    raise ValueError(f"Unknown operation kind: {kind!r}")


def _require_str(data: dict[str, Any], key: str, kind: str) -> str:
    """Return ``data[key]`` as a string.

    The JSON Schema requires ``path``, ``content`` and ``diff`` to be strings.
    ``from_dict`` applies the same rule. A ``None`` or a number fails here and
    never reaches the preview renderer.

    Raises:
        ValueError: The key is missing or its value is not a string.
    """
    if key not in data:
        raise ValueError(f"{kind!r} operation is missing required field {key!r}")
    value = data[key]
    if not isinstance(value, str):
        raise ValueError(
            f"{kind!r} operation field {key!r} must be a string, "
            f"got {type(value).__name__}"
        )
    return value


def _optional_str(data: dict[str, Any], key: str, kind: str, default: str) -> str:
    """Return ``data[key]`` as a string, or *default* when the key is absent.

    Raises:
        ValueError: The key is present and its value is not a string.
    """
    if key not in data:
        return default
    return _require_str(data, key, kind)


@dataclass(frozen=True)
class ChangePlan:
    """An ordered, serializable description of a change to a project.

    A plan is data only, and building one changes no file.
    :func:`~protean.scaffold.apply.apply_plan` applies it.

    Args:
        operations: The operations, applied in this order.
        description: A summary of the plan for a human reader.
    """

    operations: tuple[Operation, ...] = ()
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-ready dict, carrying the ``plan_version`` marker."""
        result: dict[str, Any] = {
            "plan_version": PLAN_VERSION,
            "operations": [op.to_dict() for op in self.operations],
        }
        if self.description is not None:
            result["description"] = self.description
        return result

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize to a JSON string with sorted keys.

        The same plan always serializes to the same text, so a preview or a diff
        of it is stable.
        """
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChangePlan:
        """Build a :class:`ChangePlan` from its serialized dict.

        Raises:
            ValueError: The payload is not a mapping, ``operations`` is not a
                list, or ``description`` is not a string. It also raises on an
                unknown operation ``kind``, on a missing required field, and on
                a ``plan_version`` other than ``PLAN_VERSION``.
        """
        if not isinstance(data, dict):
            raise ValueError("A serialized ChangePlan must be a mapping")

        version = data.get("plan_version")
        if version != PLAN_VERSION:
            raise ValueError(
                f"Unsupported plan_version: {version!r}. "
                f"This build understands {PLAN_VERSION!r}."
            )

        raw_operations = data.get("operations")
        if not isinstance(raw_operations, list):
            raise ValueError("ChangePlan 'operations' must be a list")

        operations = tuple(_operation_from_dict(op) for op in raw_operations)

        description = data.get("description")
        if description is not None and not isinstance(description, str):
            raise ValueError("ChangePlan 'description' must be a string or omitted")

        return cls(operations=operations, description=description)

    @classmethod
    def from_json(cls, payload: str) -> ChangePlan:
        """Build a :class:`ChangePlan` from a JSON string.

        Raises:
            ValueError: The JSON is invalid or the plan is malformed.
        """
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid ChangePlan JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("A serialized ChangePlan must be a JSON object")
        return cls.from_dict(data)
