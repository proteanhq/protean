"""The metaclass of the Pydantic element kinds.

``protean.fields.spec`` imports ``protean.utils.class_form``. The metaclass
names ``field`` as its field specifier, so it lives in a module that imports both.
"""

import sys
from collections.abc import Collection
from typing import Any, dataclass_transform, override

from pydantic import BaseModel
from pydantic._internal._decorators import mro_for_bases
from pydantic._internal._model_construction import (
    ModelMetaclass,
    build_lenient_weakvaluedict,
)
from pydantic._internal._typing_extra import parent_frame_namespace

from protean.fields.spec import (
    field,
    inherited_descriptors,
    inherited_field_bases,
    is_plain_value,
    takes_plain_default,
)
from protean.utils.class_form import (
    _COPIED_DECORATORS,
    BODY_DEFAULTS,
    FRAMEWORK_BUILT,
    BodyDefaults,
    _element_kind,
    _reassigned_mixin_fields,
    _refuse_model_validators,
    _refuse_pydantic_settings,
    _refuse_weakened_settings,
    _warn_validators_and_settings,
    _without_shadow_warnings,
    refuse_pydantic_computed_fields,
    register_class_statement,
)

if sys.version_info >= (3, 14):  # pragma: no branch
    import annotationlib


@dataclass_transform(kw_only_default=True, field_specifiers=(field,))
class ElementModelMetaclass(ModelMetaclass):
    """The metaclass of the Pydantic element kinds.

    It refuses a Pydantic setting given as a class keyword before Pydantic reads
    it, checks the class's Pydantic validators and settings once Pydantic has
    built its fields, and then registers the class statement. A
    class that Pydantic builds for a parametrized generic, such as
    ``Query[OrderSummary]``, registers in no domain.

    A type checker reads the ``dataclass_transform`` here, so an element's
    annotations and ``field()`` calls state its constructor keywords.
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
        """Create the element class and register its class statement.

        Raises:
            ConfigurationError: A class keyword names a Pydantic setting.
            IncorrectUsageError: The class has a Pydantic ``@computed_field`` or
                ``@model_validator``, or a ``model_config`` value that lets it
                hold undeclared or unchecked values.
        """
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
        namespace = _without_body_defaults(bases, namespace)
        with _without_shadow_warnings(
            _reassigned_mixin_fields(bases) | _fields_with_base_value(bases, namespace)
        ):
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


def _without_body_defaults(
    bases: tuple[type[Any], ...], namespace: dict[str, Any]
) -> dict[str, Any]:
    """Return *namespace* with the plain values over inherited fields under one private key.

    Pydantic refuses a value such as a ``time`` that the class body gives an inherited
    field with no annotation. ``BodyDefaults`` sets the values on the class, and
    ``resolve_fieldspecs`` makes each one the default of its field or refuses it.
    """
    if namespace.get(FRAMEWORK_BUILT):
        return namespace
    fields = inherited_field_bases(bases)
    mro = mro_for_bases(bases)
    descriptors = inherited_descriptors(bases)
    defaults = {
        name: value
        for name, value in namespace.items()
        if is_plain_value(value)
        and (
            name in descriptors
            or (name in fields and takes_plain_default(mro, fields[name], name))
        )
    }
    if not defaults:
        return namespace
    kept = {name: value for name, value in namespace.items() if name not in defaults}
    return {**kept, BODY_DEFAULTS: BodyDefaults(defaults)}


def _fields_with_base_value(
    bases: tuple[type[Any], ...], namespace: dict[str, Any]
) -> set[str]:
    """Return the inherited fields that a class in *bases* holds a value for and the class body does not annotate."""
    names = {
        name
        for name in inherited_field_bases(bases)
        if any(hasattr(base, name) for base in bases)
    }
    return names.difference(_annotated_names(namespace)) if names else names


def _annotated_names(namespace: dict[str, Any]) -> Collection[str]:
    """Return the names that a class body annotates, before Python creates the class."""
    if "__annotations__" in namespace or sys.version_info < (3, 14):
        annotations: dict[str, Any] = namespace.get("__annotations__", {})
        return annotations
    annotate = annotationlib.get_annotate_from_class_namespace(namespace)
    if annotate is None:
        return ()
    return annotationlib.call_annotate_function(
        annotate, format=annotationlib.Format.FORWARDREF
    )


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
        held for held in cls.__mro__ if isinstance(held, ElementModelMetaclass)
    ]
    protean_config = element_classes[-1].model_config

    _refuse_model_validators(cls, cls.__pydantic_decorators__.model_validators)
    _refuse_weakened_settings(cls, protean_config)
    _warn_validators_and_settings(cls, element_classes[1:], protean_config)
