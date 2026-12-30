"""Resolve string references between domain elements and assign aggregate clusters."""

from __future__ import annotations

import ast
import builtins
import inspect
import logging
import sys
from collections.abc import Callable, Container, Mapping
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    ForwardRef,
    Literal,
    Union,
    cast,
    get_args,
    get_origin,
    override,
)

from pydantic._internal._model_construction import unpack_lenient_weakvaluedict
from pydantic.errors import PydanticSchemaGenerationError, PydanticUndefinedAnnotation
from pydantic.fields import FieldInfo

from protean.core.aggregate import BaseAggregate
from protean.core.command_handler import derive_command_stream_category
from protean.core.database_model import (
    check_fields_and_register_stored_names,
    check_target_takes_database_model,
)
from protean.core.event_sourced_repository import check_event_sourced_part_of
from protean.core.process_manager import BaseProcessManager
from protean.core.value_object import BaseValueObject, project_resolved_names
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields.association import Association
from protean.fields.child import (
    install_late_child_field,
    late_child_field,
    names_child_entity,
    refuse_shared_child_type,
    replace_with_child_field,
)
from protean.fields.computed_fields import (
    ComputedField,
    refuse_computed_value_objects,
    resolve_computed_field,
)
from protean.fields.embedded import ValueObject as ValueObjectField
from protean.fields.embedded import _DescriptorRefusesDict
from protean.fields.legal_types import (
    check_annotation,
    check_element_reference,
    named_elements,
)
from protean.fields.resolved import ResolvedField
from protean.fields.spec import (
    _UNRESOLVED,
    _NamespaceReader,
    add_late_value_checks,
    annotations_beside,
    associated_field_message,
    build_deferred_field,
    built_identifier_at_init,
    deferred_fields,
    evaluate_annotation,
    expand_late_shared_type,
    holds_forward_reference,
    install_late_shared_field,
    late_shared_annotations,
    late_shared_field,
    waits_for_rebuild,
)
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import (
    PART_OF_KINDS,
    DomainObjects,
    _check_part_of_kind,
    _fully_qualified_name,
    folders,
)
from protean.utils.class_form import FRAMEWORK_BUILT
from protean.utils.reflection import _FIELDS, _ID_FIELD_NAME

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def _resolve_container_value_object(
    domain: Domain, descriptor: ValueObjectField, owner_cls: Any, field_name: str
) -> None:
    """Resolve the string value object of the ``Dict`` or ``List`` field ``field_name``.

    The owner's Pydantic model and its ``ResolvedField`` entry then carry the
    class in place of the string, as if the class had been declared first.

    Raises:
        ConfigurationError: No value object is registered under the string,
            or more than one is.
    """
    # A subclass registered next to its parent records the same descriptor, and
    # the parent's entry may have resolved it already.
    if isinstance(descriptor.value_object_cls, str):
        registered = cast(
            "type[BaseValueObject]",
            domain.fetch_element_cls_from_registry(
                descriptor.value_object_cls, (DomainObjects.VALUE_OBJECT,)
            ),
        )
        descriptor._resolve_to_cls(domain, registered, owner_cls)

    # The field's type comes from the resolved descriptor. A lookup by name in
    # a namespace misses a dotted name such as ``"money.Rate"``, and binds to
    # the wrong class when two value objects share a ``__name__``.
    spec = owner_cls.__protean_field_meta__[field_name]
    vo_cls = descriptor.value_object_cls
    if get_origin(spec.python_type) is dict:
        spec.python_type = dict[str, vo_cls]  # type: ignore[valid-type]
    else:
        spec.python_type = list[vo_cls]  # type: ignore[valid-type]
    annotation = spec.resolve_annotated()
    owner_cls.__annotations__[field_name] = annotation
    owner_cls.__pydantic_fields__[field_name] = FieldInfo.from_annotation(annotation)
    # A string another field still holds leaves the model incomplete until
    # that field resolves, so this rebuild does not raise.
    owner_cls.model_rebuild(force=True, raise_errors=False)

    field_info = owner_cls.model_fields[field_name]
    getattr(owner_cls, _FIELDS)[field_name] = ResolvedField(
        field_name, field_info, field_info.annotation
    )


class ElementResolver:
    """Resolve string references in domain elements and assign aggregate clusters.

    A string reference such as ``HasMany("Comment")`` resolves to the registered
    ``Comment`` class. ``Domain.__init__()`` creates one resolver, and
    ``Domain.init()`` calls it.

    Args:
        domain: The domain whose elements it resolves.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain

    def register_shared_value_objects(self) -> None:
        """Register each value object outside every folder that a field names by class.

        Such a value object has no ``part_of``. Every domain that names it
        registers the one class (ADR-0051 decision 7). Domain initialization
        calls this again after annotation resolution exposes more classes.
        """
        while True:
            # A stale class bound to a field before its name was redefined
            # shares the registered class's name, and must not replace it.
            registered = self._domain.registry.value_objects
            shared = [
                cls
                for cls in _value_object_classes(self._domain)
                if _fully_qualified_name(cls) not in registered and _is_shared(cls)
            ]
            if not shared:
                return
            for cls in shared:
                self._domain._register_element(DomainObjects.VALUE_OBJECT, cls)

    def rebuild_value_objects(self) -> None:
        """Resolve the class names in value object fields.

        A value object can name another value object by a string, as
        ``ValueObject("Geo")`` or ``geo: "Geo | None"``. This step covers the
        registered value objects and the value objects that registered
        elements embed. A registered element that embeds a rebuilt value
        object rebuilds after it.

        A ``ValueObject("<name>")`` field takes the value object the registry
        holds under that name or fully qualified name. When the registry holds
        none, the field keeps the class that Pydantic found while it built the
        class, and that class must be a value object.

        Pydantic resolves a string annotation. A name that the defining
        function or module already holds resolves while Python defines the
        class. Any other name resolves here, from the defining function, then
        the registered value objects, then the defining module. A name that
        two registered value objects share stays out of the registered set.
        A field gets the same spec whether its class comes before or after its
        shared type, when the shared type holds no ``field()``.

        A name that stays unresolved is recorded in
        ``_pending_class_resolutions`` for each field that holds it, and
        ``DomainValidator`` reports it. A ``ValueObject("<name>")`` field whose
        name more than one registered value object has is recorded in
        ``_ambiguous_class_resolutions``, even when Pydantic found one of
        those classes.

        Raises:
            ConfigurationError: A value object stays incomplete for a reason
                that no field's annotation explains, or a field's annotation
                names a class that Pydantic cannot validate.
            IncorrectUsageError: A deferred ``field()`` declaration's
                annotation does not evaluate to a type, or the declaration
                fails a check that class creation runs. A shared type declared
                after the class holds a ``field()``, or its field fails a check
                that class creation runs.
        """
        registered: list[type[BaseValueObject]] = [
            record.cls for record in self._domain.registry.value_objects.values()
        ]
        namespace = _unique_names(registered)
        self._forget_ambiguities(lambda entry: entry[0] == "ValueObjectName")

        # Pydantic would read a late shared type itself when it rebuilds an element
        # that embeds a value object, so each one is built before any class rebuilds.
        lookup = _NameLookup(self._domain)
        for element_cls in _elements_with_fields(self._domain):
            if not _is_value_object(element_cls):
                self._build_late_shared_fields(element_cls, lookup)

        bindings, built = self._bind_and_build_value_objects()

        # A class that embeds a rebuilt class rebuilds after it, because its
        # schema holds a copy of the embedded class's old schema. The order is
        # read again because a bound name adds an embedding.
        rebuilt: set[type[BaseValueObject]] = set()
        for cls in _value_object_classes(self._domain):
            bound, unbound, ambiguous = bindings[cls]
            force = (
                bound
                or cls in built
                or any(embedded in rebuilt for embedded in _embedded_value_objects(cls))
            )
            if (force or not cls.__pydantic_complete__) and self._rebuild_value_object(
                cls, namespace, unbound, force
            ):
                rebuilt.add(cls)
            self._record_unbound_names(cls, unbound, ambiguous)

        rebuilt |= self._project_resolved_value_objects(namespace)
        if rebuilt:
            _rebuild_elements_embedding(self._domain, rebuilt)

    def _project_resolved_value_objects(
        self, namespace: Mapping[str, type]
    ) -> set[type[BaseValueObject]]:
        """Finish each class that ``_value_object_from_entity()`` made before a name in it resolved.

        Such a class still holds the original value object. Returns every class
        that was rebuilt.
        """
        rebuilt: set[type[BaseValueObject]] = set()
        for cls in _value_object_classes(self._domain):
            if not cls.__pydantic_complete__:
                continue
            if project_resolved_names(cls) or any(
                embedded in rebuilt for embedded in _embedded_value_objects(cls)
            ):
                self._rebuild_value_object(cls, namespace, [], force=True)
                rebuilt.add(cls)
        return rebuilt

    def _bind_and_build_value_objects(
        self,
    ) -> tuple[
        dict[type[BaseValueObject], tuple[bool, list[str], dict[str, list[str]]]],
        set[type[BaseValueObject]],
    ]:
        """Bind the names and build the unresolved fields of every value object.

        Returns the binding of each class, and the classes that had a field built
        or the check of a ``time`` or a ``timedelta`` added.
        """
        # Every name binds before any class rebuilds, because rebuilding a
        # class also builds the schema of each value object it embeds. Building
        # a deferred field can expose an unregistered value object, so discovery
        # repeats until every embedded class has been bound and built too.
        bindings: dict[
            type[BaseValueObject],
            tuple[bool, list[str], dict[str, list[str]]],
        ] = {}
        lookup = _NameLookup(self._domain)
        built: set[type[BaseValueObject]] = set()
        while True:
            classes = _value_object_classes(self._domain)
            discovered = [cls for cls in classes if cls not in bindings]
            if not discovered:
                return bindings, built
            for cls in discovered:
                bindings[cls] = self._bind_value_object_names(cls)
                self._build_late_shared_fields(cls, lookup)
                checked = add_late_value_checks(cls, lookup.namespace(cls))
                if _build_deferred_fields(cls, lookup) or checked:
                    built.add(cls)

    def resolve_computed_fields(self) -> None:
        """Resolve the class names in the return annotations of ``@computed`` methods.

        A field whose return annotation names a class the domain does not know
        yet stays unresolved. A later call can resolve it, and
        :meth:`check_computed_fields` reports it.

        Raises:
            IncorrectUsageError: A return annotation is not a valid Python
                expression, is not a legal field type, or names an entity.
        """
        lookup = _NameLookup(self._domain)
        for cls, field in _unresolved_computed_fields(self._domain):
            known = lookup.computed_namespace(cls, field)
            names = _names_in_return_annotation(field)
            if all(name in known or hasattr(builtins, name) for name in names):
                resolve_computed_field(cls, field, known)

    def check_computed_fields(self) -> None:
        """Raise when a ``@computed`` method returns a class that no name resolves to.

        Raises:
            ConfigurationError: The message names the element, the method and
                each name.
        """
        lookup = _NameLookup(self._domain)
        for cls, field in _unresolved_computed_fields(self._domain):
            known = lookup.computed_namespace(cls, field)
            reasons = [
                f"the return annotation of `{field.field_name}` names `{name}`"
                + (
                    f", which more than one value object has: "
                    f"{', '.join(f'`{found}`' for found in lookup.shared[name])}"
                    if name in lookup.shared
                    else ", which nothing defines"
                )
                for name in _unknown_names(field._python_type, known)
            ]
            raise ConfigurationError(
                {
                    "element": f"`{cls.__name__}` names an undefined type: "
                    f"{'; '.join(reasons)}"
                }
            )

    def check_event_value_objects(self) -> None:
        """Raise when an event holds a value object with a ``@computed`` method.

        Class creation makes the same check, before the names that an event or a
        value object declares as strings resolve.

        Raises:
            IncorrectUsageError: The message names the event, the field, the
                value object and its method.
        """
        for record in self._domain.registry.events.values():
            refuse_computed_value_objects(record.cls)

    def resolve_element_annotations(self) -> None:
        """Resolve the class names in the field annotations of every element other than a value object.

        A field such as ``shipping_address: "Address | None"``, a ``field()``
        whose annotation did not resolve when the class was created, and a
        ``List(content_type="Address")`` field hold a name. Each name
        resolves from the defining function, then the registered value
        objects, then the defining module, then the other registered
        elements. A deferred ``field()`` declaration then builds its spec,
        and the element rebuilds. A field gets the same spec whether its class
        comes before or after its shared type, when the shared type holds no
        ``field()``.

        On an aggregate or entity, an annotation that names a child entity
        becomes a ``HasMany`` or ``HasOne`` field, also when Pydantic
        resolved the name from the defining function. An annotation that
        names an aggregate, or an entity on any other kind of element, raises
        an error. This check also covers a value object, a name that
        Pydantic resolved from the defining function, and the annotation
        beside a ``ValueObject(...)`` field. Any other bare
        annotation that names a registered entity stays as it is. A name that
        matches no class is recorded in ``_pending_class_resolutions``, and a
        name that two registered value objects share in
        ``_ambiguous_class_resolutions``. ``DomainValidator`` reports both.

        Raises:
            IncorrectUsageError: An annotation does not evaluate to a type, a
                resolved annotation is not a legal field type, such as a
                registered event, a deferred ``field()`` declaration names an
                aggregate, or an entity outside a child entity field, a field
                names an element its kind refuses, or it or its default fails a
                check that class creation runs. A shared type declared after
                the class holds a ``field()``.
        """
        lookup = _NameLookup(self._domain)
        self._forget_ambiguities(lambda entry: entry[0] == "ElementAnnotation")
        for cls in _elements_with_fields(self._domain):
            _check_resolved_references(cls)
            _check_annotations_beside(cls, lookup)
            if _is_value_object(cls):
                _check_associated_names(cls, lookup)
            else:
                self._resolve_annotations_of(cls, lookup)

    def _resolve_annotations_of(self, cls: Any, lookup: _NameLookup) -> None:
        """Resolve the names in the field annotations of ``cls``, and rebuild it when one resolves or a field gets the ``time`` check."""
        namespace = lookup.namespace(cls)
        resolved_any = self._build_resolved_child_fields(cls)
        # Registering a value object after the first step can make a name resolve.
        self._build_late_shared_fields(cls, lookup)
        for fname, raw in _named_annotations(cls).items():
            names = _names_in(raw)
            unknown = [name for name in names if not lookup.knows(cls, name)]
            if self._record_unknown_names(cls, fname, unknown, lookup):
                continue
            associated = [name for name in names if lookup.is_associated(cls, name)]
            if associated:
                annotation = _checked_associated_annotation(cls, fname, raw, lookup)
                if self._build_child_field(cls, fname, annotation):
                    resolved_any = True
                    continue
                if fname in deferred_fields(cls):
                    _refuse_associated_field_call(cls, fname, associated)
                # An entity that the element may name stays as written.
                continue
            _build_resolved_annotation(cls, fname, raw, namespace)
            resolved_any = True
        if (
            add_late_value_checks(cls, namespace)
            or resolved_any
            or waits_for_rebuild(cls)
        ):
            cls.model_rebuild(
                force=True, raise_errors=False, _types_namespace=namespace
            )
        _refresh_fields(cls)
        if built_identifier_at_init(cls):
            _track_deferred_identifier(cls)

    def _build_late_shared_fields(self, cls: Any, lookup: _NameLookup) -> None:
        """Build each field of ``cls`` whose shared type is declared after its class.

        ``cls`` stays as it is when a field cannot be built. The caller rebuilds
        the model.

        Raises:
            IncorrectUsageError: As ``late_shared_annotations``,
                ``expand_late_shared_type``, ``late_shared_field`` and
                ``late_child_field`` raise.
        """
        children: dict[str, Association] = {}
        built: dict[str, tuple[Any, Any]] = {}
        found = late_shared_annotations(cls, lookup.declared_namespace)
        for fname, annotation in found.items():
            if _holds_child_fields(cls):
                refuse_shared_child_type(cls.__name__, fname, annotation)
            expanded, use = expand_late_shared_type(cls, fname, annotation)
            if (
                fname not in deferred_fields(cls)
                and _holds_child_fields(cls)
                and names_child_entity(expanded)
            ):
                children[fname] = late_child_field(self._domain, cls, fname, expanded)
            else:
                built[fname] = late_shared_field(cls, fname, expanded, use)
        for fname, descriptor in children.items():
            install_late_child_field(cls, fname, descriptor)
        for fname, (spec, resolved) in built.items():
            install_late_shared_field(cls, fname, spec, resolved)

    def _build_resolved_child_fields(self, cls: Any) -> bool:
        """Replace each field of ``cls`` whose resolved annotation names a child entity, and return whether one was replaced.

        Pydantic resolves a quoted name from the function that defines
        ``cls``, so such an annotation holds no name for the other steps to
        read.

        Raises:
            IncorrectUsageError: The annotation is not a legal child entity
                field, as at class creation.
        """
        if not _holds_child_fields(cls):
            return False
        replaced = False
        for fname, finfo in list(cls.model_fields.items()):
            annotation = finfo.annotation
            if holds_forward_reference(annotation) or not names_child_entity(
                annotation
            ):
                continue
            replace_with_child_field(self._domain, cls, fname, annotation)
            replaced = True
        return replaced

    def _build_child_field(self, cls: Any, fname: str, annotation: Any) -> bool:
        """Replace field ``fname`` of an entity or aggregate with its child entity field, and return whether it did.

        Raises:
            IncorrectUsageError: The annotation names a child entity and is
                not a legal child entity field, as at class creation.
        """
        if not _holds_child_fields(cls):
            return False
        if not names_child_entity(annotation):
            return False
        replace_with_child_field(self._domain, cls, fname, annotation)
        return True

    def _record_unknown_names(
        self, cls: Any, fname: str, unknown: list[str], lookup: _NameLookup
    ) -> bool:
        """Record each name in ``unknown`` that names no entity or aggregate, and return whether any was recorded.

        A name that two registered value objects share is also recorded as
        ambiguous.
        """
        entry = ("ElementAnnotation", (fname, cls))
        recorded = False
        for name in unknown:
            if name in lookup.shared:
                self._record_ambiguity(name, entry, lookup.shared[name])
            elif lookup.is_associated(cls, name):
                continue
            self._add_pending(name, entry)
            recorded = True
        return recorded

    def _record_unbound_names(
        self,
        cls: type[BaseValueObject],
        unbound: list[str],
        ambiguous: Mapping[str, list[str]],
    ) -> None:
        """Record each field in ``unbound`` that holds no value object as pending.

        Each field in ``ambiguous`` is recorded with its matching qualified
        names, whether or not it holds a value object.
        """
        for fname in unbound:
            name = cls.__value_object_names__[fname][0]
            entry = ("ValueObjectName", (fname, cls))
            if fname in ambiguous:
                # The class Pydantic found in the defining module can be one of
                # the matches, and that still picks one match silently.
                self._record_ambiguity(name, entry, ambiguous[fname])
            if not _value_object_name_resolved(cls, fname):
                self._add_pending(name, entry)

    def _rebuild_value_object(
        self,
        cls: type[BaseValueObject],
        namespace: Mapping[str, type],
        unbound: list[str],
        force: bool,
    ) -> bool:
        """Rebuild ``cls`` and return whether the rebuild completed it.

        Raises:
            ConfigurationError: A field's annotation names a class that
                Pydantic cannot validate, and no field in ``unbound`` explains
                it.
        """
        try:
            # ``force=True`` replaces the schema that Pydantic built while
            # defining the class, when the defining function or module held
            # another class under the same name.
            cls.model_rebuild(force=force, _types_namespace=namespace)
        except PydanticUndefinedAnnotation as exc:
            self._record_unresolved_annotations(cls, namespace, unbound, exc)
            return False
        except PydanticSchemaGenerationError as exc:
            # ``rebuild_value_objects`` records an unbound name that resolves
            # to a class other than a value object.
            if unbound:
                return False
            raise ConfigurationError(
                {"element": f"`{cls.__name__}` names an invalid type: {exc}"}
            ) from exc
        cls._rebind_fields()
        return True

    def _bind_value_object_names(
        self, cls: type[BaseValueObject]
    ) -> tuple[bool, list[str], dict[str, list[str]]]:
        """Bind each ``ValueObject("<name>")`` field of ``cls`` to the registry's class.

        Returns:
            Whether any field was bound, the fields whose name the registry
            does not hold exactly once, and for each of those fields whose name
            the registry holds more than once, the matching qualified names.
        """
        unbound: list[str] = []
        ambiguous: dict[str, list[str]] = {}
        bound = False
        for fname, (name, _required) in cls.__value_object_names__.items():
            try:
                vo_cls = self._domain.fetch_element_cls_from_registry(
                    name, (DomainObjects.VALUE_OBJECT,)
                )
            except ConfigurationError as exc:
                unbound.append(fname)
                matches = _ambiguous_matches(exc)
                if matches is not None:
                    ambiguous[fname] = matches
            else:
                cls._bind_value_object_name(fname, vo_cls)
                bound = True
        return bound, unbound, ambiguous

    def _record_unresolved_annotations(
        self,
        cls: type[BaseValueObject],
        namespace: Mapping[str, type],
        unbound: list[str],
        exc: PydanticUndefinedAnnotation,
    ) -> None:
        """Record one pending resolution per field and unknown name in ``cls``.

        The fields in ``unbound`` are recorded by name, so their annotations
        are skipped.

        Raises:
            ConfigurationError: Neither an unbound field, an unknown name in a
                field's annotation, nor an incomplete value object that a
                field embeds explains why ``cls`` is incomplete.
        """
        module = sys.modules.get(cls.__module__)
        known: set[str] = {
            *namespace,
            *(vars(module) if module else {}),
            *(cls.__pydantic_parent_namespace__ or {}),
        }
        explained = bool(unbound)
        for fname, finfo in cls.model_fields.items():
            if fname in unbound:
                continue
            for name in _unknown_names(finfo.annotation, known):
                self._add_pending(name, ("ValueObjectAnnotation", (fname, cls)))
                explained = True
            # An embedded value object records its own unknown names.
            explained = explained or any(
                issubclass(embedded, BaseValueObject)
                and not embedded.__pydantic_complete__
                for embedded in _classes_in(finfo.annotation)
            )
        if not explained:
            raise ConfigurationError(
                {"element": f"`{cls.__name__}` names an undefined type: {exc}"}
            ) from exc

    def _add_pending(self, name: str, entry: tuple[str, Any]) -> None:
        # A second ``init()`` or a ``check()`` before ``init()`` records the
        # same entry again.
        entries = self._domain._pending_class_resolutions[name]
        if entry not in entries:
            entries.append(entry)

    def _record_ambiguity(
        self, name: str, entry: tuple[str, Any], matches: list[str]
    ) -> None:
        self._domain._ambiguous_class_resolutions.append((name, entry, matches))

    def _forget_ambiguities(self, owned: Callable[[tuple[str, Any]], bool]) -> None:
        # Each pass records its ambiguities again, so a second ``init()`` or a
        # ``check()`` before ``init()`` neither repeats one nor keeps one whose
        # name has since resolved.
        self._domain._ambiguous_class_resolutions[:] = [
            record
            for record in self._domain._ambiguous_class_resolutions
            if not owned(record[1])
        ]

    def resolve_references(self) -> None:
        """Resolve the domain's pending string references to classes.

        A reference whose target is not registered stays in
        ``_pending_class_resolutions``, and ``DomainValidator`` reports it with
        context. Only the failed entries stay, because one name can be the
        target of several references and the resolved ones must not be
        reported. A reference whose name matches more than one registered
        element is also recorded in ``_ambiguous_class_resolutions``.
        """
        # ``rebuild_value_objects`` records the ambiguous value object names, and
        # ``resolve_element_annotations`` the ambiguous names in annotations.
        self._forget_ambiguities(
            lambda entry: entry[0] not in ("ValueObjectName", "ElementAnnotation")
        )
        pending = self._domain._pending_class_resolutions
        for name in list(pending.keys()):
            unresolved: list[Any] = []
            # An entity's ``part_of`` is resolved and checked before its
            # reference field, which cannot point at an owner without an
            # identity field.
            entries = sorted(pending[name], key=lambda e: e[0] != "AggregateCls")
            for entry in entries:
                resolution_type, params = entry
                try:
                    self._resolve_entry(name, resolution_type, params)
                except ConfigurationError as exc:
                    unresolved.append(entry)
                    matches = _ambiguous_matches(exc)
                    if matches is not None:
                        self._record_ambiguity(name, entry, matches)

            if unresolved:
                pending[name] = unresolved
            else:
                del pending[name]

    def _resolve_entry(self, name: str, resolution_type: str, params: Any) -> None:
        """Resolve one pending reference to the element named ``name``.

        Raises:
            ConfigurationError: The reference stays unresolved.
            NotSupportedError: ``resolution_type`` is unknown.
        """
        match resolution_type:
            case "Association":
                field_obj, owner_cls = params
                to_cls = self._domain.fetch_element_cls_from_registry(
                    field_obj.to_cls,
                    (
                        DomainObjects.AGGREGATE,
                        DomainObjects.ENTITY,
                    ),
                )
                field_obj._resolve_to_cls(self._domain, to_cls, owner_cls)
            case "ValueObject":
                field_obj, owner_cls = params
                to_cls = self._domain.fetch_element_cls_from_registry(
                    field_obj.value_object_cls,
                    (DomainObjects.VALUE_OBJECT,),
                )
                field_obj._resolve_to_cls(self._domain, to_cls, owner_cls)
            case "ContainerValueObject":
                field_obj, owner_cls, field_name = params
                _resolve_container_value_object(
                    self._domain, field_obj, owner_cls, field_name
                )
            case "ValueObjectName":
                field_name, vo_cls = params
                if not _value_object_name_resolved(vo_cls, field_name):
                    raise ConfigurationError(
                        {
                            "element": (
                                f"`{vo_cls.__name__}` names an "
                                f"unknown value object `{name}`"
                            )
                        }
                    )
            case "ValueObjectAnnotation":
                _field_name, vo_cls = params
                if not vo_cls.__pydantic_complete__:
                    raise ConfigurationError(
                        {
                            "element": (
                                f"`{vo_cls.__name__}` names an "
                                f"unknown value object `{name}`"
                            )
                        }
                    )
            case "ElementAnnotation":
                field_name, owner_cls = params
                if field_name in _named_annotations(owner_cls):
                    raise ConfigurationError(
                        {
                            "element": (
                                f"`{owner_cls.__name__}.{field_name}` has a "
                                f"type annotation that names undefined `{name}`"
                            )
                        }
                    )
            case "AggregateCls":
                cls = params
                to_cls = self._resolve_part_of(cls)
                cls.meta_.part_of = to_cls
                _check_part_of_kind(cls)
                self._finalize_aggregate_link(cls, to_cls)
            case "ProjectionCls":
                cls = params
                to_cls = self._domain.fetch_element_cls_from_registry(
                    cls.meta_.projector_for,
                    (DomainObjects.PROJECTION,),
                )
                cls.meta_.projector_for = to_cls
            case "QueryProjectionCls":
                cls = params
                to_cls = self._domain.fetch_element_cls_from_registry(
                    cls.meta_.part_of,
                    (DomainObjects.PROJECTION,),
                )
                cls.meta_.part_of = to_cls
            case "QueryHandlerProjectionCls":
                cls = params
                to_cls = self._domain.fetch_element_cls_from_registry(
                    cls.meta_.part_of,
                    (DomainObjects.PROJECTION,),
                )
                cls.meta_.part_of = to_cls
            case _:
                raise NotSupportedError(
                    f"Resolution Type {resolution_type} not supported"
                )

    def _resolve_part_of(self, cls: Any) -> Any:
        """Resolve a string ``part_of`` against the kinds the element allows.

        Each kind is tried on its own, aggregate first. A name shared by an
        aggregate and an entity or process manager resolves to the aggregate,
        and is never ambiguous across two kinds. The search moves to the next
        kind only when no element of the current kind has the name. A name that
        is ambiguous within one kind fails, and never binds to an element of a
        later kind.
        """
        name = cls.meta_.part_of
        *preferred, last = PART_OF_KINDS[cls.element_type]
        for kind in preferred:
            if self._has_element_named(name, kind):
                return self._domain.fetch_element_cls_from_registry(name, (kind,))
        return self._domain.fetch_element_cls_from_registry(name, (last,))

    def _has_element_named(self, name: str, kind: DomainObjects) -> bool:
        registry = self._domain._domain_registry
        return name in registry._elements[kind.value] or any(
            record.class_type == kind.value
            for record in registry._elements_by_name.get(name, [])
        )

    def _finalize_aggregate_link(self, cls: Any, aggregate_cls: Any) -> None:
        """Do the registration work that a string ``part_of`` deferred.

        Registration does this work for a class ``part_of``, and skips it for a
        string until the reference resolves:

        - A command handler derives its ``stream_category`` from the aggregate.
        - An event handler with no ``stream_category`` of its own takes the
          aggregate's.
        - Handler setup in ``Domain.init()`` sets both categories again later.
        - An event-sourced repository checks that the aggregate is event
          sourced.
        - A database model's fields are checked against its target, an
          aggregate, an entity or a projection, its renames are read, and the
          model is filed under that target. The check and the renames wait for
          the child links when a model of an entity declares a name the entity
          does not have.
        """
        element_type = cls.element_type
        if element_type == DomainObjects.COMMAND_HANDLER:
            cls.meta_.stream_category = derive_command_stream_category(aggregate_cls)
        elif (
            element_type == DomainObjects.EVENT_HANDLER
            and cls.meta_.stream_category is None
        ):
            cls.meta_.stream_category = aggregate_cls.meta_.stream_category
        elif element_type == DomainObjects.EVENT_SOURCED_REPOSITORY:
            check_event_sourced_part_of(cls)
        elif element_type == DomainObjects.DATABASE_MODEL:
            check_target_takes_database_model(cls, location="Domain.init")
            check_fields_and_register_stored_names(cls)
            self._domain._file_database_model(cls)

    def assign_aggregate_clusters(self) -> None:
        """Set the aggregate cluster of each aggregate, entity, event and command.

        An aggregate or process manager is its own cluster. An entity, event or
        command gets the root at the end of its ``part_of`` chain.
        """
        registry = self._domain._domain_registry

        for element_type in [DomainObjects.AGGREGATE, DomainObjects.PROCESS_MANAGER]:
            for element in registry._elements[element_type.value].values():
                element.cls.meta_.aggregate_cluster = element.cls

        for element_type in [
            DomainObjects.ENTITY,
            DomainObjects.EVENT,
            DomainObjects.COMMAND,
        ]:
            for element in registry._elements[element_type.value].values():
                element.cls.meta_.aggregate_cluster = _cluster_root(element.cls)

    def set_aggregate_cluster_options(self) -> None:
        """Give each concrete entity its aggregate cluster's ``database``."""
        registry = self._domain._domain_registry
        for element in registry._elements[DomainObjects.ENTITY.value].values():
            if element.cls.meta_.abstract:
                continue
            element.cls.meta_.database = (
                element.cls.meta_.aggregate_cluster.meta_.database
            )


class _NameLookup:
    """Look up the class names in an element's annotations.

    A name resolves from the class's defining function, then the registered
    value objects, then the class's module, then the other registered
    elements, such as events, so that the legal-type check refuses them by
    name. A name that two registered value objects share is in ``shared``
    with their qualified names, and the name of a registered entity or
    aggregate is in ``associated``.
    """

    def __init__(self, domain: Domain) -> None:
        registered: list[type[BaseValueObject]] = [
            record.cls for record in domain.registry.value_objects.values()
        ]
        self.unique = _unique_names(registered)
        by_name: dict[str, list[str]] = {}
        for vo_cls in registered:
            by_name.setdefault(vo_cls.__name__, []).append(
                _fully_qualified_name(vo_cls)
            )
        self.shared = {name: fqns for name, fqns in by_name.items() if len(fqns) > 1}
        associated = [
            record.cls
            for records in (domain.registry.aggregates, domain.registry.entities)
            for record in records.values()
        ]
        # Entities come last in ``associated``, so an entity wins a name that it
        # shares with an aggregate. An element that refuses the entity refuses
        # the aggregate too.
        self.associated = {cls.__name__: cls for cls in associated}
        self.associated_classes = set(associated)
        self.associated_by_name = _unique_names(associated)
        self.other = _unique_names(
            [
                other
                for kind, classes in domain.registry.elements.items()
                if kind not in ("value_objects", "aggregates", "entities")
                for other in classes
            ]
        )

    def is_associated(self, cls: Any, name: str) -> bool:
        """Return whether the binding that wins for ``cls`` is an entity or aggregate.

        The fallback to a registered name applies only when no defining
        function, value object, module, builtin or other element binding wins.
        """
        parent = _parent_namespace(cls)
        if name in parent:
            return parent[name] in self.associated_classes
        if name in self.shared or name in self.unique:
            return False
        module = _module_namespace(cls)
        if name in module:
            return module[name] in self.associated_classes
        if hasattr(builtins, name) or name in self.other:
            return False
        return name in self.associated

    def knows(self, cls: Any, name: str) -> bool:
        """Return whether ``name`` resolves to exactly one object for ``cls``."""
        if name in _parent_namespace(cls):
            return True
        if name in self.shared:
            return False
        return (
            name in self.unique
            or name in _module_namespace(cls)
            or hasattr(builtins, name)
            or name in self.other
        )

    def namespace(self, cls: Any) -> dict[str, Any]:
        return {
            **self.other,
            **_module_namespace(cls),
            **self.unique,
            **_parent_namespace(cls),
        }

    def declared_namespace(self, cls: type, module_owner: type) -> dict[str, Any]:
        """Return the names that an annotation in the body of ``cls`` has when its shared type is declared first.

        The class body wins, then the function that defines ``cls``, then the
        module of ``module_owner``, then the module of ``cls``. A registered
        element takes a name that none of them binds.
        """
        own_annots = inspect.get_annotations(cls)
        body = {k: v for k, v in vars(cls).items() if k not in own_annots}
        parent = (
            _parent_namespace(cls)
            if hasattr(cls, "__pydantic_parent_namespace__")
            else {}
        )
        return {
            **self.other,
            **self.unique,
            **_module_namespace(cls),
            **_module_namespace(module_owner),
            **parent,
            **body,
        }

    def computed_namespace(self, cls: Any, field: ComputedField) -> dict[str, Any]:
        """Return the names that the return annotation of the ``@computed`` field ``field`` can use.

        They are the names of the registered elements, the names in the module
        of the class whose body holds the method, and the names in the function
        that defines that class. When the method comes from a plain mixin, the
        function that defines ``cls`` gives its names instead. A name that two
        value objects share is left out unless the function holds it.
        """
        owner = field.owner
        parent = _parent_namespace(
            owner if hasattr(owner, "__pydantic_parent_namespace__") else cls
        )
        found = {
            **self.associated_by_name,
            **self.other,
            **_module_namespace(owner),
            **self.unique,
        }
        for name in self.shared:
            found.pop(name, None)
        return {**found, **parent}

    def namespace_beside(self, cls: Any) -> dict[str, Any]:
        """Return the names that an annotation beside a field function of ``cls`` can use.

        The class body wins, then the names ``namespace`` returns. A registered
        entity or aggregate takes a name that has no other binding.
        """
        associated = {
            name: found
            for name, found in self.associated.items()
            if name not in self.shared and not hasattr(builtins, name)
        }
        # A field's value is its declaration, so ``Buyer: "Buyer | None"`` reads
        # the class ``Buyer``.
        fields = getattr(cls, _FIELDS, {})
        body = {name: value for name, value in vars(cls).items() if name not in fields}
        return {**associated, **self.namespace(cls), **body}


def _checked_associated_annotation(
    cls: Any, fname: str, raw: Any, lookup: _NameLookup
) -> Any:
    """Return the annotation of field ``fname`` evaluated with the registered entities and aggregates.

    Raises:
        IncorrectUsageError: The annotation does not evaluate, or it names an
            entity or aggregate ``cls`` cannot hold.
    """
    namespace = {**lookup.associated_by_name, **lookup.namespace(cls)}
    annotation = evaluate_annotation(cls.__name__, fname, raw, namespace)
    check_element_reference(cls.__name__, cls.element_type, fname, annotation)
    return annotation


def _check_associated_names(cls: Any, lookup: _NameLookup) -> None:
    """Raise when a value object's quoted annotation names a registered entity or aggregate.

    A value object resolves its names from the registered value objects, so
    such a name never resolves there. Each name is checked alone, so a name
    in the same annotation that matches no class stays for
    ``rebuild_value_objects`` to record.

    Raises:
        IncorrectUsageError: As ``check_element_reference`` raises.
    """
    namespace = {**lookup.associated_by_name, **lookup.namespace(cls)}
    for fname, raw in _named_annotations(cls).items():
        for name in _names_in(raw):
            if lookup.is_associated(cls, name):
                check_element_reference(
                    cls.__name__, cls.element_type, fname, namespace.get(name)
                )


def _check_annotations_beside(cls: Any, lookup: _NameLookup) -> None:
    """Raise when a quoted annotation beside a ``ValueObject(...)`` field names a registered entity or aggregate ``cls`` cannot hold.

    A name that matches no registered entity or aggregate passes, because the
    ``ValueObject(...)`` call sets the field's type. The message names the class
    that declares the field, which can be an unregistered base of ``cls``.

    Raises:
        IncorrectUsageError: As ``check_element_reference`` raises.
    """
    for owner in cls.__mro__:
        if not (beside := annotations_beside(owner)):
            continue
        reader = _NamespaceReader(lookup.namespace_beside(owner))
        for fname, raw in beside.items():
            for found in _elements_beside(raw, reader, set()):
                if found in lookup.associated_classes:
                    check_element_reference(
                        owner.__name__, owner.element_type, fname, found
                    )


def _elements_beside(
    annotation: Any, reader: _NamespaceReader, seen: set[str]
) -> list[type]:
    """Return each entity or aggregate class that ``annotation`` names, with its quoted parts evaluated by ``reader``.

    When a quoted part does not evaluate as a whole, each reference in it is
    evaluated alone, so ``"Item | Unknown"`` still names ``Item``. ``seen``
    collects the quoted parts already read.
    """
    found = named_elements(annotation)
    for text in _quoted_texts(annotation):
        if text in seen:
            continue
        seen.add(text)
        value = reader.evaluate(text)
        parts = _references_in(text, reader) if value is _UNRESOLVED else [value]
        for part in parts:
            found.extend(_elements_beside(part, reader, seen))
    return found


def _check_resolved_references(cls: Any) -> None:
    """Raise when a field annotation that holds no name names an entity or aggregate ``cls`` cannot hold.

    The class creation check passes a quoted name it cannot resolve. Pydantic
    can resolve that name from the function that defines ``cls``, and a value
    object resolves its names when it rebuilds, so this check reads the
    resolved field annotations.

    Raises:
        IncorrectUsageError: As ``check_element_reference`` raises.
    """
    for fname, finfo in cls.model_fields.items():
        # A ``ValueObject(...)`` descriptor writes this marker, and domain
        # validation refuses its target when it is not a value object.
        if any(isinstance(item, _DescriptorRefusesDict) for item in finfo.metadata):
            continue
        if not holds_forward_reference(finfo.annotation):
            check_element_reference(
                cls.__name__,
                getattr(cls, "element_type", None),
                fname,
                finfo.annotation,
            )


def _holds_child_fields(cls: Any) -> bool:
    return getattr(cls, "element_type", None) in (
        DomainObjects.AGGREGATE,
        DomainObjects.ENTITY,
    )


def _refuse_associated_field_call(cls: Any, fname: str, names: list[str]) -> None:
    """Raise ``IncorrectUsageError`` for a ``field()`` whose annotation names an entity or aggregate."""
    raise IncorrectUsageError(
        associated_field_message(cls.__name__, fname, ", ".join(names))
    )


def _parent_namespace(cls: Any) -> Mapping[str, Any]:
    """Return the names of the function that defines ``cls``, or none at module level."""
    # Pydantic stores the namespace with each class behind a weak reference.
    return unpack_lenient_weakvaluedict(cls.__pydantic_parent_namespace__) or {}


def _module_namespace(cls: Any) -> Mapping[str, Any]:
    module = sys.modules.get(cls.__module__)
    return vars(module) if module else {}


def _named_annotations(cls: Any) -> dict[str, Any]:
    """Return each field of ``cls`` whose annotation holds a class name, with that annotation.

    A ``Dict`` or ``List`` whose values are ``ValueObject("<name>")`` is left
    out, because ``resolve_references`` resolves its descriptor.
    """
    deferred = deferred_fields(cls)
    specs = getattr(cls, "__protean_field_meta__", {})
    named: dict[str, Any] = {}
    for fname, finfo in cls.model_fields.items():
        if isinstance(
            getattr(specs.get(fname), "content_type", None), ValueObjectField
        ):
            continue
        if fname in deferred or holds_forward_reference(finfo.annotation):
            named[fname] = finfo.annotation
    return named


def _names_in(annotation: Any) -> list[str]:
    """Return the names that the forward references in ``annotation`` use.

    The names inside one string come back sorted. The names of separate
    union or generic arguments keep the order of the arguments. A quoted
    generic argument is another type expression; a ``Literal`` value and
    ``Annotated`` metadata are not.
    """
    names: list[str] = []
    for text in _quoted_texts(annotation):
        # Pydantic refuses a field annotation that is not an expression when it
        # creates the class. Only the return annotation of a ``@computed``
        # method can fail to parse here.
        tree = ast.parse(text, mode="eval")
        collector = _TypeNameCollector()
        collector.visit(tree)
        names.extend(sorted(collector.names))
    return names


def _quoted_texts(annotation: Any) -> list[str]:
    """Return the text of each forward reference in ``annotation``, in the order written.

    A ``Literal`` value, ``Annotated`` metadata and the content of a
    ``ClassVar`` are left out.
    """
    if isinstance(annotation, str):
        return [annotation]
    if isinstance(annotation, ForwardRef):
        return [annotation.__forward_arg__]
    args: list[Any] | tuple[Any, ...]
    if isinstance(annotation, list):
        args = annotation
    else:
        origin = get_origin(annotation)
        if origin is Literal or origin is ClassVar:
            return []
        args = get_args(annotation)
        if origin is Annotated:
            args = args[:1]
    return [text for arg in args for text in _quoted_texts(arg)]


def _references_in(text: str, reader: _NamespaceReader) -> list[str]:
    """Return each reference in the type expression ``text``, sorted, or none when ``text`` does not parse.

    ``reader`` evaluates each generic, so an alias of ``ClassVar``, ``Literal``
    or ``Annotated`` reads as the form it names.
    """
    collector = _ReferenceCollector(reader)
    try:
        # ``eval`` accepts leading spaces, and ``ast.parse`` refuses them.
        collector.visit(ast.parse(text.strip(), mode="eval"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        # ``ValueError`` covers a lone surrogate, and the last two a deeply
        # nested expression.
        return []
    return sorted(collector.names)


class _TypeNameCollector(ast.NodeVisitor):
    """Collect names in type positions, including nested string annotations."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    @override
    def visit_Name(self, node: ast.Name) -> None:
        self.names.add(node.id)

    @override
    def visit_Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, str):
            return
        try:
            tree = ast.parse(node.value, mode="eval")
        except SyntaxError:
            # The evaluator reports a string that is not a type expression.
            return
        self.visit(tree)

    @override
    def visit_Call(self, node: ast.Call) -> None:
        # A field factory's arguments are values, not type positions.
        self.visit(node.func)

    @override
    def visit_Subscript(self, node: ast.Subscript) -> None:
        self.visit(node.value)
        kind = (
            node.value.id
            if isinstance(node.value, ast.Name)
            else node.value.attr
            if isinstance(node.value, ast.Attribute)
            else None
        )
        if kind == "Literal":
            return
        if kind == "Annotated":
            if isinstance(node.slice, ast.Tuple):
                if node.slice.elts:
                    self.visit(node.slice.elts[0])
            else:
                self.visit(node.slice)
            return
        self.visit(node.slice)


class _ReferenceCollector(_TypeNameCollector):
    """Collect references in type positions: a name, a whole dotted name or a nested string.

    The content of a ``ClassVar`` is left out.
    """

    def __init__(self, reader: _NamespaceReader) -> None:
        super().__init__()
        self._reader = reader

    @override
    def visit_Attribute(self, node: ast.Attribute) -> None:
        self.names.add(ast.unparse(node))

    @override
    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self.names.add(node.value)

    @override
    def visit_Subscript(self, node: ast.Subscript) -> None:
        form = self._reader.evaluate(ast.unparse(node.value))
        if form is ClassVar or form is Literal:
            return
        if form is Annotated and isinstance(node.slice, ast.Tuple):
            for written in node.slice.elts[:1]:
                self.visit(written)
            return
        super().visit_Subscript(node)


def _refresh_fields(cls: Any) -> None:
    """Point the ``ResolvedField`` entries of ``cls`` at its rebuilt model fields."""
    fields_map = getattr(cls, _FIELDS)
    for fname, finfo in cls.model_fields.items():
        current = fields_map.get(fname)
        if isinstance(current, ResolvedField) and current._field_info is not finfo:
            # ``_bind`` clears the mark that the entity base sets.
            stored_whole = current._stored_whole
            current._bind(finfo, finfo.annotation)
            current._stored_whole = stored_whole


def _build_resolved_annotation(
    cls: Any, fname: str, raw: Any, namespace: dict[str, Any]
) -> None:
    """Build a deferred ``field()`` or check a plain annotation of ``cls``."""
    annotation = evaluate_annotation(cls.__name__, fname, raw, namespace)
    if fname in deferred_fields(cls):
        build_deferred_field(cls, fname, annotation)
        return
    check_element_reference(cls.__name__, cls.element_type, fname, annotation)
    check_annotation(cls.__name__, fname, annotation)


def _track_deferred_identifier(cls: Any) -> None:
    """Record the name of the identifier of ``cls`` after a deferred ``field(identifier=True)`` builds.

    Class creation counted the identifiers before the deferred field held
    its ``identifier`` option.

    Raises:
        NotSupportedError: ``cls`` is not abstract and has more than one
            identifier field, such as the ``id`` a base adds and the deferred
            identifier.
    """
    if getattr(getattr(cls, "meta_", None), "abstract", False):
        return
    names = [
        name
        for name, fobj in getattr(cls, _FIELDS, {}).items()
        if getattr(fobj, "identifier", False)
    ]
    if len(names) > 1:
        listed = ", ".join(f"`{name}`" for name in names)
        raise NotSupportedError(
            f"`{cls.__name__}` has more than one identifier field: {listed}. "
            f"An element has one identifier."
        )
    setattr(cls, _ID_FIELD_NAME, names[0])


def _build_deferred_fields(cls: Any, lookup: _NameLookup) -> bool:
    """Build each deferred ``field()`` of ``cls`` whose names resolve, and return whether any did.

    A field whose name does not resolve stays deferred, and the rebuild
    records it as pending.
    """
    namespace = lookup.namespace(cls)
    built = False
    for fname in list(deferred_fields(cls)):
        raw = cls.model_fields[fname].annotation
        if all(lookup.knows(cls, name) for name in _names_in(raw)):
            annotation = evaluate_annotation(cls.__name__, fname, raw, namespace)
            build_deferred_field(cls, fname, annotation)
            built = True
    return built


def _ambiguous_matches(exc: ConfigurationError) -> list[str] | None:
    """Return the qualified names an ambiguous lookup matched, or ``None`` for another failure."""
    if exc.code != DiagnosticCode.CONFIG_AMBIGUOUS_ELEMENT_NAME:
        return None
    return list((exc.extra_info or {}).get("matches", []))


def _unique_names(classes: list[type]) -> dict[str, type]:
    """Map each class name that exactly one of ``classes`` has to that class."""
    by_name: dict[str, list[type]] = {}
    for cls in classes:
        by_name.setdefault(cls.__name__, []).append(cls)
    return {name: found[0] for name, found in by_name.items() if len(found) == 1}


def _elements_with_fields(domain: Domain) -> list[Any]:
    return [
        cls
        for classes in domain.registry.elements.values()
        for cls in classes
        if hasattr(cls, "model_fields")
    ]


def _rebuild_elements_embedding(
    domain: Domain, rebuilt: Container[type[BaseValueObject]]
) -> None:
    """Rebuild each registered element other than a value object that embeds a class in ``rebuilt``."""
    for classes in domain.registry.elements.values():
        for cls in classes:
            if _is_value_object(cls) or not hasattr(cls, "model_rebuild"):
                continue
            if any(embedded in rebuilt for embedded in _embedded_value_objects(cls)):
                cls.model_rebuild(force=True, raise_errors=False)


def _names_in_return_annotation(field: ComputedField) -> list[str]:
    """Return the names that the return annotation of a ``@computed`` method uses.

    Raises:
        IncorrectUsageError: The annotation holds a string that Python cannot parse.
    """
    try:
        return _names_in(field._python_type)
    except SyntaxError as exc:
        raise IncorrectUsageError(
            f"`{field.owner.__name__}.{field.field_name}` is a `@computed` method "
            f"annotated to return `{field._python_type}`, which is not a valid "
            f"Python expression."
        ) from exc


def _unresolved_computed_fields(domain: Domain) -> list[tuple[type, ComputedField]]:
    """Return each ``@computed`` field whose return annotation names an undefined class.

    The list covers every registered element and every value object that one embeds.
    """
    classes = dict.fromkeys(
        cls for found in domain.registry.elements.values() for cls in found
    )
    classes.update(dict.fromkeys(_value_object_classes(domain)))
    return [
        (cls, field)
        for cls in classes
        for field in getattr(cls, _FIELDS, {}).values()
        if isinstance(field, ComputedField) and field.unresolved
    ]


def _value_object_classes(domain: Domain) -> list[type[BaseValueObject]]:
    """Return the registered value objects and the value objects that elements embed.

    A value object counts when a registered element or a value object in the
    result names it in a field's type, or embeds it with ``ValueObject(<class>)``.
    Each value object comes after the value objects it embeds, except within a
    cycle.
    """
    found: dict[type[BaseValueObject], None] = {}
    visited: set[type[BaseValueObject]] = set()
    for classes in domain.registry.elements.values():
        for cls in classes:
            roots = [cls] if _is_value_object(cls) else _embedded_value_objects(cls)
            for root in roots:
                _visit_value_object(root, found, visited)
    return list(found)


def _visit_value_object(
    cls: type[BaseValueObject],
    found: dict[type[BaseValueObject], None],
    visited: set[type[BaseValueObject]],
) -> None:
    """Add ``cls`` to ``found`` after the value objects it embeds."""
    if cls in visited:
        return
    visited.add(cls)
    for embedded in _embedded_value_objects(cls):
        _visit_value_object(embedded, found, visited)
    found[cls] = None


def _embedded_value_objects(cls: Any) -> list[type[BaseValueObject]]:
    """Return the value objects that ``cls`` names in its fields' types or descriptors."""
    candidates: list[Any] = [
        embedded
        for finfo in getattr(cls, "model_fields", {}).values()
        for embedded in _classes_in(finfo.annotation)
    ]
    candidates.extend(
        embedded
        for field in getattr(cls, _FIELDS, {}).values()
        if isinstance(field, ComputedField)
        for embedded in _classes_in(field._python_type)
    )
    candidates.extend(
        field.value_object_cls
        for field in getattr(cls, _FIELDS, {}).values()
        if isinstance(field, ValueObjectField)
    )
    return [embedded for embedded in candidates if _is_value_object(embedded)]


def _is_value_object(cls: Any) -> bool:
    """Return whether ``cls`` is a value object class other than ``BaseValueObject``."""
    return (
        isinstance(cls, type)
        and issubclass(cls, BaseValueObject)
        and cls is not BaseValueObject
    )


def _value_object_name_resolved(cls: type[BaseValueObject], field_name: str) -> bool:
    """Return whether the ``ValueObject("<name>")`` field of ``cls`` holds a value object."""
    return cls.__pydantic_complete__ and _names_value_object(
        cls.model_fields[field_name].annotation
    )


def _classes_in(annotation: Any) -> list[type]:
    if isinstance(annotation, type):
        return [annotation]
    return [cls for arg in get_args(annotation) for cls in _classes_in(arg)]


def _names_value_object(annotation: Any) -> bool:
    """Return whether ``annotation`` is a value object class, optionally with ``None``."""
    if get_origin(annotation) in (Union, UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(args) != 1:
            return False
        annotation = args[0]
    return isinstance(annotation, type) and issubclass(annotation, BaseValueObject)


def _unknown_names(annotation: Any, known: Container[str]) -> list[str]:
    """Return the names in ``annotation``'s forward references that ``known`` lacks.

    A string annotation such as ``"Geo | None"`` arrives as one forward
    reference to the whole expression, so the names come from parsing it.
    """
    return [
        name
        for name in _names_in(annotation)
        if name not in known and not hasattr(builtins, name)
    ]


def _cluster_root(cls: Any) -> Any:
    """Return the aggregate or process manager at the end of the ``part_of`` chain.

    Returns ``cls``'s own unset ``part_of`` when it has none.

    Raises:
        ConfigurationError: The ``part_of`` chain loops back on itself.
    """
    part_of = cls.meta_.part_of
    if part_of:
        chain = [cls]
        while not issubclass(part_of, BaseAggregate) and not issubclass(
            part_of, BaseProcessManager
        ):
            if part_of in chain:
                names = " -> ".join(f"`{c.__name__}`" for c in [*chain, part_of])
                raise ConfigurationError(
                    {
                        "element": (
                            f"The `part_of` chain {names} loops back "
                            "on itself; an entity chain must end at "
                            "an aggregate"
                        )
                    }
                )
            chain.append(part_of)
            part_of = part_of.meta_.part_of

    return part_of


def _is_shared(cls: type[BaseValueObject]) -> bool:
    """Return whether *cls* is a value object any domain may share."""
    return (
        not cls.__dict__.get(FRAMEWORK_BUILT)
        and not getattr(cls.__dict__.get("meta_"), "abstract", False)
        and not cls.meta_.part_of
        and folders.domain_of_class(cls) is None
    )
