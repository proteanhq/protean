"""The ``@computed`` decorator, which marks a method whose result an element stores as a field.

``protean.fields.computed_fields`` checks the marked methods and builds the fields.
"""

from collections.abc import Callable
from typing import Any, Generic, Never, Self, TypeVar, overload, override

from protean.exceptions import InvalidOperationError

_T = TypeVar("_T")


# Mypy reports false errors on ``class computed[T]`` here, because this module is
# in an import cycle and mypy then gives ``T`` a new identity in each pass.
class computed(Generic[_T]):  # noqa: UP046
    """Declare a stored field whose value a method computes from the live object.

    The method takes ``self`` alone and annotates the type it returns::

        @computed
        def total(self) -> Decimal:
            return sum((item.price for item in self.items), Decimal("0"))

    ``order.total`` calls the method on every read. The field is in
    ``to_dict()``, in the stored record, in the payload of a command and in a
    fact event. A load ignores the stored value and computes the field again.

    An aggregate, an entity, a value object, a projection, a command, a query
    and a process manager take it. An event refuses it.

    Raises:
        InvalidOperationError: Code assigns to the field or deletes it.
    """

    def __init__(self, method: Callable[[Any], _T]) -> None:
        self.method = method
        self.name: str = getattr(method, "__name__", "")
        self.__doc__ = getattr(method, "__doc__", None)

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    # The body of an ``@overload`` stub never runs.
    @overload
    def __get__(
        self, instance: None, owner: type | None = None
    ) -> Self: ...  # pragma: no cover

    @overload
    def __get__(
        self, instance: object, owner: type | None = None
    ) -> _T: ...  # pragma: no cover

    def __get__(self, instance: object | None, owner: type | None = None) -> Self | _T:
        if instance is None:
            return self
        return self.method(instance)

    # ``Never`` makes a type checker report every assignment.
    def __set__(self, instance: object, value: Never) -> None:
        raise assignment_error(type(instance), self.name)

    def __delete__(self, instance: object) -> None:
        raise assignment_error(type(instance), self.name)

    @override
    def __repr__(self) -> str:
        return f"computed({self.name})"


def assignment_error(cls: type, name: str) -> InvalidOperationError:
    """Return the error for an assignment to the ``@computed`` field ``name`` of ``cls``."""
    return InvalidOperationError(
        f"`{cls.__name__}.{name}` is a `@computed` field, so it takes no "
        f"assignment. Change the fields that its method reads."
    )
