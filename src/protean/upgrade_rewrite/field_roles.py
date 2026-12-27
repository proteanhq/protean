"""Choose the new form of an identifier, a surrogate key or a time role."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.classes import IdentifierField, is_false
from protean.upgrade_rewrite.elements import Elements
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.identity import IdentitySettings
from protean.upgrade_rewrite.scope import dotted

# Kinds whose identifier Protean generates.
_GENERATING = {"Aggregate", "Entity", "ProcessManager", "Projection"}
# Kinds whose identifier is a stored key. A text key needs a ``max_length``.
STORED = {"Aggregate", "Entity", "Projection"}
_MESSAGES = {"Command", "Event", "Query"}
_TYPE_NAMES = {"string": "str", "integer": "int", "uuid": "uuid.UUID"}
_UNREADABLE = "Left unchanged: the pass cannot read this domain's `identity_strategy` and `identity_type`."
_TEXT_OPTIONS = ("max_length", "min_length", "pattern", "sanitize")
_NUMBER_OPTIONS = ("greater_than", "less_than", "max_value", "min_value")
_OTHER_OPTIONS = ("precision", "scale", "transitions")
# The options that a field of each identity type refuses.
_REFUSED_OPTIONS = {
    "string": (*_NUMBER_OPTIONS, *_OTHER_OPTIONS),
    "integer": (*_TEXT_OPTIONS, *_OTHER_OPTIONS),
    "uuid": (*_TEXT_OPTIONS, *_NUMBER_OPTIONS, *_OTHER_OPTIONS),
}
_HOLDS_CONSTRUCTION_TIME = "The field now holds the construction time."


@dataclass
class Role:
    """The new form of one call: its function, first argument, type and default factory."""

    function: str
    leading: str | None = None
    # ``None`` keeps the type that the old field function names.
    identity_type: str | None = None
    factory: str | None = None
    behaviours: list[tuple[str, str]] = field(default_factory=list)

    @property
    def takes_required_message(self) -> bool:
        """Return whether the new form accepts a ``required`` error message."""
        return self.function == "auto" or (
            self.function == "field" and self.factory is None
        )


@dataclass
class FieldSite:
    """One field call: its target, its class and its arguments by old name."""

    target: str
    cls: ast.ClassDef
    arguments: dict[str, ast.expr]
    elements: Elements
    defaults: DefaultSorter

    @property
    def element(self) -> str | None:
        """Return the element kind of the class, or ``None`` when the module states none."""
        return self.elements.kind(self.cls)

    def argument(self, name: str) -> ast.expr | None:
        """Return the value of ``name``, or ``None`` when it is absent or ``None``."""
        value = self.arguments.get(name)
        if isinstance(value, ast.Constant) and value.value is None:
            return None
        return value

    def segment(self, expression: ast.expr) -> str:
        """Return the source text of ``expression``."""
        return self.elements.scope.source.segment(expression)


def _stored_text(settings: IdentitySettings, factory: str | None) -> str | None:
    """Return the reason to leave a stored identifier whose text a function makes."""
    if settings.type != "string":
        return None
    if factory is not None:
        return "Left unchanged: a function of its own makes this stored text identifier. Write `field(identifier=True, default_factory=...)` by hand, with the options that a stored `str` needs."
    if settings.strategy == "function":
        return "Left unchanged: the domain's own function makes this stored text identifier. Write `auto(identifier=True)` by hand, with the options that a stored `str` needs."
    return None


def identifier_role(site: FieldSite, settings: IdentitySettings | None) -> Role | str:
    """Return the new form of ``Auto`` or ``Identifier`` with ``identifier=True``.

    A string is the reason to leave the call unchanged.
    """
    element = site.element
    if element == "ValueObject":
        return "Left unchanged: a value object has no identity. Remove `identifier=True`, then write the new field statement by hand."
    if element not in _GENERATING | _MESSAGES:
        return "Left unchanged: this module does not state the element kind of the class. Write `auto(identifier=True)` on an aggregate, an entity, a projection or a process manager, and `field(identifier=True)` on a command, an event or a query."
    function = "auto" if element in _GENERATING else "field"
    if settings is None:
        return _unreadable_settings(site.target, f"{function}(identifier=True)")
    by_hand = "field(identifier=True, default_factory=...)"
    reason = _own_settings(site, settings, by_hand) or _refused_options(site, settings)
    if reason:
        return reason
    factory, reason = _own_function(site, settings)
    if reason:
        return reason
    role = Role(function, "identifier=True", settings.type, factory)
    if factory is not None:
        role.function = "field"
    if element in STORED:
        reason = _stored_text(settings, factory)
        if reason:
            return reason
    if element in _MESSAGES and factory is None:
        role.behaviours.append(
            (
                codes.FIELD_NO_LONGER_GENERATED,
                "The field no longer generates a value. The caller passes the identifier to each new instance.",
            )
        )
    role.behaviours.extend(held_type(settings.type))
    return role


def surrogate_role(site: FieldSite, settings: IdentitySettings | None) -> Role | str:
    """Return the new form of ``Auto`` with no ``identifier=True``.

    A string is the reason to leave the call unchanged.
    """
    if site.element == "ValueObject":
        return "Left unchanged: a value object refuses `auto()`. Write `field(default_factory=...)` by hand, with a function that returns the value."
    if settings is None:
        return _unreadable_settings(site.target, "auto()")
    if "default" in site.arguments or site.argument("default_factory") is not None:
        return "Left unchanged: `auto()` takes no default. Write `field(default=...)` for a value or `field(default_factory=...)` for a function by hand."
    by_hand = "field(default_factory=...)"
    reason = _own_settings(site, settings, by_hand) or _refused_options(site, settings)
    if reason:
        return reason
    if (
        settings.strategy == "function"
        and site.argument("identity_function") is not None
    ):
        return "Left unchanged: `auto()` takes no `identity_function`. Write `field(default_factory=...)` by hand to keep the function, or remove `identity_function` to use the domain's own."
    role = Role("auto", identity_type=settings.type)
    if settings.strategy == "function" or settings.type == "integer":
        role.behaviours.append(
            (
                codes.FIELD_GENERATOR_CHANGED,
                f"In Protean 0.18, the field held a UUID in text form. The new field takes its value from the domain's `{settings.strategy}` strategy and `{settings.type}` type.",
            )
        )
    role.behaviours.extend(held_type(settings.type))
    return role


def time_role(site: FieldSite, on: str) -> Role | str:
    """Return the ``timestamp`` form that sets a field on ``"create"`` or ``"save"``.

    A string is the reason to leave the call unchanged.
    """
    for option in (*_TEXT_OPTIONS, *_NUMBER_OPTIONS, *_OTHER_OPTIONS):
        if site.argument(option) is not None:
            return f"Left unchanged: `timestamp()` takes no `{option}`. Remove `{option}`, then run the command again."
    role = Role("timestamp", f'on="{on}"')
    event_sourced = site.elements.event_sourced(site.cls)
    if event_sourced:
        role.behaviours.append(
            (
                codes.FIELD_TIME_FROM_EVENTS,
                "Protean sets the field from the event's `headers.time`. A time value passed to the constructor or assigned outside an `@apply` method raises.",
            )
        )
    filled = [*_dropped_default(site, event_sourced), *_newly_filled(site, on)]
    if filled:
        fix = " ".join(dict.fromkeys(filled))
        role.behaviours.append((codes.FIELD_TIME_NOW_FILLED, fix))
    return role


def may_hold_identity(settings: IdentitySettings) -> list[tuple[str, str]]:
    """Return the finding of an ``Identifier`` with no role, on a domain with no text identity."""
    if settings.type == "string":
        return []
    name = _TYPE_NAMES[settings.type]
    return [
        (
            codes.FIELD_MAY_HOLD_IDENTITY,
            f"When the field holds another aggregate's identity, annotate it with `{name}` or with the shared identity type of that aggregate.",
        )
    ]


def unreadable_reference_settings(site: FieldSite) -> str:
    """Return the reason to leave an ``Identifier`` with no role when no settings are known."""
    optional = not any(
        site.argument(name) is not None
        and not (name == "required" and _is_false(site.arguments[name]))
        for name in ("required", "default", "default_factory")
    )
    annotation = "str | None = None" if optional else "str"
    return f"{_UNREADABLE} Write `{site.target}: {annotation}` by hand as for a `String` field. When the field holds another aggregate's identity, write that aggregate's type instead: `str`, `int` or `uuid.UUID`."


def _unreadable_settings(target: str, value: str) -> str:
    return f"{_UNREADABLE} Write `{target}: str = {value}` by hand on a `string` domain, with `int` on an `integer` domain and `uuid.UUID` on a `uuid` domain."


def _is_false(expression: ast.expr | None) -> bool:
    return isinstance(expression, ast.Constant) and expression.value is False


def _own_settings(
    site: FieldSite, settings: IdentitySettings, by_hand: str
) -> str | None:
    """Return why the call's own identity settings stop the rewrite, if they do."""
    for name, expected in (
        ("identity_strategy", settings.strategy),
        ("identity_type", settings.type),
    ):
        value = site.argument(name)
        if value is None:
            continue
        if not (isinstance(value, ast.Constant) and value.value == expected):
            return f"Left unchanged: the new form has no `{name}`, and the pass cannot match this value to the domain's `{expected}`. Remove `{name}` to use the domain's setting, or write `{by_hand}` on the type the field needs."
    return None


def _refused_options(site: FieldSite, settings: IdentitySettings) -> str | None:
    """Return why an option that the domain's identity type refuses stops the rewrite."""
    name = _TYPE_NAMES[settings.type]
    if settings.type != "string" and site.argument("choices") is not None:
        return f"Left unchanged: the old `choices` hold text, and the domain's identity type is `{name}`. Write the new field statement by hand, with `choices=` as a list of `{name}` values."
    for option in _REFUSED_OPTIONS[settings.type]:
        if site.argument(option) is not None:
            return f"Left unchanged: `{name}`, the domain's identity type, takes no `{option}`. Remove `{option}`, then run the command again."
    return None


def _own_function(
    site: FieldSite, settings: IdentitySettings
) -> tuple[str | None, str | None]:
    """Return the function that makes this identifier, and the reason to leave the call."""
    factory = site.argument("default_factory")
    if factory is not None:
        return site.segment(factory), None
    default = site.arguments.get("default")
    if default is not None:
        found = site.defaults.sort(default, None)
        if found is None:
            return None, unsorted_identifier_default_reason()
        text, is_factory = found
        return (text, None) if is_factory else (None, identifier_default_reason())
    function = site.argument("identity_function")
    if function is None or settings.strategy != "function":
        return None, None
    if isinstance(function, ast.Constant):
        return (
            None,
            "Left unchanged: `identity_function` is not a function. Write `field(identifier=True, default_factory=...)` by hand, with the function itself.",
        )
    return site.segment(function), None


def identifier_default_reason() -> str:
    """Return the reason to leave an identifier whose default is a value."""
    return "Left unchanged: an identifier takes no constant default and no `None`. Remove `default=`, or write `field(identifier=True, default_factory=...)` with a function."


def unsorted_identifier_default_reason() -> str:
    """Return the reason to leave an identifier whose default can be a value or a function."""
    return "Left unchanged: the pass cannot sort this default. When it is a function, write `field(identifier=True, default_factory=...)` by hand. When it is a value, remove `default=`, because an identifier takes no constant default."


def unset_identifier_reason() -> str:
    """Return the reason to leave an ``init=False`` identifier that nothing fills."""
    return "Left unchanged: `init=False` stops the caller from passing this identifier, and the new form generates no value. Remove `init=False`, or write `field(identifier=True, init=False, default_factory=...)` by hand with a function."


def held_type(identity_type: str) -> list[tuple[str, str]]:
    """Return the finding of a field that held text and now holds ``identity_type``."""
    if identity_type == "string":
        return []
    code = {
        "uuid": codes.FIELD_HOLDS_UUID,
        "integer": codes.FIELD_HOLDS_INT,
    }[identity_type]
    return [
        (
            code,
            f"The held type changes from text to `{_TYPE_NAMES[identity_type]}`. Check each comparison of this field with text.",
        )
    ]


def linked_identity(
    identifier: IdentifierField, settings: IdentitySettings | None
) -> tuple[str, bool] | None:
    """Return the type of ``identifier``, and whether an old link to it held text.

    ``settings`` are those of the domain that holds the identifier's class.
    ``None`` means the source does not settle the type.
    """
    kind = identifier.kind
    if kind in {"String", "Text"}:
        return "string", True
    if kind == "Integer":
        return "integer", False
    if kind in {"auto", "field", "Custom"}:
        annotated = _annotated_identity(_stated_type(identifier))
        if annotated is None:
            return None
        return annotated, kind == "auto" or annotated != "integer"
    if kind not in {None, "Auto", "Identifier"}:
        return None
    # Only ``Auto`` takes ``increment`` and ``identity_type``.
    arguments = identifier.arguments if kind == "Auto" else {}
    increment = arguments.get("increment")
    if increment is not None and not is_false(increment):
        settled = isinstance(increment, ast.Constant) and increment.value is True
        return ("integer", False) if settled else None
    generated = _generated_type(arguments.get("identity_type"), settings)
    if generated is None:
        return None
    return generated, kind is not None or generated != "integer"


def _generated_type(
    own: ast.expr | None, settings: IdentitySettings | None
) -> str | None:
    """Return the type that ``identity_type=`` states, else the type of the domain."""
    if own is None or is_false(own):
        return settings.type if settings is not None else None
    stated = own.value if isinstance(own, ast.Constant) else None
    return stated if isinstance(stated, str) and stated in _TYPE_NAMES else None


def _stated_type(identifier: IdentifierField) -> ast.expr | None:
    """Return the type that a ``Custom`` call names, or the annotation of another declaration."""
    if identifier.kind == "Custom":
        return identifier.arguments.get("python_type")
    return identifier.annotation


def _annotated_identity(annotation: ast.expr | None) -> str | None:
    name = dotted(annotation)[-1:] if annotation is not None else []
    return {"str": "string", "int": "integer", "UUID": "uuid"}.get("".join(name))


def _dropped_default(site: FieldSite, event_sourced: bool) -> list[str]:
    """Return what the rewrite does to the default of a time field, if it has one."""
    default = site.arguments.get("default")
    if default is None:
        default = site.argument("default_factory")
    if default is None:
        return []
    dropped = f"The rewrite drops the default `{site.segment(default)}`."
    return [dropped] if event_sourced else [dropped, _HOLDS_CONSTRUCTION_TIME]


def _newly_filled(site: FieldSite, on: str) -> list[str]:
    """Return the fix for a time field that the old form never filled, if this is one."""
    element = site.element
    if element in _MESSAGES | {"ValueObject"} and on == "create":
        return [
            _HOLDS_CONSTRUCTION_TIME,
            "Two value objects built from the same arguments at different times no longer compare equal. A stored instance that holds no time raises on load until a data migration fills it.",
        ]
    if element == "ProcessManager" or (
        element == "Projection" and site.elements.sets(site.cls, "cache")
    ):
        return ["The field now holds a time where each stored instance holds none."]
    return []
