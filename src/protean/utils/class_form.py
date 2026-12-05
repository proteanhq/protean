"""Read the class keywords of an element class statement and register the class.

``class Order(Aggregate, domain=shop, stream_category="orders")`` declares an
aggregate. :class:`~protean.utils.container.OptionsMixin` calls
:func:`prepare_element_class` when Python creates the class. The function checks
the keywords, builds ``meta_`` and resolves the domain. The class then registers
in that domain through the same factory as the decorator form.
"""

import difflib
from typing import TYPE_CHECKING, Any

from pydantic import ConfigDict
from pydantic._internal._model_construction import (
    ModelMetaclass,
    build_lenient_weakvaluedict,
)
from pydantic._internal._typing_extra import parent_frame_namespace

from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.utils import _normalize_deprecated
from protean.utils.container import Options

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.utils.container import OptionsMixin

# A class the framework builds on an element base for its own use, such as a
# database model an adapter derives, holds this name in its own ``__dict__``. It
# registers in no domain at class creation. A subclass does not inherit it,
# because only the class's own ``__dict__`` is read.
FRAMEWORK_BUILT = "__protean_framework_built__"

# The class keywords of a class statement, in the names the decorator takes,
# without ``domain``. ``domain.register(cls)`` passes them to the factory.
CLASS_KEYWORDS = "__protean_class_keywords__"

# The domain a class statement gave the class through ``domain=``, a base class
# or its ``part_of`` class. A decorator or ``domain.register()`` never sets it.
CLASS_DOMAIN = "__protean_class_domain__"

# Set while a class waits to register at the end of its creation.
_PENDING_REGISTRATION = "__protean_pending_registration__"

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


def public_options(cls: "type[OptionsMixin]") -> list[str]:
    """Return the class keywords that the element kind of *cls* takes."""
    defaults = [name for name, _ in cls._default_options]
    names = [
        name
        for name in defaults
        if name not in cls._internal_options
        and name not in _FRAMEWORK_SET_OPTIONS
        and name not in _STORAGE_ONLY_OPTIONS
    ]
    if "is_event_sourced" in defaults:
        names.append("event_sourced")
    names.extend(name for name in _UNIVERSAL_KEYWORDS if name not in names)
    return names


def _check_class_keywords(cls: "type[OptionsMixin]", keywords: dict[str, Any]) -> None:
    """Raise ``ConfigurationError`` for a renamed, framework-set or unknown keyword."""
    renamed = sorted(set(keywords) & cls._renamed_options.keys())
    if renamed:
        renames = ", ".join(
            f"`{old}` is now `{cls._renamed_options[old]}`" for old in renamed
        )
        raise ConfigurationError(f"Renamed option(s) on `{cls.__name__}`: {renames}")

    defaults = {name for name, _ in cls._default_options}
    framework_set = sorted(
        set(keywords) & ((cls._internal_options | _FRAMEWORK_SET_OPTIONS) & defaults)
    )
    if framework_set:
        names = ", ".join(f"`{name}`" for name in framework_set)
        raise ConfigurationError(
            f"Option(s) {names} on `{cls.__name__}` are set by the framework "
            f"and cannot be provided directly."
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


def _resolve_domain(
    cls: type, domain: "Domain | None", part_of: object
) -> "Domain | None":
    """Return the one domain that ``domain=``, the bases and ``part_of`` give.

    Raises:
        IncorrectUsageError: When two of them name different domains.
    """
    sources: list[tuple[str, Domain]] = []
    if domain is not None:
        sources.append(("`domain=`", domain))
    for base in cls.__bases__:
        base_domain = getattr(base, CLASS_DOMAIN, None)
        if base_domain is not None:
            sources.append((f"its base class `{base.__name__}`", base_domain))
    if isinstance(part_of, type):
        part_of_domain = getattr(part_of, CLASS_DOMAIN, None)
        if part_of_domain is not None:
            sources.append(
                (f"its `part_of` class `{part_of.__name__}`", part_of_domain)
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
            no ``Domain``, or an unknown, renamed or framework-set keyword.
        IncorrectUsageError: When the class gets two different domains.
    """
    own = cls.__dict__
    if "Meta" in own:
        raise ConfigurationError(
            f"`{cls.__name__}` declares an inner `class Meta:`, which Protean "
            f"does not read. Pass its options as class keywords on the class "
            f"statement, or as decorator arguments."
        )

    keywords = {**own.get(PASSED_KEYWORDS, {}), **kwargs}
    domain = keywords.pop("domain", None)
    if domain is not None:
        domain = _check_domain(cls, domain)
    if keywords:
        _check_class_keywords(cls, keywords)

    if "meta_" in own:
        # The framework built this class and set its options.
        setattr(cls, CLASS_KEYWORDS, {})
        setattr(cls, CLASS_DOMAIN, None)
        return

    resolved = _resolve_domain(cls, domain, keywords.get("part_of"))

    options = dict(keywords)
    deprecated = options.pop("deprecated", None)
    if "event_sourced" in options:
        options["is_event_sourced"] = bool(options.pop("event_sourced"))

    parent_meta = getattr(cls, "meta_", None)
    if not keywords and resolved is None and parent_meta is not None:
        # A subclass that a decorator registers later reads as abstract until
        # then when its parent is abstract, as it did when it shared the
        # parent's ``meta_``. Registration builds its ``meta_`` afresh.
        options["abstract"] = bool(parent_meta.abstract)

    cls.meta_ = Options(options)
    if deprecated is not None:
        cls.meta_.deprecated = _normalize_deprecated(deprecated)

    setattr(cls, CLASS_KEYWORDS, keywords)
    setattr(cls, CLASS_DOMAIN, resolved)
    if (
        resolved is not None
        and not keywords.get("abstract")
        and not own.get(FRAMEWORK_BUILT)
    ):
        setattr(cls, _PENDING_REGISTRATION, True)


def register_class_statement(cls: type) -> None:
    """Register *cls* in the domain its class statement gave, if one is pending."""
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


class _ElementModelMetaclass(ModelMetaclass):
    """The metaclass of the Pydantic element kinds.

    It refuses a Pydantic setting given as a class keyword before Pydantic reads
    it, and registers a class statement once Pydantic has built its fields. A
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
        register_class_statement(cls)
        return cls


# A type checker sees Pydantic's own metaclass. pyright reads a subclass of it
# named in ``metaclass=`` as a different transform, and then reports every
# unannotated field of a decorated element as an error.
if TYPE_CHECKING:
    ElementModelMetaclass = ModelMetaclass
else:
    ElementModelMetaclass = _ElementModelMetaclass
