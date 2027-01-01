"""Mixins that give field classes a value cache and descriptor behaviour."""

from collections.abc import Mapping
from typing import Any

NOT_PROVIDED = object()


def refuse_referenced_as(options: Mapping[str, Any]) -> None:
    """Raise when ``options`` holds the removed keyword ``referenced_as``.

    Raises:
        TypeError: ``options`` holds the key, with any value.
    """
    if "referenced_as" in options:
        raise TypeError(
            "`referenced_as` is removed. Deleting it alone changes the stored name "
            "of the field. To keep the stored name, rename the field on its "
            'database model, such as `name = sa.Column("full_name")` on SQLAlchemy.'
        )


_ON_THE_DATABASE_MODEL = "Declare the column on a `DatabaseModel` class."

#: The fix for a keyword that ``field()`` does not take and another form replaces.
_KEYWORD_FIXES = {
    "max_digits": "Use `precision`.",
    "decimal_places": "Use `scale`.",
    "identity_strategy": "Set `identity_strategy` in the domain's config.",
    "identity_type": "Set `identity_type` in the domain's config.",
    "identity_function": "Use `field(identifier=True, default_factory=...)`.",
    "increment": "Use `field(default_factory=..., unique=True)`.",
    "references": "Annotate the field with the other aggregate's shared identifier type.",
    "column_type": _ON_THE_DATABASE_MODEL,
    "column_name": _ON_THE_DATABASE_MODEL,
}


def refuse_unknown_options(owner: str, options: Mapping[str, Any]) -> None:
    """Raise for ``options``, the keywords ``owner`` does not take.

    The error is about ``referenced_as`` when ``options`` holds it, and otherwise
    names the first keyword, with the form that replaces it when there is one.

    Raises:
        TypeError: ``options`` is not empty.
    """
    refuse_referenced_as(options)
    if options:
        keyword = next(iter(options))
        fix = f". {_KEYWORD_FIXES[keyword]}" if keyword in _KEYWORD_FIXES else ""
        raise TypeError(
            f"{owner}() got an unexpected keyword argument '{keyword}'{fix}"
        )


def _refuse_assignment(_field: Any, value: Any) -> None:
    refuse_referenced_as({"referenced_as": value})


#: The class attribute ``referenced_as`` of a field. Setting it on an instance
#: raises the ``TypeError`` of ``refuse_referenced_as``.
REMOVED_REFERENCED_AS = property(fset=_refuse_assignment)


class FieldCacheMixin:
    """Read and write a field's value in the owning entity's ``state_.fields_cache``."""

    def get_cache_name(self) -> "str | None":
        """Return the key the field's value takes in the cache."""
        raise NotImplementedError

    def get_cached_value(self, instance: Any, default: Any = NOT_PROVIDED) -> Any:
        """Return the cached value, or ``default`` when the cache holds none.

        Raises:
            KeyError: The cache holds no value and no ``default`` was given.
        """
        cache_name = self.get_cache_name()
        try:
            return instance.state_.fields_cache[cache_name]
        except KeyError:
            if default is NOT_PROVIDED:
                raise
            return default

    def is_cached(self, instance: Any) -> bool:
        """Return whether the cache holds a value for the field."""
        return self.get_cache_name() in instance.state_.fields_cache

    def set_cached_value(self, instance: Any, value: Any) -> None:
        """Store ``value`` in the cache."""
        instance.state_.fields_cache[self.get_cache_name()] = value

    def delete_cached_value(self, instance: Any) -> None:
        """Remove the cached value, if there is one."""
        if self.get_cache_name() in instance.state_.fields_cache:
            del instance.state_.fields_cache[self.get_cache_name()]


class FieldDescriptorMixin:
    """Bind a field to its owning entity class as a Python descriptor."""

    field_name: str | None
    attribute_name: str | None
    _entity_cls: type
    referenced_as = REMOVED_REFERENCED_AS

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # ``__set_name__`` sets both names when the entity class adds the field.
        self.field_name = None
        self.attribute_name = None
        self.description = kwargs.pop("description", None)

    def __set_name__(self, entity_cls: type, name: str) -> None:
        self.field_name = name
        self.attribute_name = self.get_attribute_name()
        self._entity_cls = entity_cls

    def get_attribute_name(self) -> "str | None":
        """Return the attribute name, which is the field name.

        A subclass overrides it to store the value under a shadow attribute, such as
        a foreign key.
        """
        return self.field_name

    def __get__(self, instance: Any, owner: Any) -> Any:
        raise NotImplementedError

    def __set__(self, instance: Any, value: Any) -> None:
        raise NotImplementedError

    def __delete__(self, instance: Any) -> None:
        raise NotImplementedError
