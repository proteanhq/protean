"""Give every domain element class its ``meta_`` options and their defaults."""

import copy
import logging
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, override

logger = logging.getLogger(__name__)


# The ``_moved_options`` entry of the aggregate, entity and projection. The
# check formats ``{name}`` with the element's class name.
SCHEMA_NAME_MOVED: Mapping[str, str] = {
    "schema_name": "`@domain.database_model(part_of={name})`"
}


class DerivedDefault:
    """Compute an option default from the element class.

    A ``schema_name`` derived from the class name is one such default. An element
    root declares the default as data in ``_default_options``, as
    ``DerivedDefault(lambda cls: ...)``. :meth:`OptionsMixin._set_defaults` calls the
    function with each element class when the class is defined.

    Args:
        fn: A function that takes the element class and returns the default.
    """

    __slots__ = ("fn",)

    def __init__(self, fn: Callable[[type["OptionsMixin"]], Any]) -> None:
        self.fn = fn

    def __call__(self, cls: type) -> Any:
        """Return the default for the element class *cls*."""
        return self.fn(cls)


class Element:
    """Base class of every Protean domain element."""


class Options(dict[str, Any]):
    """Hold the meta options of a domain element, readable as attributes.

    ``abstract`` is always set and defaults to False. An abstract element ignores all
    other meta options.

    Args:
        opts: The options to start with.

    Raises:
        ValueError: When *opts* cannot be turned into a dict.
    """

    def __init__(self, opts: dict[str, str | bool | None] | None = None) -> None:
        if opts is None:
            opts = {}
        super().__init__()

        if opts is None:
            opts = {}
        else:
            try:
                opts = dict(opts)
            except (TypeError, ValueError) as e:
                raise ValueError(f"Invalid options `{opts}`. Must be a dict.") from e

        self.update(opts)
        self["abstract"] = opts.get("abstract") or False

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(
                f"'Options' object has no attribute '{name}'"
            ) from None

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value

    @override
    def __delattr__(self, name: str) -> None:
        try:
            del self[name]
        except KeyError:
            raise AttributeError(
                f"'Options' object has no attribute '{name}'"
            ) from None

    def __add__(self, other: "Options") -> "Options":
        new_options = self.__class__(self)
        new_options.update(other)
        return new_options


class OptionsMixin:
    """Give an element class ``meta_`` options with the defaults of its element root."""

    meta_: ClassVar["Options"]

    @override
    def __init_subclass__(cls, **kwargs: Any) -> None:
        # ``class_form`` imports this module.
        from protean.utils import class_form  # noqa: PLC0415

        class_form.prepare_element_class(cls, kwargs)
        cls._set_defaults()

        super().__init_subclass__()

        # A Pydantic kind registers after Pydantic builds its fields, in its
        # metaclass. A plain kind is complete here.
        if not class_form.registers_after_creation(cls):
            class_form.register_class_statement(cls)

    # Each element root, such as ``Aggregate``, sets its own defaults here. A default
    # computed per class, such as a schema name, is a :class:`DerivedDefault`. The
    # defaults are data, so nothing element-specific runs at class definition.
    _default_options: ClassVar[list[tuple[str, Any]]] = []

    # Users may not set these internal options. Each one has a default in
    # ``_default_options``, so ``meta_`` always holds it. Element roots override this
    # with their own internal options. :func:`protean.utils._derive_element_class`
    # rejects any such key passed through the decorator or ``domain.register``.
    _internal_options: ClassVar[frozenset[str]] = frozenset()

    # Old option names mapped to the names that replaced them. Element roots override
    # this. Registration rejects an old name with an error that names its
    # replacement.
    _renamed_options: ClassVar[Mapping[str, str]] = {}

    # Options that moved to another element, mapped to their new home as text.
    # Element roots override this. Registration rejects a moved option with an
    # error that names its new home.
    _moved_options: ClassVar[Mapping[str, str]] = {}

    @classmethod
    def _set_defaults(cls) -> None:
        # An explicit None is a set value, so only a missing option gets the default.
        for key, default in cls._default_options:
            if not hasattr(cls.meta_, key):
                value = default(cls) if isinstance(default, DerivedDefault) else default
                # Every element class shares ``_default_options``, so a mutable
                # literal default such as ``[]`` is one object for all of them. The
                # copy keeps one class's ``meta_`` from sharing it with another's.
                if isinstance(value, (list, dict, set)):
                    value = copy.copy(value)
                setattr(cls.meta_, key, value)

        if not hasattr(cls.meta_, "deprecated"):
            cls.meta_.deprecated = None
