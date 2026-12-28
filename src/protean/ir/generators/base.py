"""Helpers that the IR documentation and schema generators share."""

from __future__ import annotations

import re
from collections import ChainMap
from collections.abc import Mapping
from typing import Any

# Characters with syntactic meaning in Mermaid node and edge labels.
_MERMAID_SPECIAL = re.compile(r'([|{}\[\]()<>#"&])')


def mermaid_escape(text: str) -> str:
    """Make *text* safe to use as a Mermaid node or edge label.

    Text that contains any of ``|``, ``{}``, ``[]``, ``()``, ``<>``, ``#``,
    ``"`` or ``&`` comes back wrapped in double quotes, with each ``"`` in it
    replaced by ``#quot;``. Other text, and the empty string, come back
    unchanged.

    Examples::

        >>> mermaid_escape("Order")
        'Order'
        >>> mermaid_escape("dict[str, int]")
        '"dict[str, int]"'
        >>> mermaid_escape("")
        ''
    """
    if not text:
        return text
    if _MERMAID_SPECIAL.search(text):
        # Double-quoting is the Mermaid-recommended way to include
        # special characters in labels.
        escaped = text.replace('"', "#quot;")
        return f'"{escaped}"'
    return text


def mermaid_fence(body: str, *, title: str = "") -> str:
    r"""Wrap ``body`` in a fenced ``mermaid`` code block.

    A non-empty ``title`` goes before the fence as a level-2 Markdown heading.

    Examples::

        >>> print(mermaid_fence("graph LR\n  A --> B"))
        ```mermaid
        graph LR
          A --> B
        ```
    """
    # Choose a fence length longer than any run of backticks in the body
    # so the Markdown fence is never prematurely closed.
    fence_len = 3
    for match in re.finditer(r"`+", body):
        run_len = len(match.group(0))
        if run_len >= fence_len:
            fence_len = run_len + 1
    fence = "`" * fence_len

    parts: list[str] = []
    if title:
        parts.append(f"## {title}\n")
    parts.append(f"{fence}mermaid")
    parts.append(body)
    parts.append(fence)
    return "\n".join(parts)


def short_name(fqn: str) -> str:
    """Extract the short class name from a fully-qualified name.

    Examples::

        >>> short_name("ecommerce.ordering.Order")
        'Order'
        >>> short_name("Order")
        'Order'
        >>> short_name("")
        ''
    """
    if not fqn:
        return fqn
    return fqn.rsplit(".", 1)[-1]


def module_path(fqn: str) -> str:
    """Return the part of a fully qualified name before the last dot, or ``""``.

    Examples::

        >>> module_path("ecommerce.ordering.Order")
        'ecommerce.ordering'
        >>> module_path("Order")
        ''
    """
    if "." not in fqn:
        return ""
    return fqn.rsplit(".", 1)[0]


def has_null_branch(field: Mapping[str, Any]) -> bool:
    """Return whether the generated schemas of an IR field accept ``None``.

    They do when the field is ``nullable``, or a ``reference``, which holds
    ``None`` until its entity is attached.

    Examples::

        >>> has_null_branch({"type": "String", "required": True})
        False
        >>> has_null_branch({"type": "String", "required": True, "nullable": True})
        True
        >>> has_null_branch({"type": "String"})
        False
        >>> has_null_branch({"kind": "reference", "target": "app.Order"})
        True
    """
    return bool(field.get("nullable")) or field.get("kind") == "reference"


def carried_fields(field: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Return the fields of the target that an IR field entry itself holds, or ``None``.

    A ``fields`` value of any type but a mapping counts as absent.
    """
    fields = field.get("fields")
    return fields if isinstance(fields, Mapping) else None


class ElementScope(ChainMap[str, dict[str, Any]]):
    """An index from FQN to IR element, as the field entries at one place in the IR see it.

    The last map is the index of registered elements. Each map before it holds one
    target whose field entry carries its fields, innermost first.
    """

    def enter(self, holder: Mapping[str, Any]) -> ElementScope:
        """Return the scope for the fields of the target that ``holder`` refers to.

        Fields that ``holder`` carries win over the index, because a registered value
        object can have the same FQN and other fields.
        """
        target = holder.get("target", "")
        fields = carried_fields(holder)
        if fields is not None:
            return ElementScope({target: {"fqn": target, "fields": fields}}, *self.maps)
        # A value object that holds itself carries its fields on the outer entry
        # only. A registered target sees none of the targets carried around it.
        for depth, layer in enumerate(self.maps):
            if target in layer:
                return ElementScope(*self.maps[depth:])
        return self


def field_type_label(field: dict[str, Any]) -> str:
    """Build a human-readable type label for an IR field dict.

    The label depends on the field's ``kind``, which defaults to ``standard``:

    - ``auto``: ``"Auto"``
    - ``standard``: the ``type`` name, such as ``"String"``, or ``"?"``. A
      ``List`` or ``Set`` field gives ``"List[ContentType]"`` or
      ``"Set[ContentType]"``, or the bare type name with no content type.
    - ``value_object``, ``has_one``, ``reference``: the target's short name,
      such as ``"Address"``, or the kind itself with no target
    - ``has_many``: ``"Target[]"``, or ``"?[]"`` with no target
    - ``value_object_list``, ``value_object_set``: ``"List[Target]"`` or
      ``"Set[Target]"``, with ``?`` in place of a missing target
    - ``value_object_dict``: ``"Dict"``

    Examples::

        >>> field_type_label({"kind": "standard", "type": "String"})
        'String'
        >>> field_type_label({"kind": "has_many", "target": "app.OrderItem"})
        'OrderItem[]'
        >>> field_type_label({"kind": "standard", "type": "List", "content_type": "String"})
        'List[String]'
        >>> field_type_label({"kind": "value_object", "target": "app.Address"})
        'Address'
    """
    kind = field.get("kind", "standard")

    if kind == "auto":
        return "Auto"

    if kind in ("value_object", "has_one", "reference"):
        target = field.get("target", "")
        return short_name(target) if target else kind

    if kind == "has_many":
        target = field.get("target", "")
        name = short_name(target) if target else "?"
        return f"{name}[]"

    if kind in ("value_object_list", "value_object_set"):
        target = field.get("target", "")
        name = short_name(target) if target else "?"
        collection = "List" if kind == "value_object_list" else "Set"
        return f"{collection}[{name}]"

    if kind == "value_object_dict":
        return "Dict"

    type_name: str = field.get("type", "?")
    content = field.get("content_type", "")
    if type_name in ("List", "Set") and content:
        return f"{type_name}[{content}]"
    return type_name


def field_summary(field: dict[str, Any]) -> str:
    """Return the type label of an IR field, followed by its constraints in parentheses.

    Examples::

        >>> field_summary({"kind": "standard", "type": "String", "required": True})
        'String (required)'
        >>> field_summary({"kind": "auto", "identifier": True})
        'Auto (identifier)'
        >>> field_summary({"kind": "standard", "type": "Integer"})
        'Integer'
    """
    label = field_type_label(field)
    tags: list[str] = []
    if field.get("identifier"):
        tags.append("identifier")
    if field.get("required") and not field.get("identifier"):
        tags.append("required")
    if field.get("unique") and not field.get("identifier"):
        tags.append("unique")
    if tags:
        return f"{label} ({', '.join(tags)})"
    return label


def mermaid_field_summary(field: dict[str, Any]) -> str:
    """Return :func:`field_summary` with the constraints in Mermaid generic notation.

    A Mermaid ``classDiagram`` parses parentheses as a method. The constraints
    therefore go in ``~tag~``, and the diagram renders it as ``<tag>``.

    Examples::

        >>> mermaid_field_summary({"kind": "standard", "type": "String", "required": True})
        'String~required~'
        >>> mermaid_field_summary({"kind": "auto", "identifier": True})
        'Auto~identifier~'
        >>> mermaid_field_summary({"kind": "standard", "type": "Integer"})
        'Integer'
    """
    label = field_type_label(field)
    tags: list[str] = []
    if field.get("identifier"):
        tags.append("identifier")
    if field.get("required") and not field.get("identifier"):
        tags.append("required")
    if field.get("unique") and not field.get("identifier"):
        tags.append("unique")
    if tags:
        return f"{label}~{', '.join(tags)}~"
    return label


def sanitize_mermaid_id(text: str) -> str:
    """Return ``text`` as a valid Mermaid node ID.

    A Mermaid node ID holds only letters, digits and underscores. Each run of other
    characters becomes one underscore. Leading and trailing underscores are
    stripped, and an empty result becomes ``"node"``.

    Examples::

        >>> sanitize_mermaid_id("ecommerce.ordering.Order")
        'ecommerce_ordering_Order'
        >>> sanitize_mermaid_id("Order")
        'Order'
    """
    sanitized = re.sub(r"\W+", "_", text).strip("_")
    return sanitized or "node"


def build_cmd_type_to_fqn(ir: dict[str, Any]) -> dict[str, str]:
    """Map the ``__type__`` string of each command in the IR to the command's FQN.

    For example, ``"Ordering.PlaceOrder.v1"`` maps to
    ``"ecommerce.ordering.PlaceOrder"``.
    """
    mapping: dict[str, str] = {}
    for cluster in ir.get("clusters", {}).values():
        for cmd_fqn, cmd in cluster.get("commands", {}).items():
            type_str = cmd.get("__type__", "")
            if type_str:
                mapping[type_str] = cmd_fqn
    return mapping


def build_evt_type_to_fqn(ir: dict[str, Any]) -> dict[str, str]:
    """Map the ``__type__`` string of each event in the IR to the event's FQN.

    For example, ``"Ordering.OrderPlaced.v1"`` maps to
    ``"ecommerce.ordering.OrderPlaced"``.
    """
    mapping: dict[str, str] = {}
    for cluster in ir.get("clusters", {}).values():
        for evt_fqn, evt in cluster.get("events", {}).items():
            type_str = evt.get("__type__", "")
            if type_str:
                mapping[type_str] = evt_fqn
    return mapping
