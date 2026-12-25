"""The converter and serializer pair of a field typed with a class outside the legal field types.

``field(converter=..., serializer=...)`` builds a :class:`Conversion`. It sits
in the field's Pydantic annotation, beside the class. The class creation
checks, the stores and the IR builder read the pair from there.
"""

import functools
import inspect
import types
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import Field as PydanticField
from pydantic import GetCoreSchemaHandler, TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import CoreSchema, PydanticKnownError, core_schema

from protean.exceptions import IncorrectUsageError


# ``eq=False`` hashes by identity. A converter can be an object with no hash,
# and ``typing`` hashes the metadata of ``Annotated[...]``.
@dataclass(frozen=True, eq=False)
class Conversion:
    """Convert a passed value to ``python_type``, and an instance to ``stored_type``.

    Args:
        python_type: The annotated class.
        converter: Takes a passed value and returns a ``python_type`` instance.
        serializer: Takes a ``python_type`` instance and returns its stored value.
        stored_type: The serializer's return annotation.
        stored_rule: Takes output that is of ``stored_type``, and returns the
            value to store. It raises ``ValueError`` for an aware ``time``, and
            for free-form JSON that holds a value outside JSON.
        bounds: The field's ``min_value``, ``max_value``, ``greater_than`` and
            ``less_than``, by option name. The serializer's output must meet them.
    """

    python_type: type
    converter: Callable[[Any], Any]
    serializer: Callable[[Any], Any]
    stored_type: Any
    stored_rule: Callable[[Any], Any]
    bounds: dict[str, Any] = field(default_factory=dict)

    def convert(self, value: Any) -> Any:
        """Return ``value`` as a ``python_type`` instance. An instance comes back unchanged.

        Pydantic reads ``| None`` in the annotation first, so it passes ``None``
        only where the annotation does not accept it.

        Raises:
            ValueError: ``value`` is ``None``, or the converter returns
                another type.
            PydanticKnownError: The serialized value breaks a bound.
            IncorrectUsageError: The field has a bound, and ``dump`` raises.
            Exception: The converter or the serializer raises it.
        """
        if value is None:
            raise ValueError(f"Input should be a valid {self.python_type.__name__}")
        instance = (
            value if isinstance(value, self.python_type) else self.converter(value)
        )
        if not isinstance(instance, self.python_type):
            # Pydantic turns a ``ValueError`` into an error keyed by the field,
            # and lets a ``TypeError`` escape.
            raise ValueError(  # noqa: TRY004
                f"`{callable_name(self.converter)}` returned "
                f"`{type(instance).__name__}`, not `{self.python_type.__name__}`"
            )
        if self.bounds:
            self._check_bounds(self.dump(instance))
        return instance

    def dump(self, value: Any) -> Any:
        """Return the serializer's output for a ``python_type`` instance, and any other value unchanged.

        Raises:
            IncorrectUsageError: The output does not fit ``stored_type``, or
                ``stored_rule`` refuses it. An ``int`` and a ``Decimal`` fit
                ``float``, and come back as a ``float``.
        """
        if not isinstance(value, self.python_type):
            return value
        output = self.serializer(value)
        try:
            # Lax mode would accept text for a number, and a ``-> date``
            # serializer could return a ``datetime``.
            return self.stored_rule(
                self._output_type.validate_python(output, strict=True)
            )
        except ValueError as exc:
            reason = (
                exc.errors()[0]["msg"]
                if isinstance(exc, PydanticValidationError)
                else str(exc)
            )
            raise IncorrectUsageError(
                f"The serializer `{callable_name(self.serializer)}` of "
                f"`{self.python_type.__name__}` returned a "
                f"`{type(output).__name__}` that does not fit its return "
                f"annotation: {reason}"
            ) from exc

    @functools.cached_property
    def _output_type(self) -> TypeAdapter[Any]:
        return TypeAdapter(self.stored_type)

    @functools.cached_property
    def _bounded_type(self) -> Any:
        if not self.bounds:
            return self.stored_type
        constraints = {_CONSTRAINTS[name]: bound for name, bound in self.bounds.items()}
        return Annotated[self.stored_type, PydanticField(**constraints)]

    @functools.cached_property
    def _bound_check(self) -> TypeAdapter[Any]:
        return TypeAdapter(self._bounded_type)

    def _check_bounds(self, stored: Any) -> None:
        try:
            self._bound_check.validate_python(stored)
        except PydanticValidationError as exc:
            # A raise of the same error type keeps the message and the
            # ``error_messages`` key that a plain field of this type has.
            error = exc.errors()[0]
            error_type: Any = error["type"]
            raise PydanticKnownError(error_type, error.get("ctx")) from None

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        # ``handler(source)`` raises for a plain class, and would check a dataclass
        # by its own fields. The field accepts what ``convert`` accepts.
        stored = handler.generate_schema(self._bounded_type)
        return core_schema.no_info_plain_validator_function(
            self.convert,
            serialization=core_schema.plain_serializer_function_ser_schema(
                self.dump, return_schema=stored
            ),
            json_schema_input_schema=stored,
        )


# The Pydantic constraint of each bound option.
_CONSTRAINTS = {
    "min_value": "ge",
    "max_value": "le",
    "greater_than": "gt",
    "less_than": "lt",
}


def callable_name(function: Callable[..., Any]) -> str:
    """Return the name of a function or a class, of the function a ``partial`` wraps, or of a callable object's class."""
    if isinstance(function, functools.partial):
        return callable_name(function.func)
    name = getattr(function, "__name__", None)
    return name if isinstance(name, str) else type(function).__name__


def return_annotation(function: Callable[..., Any]) -> Any:
    """Return the evaluated return annotation of ``function``, or ``None`` in place of a missing one.

    ``-> None`` gives ``NoneType``.

    Raises:
        Exception: An annotation of ``function`` raises when it is evaluated,
            such as a ``NameError``.
    """
    try:
        inspect.signature(function)
    except (TypeError, ValueError):
        # A builtin class such as ``str`` has no readable signature.
        return None
    returned = inspect.signature(function, eval_str=True).return_annotation
    if returned is inspect.Signature.empty:
        return None
    return type(None) if returned is None else returned


def find_conversion(annotation: Any, metadata: Any = ()) -> Conversion | None:
    """Return the conversion of a field's own value, or ``None``.

    Pydantic keeps the metadata of an annotation that accepts ``None`` inside
    ``annotation``, and that of any other annotation in ``metadata``.
    """
    for item in metadata:
        if isinstance(item, Conversion):
            return item
    for member in _members(annotation):
        if get_origin(member) is Annotated:
            return find_conversion(None, member.__metadata__)
    return None


def find_item_conversion(annotation: Any) -> Conversion | None:
    """Return the conversion of each item of a ``list`` or a ``set``, or of each ``dict`` value, or ``None``."""
    for member in _members(annotation):
        # A bare ``typing.List`` has an origin and no arguments.
        if get_origin(member) in (list, set, dict) and get_args(member):
            return find_conversion(get_args(member)[-1])
    return None


def stored_annotation(annotation: Any, conversion: Conversion | None) -> Any:
    """Return ``annotation`` with each converted class replaced by the type its serializer returns.

    ``conversion`` is the conversion of the field's own value.
    """
    if conversion is not None:
        return _stored_value(annotation, conversion)
    item = find_item_conversion(annotation)
    if item is None:
        return annotation
    members = [_stored_collection(m, item) for m in _members(annotation)]
    return functools.reduce(lambda left, right: left | right, members)


def _stored_collection(member: Any, item: Conversion) -> Any:
    origin = get_origin(member)
    if origin is dict:
        key, value = get_args(member)
        return dict[key, _stored_value(value, item)]  # type: ignore[valid-type,misc]
    if origin in (list, set):
        return origin[_stored_value(get_args(member)[0], item)]
    return member


def _stored_value(annotation: Any, conversion: Conversion) -> Any:
    optional = type(None) in _members(annotation)
    return conversion.stored_type | None if optional else conversion.stored_type


def _members(annotation: Any) -> tuple[Any, ...]:
    """Return the members of a union, with or without metadata on it, and any other annotation alone."""
    if get_origin(annotation) is Annotated:
        members = _members(annotation.__origin__)
        return members if len(members) > 1 else (annotation,)
    if get_origin(annotation) in (Union, types.UnionType):
        return get_args(annotation)
    return (annotation,)
