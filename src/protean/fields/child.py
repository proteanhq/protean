"""Build a ``HasMany`` or ``HasOne`` field from an annotation that names a child entity.

An entity or aggregate field annotated ``list[Child]`` holds a list of child
entities, and one annotated ``Child`` or ``Child | None`` holds one child. The
field takes the ``field()`` options that have a meaning for a child. The
entity checks the required, count and validator options it records in
``ChildRules`` with its ``@invariant.post`` checks, and refuses a change to a
``frozen`` field at the call.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    NamedTuple,
    TypeAliasType,
    cast,
    get_args,
    get_origin,
)

from inflection import underscore
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields.association import Association, HasMany, HasOne, Reference
from protean.fields.base import FieldBase, normalize_field_renamed_from
from protean.fields.legal_types import (
    check_annotation,
    check_element_reference,
    refuse_pydantic_default,
)
from protean.fields.spec import (
    _UNSET,
    DEFERRED_FIELDS,
    _AnnotationReader,
    _FieldDeclaration,
    _plain_base_annotations,
    _resolve_nested,
    _split_optional,
    _type_name,
    associated_field_message,
    holds_forward_reference,
    mark_built_at_init,
)
from protean.utils import DomainObjects, _normalize_deprecated, fqn
from protean.utils.reflection import _FIELDS, _ID_FIELD_NAME, attributes

if TYPE_CHECKING:
    from protean.domain import Domain

_LIST_OPTIONS = frozenset(
    {
        "min_length",
        "max_length",
        "validators",
        "frozen",
        "init",
        "error_messages",
        "description",
        "deprecated",
        "renamed_from",
        "via",
    }
)
_COUNT_OPTIONS = frozenset({"min_length", "max_length"})
_SINGLE_OPTIONS = _LIST_OPTIONS - _COUNT_OPTIONS


class ChildRules(NamedTuple):
    """The rules a child entity field declares."""

    required: bool
    accepts_none: bool
    min_length: int | None
    max_length: int | None
    validators: tuple[Callable[[Any], Any], ...]
    frozen: bool
    init: bool
    error_messages: Mapping[str, str]


def _is_child_entity(annotation: Any) -> bool:
    return (
        isinstance(annotation, type)
        and getattr(annotation, "element_type", None) == DomainObjects.ENTITY
    )


def names_child_entity(annotation: Any) -> bool:
    """Return whether an entity class stands anywhere in ``annotation``."""
    if _is_child_entity(annotation):
        return True
    return any(names_child_entity(arg) for arg in get_args(annotation))


def child_shape(annotation: Any) -> tuple[type[Association], type, bool] | None:
    """Return the field class, the child class and whether ``None`` is accepted.

    ``list[Child]`` gives ``HasMany``, and ``Child`` or ``Child | None`` gives
    ``HasOne``. Returns ``None`` for every other annotation.
    """
    python_type, accepts_none = _split_optional(annotation)
    if _is_child_entity(python_type):
        return HasOne, python_type, accepts_none
    args = get_args(python_type)
    if (
        get_origin(python_type) is list
        and len(args) == 1
        and _is_child_entity(args[0])
        and not accepts_none
    ):
        return HasMany, args[0], False
    return None


def build_child_field(
    owner: str, name: str, annotation: Any, declared: Any
) -> Association:
    """Return the ``HasMany`` or ``HasOne`` field that ``annotation`` and ``declared`` declare.

    ``owner`` is the name of the class that declares field ``name``.
    ``declared`` is the field's ``field()`` call, its plain default, or
    ``_UNSET`` for a bare annotation.

    Raises:
        IncorrectUsageError: The annotation is not ``list[Child]``, ``Child``
            or ``Child | None``, it names an aggregate, the child is abstract,
            or the default or an option does not fit it.
    """
    # The owner is an aggregate or an entity, and both refuse an aggregate.
    check_element_reference(owner, DomainObjects.ENTITY, name, annotation)
    check_annotation(owner, name, annotation)
    shape = child_shape(annotation)
    if shape is None:
        python_type = _split_optional(annotation)[0]
        child = get_args(python_type)[0] if get_args(python_type) else python_type
        child_name = getattr(child, "__name__", _type_name(child))
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` is annotated `list[{child_name}] | None`. "
            f"A list of child entities is never `None`, and an empty list holds "
            f"no children. Write `{owner}.{name}: list[{child_name}] = "
            f"field(default_factory=list)`."
        )
    field_cls, child, accepts_none = shape
    if getattr(getattr(child, "meta_", None), "abstract", False):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` names the abstract entity "
            f"`{child.__name__}`. A child field holds a concrete entity."
        )
    if isinstance(declared, FieldInfo):
        refuse_pydantic_default(owner, name, annotation)
    if isinstance(declared, _FieldDeclaration):
        default, factory, options = (
            declared.default,
            declared.default_factory,
            declared.options,
        )
    else:
        default, factory, options = declared, None, {}

    _check_option_names(owner, name, field_cls, child, options)
    if field_cls is HasMany:
        required = _list_required(owner, name, child, default, factory)
    else:
        required = _single_required(owner, name, child, default, factory, accepts_none)
        if accepts_none and options.get("init", True) is False:
            # No caller can set the field, so its value is `None` until code
            # inside the aggregate assigns one.
            required = False
    rules = ChildRules(
        required=required,
        accepts_none=accepts_none,
        min_length=options.get("min_length"),
        max_length=options.get("max_length"),
        validators=tuple(options.get("validators", ())),
        frozen=bool(options.get("frozen", False)),
        init=options.get("init", True) is not False,
        error_messages=_error_messages(owner, name, options.get("error_messages")),
    )
    _check_rules(owner, name, rules)

    via = options.get("via")
    if via is not None and (
        not isinstance(via, str) or not via.isidentifier() or "__" in via
    ):
        # A query reads ``__`` in a name as a lookup, such as ``price__gte``.
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `via` as `{via!r}`. `via` "
            f"takes a name for a new attribute of `{child.__name__}`, with no "
            f"`__` in it."
        )
    descriptor = field_cls(child, via=via, description=options.get("description"))
    descriptor._from_annotation = True  # type: ignore[attr-defined]
    descriptor._child_rules = rules  # type: ignore[attr-defined]
    descriptor.deprecated = _normalize_deprecated(options.get("deprecated"))  # type: ignore[attr-defined]
    descriptor.renamed_from = normalize_field_renamed_from(  # type: ignore[attr-defined]
        options.get("renamed_from")
    )
    return descriptor


def _error_messages(owner: str, name: str, value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `error_messages` as "
            f"`{value!r}`. `error_messages` takes a dict of texts by check name."
        )
    return dict(value)


def _check_option_names(
    owner: str,
    name: str,
    field_cls: type[Association],
    child: type,
    options: Mapping[str, Any],
) -> None:
    allowed = _LIST_OPTIONS if field_cls is HasMany else _SINGLE_OPTIONS
    for keyword in options:
        if keyword in allowed:
            continue
        if keyword in _COUNT_OPTIONS:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` holds one `{child.__name__}` and "
                f"declares `{keyword}`. `{keyword}` fits only a child list, "
                f"`list[{child.__name__}]`."
            )
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` holds a child entity and declares "
            f"`{keyword}`, which a child entity field does not take. It takes "
            f"{', '.join(f'`{option}`' for option in sorted(allowed))}."
        )


def _list_required(
    owner: str, name: str, child: type, default: Any, factory: Any
) -> bool:
    written = f"`{name}: list[{child.__name__}] = field(default_factory=list)`"
    if factory is not None and factory is not list:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` holds a list of child entities and "
            f"declares a default factory other than `list`. Write {written}."
        )
    if default is not _UNSET:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` holds a list of child entities and "
            f"has the default `{default!r}`. Write {written} for an optional "
            f"list."
        )
    return factory is None


def _single_required(
    owner: str,
    name: str,
    child: type,
    default: Any,
    factory: Any,
    accepts_none: bool,
) -> bool:
    if factory is not None or (default is not _UNSET and default is not None):
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` holds one `{child.__name__}` and "
            f"declares a default other than `None`. Write "
            f"`{name}: {child.__name__} | None = None` for an optional child."
        )
    if default is None and not accepts_none:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` has the default `None`, and its "
            f"annotation `{child.__name__}` does not accept `None`. Annotate it "
            f"as `{child.__name__} | None`."
        )
    return default is _UNSET


def _check_rules(owner: str, name: str, rules: ChildRules) -> None:
    for keyword in _COUNT_OPTIONS:
        count = getattr(rules, keyword)
        if count is not None and (type(count) is not int or count < 0):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares `{keyword}` as "
                f"`{count!r}`. `{keyword}` takes a whole number of zero or more."
            )
    # A required list with no ``min_length`` holds at least one child.
    minimum = rules.min_length if rules.min_length is not None else int(rules.required)
    if rules.max_length is not None and minimum > rules.max_length:
        declared_minimum = (
            f"declares `min_length` as {minimum}"
            if rules.min_length is not None
            else "is required, so it holds at least 1 child"
        )
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` {declared_minimum}, above its "
            f"`max_length` of {rules.max_length}, so no list fits."
        )
    for validator in rules.validators:
        if not callable(validator):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares the validator "
                f"`{validator!r}`, which is not callable."
            )
    if not rules.init and rules.required:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` declares `init=False` and has no "
            f"default, so no value can set it. Give it a default."
        )
    _check_error_messages(owner, name, rules)


def _check_error_messages(owner: str, name: str, rules: ChildRules) -> None:
    keys = {
        "required": rules.required,
        "min_length": rules.min_length is not None,
        "max_length": rules.max_length is not None,
        "frozen": rules.frozen,
    }
    for key, text in rules.error_messages.items():
        if not keys.get(key, False):
            declared = ", ".join(f"`{k}`" for k, held in keys.items() if held)
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares an `error_messages` text "
                f"under `{key}`, which names no check the field has. Its checks "
                f"are {declared or 'none'}."
            )
        if not isinstance(text, str):
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares the `error_messages` text "
                f"`{text!r}` under `{key}`. A text is a string."
            )
        try:
            _format(text, key, getattr(rules, key, None))
        except (KeyError, IndexError, ValueError, AttributeError, TypeError) as exc:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner}` declares the `error_messages` text "
                f"`{text}` under `{key}`, which does not format. Only "
                f"`min_length` and `max_length` texts take a placeholder, their "
                f"own key in braces."
            ) from exc


def _format(text: str, key: str, value: Any) -> str:
    if key in _COUNT_OPTIONS:
        return text.format(**{key: value})
    return text.format()


def _text(rules: ChildRules, key: str, default: str) -> str:
    text = rules.error_messages.get(key)
    return default if text is None else _format(text, key, getattr(rules, key, None))


def child_rules(field_obj: Any) -> ChildRules | None:
    """Return the rules of a child entity field, or ``None`` for any other field."""
    return getattr(field_obj, "_child_rules", None)


def frozen_text(field_obj: Any) -> str | None:
    """Return the message for a change to a frozen child entity field, or ``None`` when it is not frozen."""
    rules = child_rules(field_obj)
    if rules is None or not rules.frozen:
        return None
    return _text(rules, "frozen", "is frozen and cannot be changed")


def child_rule_errors(entity: Any) -> dict[str, list[str]]:
    """Return the messages of each child entity field of ``entity`` that breaks its rules, by field."""
    errors: dict[str, list[str]] = {}
    holders: dict[tuple[type, Any], str] = {}
    declared = getattr(type(entity), _FIELDS, {})
    if not any(child_rules(field_obj) for field_obj in declared.values()):
        return errors
    for name, field_obj in declared.items():
        if isinstance(field_obj, (HasMany, HasOne)) and child_rules(field_obj) is None:
            # A field declared with ``HasMany`` or ``HasOne`` raises nothing, as
            # before child fields took annotations. Its children still count
            # as held.
            _holder_messages(field_obj, name, getattr(entity, name), holders)
    for name, field_obj in declared.items():
        rules = child_rules(field_obj)
        if rules is None:
            continue
        value = getattr(entity, name)
        messages = _holder_messages(field_obj, name, value, holders)
        messages.extend(_field_messages(rules, field_obj, value))
        if messages:
            errors[name] = messages
    return errors


def _holder_messages(
    field_obj: Any, name: str, value: Any, holders: dict[tuple[type, Any], str]
) -> list[str]:
    """Return a message for each child in ``value`` that a field already holds, and record the others in ``holders`` under ``name``.

    A save stores one row for a child, so a child held twice would load once.
    """
    children = list(value or []) if isinstance(field_obj, HasMany) else [value]
    messages: list[str] = []
    own: set[tuple[type, Any]] = set()
    for child in children:
        if child is None:
            continue
        identity = _identity(child)
        # An unsaved child can have a ``None`` identifier, so it counts by its
        # object. The list keeps the object alive, so its ``id()`` stays unique.
        key = (
            type(child),
            identity if identity is not None else ("unsaved", id(child)),
        )
        if key in own:
            where = "twice"
        elif key in holders:
            where = f"as `{holders[key]}` does"
        else:
            holders[key] = name
            own.add(key)
            continue
        held = f"`{identity}`" if identity is not None else "unsaved child"
        message = (
            f"holds the `{type(child).__name__}` {held} {where}. A child "
            f"sits in one field of its parent, once"
        )
        if message not in messages:
            messages.append(message)
    return messages


def _identity(child: Any) -> Any:
    if not hasattr(child, _ID_FIELD_NAME):
        return None
    return getattr(child, getattr(child, _ID_FIELD_NAME), None)


def _field_messages(rules: ChildRules, field_obj: Any, value: Any) -> list[str]:
    if isinstance(field_obj, HasMany):
        items = list(value or [])
        if rules.required and rules.min_length is None and not items:
            return [_text(rules, "required", "is required")]
        if rules.min_length is not None and len(items) < rules.min_length:
            return [
                _text(
                    rules,
                    "min_length",
                    f"should have at least {_items(rules.min_length)}",
                )
            ]
        if rules.max_length is not None and len(items) > rules.max_length:
            return [
                _text(
                    rules,
                    "max_length",
                    f"should have at most {_items(rules.max_length)}",
                )
            ]
        value = items
    elif value is None:
        return [_text(rules, "required", "is required")] if rules.required else []
    return _validator_messages(rules, value)


def _items(count: int) -> str:
    return f"{count} item" if count == 1 else f"{count} items"


def _validator_messages(rules: ChildRules, value: Any) -> list[str]:
    messages: list[str] = []
    for validator in rules.validators:
        try:
            validator(value)
        except ValidationError as err:
            found = err.messages
            if isinstance(found, dict):
                messages.extend(str(m) for ms in found.values() for m in ms)
            elif isinstance(found, list):
                messages.extend(str(m) for m in found)
            else:
                messages.append(str(found))
        except ValueError as err:
            messages.append(str(err))
    return messages


def build_child_fields(cls: type) -> dict[str, Any]:
    """Replace each own annotation of ``cls`` that names a child entity with its field.

    An annotation that holds a name that does not resolve yet stays, and
    ``Domain.init()`` builds its field. The field replaces the annotation and
    the class attribute, and the checks against the child's own fields run.
    Returns the evaluated annotations that stay on ``cls``.

    Raises:
        IncorrectUsageError: The annotation is not a legal child entity
            form, its default or an option does not fit, or the child
            declares a field under the name of the link or of the parent
            object.
    """
    own_annots = inspect.get_annotations(cls)
    reader = _AnnotationReader(cls, own_annots)
    namespace = vars(cls)
    built: list[str] = []
    plain_defaults: set[str] = set()
    evaluated: dict[str, Any] = {}
    for name, raw in own_annots.items():
        if name.startswith("_") or name in _descriptor_names(cls):
            continue
        annotation = _resolve_nested(reader.evaluate(raw), reader)
        evaluated[name] = annotation
        check_element_reference(
            cls.__name__, getattr(cls, "element_type", None), name, annotation
        )
        refuse_shared_child_type(cls.__name__, name, annotation)
        if not _is_child_annotation(annotation):
            continue
        declared = namespace.get(name, _UNSET)
        descriptor = build_child_field(cls.__name__, name, annotation, declared)
        if declared is not _UNSET and not isinstance(declared, _FieldDeclaration):
            plain_defaults.add(name)
        install_child_field(cls, name, descriptor)
        check_child_clashes(cls, name, descriptor)
        built.append(name)
        del evaluated[name]
    if built:
        held = plain_defaults | _names_on_plain_bases(cls, built)
        _drop_built_annotations(cls, own_annots, built, held)
        evaluated.update(dict.fromkeys(held, ClassVar[Any]))
    return evaluated


def hide_mixin_annotations(cls: type) -> None:
    """Keep Pydantic from building a model field over a field object such as ``HasMany(...)``.

    It hides a plain mixin's annotation when ``cls``, or a class before the mixin
    in the MRO, holds a field object under the same name.
    """
    own_annots = inspect.get_annotations(cls)
    hidden: dict[str, Any] = {}
    for mixin, fields in _plain_base_annotations(cls, own_annots):
        before_mixin = cls.__mro__[: cls.__mro__.index(mixin)]
        for name in fields:
            holder = next((held for held in before_mixin if name in vars(held)), None)
            if holder is not None and isinstance(vars(holder)[name], FieldBase):
                hidden[name] = ClassVar[Any]
    if hidden:
        cls.__annotations__ = {**own_annots, **hidden}


def _names_on_plain_bases(cls: type, names: Iterable[str]) -> set[str]:
    """Return the names in ``names`` that a base of ``cls`` outside Pydantic annotates."""
    annotated: set[str] = set()
    for base in cls.__mro__[1:]:
        if not issubclass(base, BaseModel):
            annotated.update(inspect.get_annotations(base))
    return annotated.intersection(names)


def refuse_shared_child_type(owner: str, name: str, annotation: Any) -> None:
    """Raise when ``annotation`` is a ``type`` statement whose value names a child entity.

    A value that does not evaluate yet is left to the legal-type check.

    Raises:
        IncorrectUsageError: The shared type names a child entity.
    """
    if not isinstance(annotation, TypeAliasType):
        return
    try:
        value = annotation.__value__
    except Exception:  # noqa: BLE001 - the legal-type check reports the error
        return
    if get_origin(value) is Annotated:
        value = get_args(value)[0]
    if names_child_entity(value):
        raise IncorrectUsageError(
            associated_field_message(owner, name, _type_name(value))
        )


def _is_child_annotation(annotation: Any) -> bool:
    """Return whether an evaluated annotation names a child entity outside a ``ClassVar``."""
    if holds_forward_reference(annotation) or not names_child_entity(annotation):
        return False
    return annotation is not ClassVar and get_origin(annotation) is not ClassVar


def _drop_built_annotations(
    cls: type, own_annots: Mapping[str, Any], built: list[str], held: set[str]
) -> None:
    """Remove the annotations of the built child fields from ``cls``.

    A name in ``held`` has a ``ClassVar`` annotation until ``drop_placeholders`` runs.
    """
    annots = dict(own_annots)
    for name in built:
        if name in held:
            # Pydantic took the plain default for a field before this hook ran,
            # and refuses an attribute with no annotation. It also builds a field
            # from the annotation of a plain mixin. A ``ClassVar`` annotation on
            # ``cls`` prevents both.
            annots[name] = ClassVar[Any]
        else:
            del annots[name]
    cls.__annotations__ = annots
    if held:
        cls.__protean_child_placeholders__ = held  # type: ignore[attr-defined]


def drop_placeholders(cls: Any) -> None:
    """Remove the ``ClassVar`` annotations that ``build_child_fields`` left for Pydantic.

    A field object that ``hide_mixin_annotations`` hid also leaves the model's
    class variables, because an instance cannot assign a class variable.
    """
    cls.__class_vars__.difference_update(
        [
            name
            for name in cls.__class_vars__
            if isinstance(inspect.getattr_static(cls, name, None), FieldBase)
        ]
    )
    names = vars(cls).get("__protean_child_placeholders__")
    if not names:
        return
    annots = dict(inspect.get_annotations(cls))
    for name in names:
        annots.pop(name, None)
        cls.__class_vars__.discard(name)
    cls.__annotations__ = annots
    delattr(cls, "__protean_child_placeholders__")


def _descriptor_names(cls: type) -> set[str]:
    return {
        name
        for name, value in vars(cls).items()
        if isinstance(value, (Association, Reference))
    }


def install_child_field(cls: type, name: str, descriptor: Association) -> None:
    """Set ``descriptor`` on ``cls`` as field ``name``, in place of its annotation."""
    deferred = vars(cls).get(DEFERRED_FIELDS)
    if deferred is not None:
        deferred.pop(name, None)
    setattr(cls, name, descriptor)
    descriptor.__set_name__(cls, name)


def replace_with_child_field(
    domain: Domain, cls: Any, name: str, annotation: Any
) -> None:
    """Replace the Pydantic field ``name`` of the built class ``cls`` with its child entity field.

    ``cls`` stays as it is when the field is refused. The caller rebuilds the model.

    Raises:
        IncorrectUsageError: As ``build_child_fields`` raises.
    """
    descriptor = late_child_field(domain, cls, name, annotation)
    install_late_child_field(cls, name, descriptor)


def late_child_field(
    domain: Domain, cls: Any, name: str, annotation: Any
) -> Association:
    """Return the child entity field that replaces the Pydantic field ``name`` of the built class ``cls``.

    ``install_late_child_field`` puts it on ``cls``.

    Raises:
        IncorrectUsageError: As ``build_child_fields`` raises.
    """
    deferred = vars(cls).get(DEFERRED_FIELDS) or {}
    if name in deferred:
        declared = deferred[name]
    else:
        finfo = cls.model_fields[name]
        declared = _UNSET if finfo.is_required() else finfo.default
    descriptor = build_child_field(cls.__name__, name, annotation, declared)
    descriptor._resolve_to_cls(domain, descriptor.to_cls, cls)  # type: ignore[arg-type]
    check_child_clashes(cls, name, descriptor)
    return descriptor


def install_late_child_field(cls: Any, name: str, descriptor: Association) -> None:
    """Put the field that ``late_child_field`` returned on ``cls``, in place of the Pydantic field ``name``.

    The caller rebuilds the model.
    """
    cls.__pydantic_fields__.pop(name, None)
    annots = dict(inspect.get_annotations(cls))
    annots.pop(name, None)
    cls.__annotations__ = annots
    meta = dict(getattr(cls, "__protean_field_meta__", {}))
    if meta.pop(name, None) is not None:
        cls.__protean_field_meta__ = meta
    install_child_field(cls, name, descriptor)
    getattr(cls, _FIELDS)[name] = descriptor
    mark_built_at_init(cls, name)


def link_name(owner: type, descriptor: Association) -> str:
    """Return the name of the child attribute that holds the identifier of ``owner``."""
    return descriptor._linked_attribute(owner)


def check_child_clashes(owner: type, name: str, descriptor: Association) -> None:
    """Raise when the link or the parent object of field ``name`` takes the name of a child field.

    Raises:
        IncorrectUsageError: ``via`` names the parent object, or the child
            declares a field or stores an attribute named like the link, or
            declares a field other than its generated ``Reference`` named like
            the parent object.
    """
    child = descriptor.to_cls
    # Each caller passes a field whose child class is resolved.
    assert not isinstance(child, str)
    link = link_name(owner, descriptor)
    parent_object = underscore(owner.__name__)
    if link == parent_object:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner.__name__}` names its link `{link}` with "
            f"`via`, and `{child.__name__}.{parent_object}` holds the "
            f"{parent_object} object. Name another link with `via`."
        )
    taken = _child_names(child, parent_object)
    # A declared ``Reference`` stores its own link, so the field it sits
    # under is the name the user wrote.
    if parent_object in taken:
        declared = getattr(child, _FIELDS, {}).get(parent_object)
        if isinstance(declared, Reference) and same_target(declared.to_cls, owner):
            raise _declared_reference_error(owner, name, child, link, parent_object)
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner.__name__}` gives each `{child.__name__}` "
            f"its {parent_object} as `{child.__name__}.{parent_object}`, and "
            f"`{child.__name__}` declares `{parent_object}` itself. Rename "
            f"`{child.__name__}.{parent_object}`."
        )
    if link in taken and descriptor.via:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner.__name__}` names its link `{link}` with "
            f"`via`, and `{child.__name__}.{link}` already exists. Name another "
            f"link with `via`."
        )
    if link in taken:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner.__name__}` links each `{child.__name__}` "
            f"to its {parent_object} through `{child.__name__}.{link}`, and "
            f"`{child.__name__}` declares `{link}` itself. Remove "
            f"`{child.__name__}.{link}`, or name another link with `via`."
        )


def _declared_reference_error(
    owner: type, name: str, child: type, link: str, fname: str
) -> IncorrectUsageError:
    return IncorrectUsageError(
        f"Field `{name}` of `{owner.__name__}` links each `{child.__name__}` "
        f"to its {underscore(owner.__name__)} through `{child.__name__}.{link}`, "
        f"and `{child.__name__}.{fname}` declares a `Reference` to "
        f"`{owner.__name__}` itself. Remove `{child.__name__}.{fname}`. The "
        f"link to the parent comes from the parent's field, and `via` names it."
    )


def _child_names(child: type, parent_object: str) -> set[str]:
    """Return the names ``child`` uses, other than its generated parent ``Reference`` and that ``Reference``'s links.

    The names are the fields, the stored attributes, the class attributes
    and methods, and the methods each child ``HasMany`` field adds.
    """
    child_fields = getattr(child, _FIELDS, {})
    names = set(attributes(child)) | set(dir(child))
    generated = child_fields.get(parent_object)
    if isinstance(generated, Reference) and getattr(
        generated, "_auto_generated", False
    ):
        child_fields = {k: v for k, v in child_fields.items() if v is not generated}
        names.discard(parent_object)
        names -= {link for link, _ in generated.link_fields()}
    names |= set(child_fields)
    for fname, field_obj in child_fields.items():
        if isinstance(field_obj, HasMany):
            names |= {
                f"{prefix}_{fname}"
                for prefix in ("add", "remove", "get_one_from", "filter")
            }
    return names


def wire_child_links(domain: Domain) -> None:
    """Give each child entity the link and the parent object that its parent's field reads.

    The child's generated ``Reference`` holds one link per name its parent's
    fields read. When a descriptor field sets a ``via`` that the child declares,
    the own link is the one of the first field with no ``via``, or of the first
    descriptor field when each sets ``via``. Otherwise the own link is the one of
    the first field, and descriptor fields go before fields built from an
    annotation. Each other name is an extra link. The ``via`` of a
    descriptor field that the child does not declare gets no link. Running it
    again changes nothing.

    Raises:
        IncorrectUsageError: A child of a field built from an annotation
            declares a ``Reference`` to its parent, or a field under the
            link or parent object name, or more than one field of a parent reads one
            link. A child of a ``HasMany`` or ``HasOne`` descriptor declares
            a ``Reference`` to its parent under another name than
            ``<parent>`` or holding another link, or another kind of field
            named ``<parent>``.
    """
    associations = list(_resolved_associations(domain))
    claims: dict[tuple[int, str], tuple[type, str]] = {}
    for owner, name, field_obj in associations:
        if not getattr(field_obj, "_from_annotation", False):
            _check_descriptor_link(owner, name, field_obj, claims)
    _wire_descriptor_links(domain, associations)
    for owner, name, field_obj in associations:
        if getattr(field_obj, "_from_annotation", False):
            _wire_annotation_link(domain, owner, name, field_obj, claims)


def _resolved_associations(domain: Domain) -> Iterator[tuple[type, str, Association]]:
    """Yield each ``HasOne`` and ``HasMany`` field of a registered aggregate or entity whose child class is resolved."""
    for records in (domain.registry.aggregates, domain.registry.entities):
        for record in list(records.values()):
            owner = record.cls
            for name, field_obj in list(getattr(owner, _FIELDS, {}).items()):
                if isinstance(field_obj, Association) and not isinstance(
                    field_obj.to_cls, str
                ):
                    yield owner, name, field_obj


def _wire_descriptor_links(
    domain: Domain, associations: Iterable[tuple[type, str, Association]]
) -> None:
    """Make each generated ``Reference`` hold the declared ``via`` links of the descriptor fields."""
    held: dict[int, list[tuple[type, Association]]] = {}
    for owner, _, field_obj in associations:
        reference = _generated_reference(owner, field_obj.to_cls)
        if reference is not None:
            held.setdefault(id(reference), []).append((owner, field_obj))
    for holders in held.values():
        # Descriptor fields go first, in the order the parent declares them.
        holders.sort(key=lambda holder: getattr(holder[1], "_from_annotation", False))
        _wire_shared_reference(domain, holders)


def _generated_reference(owner: type, child: Any) -> Reference | None:
    reference = getattr(child, _FIELDS, {}).get(underscore(owner.__name__))
    if (
        isinstance(reference, Reference)
        and getattr(reference, "_auto_generated", False)
        and same_target(reference.to_cls, owner)
    ):
        return reference
    return None


def _wire_shared_reference(
    domain: Domain, holders: list[tuple[type, Association]]
) -> None:
    """Give the ``Reference`` that ``holders`` read the declared ``via`` links of its descriptor fields."""
    owner, first = holders[0]
    child = cast(Any, first.to_cls)
    vias = [
        field_obj.via
        for _, field_obj in holders
        if field_obj.via
        and not getattr(field_obj, "_from_annotation", False)
        and field_obj.via in child.model_fields
    ]
    if not vias:
        return
    defaults = [
        link_name(owner, field_obj) for _, field_obj in holders if not field_obj.via
    ]
    reference = cast(Reference, _generated_reference(owner, child))
    own = (defaults or vias)[0]
    changed = False
    # A ``via`` can name the default link. The declared field then replaces the
    # shadow field.
    if reference.attribute_name != own or (
        own in vias and own not in reference._declared_links
    ):
        _rename_link(reference, child, own)
        changed = True
    for via in vias:
        if via != own and via not in reference.extra_links:
            reference.add_extra_link(child, via)
            changed = True
    if changed:
        domain._replace_element_by_class(child)


def _declared_parent_references(owner: type, child: type) -> dict[str, Reference]:
    return {
        fname: fobj
        for fname, fobj in getattr(child, _FIELDS, {}).items()
        if isinstance(fobj, Reference)
        and fobj.to_cls is owner
        and not getattr(fobj, "_auto_generated", False)
    }


def _wire_annotation_link(
    domain: Domain,
    owner: type,
    name: str,
    descriptor: Association,
    claims: dict[tuple[int, str], tuple[type, str]],
) -> None:
    child: Any = descriptor.to_cls
    link = link_name(owner, descriptor)
    for fname in _declared_parent_references(owner, child):
        raise _declared_reference_error(owner, name, child, link, fname)
    check_child_clashes(owner, name, descriptor)

    parent_object = underscore(owner.__name__)
    reference = getattr(child, _FIELDS).get(parent_object)
    if reference is None:
        reference = Reference(owner)
        reference._auto_generated = True
        setattr(child, parent_object, reference)
        reference.__set_name__(child, parent_object)
        getattr(child, _FIELDS)[parent_object] = reference
        # The entity factory bound the shadows of the child's own references
        # before this one existed, and a save reads the shadow's names.
        shadow_name, shadow = reference.get_shadow_field()
        if shadow_name is not None:
            shadow.__set_name__(child, shadow_name)
    assert isinstance(reference, Reference)

    first = not any(key[0] == id(reference) for key in claims)
    _claim_link(claims, reference, link, owner, name, child)
    if not descriptor.via:
        reference._annotation_link = link
    if reference.attribute_name == link or link in reference.extra_links:
        return
    if first:
        _rename_link(reference, child, link)
    else:
        reference.add_extra_link(child, link)
    domain._replace_element_by_class(child)


def _claim_link(
    claims: dict[tuple[int, str], tuple[type, str]],
    reference: Reference,
    link: str,
    owner: type,
    name: str,
    child: Any,
) -> None:
    """Record that field ``name`` of ``owner`` reads ``link``, and raise when another field reads it.

    Raises:
        IncorrectUsageError: Another field already reads ``link``, so a load
            would put each child in both fields.
    """
    holder = claims.setdefault((id(reference), link), (owner, name))
    if holder == (owner, name):
        return
    other_owner, other_name = holder
    raise IncorrectUsageError(
        f"Fields `{other_owner.__name__}.{other_name}` and "
        f"`{owner.__name__}.{name}` both link each `{child.__name__}` through "
        f"`{child.__name__}.{link}`, so a load would put every child in both. "
        f"Give `{owner.__name__}.{name}` its own link with `via`."
    )


def _rename_link(reference: Reference, child: type, link: str) -> None:
    old = reference.attribute_name
    if old is not None and isinstance(vars(child).get(old), type(reference.relation)):
        delattr(child, old)
    reference.referenced_as = link
    reference.attribute_name = link
    reference.relation = type(reference.relation)(reference)
    reference._bind_link(child, link, reference.relation)


def _check_descriptor_link(
    owner: type,
    name: str,
    descriptor: Association,
    claims: dict[tuple[int, str], tuple[type, str]],
) -> None:
    child: Any = descriptor.to_cls
    link = link_name(owner, descriptor)
    parent_object = underscore(owner.__name__)
    expected = (
        f"`{child.__name__}` links to `{owner.__name__}` through a `Reference` "
        f"named `{parent_object}` that holds the link `{link}`"
    )
    for fname, reference in _declared_parent_references(owner, child).items():
        held = reference.get_attribute_name()
        if fname != parent_object or held != link:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner.__name__}` cannot link to "
                f"`{child.__name__}.{fname}`, a `Reference` that holds the link "
                f"`{held}`. {expected}. Rename `{child.__name__}.{fname}` to "
                f"`{parent_object}`, and give it the link `{link}`."
            )
    other = getattr(child, _FIELDS, {}).get(parent_object)
    if not isinstance(other, Reference) or not same_target(other.to_cls, owner):
        if other is not None:
            raise IncorrectUsageError(
                f"Field `{name}` of `{owner.__name__}` gives each `{child.__name__}` "
                f"its {parent_object} as `{child.__name__}.{parent_object}`, and "
                f"`{child.__name__}` declares `{parent_object}` as a field that does "
                f"not refer to `{owner.__name__}`. {expected}. Rename `{child.__name__}.{parent_object}`."
            )
        return
    # The descriptor field reads this link, so a field built from an
    # annotation that holds the same child needs its own link.
    claims.setdefault((id(other), link), (owner, name))


def same_target(target: Any, other: Any) -> bool:
    """Return whether two ``Reference`` targets, each a class or a class name, name one class.

    Two classes match only when they are the same class. A name matches a
    class by its class name or its fully qualified name. Two names match when
    they are equal, or when either is a bare class name and the class names
    are equal.
    """
    if not isinstance(target, str) and not isinstance(other, str):
        return target is other
    if isinstance(target, str) and isinstance(other, str):
        if target == other:
            return True
        if "." in target and "." in other:
            return False
        return target.rsplit(".", 1)[-1] == other.rsplit(".", 1)[-1]
    name, cls = (target, other) if isinstance(target, str) else (other, target)
    return name in (cls.__name__, fqn(cls))
