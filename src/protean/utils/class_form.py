"""Read the class keywords of an element class statement and register the class.

``class Order(Aggregate, domain=shop, stream_category="orders")`` declares an
aggregate. :class:`~protean.utils.container.OptionsMixin` calls
:func:`prepare_element_class` when Python creates the class. The function checks
the keywords, builds ``meta_`` and resolves the domain. The class then registers
in that domain through the same factory as the decorator form.
"""

import copy
import difflib
import re
import warnings
import weakref
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from types import FunctionType
from typing import TYPE_CHECKING, Any, get_args, override

from pydantic import BaseModel, ConfigDict
from pydantic._internal._decorators import (
    DecoratorInfos,
    ModelValidatorDecoratorInfo,
    PydanticDescriptorProxy,
    mro_for_bases,
)
from pydantic._internal._model_construction import (
    ModelMetaclass,
    build_lenient_weakvaluedict,
)
from pydantic._internal._typing_extra import parent_frame_namespace
from pydantic.fields import ComputedFieldInfo

from protean._deprecation import external_stacklevel, warn_from_registry
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import DomainObjects, _normalize_deprecated, folders
from protean.utils.container import Options

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.utils.container import OptionsMixin

# A class the framework builds on an element base for its own use, such as a
# database model an adapter derives, holds this name in its own ``__dict__``. It
# registers in no domain at class creation. A subclass does not inherit it,
# because only the class's own ``__dict__`` is read.
FRAMEWORK_BUILT = "__protean_framework_built__"

# Holds the source class on a class whose fields Protean copies from it.
COPIED_FROM = "__protean_copied_from__"

# The names of the value object fields that a framework aggregate stores in one
# column each. The registered class is a subclass, so a subclass inherits it.
STORED_WHOLE = "__protean_stored_whole__"

# The class keywords of a class statement, in the names the decorator takes,
# without ``domain``. ``domain.register(cls)`` passes them to the factory.
CLASS_KEYWORDS = "__protean_class_keywords__"

# The domain a class statement gave the class through ``domain=``, a base class
# or its ``part_of`` class. A decorator or ``domain.register()`` never sets it.
CLASS_DOMAIN = "__protean_class_domain__"

# Set while a class waits to register at the end of its creation.
_PENDING_REGISTRATION = "__protean_pending_registration__"
# Set while a folder candidate waits for the end of its creation. The value says
# whether the running traversals collect it.
_PENDING_CANDIDATE = "__protean_pending_candidate__"

# The domain that registered the class last. Only the class's own ``__dict__``
# is read, so a subclass holds no domain until it registers.
HELD_BY = "__protean_held_by__"

# The domain a class registered in after that domain's ``init()``. The class
# waits for the next ``init()`` of that domain.
PENDING_INIT = "__protean_pending_init__"

# A function a domain sets on a class it holds carries this name set to
# ``True``, so a restore removes the function.
ADDED_BY_DOMAIN = "__protean_added_by_domain__"

# The domains that mapped an event class with ``register_external_event()``.
EXTERNAL_EVENT = "__protean_external_event__"

# The renames a registered database model declares, keyed by domain name. The
# value is a dict, so SQLAlchemy and elasticsearch-dsl map no column or field
# for it.
STORED_NAME_RENAMES = "_protean_stored_name_renames"

# The rename strings registration removed from a database model, keyed by
# attribute name. The check on a subclass reads them.
RENAME_STRINGS = "_protean_rename_strings"

# The field objects and the field specs of a class, which reference resolution
# changes in place.
_FIELDS = "__container_fields__"
_FIELD_META = "__protean_field_meta__"

# The type string and the mappers follow the rule for mapped classes, so a
# snapshot neither records nor restores them.
_NOT_SNAPSHOT = frozenset(
    {"__dict__", "__weakref__", "__type__", EXTERNAL_EVENT, HELD_BY, PENDING_INIT}
)
# The attributes a domain adds to a class it holds. A restore removes these and
# any added field, and leaves other added attributes, such as a test's patch.
_ADDED_BY_DOMAIN = frozenset(
    {
        HELD_BY,
        PENDING_INIT,
        "_fact_event_cls",
        "_transition_event_cls",
        "_deprecated_options",
        "_deprecated_options_used",
        "_stream_category_from_aggregate",
        "_stream_categories_from_aggregates",
        "__version__",
        STORED_NAME_RENAMES,
        RENAME_STRINGS,
        # Before Python 3.14, reading ``cls.__annotations__`` stores an empty
        # dict on a class that declared no annotations.
        "__annotations__",
    }
)

# Every concrete class a class statement created with no domain, or with a
# domain outside every claimed folder, in creation order. Folder assignment at
# ``init()`` reads it.
_folder_candidates: "weakref.WeakKeyDictionary[type, None]" = (
    weakref.WeakKeyDictionary()
)

# One list per running traversal. Each list collects the candidates the
# traversal creates.
_collectors: list[list[type]] = []

# The Elasticsearch ``Document`` metaclass passes no keywords to
# ``__init_subclass__``, so the model metaclass hands them over in the namespace.
PASSED_KEYWORDS = "__protean_passed_keywords__"

# ``domain/resolver.py`` writes ``aggregate_cluster`` at ``init()``.
_FRAMEWORK_SET_OPTIONS = frozenset({"aggregate_cluster"})

# ``is_event_sourced`` is the key ``meta_`` holds. The class keyword is
# ``event_sourced``.
_STORAGE_ONLY_OPTIONS = frozenset({"is_event_sourced"})

_UNIVERSAL_KEYWORDS = ("abstract", "deprecated", "domain")

_PYDANTIC_SETTINGS = frozenset(ConfigDict.__annotations__)

# With another value than Protean's, each of these settings lets an element accept
# undeclared values or hold unchecked ones.
_GUARANTEE_SETTINGS = ("extra", "validate_assignment", "validate_default")

# Holds the ``DecoratorInfos`` of the ``BaseModel`` class that the decorator form
# copied into a class.
_COPIED_DECORATORS = "__protean_copied_decorators__"


def public_options(cls: "type[OptionsMixin]") -> list[str]:
    """Return the class keywords that the element kind of *cls* takes."""
    defaults = [name for name, _ in cls._default_options]
    names = [
        name
        for name in defaults
        if name not in cls._internal_options
        and name not in _FRAMEWORK_SET_OPTIONS
        and name not in _STORAGE_ONLY_OPTIONS
        and name not in _derived_options(cls)
        and name not in cls._moved_options
    ]
    if "is_event_sourced" in defaults:
        names.append("event_sourced")
    names.extend(name for name in _UNIVERSAL_KEYWORDS if name not in names)
    return names


def _check_class_keywords(cls: "type[OptionsMixin]", keywords: dict[str, Any]) -> None:
    """Raise ``ConfigurationError`` for a moved, renamed, framework-set or unknown keyword."""
    moved = sorted(set(keywords) & cls._moved_options.keys())
    if moved:
        moves = ", ".join(
            f"`{name}` is now set on "
            f"{cls._moved_options[name].format(name=cls.__name__)}"
            for name in moved
        )
        raise ConfigurationError(f"Moved option(s) on `{cls.__name__}`: {moves}")

    renamed = sorted(set(keywords) & cls._renamed_options.keys())
    if renamed:
        renames = ", ".join(
            f"`{old}` is now `{cls._renamed_options[old]}`" for old in renamed
        )
        raise ConfigurationError(f"Renamed option(s) on `{cls.__name__}`: {renames}")

    defaults = {name for name, _ in cls._default_options}
    framework_set = sorted(
        set(keywords)
        & (
            (cls._internal_options | _FRAMEWORK_SET_OPTIONS | _derived_options(cls))
            & defaults
        )
    )
    if framework_set:
        names = ", ".join(f"`{name}`" for name in framework_set)
        raise ConfigurationError(
            f"Option(s) {names} on `{cls.__name__}` are set by the framework "
            f"and cannot be provided directly."
        )

    if "abstract" in keywords and not isinstance(keywords["abstract"], bool):
        raise ConfigurationError(
            f"`abstract` on `{cls.__name__}` takes `True` or `False`, "
            f"got {keywords['abstract']!r}."
        )

    known = public_options(cls)
    unknown = [name for name in keywords if name not in known]
    if unknown:
        parts = []
        for name in unknown:
            matches = difflib.get_close_matches(name, known)
            hint = f" (did you mean '{matches[0]}'?)" if matches else ""
            parts.append(f"`{name}`{hint}")
        raise ConfigurationError(
            f"Unknown class keyword(s) on `{cls.__name__}`: {', '.join(parts)}. "
            f"Its class keywords are {', '.join(f'`{n}`' for n in known)}."
        )


def _check_domain(cls: type, domain: object) -> "Domain":
    # ``protean.domain`` imports every element module, so this import breaks
    # the cycle.
    from protean.domain import Domain  # noqa: PLC0415

    if not isinstance(domain, Domain):
        raise ConfigurationError(
            f"`domain=` on `{cls.__name__}` takes a `Domain` object, got {domain!r}."
        )
    return domain


# The class keywords that name another element. A class statement gets its
# domain from each class they name. A name given as a string names no domain.
_LINK_KEYWORDS = ("part_of", "projector_for", "event_type")

# Options a kind derives itself, keyed by element type name. A class statement
# refuses them. The decorator still takes them and overwrites the value.
_DERIVED_OPTIONS: dict[str, frozenset[str]] = {
    "COMMAND_HANDLER": frozenset({"stream_category"}),
}


def _derived_options(cls: "type[OptionsMixin]") -> frozenset[str]:
    element_type = getattr(cls, "element_type", None)
    return _DERIVED_OPTIONS.get(getattr(element_type, "name", ""), frozenset())


def _class_domain_of(cls: type, holder: type) -> "Domain | None":
    holder_domain = getattr(holder, CLASS_DOMAIN, None)
    if holder_domain is None:
        return None

    # ``protean.domain`` imports every element module, so this import breaks
    # the cycle.
    from protean.domain import Domain  # noqa: PLC0415

    if isinstance(holder_domain, Domain):
        return holder_domain
    raise ConfigurationError(
        f"`{cls.__name__}` reads its domain from `{holder.__name__}`, which "
        f"holds {holder_domain!r} in place of a `Domain`."
    )


def _linked_classes(keywords: dict[str, Any]) -> list[tuple[str, type]]:
    linked: list[tuple[str, type]] = []
    for keyword in _LINK_KEYWORDS:
        linked.extend((keyword, item) for item in _types_in(keywords.get(keyword)))
    return linked


def _types_in(value: Any) -> list[type]:
    values = value if isinstance(value, (list, tuple)) else [value]
    return [item for item in values if isinstance(item, type)]


def _resolve_domain(
    cls: type, domain: "Domain | None", keywords: dict[str, Any]
) -> "Domain | None":
    """Return the one domain that ``domain=``, the bases and the linked classes give.

    Raises:
        IncorrectUsageError: When two of them name different domains.
    """
    sources: list[tuple[str, Domain]] = []
    if domain is not None:
        sources.append(("`domain=`", domain))
    for base in cls.__bases__:
        base_domain = _class_domain_of(cls, base)
        if base_domain is not None:
            sources.append((f"its base class `{base.__name__}`", base_domain))
    for keyword, linked in _linked_classes(keywords):
        linked_domain = _class_domain_of(cls, linked)
        if linked_domain is not None:
            sources.append(
                (f"its `{keyword}` class `{linked.__name__}`", linked_domain)
            )

    if not sources:
        return None
    first_source, first = sources[0]
    for source, other in sources[1:]:
        if other is not first:
            raise IncorrectUsageError(
                f"`{cls.__name__}` gets domain `{first.name}` from {first_source} "
                f"and domain `{other.name}` from {source}. "
                f"An element belongs to one domain."
            )
    return first


def prepare_element_class(cls: "type[OptionsMixin]", kwargs: dict[str, Any]) -> None:
    """Check the class keywords of *cls*, build its ``meta_`` and resolve its domain.

    A ``meta_`` in the class's own namespace, which the framework passes when it
    builds a class, is kept. Any other class gets a ``meta_`` from its own class
    keywords and the kind's defaults.

    Raises:
        ConfigurationError: For an inner ``class Meta:``, a ``domain=`` that is
            no ``Domain``, an unknown, renamed or framework-set keyword, a
            non-bool ``abstract``, or a namespace ``meta_`` that is no
            ``Options`` or comes with class keywords.
        IncorrectUsageError: When the class gets two different domains, or
            when :func:`_apply_folder_rules` refuses it. It also raises when a
            subclass with a domain and no class keywords omits a link keyword
            that its base's class statement names.
    """
    own = cls.__dict__
    if "Meta" in own:
        raise ConfigurationError(
            f"`{cls.__name__}` declares an inner `class Meta:`. Protean takes "
            f"options as class keywords on the class statement, or as decorator "
            f"arguments."
        )

    for recorded in cls.__mro__:
        # A plain base class has no other moment that records its load.
        folders.record_load(recorded)

    keywords = {**own.get(PASSED_KEYWORDS, {}), **kwargs}
    domain = keywords.pop("domain", None)
    if domain is not None:
        domain = _check_domain(cls, domain)
    if keywords:
        _check_class_keywords(cls, keywords)

    if "meta_" in own:
        if keywords or domain is not None or not isinstance(own["meta_"], Options):
            raise ConfigurationError(
                f"`{cls.__name__}` sets `meta_` in its class body. The framework "
                f"sets `meta_`. Pass options as class keywords."
            )
        # The framework built this class and set its options.
        setattr(cls, CLASS_KEYWORDS, {})
        setattr(cls, CLASS_DOMAIN, None)
        return

    resolved = _resolve_domain(cls, domain, keywords)

    options = dict(keywords)
    deprecated = options.pop("deprecated", None)
    if "event_sourced" in options:
        options["is_event_sourced"] = bool(options.pop("event_sourced"))

    cls.meta_ = Options(options)
    if deprecated is not None:
        cls.meta_.deprecated = _normalize_deprecated(deprecated)

    setattr(cls, CLASS_KEYWORDS, keywords)
    setattr(cls, CLASS_DOMAIN, resolved)
    if not own.get(FRAMEWORK_BUILT):
        _apply_folder_rules(cls, resolved, keywords)
    if (
        resolved is not None
        and not keywords.get("abstract")
        and not own.get(FRAMEWORK_BUILT)
    ):
        if not keywords:
            _refuse_unstated_links(cls)
        setattr(cls, _PENDING_REGISTRATION, True)


def _apply_folder_rules(
    cls: type, resolved: "Domain | None", keywords: dict[str, Any]
) -> None:
    """Apply the folder rules of ADR-0051 to *cls* as it is created.

    Raises:
        IncorrectUsageError: When the class statement, a base class or a linked
            class gives *cls* a domain other than the one whose folder holds
            it, or when the statement of a concrete class with no domain runs
            in the folder of a domain that has already initialised.
    """
    folder_domain = folders.domain_of_class(cls)
    if resolved is not None:
        if folder_domain is not None and folder_domain is not resolved:
            _refuse_two_domains(cls, "its class statement", resolved, folder_domain)
        elif folder_domain is None and not keywords.get("abstract"):
            # A domain that claims the folder later checks the class at ``init()``.
            _admit(cls, collect=False)
        return
    if folder_domain is not None:
        _refuse_held_links(cls, keywords, folder_domain)
    if keywords.get("abstract"):
        return
    if folder_domain is not None and folder_domain._folder_assigned:
        raise IncorrectUsageError(
            f"`{cls.__name__}` is declared in the folder of domain "
            f"`{folder_domain.name}`, which has already initialised. Declare "
            f"element classes at module level, so `init()` assigns them."
        )
    _admit(cls, collect=True)


def _admit(cls: type, *, collect: bool) -> None:
    # The class becomes a candidate once it is built, in
    # ``register_class_statement``. Creation can still raise after this point,
    # in Pydantic's field checks, and a class whose statement raised must not
    # reach ``init()``.
    setattr(cls, _PENDING_CANDIDATE, collect)


def _record_candidate(cls: type, collect: bool) -> None:
    _folder_candidates[cls] = None
    if collect:
        for collected in _collectors:
            collected.append(cls)


def _refuse_two_domains(
    cls: type, source: str, domain: "Domain", folder_domain: "Domain"
) -> None:
    raise IncorrectUsageError(
        f"`{cls.__name__}` gets domain `{domain.name}` from {source} and lies "
        f"in the folder of domain `{folder_domain.name}`. An element belongs "
        f"to one domain."
    )


# Domains share these kinds, so the domain that holds one names no domain for
# a class that links to it.
_SHARED_KINDS = ("VALUE_OBJECT", "EVENT")


def _refuse_held_links(
    cls: type, keywords: dict[str, Any], folder_domain: "Domain"
) -> None:
    """Raise when another live domain holds a base or linked class of *cls*.

    A value object or an event that another domain holds raises nothing.
    """
    holders = [(f"its base class `{base.__name__}`", base) for base in cls.__bases__]
    holders.extend(
        (f"its `{keyword}` class `{linked.__name__}`", linked)
        for keyword, linked in _linked_classes(keywords)
    )
    for source, holder in holders:
        held_by = holder.__dict__.get(HELD_BY)
        if held_by is None or held_by is folder_domain or held_by._closed:
            continue
        kind = getattr(getattr(holder, "element_type", None), "name", None)
        if kind not in _SHARED_KINDS:
            _refuse_two_domains(cls, source, held_by, folder_domain)


# The attributes that hold the message class of a marked method.
_MESSAGE_MARKS = ("_target_cls", "_event_cls")

# The attributes of a field that hold an element class, or an annotation that
# names one.
_FIELD_TARGETS = ("to_cls", "value_object_cls", "_python_type")


def referenced_classes(cls: type) -> Iterator[type]:
    """Yield each class that *cls* refers to by class object.

    These are its ancestors, the classes its class keywords name, the messages
    its marked methods take and the classes its fields hold.
    """
    yield from cls.__mro__[1:]
    for value in cls.__dict__.get(CLASS_KEYWORDS, {}).values():
        yield from _types_in(value)
    for base in cls.__mro__:
        for method in vars(base).values():
            if isinstance(method, FunctionType):
                # ``handle``, ``read`` and ``apply`` mark a method this way.
                for name in _MESSAGE_MARKS:
                    yield from _types_in(getattr(method, name, None))
    for part in _field_parts(cls, inherited=True):
        for name in _FIELD_TARGETS:
            yield from _classes_in(getattr(part, name, None))


def _classes_in(annotation: Any) -> Iterator[type]:
    """Yield each class that *annotation* names, also inside ``list[...]`` or a union."""
    if isinstance(annotation, type):
        yield annotation
    for arg in get_args(annotation):
        yield from _classes_in(arg)


def folder_candidates() -> list[type]:
    """Return every concrete class folder assignment checks at ``init()``."""
    return list(_folder_candidates.keys())


def refuse_other_owners(cls: type, folder_domain: "Domain") -> None:
    """Raise when *cls* gets a domain other than *folder_domain*.

    Folder assignment applies the creation-time rules again, to a class created
    before *folder_domain* claimed the folder that holds it.

    Raises:
        IncorrectUsageError: When the class statement names another domain, or
            when another live domain holds a base or linked class of a class
            with no domain.
    """
    declared = cls.__dict__.get(CLASS_DOMAIN)
    if declared is None:
        _refuse_held_links(cls, cls.__dict__.get(CLASS_KEYWORDS, {}), folder_domain)
    elif declared is not folder_domain:
        _refuse_two_domains(cls, "its class statement", declared, folder_domain)


@contextmanager
def collect_created() -> Iterator[list[type]]:
    """Collect the concrete classes with no domain created inside the block."""
    collected: list[type] = []
    _collectors.append(collected)
    try:
        yield collected
    finally:
        # A traversal can start another domain's traversal, and two empty
        # lists compare equal, so the list is removed by identity.
        for index, item in enumerate(_collectors):
            if item is collected:
                del _collectors[index]
                break


@dataclass(frozen=True)
class ClassSnapshot:
    """The values of a class before a domain first registered it.

    Registration and ``init()`` replace attributes of the class, add new ones,
    change ``meta_`` and the field objects in place, and fill containers such
    as ``_handlers``. :func:`restore_class` puts back each attribute the class
    had before, except ``__type__``, and the state of each field part. It
    removes the fields and the ``_ADDED_BY_DOMAIN`` names the class gained, and
    leaves every other added attribute in place.
    """

    attributes: dict[str, Any]
    fields: dict[str, Any]
    field_states: list[tuple[Any, dict[str, Any]]]


def _copy_containers(value: Any, memo: dict[int, Any] | None = None) -> Any:
    """Copy each dict, list and set inside *value*, and keep every other object."""
    if memo is None:
        memo = {}
    if id(value) in memo:
        # A namespace dict can hold itself.
        return memo[id(value)]
    if isinstance(value, dict):
        copied = copy.copy(value)
        memo[id(value)] = copied
        for key, item in value.items():
            copied[key] = _copy_containers(item, memo)
        return copied
    if type(value) is list:
        copied_list: list[Any] = []
        memo[id(value)] = copied_list
        copied_list.extend(_copy_containers(item, memo) for item in value)
        return copied_list
    if type(value) is set:
        return set(value)
    return value


def snapshot_class(cls: type) -> ClassSnapshot:
    """Record the values of *cls* that :func:`restore_class` puts back.

    A field object that a class held by a live domain shares gets the state
    that domain's snapshot recorded, so the state from before the first
    registration survives until the last domain releases the field.
    """
    attributes = {
        name: _copy_containers(value)
        for name, value in cls.__dict__.items()
        if name not in _NOT_SNAPSHOT
    }
    fields = getattr(cls, _FIELDS, None)
    fields = fields if isinstance(fields, dict) else {}
    field_states = [
        (part, _recorded_state(cls, part) or _copy_containers(dict(vars(part))))
        for part in _field_parts(cls, inherited=True)
    ]
    return ClassSnapshot(attributes, dict(fields), field_states)


def _field_parts(cls: type, *, inherited: bool) -> list[Any]:
    """Return each object that holds the state of a field of *cls*.

    Resolution changes the field object, the ``FieldSpec`` behind it, and the
    descriptor of a ``List``, ``Dict`` or ``ValueObjectList`` value. With
    ``inherited`` off, only the containers in the namespace of *cls* count.
    """
    parts: list[Any] = []
    for name in (_FIELDS, _FIELD_META):
        container = getattr(cls, name, None) if inherited else vars(cls).get(name)
        if not isinstance(container, dict):
            continue
        for field in container.values():
            parts.extend(
                obj
                for obj in _with_nested_descriptor(field)
                if not any(obj is seen for seen in parts)
            )
    return parts


def _with_nested_descriptor(field: Any) -> list[Any]:
    """Return *field* and the field its ``content_type`` holds, when it holds one."""
    from protean.fields.base import FieldBase  # noqa: PLC0415
    from protean.fields.spec import FieldSpec  # noqa: PLC0415

    objects = [field] if hasattr(field, "__dict__") else []
    # ``content_type`` can also name a class or a field factory.
    nested = getattr(field, "content_type", None)
    if isinstance(nested, (FieldBase, FieldSpec)):
        objects.append(nested)
    return objects


def _recorded_state(cls: type, part: Any) -> dict[str, Any] | None:
    """Return the state of *part* that a live domain's snapshot recorded, if any."""
    for other in _with_subclasses(_part_owner(cls, part)):
        holder = other.__dict__.get(HELD_BY)
        if holder is None or holder._closed:
            continue
        holding = holder._held.get(other)
        snapshot: ClassSnapshot | None = getattr(holding, "snapshot", None)
        if snapshot is None:
            continue
        for recorded, state in snapshot.field_states:
            if recorded is part:
                return state
    return None


def restore_class(
    cls: type, snapshot: ClassSnapshot, *, keep: frozenset[int] = frozenset()
) -> None:
    """Give *cls* back the values in *snapshot*.

    Removes each field and domain attribute the class gained since, which
    includes ``HELD_BY``, ``PENDING_INIT`` and the invariant wrapper of an
    inherited domain service method. ``__type__`` and the mappers of
    the class stay as they are, and so does each field object whose ``id`` is
    in *keep*.
    """
    from protean.fields.base import FieldBase  # noqa: PLC0415

    for name, value in list(cls.__dict__.items()):
        if name in snapshot.attributes:
            continue
        if (
            name in _ADDED_BY_DOMAIN
            or isinstance(value, FieldBase)
            or getattr(value, ADDED_BY_DOMAIN, False) is True
        ):
            delattr(cls, name)
    for name, value in snapshot.attributes.items():
        current = cls.__dict__.get(name)
        if current is not value or isinstance(value, (dict, list, set)):
            setattr(cls, name, _copy_containers(value))
    # Entity registration adds a field to the dict a base class may share.
    fields = getattr(cls, _FIELDS, None)
    if isinstance(fields, dict):
        fields.clear()
        fields.update(snapshot.fields)
    for field, state in snapshot.field_states:
        if id(field) not in keep:
            vars(field).clear()
            vars(field).update(_copy_containers(state))


def fields_in_use_elsewhere(cls: type, domain: Any) -> frozenset[int]:
    """Return the ``id`` of each field part of *cls* that another live domain uses.

    A subclass shares the field objects of its base class, so a class that
    another live domain holds can use a field object of *cls*.
    """
    return frozenset(
        id(part)
        for part in _field_parts(cls, inherited=True)
        if any(
            _uses_part(other, part, domain)
            for other in _with_subclasses(_part_owner(cls, part))
        )
    )


def _part_owner(cls: type, part: Any) -> type:
    """Return the topmost base of *cls* whose own fields hold *part*."""
    return next(
        base
        for base in reversed(cls.__mro__)
        if base is cls
        or any(part is own for own in _field_parts(base, inherited=False))
    )


def _with_subclasses(cls: type) -> Iterator[type]:
    yield cls
    subclasses: list[type] = type.__subclasses__(cls)
    for subclass in subclasses:
        yield from _with_subclasses(subclass)


def _uses_part(cls: type, part: Any, domain: Any) -> bool:
    """Return whether a live domain other than *domain* holds *cls* and *cls* has *part*."""
    holder = cls.__dict__.get(HELD_BY)
    if holder is None or holder is domain or holder._closed:
        return False
    return any(part is own for own in _field_parts(cls, inherited=True))


def is_shared_value_object(cls: type) -> bool:
    """Return whether *cls* is a value object outside every folder with no ``part_of``."""
    element_type = getattr(cls, "element_type", None)
    return (
        getattr(element_type, "name", None) == "VALUE_OBJECT"
        and not getattr(cls.meta_, "part_of", None)  # type: ignore[attr-defined]
        and folders.domain_of_class(cls) is None
    )


def is_exempt_from_holding(cls: type) -> bool:
    """Return whether *cls* may build with no domain.

    A class the framework builds for its own use, an event that a domain
    which has not closed mapped with ``register_external_event()``, and a value
    object outside every folder with no ``part_of`` build with no domain.
    """
    own = cls.__dict__
    if own.get(FRAMEWORK_BUILT):
        return True
    if any(not domain._closed for domain in own.get(EXTERNAL_EVENT, ())):
        return True
    return is_shared_value_object(cls)


def check_held(cls: type) -> None:
    """Raise when *cls* needs a domain and has none, or waits for ``init()``.

    A shared value object, a mapped external event and a class the framework
    built for its own use need no domain.

    Raises:
        IncorrectUsageError: When no domain holds *cls* and it is none of
            those, or when its domain registered it after ``init()`` and has
            not run ``init()`` since.
    """
    own = cls.__dict__
    if own.get(HELD_BY) is not None and own.get(PENDING_INIT) is None:
        return
    _refuse_unheld(cls)


def check_not_pending(cls: type) -> None:
    """Raise when the domain of *cls* registered it after ``init()``.

    Raises:
        IncorrectUsageError: When ``init()`` has not run since the registration.
    """
    if cls.__dict__.get(PENDING_INIT) is not None:
        _refuse_unheld(cls)


def _refuse_unheld(cls: type) -> None:
    own = cls.__dict__
    pending = own.get(PENDING_INIT)
    if pending is not None:
        raise IncorrectUsageError(
            f"`{cls.__name__}` was registered in domain `{pending.name}` after "
            f"its `init()`. Call `init()` on domain `{pending.name}` again "
            f"before you use `{cls.__name__}`.",
            code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
        )
    if own.get(HELD_BY) is not None or is_exempt_from_holding(cls):
        return

    claimed = folders.claimed_folders()
    if claimed:
        where = "Domain folders: " + ", ".join(
            f"`{root}` (domain `{domain.name}`)" for root, domain in claimed
        )
    else:
        where = "No domain has claimed a folder"
    raise IncorrectUsageError(
        f"`{cls.__name__}` is not registered in a domain. {where}. Declare "
        f"`{cls.__name__}` in a domain's folder, or register it with "
        f"`domain.register({cls.__name__})`.",
        code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
    )


def _refuse_unstated_links(cls: type) -> None:
    """Raise when a base's class statement names a linked class that *cls* does not.

    A subclass takes no class keywords from its bases, so a subclass of an
    event declared with ``part_of=Order`` has no ``part_of``.
    """
    for base in cls.__bases__:
        base_keywords = base.__dict__.get(CLASS_KEYWORDS, {})
        for keyword in _LINK_KEYWORDS:
            if keyword in base_keywords:
                raise IncorrectUsageError(
                    f"`{cls.__name__}` takes no class keywords from its base "
                    f"class `{base.__name__}`. Restate `{keyword}` on its class "
                    f"statement."
                )


def register_class_statement(cls: type) -> None:
    """Register *cls* in the domain its class statement gave, if one is pending.

    It also makes *cls* a folder candidate if its class statement made it one.
    """
    collect = cls.__dict__.get(_PENDING_CANDIDATE)
    if collect is not None:
        delattr(cls, _PENDING_CANDIDATE)
        _record_candidate(cls, collect)
    if not cls.__dict__.get(_PENDING_REGISTRATION):
        return
    setattr(cls, _PENDING_REGISTRATION, False)
    domain = cls.__dict__[CLASS_DOMAIN]
    domain._register_element(cls.element_type, cls, **cls.__dict__[CLASS_KEYWORDS])  # type: ignore[attr-defined]


def registers_after_creation(cls: type) -> bool:
    """Return whether the metaclass of *cls* registers it once the class is built."""
    return bool(getattr(type(cls), "_registers_after_creation", False))


def _refuse_pydantic_settings(cls_name: str, kwargs: dict[str, Any]) -> None:
    settings = sorted(set(kwargs) & _PYDANTIC_SETTINGS)
    if not settings:
        return
    name = settings[0]
    message = (
        f"`{name}` on `{cls_name}` is a Pydantic setting. "
        f"Protean elements take no Pydantic settings."
    )
    if name == "frozen":
        message += " Declare a ValueObject for an immutable element."
    raise ConfigurationError(message)


class MixinDeclaration:
    """Base class of a ``field()`` declaration, which an element class takes from a plain mixin."""

    __slots__ = ()


def _reassigned_mixin_fields(bases: tuple[type[Any], ...]) -> set[str]:
    """Return the ``field()`` names of the plain mixins in *bases* that a mixin gives a plain value."""
    mixins = [base for base in bases if not issubclass(base, BaseModel)]
    declared = {
        name
        for mixin in mixins
        for held in mixin.__mro__
        for name, value in vars(held).items()
        if isinstance(value, MixinDeclaration)
    }
    # A declaration raises ``AttributeError`` on its class, so only another
    # value passes ``hasattr``.
    return {name for name in declared if any(hasattr(mixin, name) for mixin in mixins)}


@contextmanager
def _without_shadow_warnings(names: set[str]) -> Iterator[None]:
    """Drop Pydantic's warning that a field in *names* shadows a value on a parent class.

    The element class takes the field from the mixin, so no attribute is lost.
    """
    if not names:
        yield
        return
    choices = "|".join(re.escape(name) for name in sorted(names))
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=f'Field name "({choices})" in .* shadows an attribute in parent',
            category=UserWarning,
        )
        yield


def _check_pydantic_hooks(cls: type[BaseModel]) -> None:
    """Refuse or deprecate the model validators, field validators and settings of *cls*.

    A class the framework builds is not checked, and neither is a
    ``@root_validator``.

    Raises:
        IncorrectUsageError: For a ``@model_validator``, or for a
            ``_GUARANTEE_SETTINGS`` value that differs from Protean's.
    """
    if vars(cls).get(FRAMEWORK_BUILT):
        return
    element_classes: list[Any] = [
        held for held in cls.__mro__ if isinstance(held, _ElementModelMetaclass)
    ]
    protean_config = element_classes[-1].model_config

    _refuse_model_validators(cls, cls.__pydantic_decorators__.model_validators)
    _refuse_weakened_settings(cls, protean_config)
    _warn_validators_and_settings(cls, element_classes[1:], protean_config)


def refuse_plain_class_model_validators(cls: type) -> None:
    """Raise when *cls*, a class on no Protean base, has a ``@model_validator``.

    Raises:
        IncorrectUsageError: When the class or a base of it declares one, and no
            class before that base in the MRO replaces the name.
    """
    # The decorator form copies only the class's own body, so a plain base's
    # validator would disappear with no error. A ``BaseModel`` class keeps its
    # compiled schema, so its validators would run, but Pydantic lists none of
    # them on the copy.
    validators: list[str] = []
    replaced: set[str] = set()
    for held in cls.__mro__:
        validators += [
            name for name in _own_model_validators(held) if name not in replaced
        ]
        replaced.update(vars(held), validators)
    _refuse_model_validators(cls, validators)


def refuse_pydantic_computed_fields(
    cls_name: str, bodies: Iterable[Mapping[str, Any]], kind: Any
) -> None:
    """Raise when one of the class namespaces ``bodies`` holds a Pydantic ``@computed_field``.

    ``bodies`` is in MRO order, and a name that an earlier body replaces does not
    count. ``kind`` is the element type of the class.

    Raises:
        IncorrectUsageError: The message names the class, each method and
            ``@computed``.
    """
    methods: list[str] = []
    replaced: set[str] = set()
    for body in bodies:
        methods += [name for name in _own_computed_fields(body) if name not in replaced]
        replaced.update(body)
    if not methods:
        return
    fix = (
        "An event takes neither `@computed_field` nor Protean's `@computed`. "
        "Declare the method with `@property` alone."
        if kind == DomainObjects.EVENT
        else "Declare the method with `@computed` from `protean.fields`, and "
        "remove `@property`."
    )
    raise IncorrectUsageError(
        f"`{cls_name}` has a Pydantic `@computed_field`: {_quoted(methods)}. {fix}"
    )


def _own_computed_fields(body: Mapping[str, Any]) -> list[str]:
    built = body.get("__pydantic_decorators__")
    if built is not None:
        # Pydantic also lists an inherited method that this body replaces.
        return [
            name
            for name, found in built.computed_fields.items()
            if body.get(name) is found.info.wrapped_property
        ]
    return [
        name
        for name, value in body.items()
        if isinstance(value, PydanticDescriptorProxy)
        and isinstance(value.decorator_info, ComputedFieldInfo)
    ]


def _element_kind(bases: tuple[type[Any], ...]) -> Any:
    kinds = (vars(held).get("element_type") for base in bases for held in base.__mro__)
    return next((kind for kind in kinds if isinstance(kind, DomainObjects)), None)


def _own_model_validators(cls: type) -> list[str]:
    """Return the model validators in the body of *cls*, and those it inherits if Pydantic built it."""
    built = vars(cls).get("__pydantic_decorators__")
    if built is not None:
        return list(built.model_validators)
    return [
        name
        for name, value in vars(cls).items()
        if isinstance(value, PydanticDescriptorProxy)
        and isinstance(value.decorator_info, ModelValidatorDecoratorInfo)
    ]


def _refuse_model_validators(cls: type, validators: Collection[str]) -> None:
    if not validators:
        return
    raise IncorrectUsageError(
        f"`{cls.__name__}` has a Pydantic `@model_validator`: "
        f"{_quoted(validators)}. Protean elements take no `@model_validator`. "
        f"State a rule across fields as an `@invariant` on an aggregate, an "
        f"entity or a value object. Reshape input in a factory method before you "
        f"construct the object."
    )


def _refuse_weakened_settings(cls: type[BaseModel], protean_config: ConfigDict) -> None:
    config = cls.model_config
    weakened = [
        f"`{name}={config.get(name)!r}` where Protean sets "
        f"`{name}={protean_config.get(name)!r}`"
        for name in _GUARANTEE_SETTINGS
        if name in protean_config and config.get(name) != protean_config.get(name)
    ]
    if weakened:
        raise IncorrectUsageError(
            f"The `model_config` of `{cls.__name__}` has {', and '.join(weakened)}. "
            f"The class would accept undeclared or unchecked values. Remove each "
            f"setting named here."
        )


def _warn_validators_and_settings(
    cls: type[BaseModel],
    element_bases: list[type[BaseModel]],
    protean_config: ConfigDict,
) -> None:
    """Warn once when *cls* brings in a field validator or has a setting that differs."""
    inherited = {
        (name, _declaring_class(base, name))
        for base in element_bases
        for name in fields_by_validator(base)
    }
    # A mixin can replace a base's validator under the same name.
    validators = [
        name
        for name in fields_by_validator(cls)
        if (name, _declaring_class(cls, name)) not in inherited
    ]
    missing = object()
    settings = [
        name
        for name, value in cls.model_config.items()
        if protean_config.get(name, missing) != value
    ]
    parts = []
    if validators:
        parts.append(f"the Pydantic validator {_quoted(validators)}")
    if settings:
        parts.append(f"the `model_config` setting {_quoted(settings)}")
    if parts:
        warn_from_registry(
            "pydantic_validators_and_config",
            f"Use of {' and '.join(parts)} on `{cls.__name__}`",
            stacklevel=external_stacklevel(),
        )


def _declaring_class(cls: type, name: str) -> type | None:
    return next((held for held in cls.__mro__ if name in vars(held)), None)


def fields_by_validator(cls: type[BaseModel]) -> dict[str, tuple[str, ...]]:
    """Map each ``@field_validator`` and ``@validator`` that runs on *cls* to the fields it names."""
    # The copy of a ``BaseModel`` class keeps its compiled schema, so the
    # validators run, but Pydantic does not list them on the copy.
    copied: DecoratorInfos | None = vars(cls).get(_COPIED_DECORATORS)
    fields: dict[str, tuple[str, ...]] = {}
    for decorators in (copied, cls.__pydantic_decorators__):
        if decorators is not None:
            # Pydantic records ``@validator`` in ``validators`` only.
            for found in (decorators.field_validators, decorators.validators):
                fields.update({name: held.info.fields for name, held in found.items()})
    return fields


def _quoted(names: Iterable[str]) -> str:
    return ", ".join(f"`{name}`" for name in names)


class _ElementModelMetaclass(ModelMetaclass):
    """The metaclass of the Pydantic element kinds.

    It refuses a Pydantic setting given as a class keyword before Pydantic reads
    it, checks the class's Pydantic validators and settings once Pydantic has
    built its fields, and then registers the class statement. A
    class that Pydantic builds for a parametrized generic, such as
    ``Query[OrderSummary]``, registers in no domain.
    """

    _registers_after_creation = True

    def __new__(
        mcs,
        cls_name: str,
        bases: tuple[type[Any], ...],
        namespace: dict[str, Any],
        __pydantic_generic_metadata__: Any = None,
        __pydantic_reset_parent_namespace__: bool = True,
        _create_model_module: str | None = None,
        **kwargs: Any,
    ) -> type:
        if __pydantic_generic_metadata__ is not None:
            namespace[FRAMEWORK_BUILT] = True
        else:
            _refuse_pydantic_settings(cls_name, kwargs)

        if __pydantic_reset_parent_namespace__:
            # Pydantic reads the namespace of the frame two levels up, which is
            # this method once a metaclass sits between. The frame that
            # declares the class is read here instead, so a forward reference
            # to a class local to a function resolves.
            namespace["__pydantic_parent_namespace__"] = build_lenient_weakvaluedict(
                parent_frame_namespace()
            )

        # Pydantic refuses a ``@computed_field`` with no return annotation while it
        # builds the class, so this check comes first.
        refuse_pydantic_computed_fields(
            cls_name,
            [namespace, *(vars(held) for held in mro_for_bases(bases))],
            _element_kind(bases),
        )
        with _without_shadow_warnings(_reassigned_mixin_fields(bases)):
            cls = super().__new__(
                mcs,
                cls_name,
                bases,
                namespace,
                __pydantic_generic_metadata__,
                False,
                _create_model_module,
                **kwargs,
            )
        if "__pydantic_decorators__" in namespace:
            setattr(cls, _COPIED_DECORATORS, namespace["__pydantic_decorators__"])
        # A class this refuses must neither register nor become a folder candidate.
        _check_pydantic_hooks(cls)
        register_class_statement(cls)
        return cls

    @override
    def __setattr__(cls, name: str, value: Any) -> None:
        # Pydantic also lists a mixin's ``@computed_field`` that the class replaces,
        # and some versions then read the return type from the replacement and fail.
        # Each one listed here is replaced, because ``__new__`` refuses any other.
        # Pydantic gives no hook between listing them and building the schema.
        if name == "__pydantic_decorators__":
            value.computed_fields.clear()
        super().__setattr__(name, value)


# A type checker sees Pydantic's own metaclass. pyright reads a subclass of it
# named in ``metaclass=`` as a different transform, and then reports every
# unannotated field of a decorated element as an error.
if TYPE_CHECKING:
    ElementModelMetaclass = ModelMetaclass
else:
    ElementModelMetaclass = _ElementModelMetaclass
