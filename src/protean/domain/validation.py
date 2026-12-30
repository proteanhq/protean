"""Check a fully registered domain for configuration errors before it activates."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args
from uuid import UUID

from protean.core.aggregate import refuse_unique_fields_under_event_sourcing
from protean.core.database_model import stored_name_pairs
from protean.core.index import (
    refuse_unbounded_key_strings,
    refuse_unindexable_unique_value_objects,
    refuse_unique_dicts,
    refuse_unique_indexes_under_event_sourcing,
    validate_indexes,
)
from protean.core.projection import validate_order_by
from protean.domain.config import _default_config
from protean.domain.helpers import get_env
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import HasMany, HasOne
from protean.fields.embedded import stored_columns
from protean.fields.ir_mapping import unwrap_type
from protean.fields.spec import _UNSET
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import DomainObjects, folders, fqn
from protean.utils.class_form import HELD_BY, is_exempt_from_holding
from protean.utils.reflection import (
    _FIELDS,
    _field_attributes,
    declared_fields,
    fields,
    has_fields,
    id_field,
    value_object_fields,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from protean.domain import Domain

logger = logging.getLogger(__name__)


def _in_event_sourced_cluster(element_cls: Any) -> bool:
    # A projection has no cluster.
    aggregate_cls = getattr(element_cls.meta_, "aggregate_cluster", None)
    return aggregate_cls is not None and bool(aggregate_cls.meta_.is_event_sourced)


def _auto_field_uses_domain_identity_function(domain: Domain) -> bool:
    """Whether a concrete element has an ``Auto`` field that exempts the domain's function.

    Such a field, identifier or not, sets the ``function`` strategy and has no
    function or default of its own.
    """
    function_strategy = domain.IdentityStrategy.FUNCTION.value
    for elements in domain.registry._elements.values():
        for record in elements.values():
            meta = getattr(record.cls, "meta_", None)
            # Nothing instantiates an abstract element. A concrete subclass
            # inherits the field spec and is checked in its own right.
            if meta is not None and meta.abstract:
                continue
            specs = getattr(record.cls, "__protean_field_meta__", {})
            for spec in specs.values():
                # An identifier or surrogate ``Auto`` field with these options
                # falls back to the domain's identity function.
                if (
                    spec.field_kind == "auto"
                    and spec.default is _UNSET
                    and spec.default_factory is None
                    and getattr(spec, "_identity_strategy", None) == function_strategy
                    and not getattr(spec, "_identity_function", None)
                ):
                    return True
    return False


def _annotated_auto_fields(domain: Domain) -> Iterator[tuple[type, str, Any]]:
    """Yield each element's annotation-driven ``auto`` fields."""
    for elements in domain.registry._elements.values():
        for record in elements.values():
            specs = getattr(record.cls, "__protean_field_meta__", {})
            for name, spec in specs.items():
                if spec._annotated_auto:
                    yield record.cls, name, spec


def _inherited_association_hint(owner_cls: type, field_name: str) -> str:
    """Explain an association a class inherits from a concrete aggregate or entity.

    The child entity names the parent in ``part_of``, so the subclass's copy of
    the field never resolves.
    """
    for base in owner_cls.__mro__[1:]:
        meta = base.__dict__.get("meta_")
        if (
            meta is not None
            and not meta.abstract
            and has_fields(base)
            and field_name in declared_fields(base)
            and getattr(base, "element_type", None)
            in (DomainObjects.AGGREGATE, DomainObjects.ENTITY)
        ):
            return (
                f" (`{owner_cls.__name__}` inherits it from the concrete "
                f"`{base.__name__}`. To share fields, declare an abstract base "
                f"with `abstract=True` and subclass it)"
            )
    return ""


def _reference_text(target_name: str, resolution_type: str, params: Any) -> str:
    """Name the field or option that refers to ``target_name`` by string."""
    match resolution_type:
        case "Association":
            field_obj, owner_cls = params
            return (
                f"`{owner_cls.__name__}.{field_obj.field_name}` "
                f"references `{target_name}` via "
                f"{type(field_obj).__name__}"
                + _inherited_association_hint(owner_cls, field_obj.field_name)
            )
        case "ValueObject":
            field_obj, owner_cls = params
            return (
                f"`{owner_cls.__name__}.{field_obj.field_name}` "
                f"references `{target_name}` via ValueObject"
            )
        case "ContainerValueObject":
            _, owner_cls, field_name = params
            return (
                f"`{owner_cls.__name__}.{field_name}` "
                f"references `{target_name}` via ValueObject"
            )
        case "ValueObjectName":
            field_name, vo_cls = params
            return (
                f"`{vo_cls.__name__}.{field_name}` "
                f"references `{target_name}` via ValueObject"
            )
        case "ValueObjectAnnotation" | "ElementAnnotation":
            field_name, vo_cls = params
            return (
                f"`{vo_cls.__name__}.{field_name}` has a type "
                f"annotation that names undefined `{target_name}`"
            )
        case "AggregateCls" | "QueryProjectionCls" | "QueryHandlerProjectionCls":
            return f"`{params.__name__}` references `{target_name}` via part_of"
        case "ProjectionCls":
            return f"`{params.__name__}` references `{target_name}` via projector_for"
    raise NotSupportedError(f"Resolution Type {resolution_type} not supported")


def _named_classes(cls: type) -> Iterator[tuple[str, Any]]:
    """Yield each option, field or field annotation of ``cls`` with a value it names.

    A value is an option's value, a field's target class, or a type argument
    of a field annotation. It need not be a class.
    """
    for option, value in getattr(cls, "meta_", {}).items():
        yield from ((option, item) for item in _items(value))
    for fname, field_obj in getattr(cls, _FIELDS, {}).items():
        yield fname, getattr(field_obj, "to_cls", None)
    for fname, finfo in getattr(cls, "model_fields", {}).items():
        yield from ((fname, arg) for arg in _type_arguments(finfo.annotation))


def _items(value: Any) -> tuple[Any, ...]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    return (value,)


def _type_arguments(annotation: Any) -> Iterator[Any]:
    """Yield ``annotation`` and each type argument inside it, at any depth."""
    yield annotation
    for arg in get_args(annotation):
        yield from _type_arguments(arg)


class DomainValidator:
    """Check a domain's elements and configuration for errors.

    ``Domain.__init__()`` creates one. ``Domain.init()`` calls it after reference
    resolution and handler setup.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        self._warnings: list[dict[str, str]] = []
        self._errors: list[dict[str, str]] = []

    @property
    def warnings(self) -> list[dict[str, str]]:
        """Return a copy of the collected warnings as structured diagnostics."""
        return list(self._warnings)

    @property
    def errors(self) -> list[dict[str, str]]:
        """Return a copy of the collected errors as structured diagnostics."""
        return list(self._errors)

    def reset(self) -> None:
        """Clear the collected warnings and errors."""
        self._warnings.clear()
        self._errors.clear()

    def check_unresolved_references(self) -> None:
        """Raise if any string reference is still unresolved or is ambiguous.

        Call it right after reference resolution. Later init steps, such as
        assigning aggregate clusters, assume every reference is resolved.

        Raises:
            ConfigurationError: A reference is unresolved. The message lists
                each one with the field or option that holds it. When a name
                matches more than one registered element, the error carries
                code ``CONFIG_AMBIGUOUS_ELEMENT_NAME`` and lists only those
                references, each with the matching qualified names.
        """
        # Each resolution pass records its ambiguities afresh, so none is stale.
        ambiguous = self._domain._ambiguous_class_resolutions
        if ambiguous:
            raise ConfigurationError(
                {
                    "element": (
                        f"Ambiguous references in domain `{self._domain.name}`: "
                        + " ".join(
                            f"{_reference_text(target_name, *entry)}. "
                            f"`{target_name}` matches more than one registered "
                            "element: "
                            + ", ".join(f"`{match}`" for match in matches)
                            + ". Use the fully qualified name in the reference."
                            for target_name, entry, matches in ambiguous
                        )
                    ),
                },
                code=DiagnosticCode.CONFIG_AMBIGUOUS_ELEMENT_NAME,
                location="DomainValidator.check_unresolved_references",
            )

        pending = self._domain._pending_class_resolutions
        if not pending:
            return

        details = [
            _reference_text(target_name, resolution_type, params)
            for target_name, pending_list in pending.items()
            for resolution_type, params in pending_list
        ]
        raise ConfigurationError(
            {
                "element": (
                    f"Unresolved references in domain `{self._domain.name}`: "
                    + "; ".join(details)
                ),
            }
        )

    def check_replaced_class_references(self) -> None:
        """Raise if an aggregate or entity names, as a class, an entity that a later class of the same name replaced.

        Call it before reference resolution. Resolution wires each aggregate
        cluster, and a replaced entity would fail it with an error that does
        not name the cause, or go back into the registry. A reference from
        another element, or to a replaced class of another type, keeps the
        replaced class.

        Raises:
            ConfigurationError: A field, a field annotation or an option names
                a replaced entity. The message lists each one.
        """
        replaced = self._domain._replaced_classes
        if not replaced:
            return

        details = [
            f"`{record.cls.__name__}.{name}` names `{fqn(target)}`"
            for element_type in (DomainObjects.AGGREGATE, DomainObjects.ENTITY)
            for record in self._domain._domain_registry._elements[
                element_type.value
            ].values()
            for name, target in _named_classes(record.cls)
            if isinstance(target, type)
            and target in replaced
            and getattr(target, "element_type", None) == DomainObjects.ENTITY
        ]
        if details:
            raise ConfigurationError(
                {
                    "element": (
                        f"References to replaced classes in domain "
                        f"`{self._domain.name}`: "
                        + "; ".join(details)
                        + ". A later class of the same name replaced each "
                        "named class."
                    ),
                }
            )

    def validate(self) -> None:
        """Run every check and the warning checks, and raise on the first error.

        ``Domain.init()`` calls it just before the domain activates.

        Raises:
            ConfigurationError: A configuration value is invalid or conflicts
                with another.
            IncorrectUsageError: An element is declared or associated wrongly.
        """
        self._validate_identity_config()
        self._validate_auto_identity_types()
        self._validate_added_identifier_lengths()
        self._validate_key_string_lengths()
        self._validate_association_fields()
        self._validate_event_sourced_aggregates()
        self._validate_event_sourced_entity_unique_fields()
        self._validate_unique_command_handlers()
        self._validate_unique_query_handlers()
        self._validate_database_types()
        self._validate_projector_associations()
        self._validate_query_associations()
        self._validate_query_handler_associations()
        self._validate_outbox_subscription_consistency()
        self._validate_priority_lanes_config()
        self._validate_access_log_config()
        self._validate_indexes()
        self._validate_event_sourced_unique_indexes()
        self._validate_unique_dicts()
        self._validate_unique_value_objects()
        self._validate_projection_order_by()
        self._validate_stored_column_names()
        self._warn_low_pool_size()
        self._warn_unknown_server_keys()
        self._warn_unhandled_commands()
        self._warn_missing_apply_handlers()
        self._warn_published_events_without_external_brokers()

    def validate_all(self) -> None:
        """Run every check and collect each error in :attr:`errors`.

        Unlike :meth:`validate`, it does not stop at the first error. It also
        checks the upcaster chains. :meth:`validate_type_names` runs the event
        and command name check, which ``Domain.check()`` calls first. It runs no warning checks, because the IR
        diagnostics in ``IRBuilder._collect_diagnostics()`` report those with
        severity levels. ``Domain.check()`` and ``protean check`` call it.
        """
        self.reset()

        validators = [
            self._validate_identity_config,
            self._validate_auto_identity_types,
            self._validate_added_identifier_lengths,
            self._validate_key_string_lengths,
            self._validate_association_fields,
            self._validate_event_sourced_aggregates,
            self._validate_event_sourced_entity_unique_fields,
            self._validate_unique_command_handlers,
            self._validate_unique_query_handlers,
            self._validate_database_types,
            self._validate_projector_associations,
            self._validate_query_associations,
            self._validate_query_handler_associations,
            self._validate_outbox_subscription_consistency,
            self._validate_priority_lanes_config,
            self._validate_access_log_config,
            self._validate_indexes,
            self._validate_event_sourced_unique_indexes,
            self._validate_unique_dicts,
            self._validate_unique_value_objects,
            self._validate_projection_order_by,
            self._validate_stored_column_names,
            self._validate_upcaster_chains,
        ]
        self._collect(validators)

    def validate_type_names(self) -> None:
        """Run the event and command name check, and collect its error.

        ``Domain.check()`` calls it before it wires handlers, because handler
        wiring raises when one handler handles two same-named commands or
        queries.
        """
        self.reset()
        self._collect([self._validate_unique_type_names])

    def _collect(self, validators: list[Callable[[], None]]) -> None:
        """Run each validator and append its error to :attr:`errors`."""
        for validator_fn in validators:
            try:
                validator_fn()
            except (ConfigurationError, IncorrectUsageError) as exc:
                raw = exc.args[0] if exc.args else str(exc)
                # Some validators raise with a dict such as {"element": "..."}.
                message = (
                    raw.get("element", str(raw)) if isinstance(raw, dict) else str(raw)
                )
                self._errors.append(
                    {
                        "code": type(exc).__name__,
                        "element": validator_fn.__name__,
                        "level": "error",
                        "message": message,
                    }
                )

    def _validate_database_types(self) -> None:
        self._domain.databases.validate_database_types()

    def _validate_identity_config(self) -> None:
        domain = self._domain
        if (
            domain.config["identity_strategy"] == domain.IdentityStrategy.FUNCTION.value
            and not domain._identity_function
        ):
            raise ConfigurationError(
                {
                    "element": "Identity Strategy is set to `function`, but no Identity Function is provided"
                }
            )
        if (
            domain._identity_function
            and domain.config["identity_strategy"]
            != domain.IdentityStrategy.FUNCTION.value
            and not _auto_field_uses_domain_identity_function(domain)
        ):
            raise ConfigurationError(
                {
                    "element": (
                        "The domain has an `identity_function`, but its "
                        f"`identity_strategy` is `{domain.config['identity_strategy']}`, "
                        "so Protean never calls the function. Set "
                        '`identity_strategy = "function"` or remove `identity_function`.'
                    )
                }
            )

    def _validate_auto_identity_types(self) -> None:
        """Check each ``auto`` field's resolved type against ``identity_type``.

        On an abstract element, the field may have the type of any
        ``identity_type``. On a concrete element, the domain's ``identity_type``
        decides: ``string`` accepts ``str``, ``integer`` accepts ``int``, and
        ``uuid`` accepts ``UUID`` or ``str``.
        """
        identity_type = self._domain.config["identity_type"]
        expected = {
            "string": (str,),
            "integer": (int,),
            "uuid": (UUID, str),
        }.get(identity_type)
        if expected is None:
            raise ConfigurationError(
                {
                    "element": (
                        f"The domain's `identity_type` is `{identity_type}`. "
                        "Use `string`, `integer` or `uuid`."
                    )
                }
            )
        for element_cls, name, spec in _annotated_auto_fields(self._domain):
            python_type = unwrap_type(spec.python_type)
            actual = getattr(python_type, "__name__", str(python_type))
            meta = getattr(element_cls, "meta_", None)
            if meta is not None and meta.abstract:
                if python_type not in (str, int, UUID):
                    raise ConfigurationError(
                        {
                            "element": (
                                f"`{element_cls.__name__}.{name}` uses `auto()` "
                                f"with annotation `{actual}`. Use `str`, `int` or "
                                "`UUID` for this field."
                            )
                        }
                    )
            elif python_type not in expected:
                allowed = " or ".join(tp.__name__ for tp in expected)
                raise ConfigurationError(
                    {
                        "element": (
                            f"`{element_cls.__name__}.{name}` uses `auto()` "
                            f"with annotation `{actual}`, but the domain's "
                            f"`identity_type` is `{identity_type}`. Use "
                            f"`{allowed}` for this field."
                        )
                    }
                )

    def _validate_added_identifier_lengths(self) -> None:
        """Refuse the added ``id`` on the ``function`` strategy with the ``string`` type.

        The author never declared the added ``id``, so it has no
        ``max_length``, and the domain's identity function decides the
        length of its text. A projection stored in a cache passes, because it
        has no column.
        """
        config = self._domain.config
        if (
            config["identity_strategy"] != self._domain.IdentityStrategy.FUNCTION.value
            or config["identity_type"] != self._domain.IdentityType.STRING.value
        ):
            return
        for element_type, element_cls in self._concrete_stored_elements():
            if getattr(element_cls.meta_, "cache", None):
                continue
            id_fld = id_field(element_cls)
            if id_fld is None or not getattr(id_fld, "_auto_generated", False):
                continue
            raise ConfigurationError(
                {
                    "element": (
                        f"{element_type.title()} `{element_cls.__name__}` "
                        "gets the added `id`, and the domain generates "
                        'identities with `identity_strategy = "function"` '
                        'and `identity_type = "string"`. An identifier string '
                        "needs a `max_length`, and the added `id` has none. "
                        "Declare the identifier as `id: str = "
                        "field(identifier=True, max_length=N, "
                        "default_factory=...)`."
                    )
                }
            )

    def _validate_key_string_lengths(self) -> None:
        """Check each concrete element's unique and identifier ``str`` fields again.

        Registration runs the same check, but a field annotated with a name
        defined later resolves only now, and the identity strategy an
        ``auto`` identifier reads may have changed since registration.
        """
        for _, element_cls in self._concrete_stored_elements():
            refuse_unbounded_key_strings(
                element_cls,
                self._domain,
                check_identifier=not getattr(element_cls.meta_, "cache", None),
            )

    def _concrete_stored_elements(self) -> Iterator[tuple[str, Any]]:
        """Yield each concrete aggregate, entity and projection with its element type."""
        registry = self._domain.registry
        for element_type in (
            DomainObjects.AGGREGATE.value,
            DomainObjects.ENTITY.value,
            DomainObjects.PROJECTION.value,
        ):
            for record in registry._elements[element_type].values():
                if not record.cls.meta_.abstract:
                    yield element_type, record.cls

    def _validate_association_fields(self) -> None:
        """Require each ``HasOne`` and ``HasMany`` target to be an entity.

        The target must be resolved, never a dangling string reference. It must
        also belong to the owner's aggregate cluster.
        """
        registry = self._domain.registry
        owner_elements = list(registry.aggregates.items()) + list(
            registry._elements[DomainObjects.ENTITY.value].items()
        )
        for _, element in owner_elements:
            owner_cls = element.cls
            for field_obj in declared_fields(owner_cls).values():
                if isinstance(field_obj, (HasOne, HasMany)):
                    _check_association_target(owner_cls, field_obj)

    def _validate_event_sourced_aggregates(self) -> None:
        """Reject an event class name that two event-sourced aggregates share."""
        registry = self._domain.registry
        event_sourced_aggregates = {
            name: record
            for (name, record) in registry._elements[
                DomainObjects.AGGREGATE.value
            ].items()
            if record.cls.meta_.is_event_sourced is True
        }

        event_class_names: list[str] = []
        for es_agg in event_sourced_aggregates.values():
            event_class_names.extend(es_agg.cls._events_cls_map.keys())

        duplicate_event_class_names = {
            name for name in event_class_names if event_class_names.count(name) > 1
        }
        if duplicate_event_class_names:
            raise IncorrectUsageError(
                f"Events are associated with multiple event sourced aggregates: "
                f"{', '.join(duplicate_event_class_names)}"
            )

    def _validate_event_sourced_entity_unique_fields(self) -> None:
        """Reject a ``unique=True`` field on an entity of an event-sourced aggregate.

        The identifier is exempt. An abstract entity with ``part_of`` is checked
        too, the same as an abstract event-sourced aggregate. ``aggregate_factory``
        checks the aggregate's own fields at registration.
        """
        for record in self._domain.registry._elements[
            DomainObjects.ENTITY.value
        ].values():
            # The cluster root also covers an entity nested under another entity.
            aggregate_cls = record.cls.meta_.aggregate_cluster
            if aggregate_cls is not None and aggregate_cls.meta_.is_event_sourced:
                refuse_unique_fields_under_event_sourcing(record.cls, aggregate_cls)

    def _validate_unique_command_handlers(self) -> None:
        """Reject a command that two command handler classes handle.

        ``HandlerConfigurator.setup_command_handlers`` already rejects two
        methods for one command in one class. Without this check the
        cross-class case raises only at dispatch time.
        """
        registry = self._domain.registry
        handlers_by_command: dict[str, list[str]] = {}
        for ch_record in registry._elements[
            DomainObjects.COMMAND_HANDLER.value
        ].values():
            for command_type in ch_record.cls._handlers:
                handlers_by_command.setdefault(command_type, []).append(
                    ch_record.cls.__name__
                )

        duplicates = sorted(
            command_type
            for command_type, handler_names in handlers_by_command.items()
            if len(handler_names) > 1
        )
        if duplicates:
            raise IncorrectUsageError(
                f"Commands cannot be handled by multiple handlers: "
                f"{', '.join(duplicates)}"
            )

    def _validate_unique_query_handlers(self) -> None:
        """Reject a query that two query handler classes read.

        ``HandlerConfigurator.setup_query_handlers`` already rejects two methods
        for one query in one class. Without this check dispatch sends the query
        to the first registered handler.
        """
        registry = self._domain.registry
        handlers_by_query: dict[str, list[str]] = {}
        for qh_record in registry._elements[DomainObjects.QUERY_HANDLER.value].values():
            for query_type in qh_record.cls._handlers:
                handlers_by_query.setdefault(query_type, []).append(
                    qh_record.cls.__name__
                )

        duplicates = sorted(
            query_type
            for query_type, handler_names in handlers_by_query.items()
            if len(handler_names) > 1
        )
        if duplicates:
            raise IncorrectUsageError(
                f"Queries cannot be handled by multiple handlers: "
                f"{', '.join(duplicates)}"
            )

    def _validate_projector_associations(self) -> None:
        registry = self._domain.registry
        for projector in registry._elements[DomainObjects.PROJECTOR.value].values():
            if projector.cls.meta_.projector_for and (
                fqn(projector.cls.meta_.projector_for)
                not in registry._elements[DomainObjects.PROJECTION.value]
            ):
                raise IncorrectUsageError(
                    f"`{projector.cls.meta_.projector_for.__name__}` is not a Projection, "
                    f"or is not registered in domain {self._domain.name}"
                )

    def _validate_query_associations(self) -> None:
        registry = self._domain.registry
        for query_record in registry._elements[DomainObjects.QUERY.value].values():
            if query_record.cls.meta_.part_of and (
                fqn(query_record.cls.meta_.part_of)
                not in registry._elements[DomainObjects.PROJECTION.value]
            ):
                raise IncorrectUsageError(
                    f"`{query_record.cls.meta_.part_of.__name__}` is not a Projection, "
                    f"or is not registered in domain {self._domain.name}"
                )

    def _validate_query_handler_associations(self) -> None:
        registry = self._domain.registry
        for qh_record in registry._elements[DomainObjects.QUERY_HANDLER.value].values():
            if qh_record.cls.meta_.part_of and (
                fqn(qh_record.cls.meta_.part_of)
                not in registry._elements[DomainObjects.PROJECTION.value]
            ):
                raise IncorrectUsageError(
                    f"`{qh_record.cls.meta_.part_of.__name__}` is not a Projection, "
                    f"or is not registered in domain {self._domain.name}"
                )

    def _validate_outbox_subscription_consistency(self) -> None:
        domain = self._domain
        subscription_type = domain.config.get("server", {}).get(
            "default_subscription_type", "event_store"
        )
        if (
            domain.config.get("enable_outbox", False)
            and subscription_type == "event_store"
        ):
            raise ConfigurationError(
                "Configuration conflict: 'enable_outbox' is True but "
                "'server.default_subscription_type' is 'event_store'. "
                "When outbox is enabled, subscription type must be 'stream' "
                "so that subscriptions read from the broker where the outbox publishes. "
                "Either set server.default_subscription_type = 'stream' or remove enable_outbox."
            )

    def _validate_priority_lanes_config(self) -> None:
        """Check the types of the ``server.priority_lanes`` values."""
        server_config = self._domain.config.get("server", {})
        if not isinstance(server_config, dict) or "priority_lanes" not in server_config:
            return
        lanes_config = server_config["priority_lanes"]

        # Without this check, `priority_lanes = true` fails on the next line with
        # a bare `AttributeError` that says nothing about what to write instead.
        #
        # The type is checked before emptiness on purpose. A truthiness test
        # would let `false` and `0` through as "unset". A user could then turn
        # lanes off with `= false` and meet an error only on turning them on.
        if not isinstance(lanes_config, dict):
            raise ConfigurationError(
                f"server.priority_lanes must be a table, got "
                f"{type(lanes_config).__name__}: {lanes_config!r}. Write it as "
                f"a section:\n\n"
                f"    [server.priority_lanes]\n"
                f"    enabled = true"
            )

        if not lanes_config:
            return

        enabled = lanes_config.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ConfigurationError(
                f"server.priority_lanes.enabled must be a bool, "
                f"got {type(enabled).__name__}: {enabled!r}"
            )

        threshold = lanes_config.get("threshold", 0)
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
            raise ConfigurationError(
                f"server.priority_lanes.threshold must be an integer, "
                f"got {type(threshold).__name__}: {threshold!r}"
            )

        suffix = lanes_config.get("backfill_suffix", "backfill")
        if not isinstance(suffix, str) or not suffix.strip():
            raise ConfigurationError(
                f"server.priority_lanes.backfill_suffix must be a non-empty string, "
                f"got {type(suffix).__name__}: {suffix!r}"
            )

    def _validate_access_log_config(self) -> None:
        """Check the ``logging.access`` table and its ``scope`` value."""
        logging_config = self._domain.config.get("logging", {})
        if not isinstance(logging_config, dict) or "access" not in logging_config:
            return
        access_config = logging_config["access"]

        if not isinstance(access_config, dict):
            raise ConfigurationError(
                f"logging.access must be a table, got "
                f"{type(access_config).__name__}: {access_config!r}. Write it as "
                f"a section:\n\n"
                f"    [logging.access]\n"
                f'    scope = "server"'
            )

        scope = access_config.get("scope", "always")
        if scope not in ("always", "server"):
            raise ConfigurationError(
                f"logging.access.scope must be 'always' or 'server', got {scope!r}"
            )

    def _validate_indexes(self) -> None:
        """Validate the ``Index`` declarations on aggregates, entities and projections.

        It runs after reference resolution, so the field checks see fully
        resolved elements.
        """
        registry = self._domain.registry
        for element_type in (
            DomainObjects.AGGREGATE.value,
            DomainObjects.ENTITY.value,
            DomainObjects.PROJECTION.value,
        ):
            for record in registry._elements[element_type].values():
                validate_indexes(record.cls, self._domain.config)

    def _validate_event_sourced_unique_indexes(self) -> None:
        """Reject a unique ``Index`` on an event-sourced aggregate or its entities.

        It runs after :meth:`_validate_indexes`, so ``domain.init()`` reports
        a malformed ``indexes`` option first. Abstract elements are checked too,
        the same as in the unique field check.
        """
        registry = self._domain.registry
        for record in registry._elements[DomainObjects.AGGREGATE.value].values():
            if record.cls.meta_.is_event_sourced:
                refuse_unique_indexes_under_event_sourcing(record.cls, record.cls)

        for record in registry._elements[DomainObjects.ENTITY.value].values():
            # The cluster root also covers an entity nested under another entity.
            aggregate_cls = record.cls.meta_.aggregate_cluster
            if aggregate_cls is not None and aggregate_cls.meta_.is_event_sourced:
                refuse_unique_indexes_under_event_sourcing(record.cls, aggregate_cls)

    def _validate_unique_dicts(self) -> None:
        """Refuse uniqueness over a dict field on each concrete stored element.

        On an event-sourced aggregate and its entities, the event-sourcing
        checks report a unique index and a unique field that is no identifier.
        """
        for _, element_cls in self._concrete_stored_elements():
            refuse_unique_dicts(
                element_cls, event_sourced=_in_event_sourced_cluster(element_cls)
            )

    def _validate_unique_value_objects(self) -> None:
        """Refuse a unique value object field that no constraint can cover.

        The event-sourcing checks report a unique field on an event-sourced
        aggregate and its entities.
        """
        for _, element_cls in self._concrete_stored_elements():
            if not _in_event_sourced_cluster(element_cls):
                refuse_unindexable_unique_value_objects(element_cls)

    def _validate_projection_order_by(self) -> None:
        """Validate the ``order_by`` option on each projection."""
        for record in self._domain.registry._elements[
            DomainObjects.PROJECTION.value
        ].values():
            validate_order_by(record.cls)

    def _validate_stored_column_names(self) -> None:
        """Reject a stored column or a query name that two attributes share.

        A stored name that starts with ``-`` is rejected too. A value object
        field stores one column per field of the value object, so its columns
        can take the name of another field's column. A ``Reference`` and a
        declared field may share a column, which is then one attribute.
        """
        registry = self._domain.registry
        for element_type in (
            DomainObjects.AGGREGATE.value,
            DomainObjects.ENTITY.value,
            DomainObjects.PROJECTION.value,
        ):
            for record in registry._elements[element_type].values():
                _refuse_stored_column_clash(record.cls)
                _refuse_query_name_clash(record.cls)
                _refuse_dashed_stored_name(record.cls)

    def _validate_unique_type_names(self) -> None:
        self._domain._type_manager.validate_unique_type_names()

    def _validate_upcaster_chains(self) -> None:
        """Validate the upcaster chains on a new chain that is then discarded.

        A duplicate, cyclic, non-convergent or unreachable-version chain raises
        ``ConfigurationError``. A string ``event_type`` that names an
        unregistered event counts as unreachable. ``validate_all()`` collects
        the error, so ``protean check`` reports it without a traceback.
        ``init()`` builds and validates the runtime chain in ``_prepare()``.
        """
        self._domain._type_manager.validate_upcaster_chains()

    def _warn_unhandled_commands(self) -> None:
        """Warn about each non-abstract command that has no handler."""
        registry = self._domain.registry
        all_handled_command_types: set[str] = set()
        for ch_record in registry._elements[
            DomainObjects.COMMAND_HANDLER.value
        ].values():
            all_handled_command_types.update(ch_record.cls._handlers)

        for cmd_record in registry._elements[DomainObjects.COMMAND.value].values():
            if (
                not cmd_record.cls.meta_.abstract
                and cmd_record.cls.__type__ not in all_handled_command_types
            ):
                message = (
                    f"Command `{cmd_record.cls.__name__}` "
                    f"does not have a registered handler"
                )
                self._warnings.append(
                    {
                        "code": DiagnosticCode.UNUSED_COMMAND.value,
                        "element": fqn(cmd_record.cls),
                        "level": "warning",
                        "message": message,
                    }
                )
                logger.warning(message)

    def _warn_missing_apply_handlers(self) -> None:
        """Warn about each event-sourced aggregate event with no ``@apply`` handler.

        Fact events and abstract events are left out.
        """
        registry = self._domain.registry
        for agg_record in registry._elements[DomainObjects.AGGREGATE.value].values():
            if not agg_record.cls.meta_.is_event_sourced:
                continue

            for evt_record in registry._elements[DomainObjects.EVENT.value].values():
                if evt_record.cls.meta_.is_fact_event:
                    continue

                if (
                    evt_record.cls.meta_.part_of == agg_record.cls
                    and not evt_record.cls.meta_.abstract
                    and fqn(evt_record.cls) not in agg_record.cls._projections
                ):
                    message = (
                        f"Event `{evt_record.cls.__name__}` on event-sourced "
                        f"aggregate `{agg_record.cls.__name__}` "
                        f"does not have an @apply handler"
                    )
                    self._warnings.append(
                        {
                            "code": DiagnosticCode.ES_EVENT_MISSING_APPLY.value,
                            "element": fqn(evt_record.cls),
                            "level": "warning",
                            "message": message,
                        }
                    )
                    logger.warning(message)

    # Matches the pool_size defaults of PostgresqlDatabase and MssqlDatabase.
    _MIN_PRODUCTION_POOL_SIZE = 5

    @staticmethod
    def _coerce_pool_size(value: object) -> int | None:
        """Return the pool size as an int, or None for a bool or a non-numeric value."""
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            try:
                return int(value)
            except ValueError:
                return None
        return None

    def _warn_low_pool_size(self) -> None:
        """Warn when a database's ``pool_size`` is below the production default.

        Skipped when ``PROTEAN_ENV`` is ``development``, ``test`` or ``testing``,
        where small pools are intentional. The memory provider has no pool and is
        skipped too.
        """
        env = get_env()
        if env in ("development", "test", "testing"):
            return

        databases = self._domain.config.get("databases", {})
        for db_name, db_config in databases.items():
            if not isinstance(db_config, dict):
                continue
            pool_size = self._coerce_pool_size(db_config.get("pool_size"))
            if pool_size is not None and pool_size < self._MIN_PRODUCTION_POOL_SIZE:
                provider = db_config.get("provider", "unknown")
                if provider == "memory":
                    continue
                message = (
                    f"Database '{db_name}' has pool_size={pool_size} "
                    f"(production default is {self._MIN_PRODUCTION_POOL_SIZE}). "
                    f"Consider raising it for production workloads."
                )
                self._warnings.append(
                    {
                        "code": DiagnosticCode.LOW_POOL_SIZE.value,
                        "element": f"databases.{db_name}",
                        "level": "warning",
                        "message": message,
                    }
                )
                logger.warning(message)

    def _warn_unknown_server_keys(self) -> None:
        """Warn about each server and subscription key that Protean does not read.

        Covers the keys directly under ``[server]``, every
        ``[server.subscriptions.<Handler>]`` section and every handler's
        ``subscription_config``. Other nested tables, such as ``[server.dlq]``,
        are not checked.
        """
        # A module-level import would be circular, because ``protean.server``
        # imports the domain package.
        from protean.server.subscription.profiles import (  # noqa: PLC0415
            HANDLER_CONFIG_KEYS,
        )

        server_config = self._domain.config.get("server", {})
        _warn_unknown_keys(
            server_config, frozenset(_default_config()["server"]), "`[server]`"
        )

        subscriptions = server_config.get("subscriptions")
        if isinstance(subscriptions, dict):
            for handler_name, section in subscriptions.items():
                _warn_unknown_keys(
                    section,
                    HANDLER_CONFIG_KEYS,
                    f"`[server.subscriptions.{handler_name}]`",
                )

        for element_type in (
            DomainObjects.EVENT_HANDLER,
            DomainObjects.COMMAND_HANDLER,
            DomainObjects.PROJECTOR,
            DomainObjects.PROCESS_MANAGER,
        ):
            for record in self._domain.registry._elements[element_type.value].values():
                _warn_unknown_keys(
                    record.cls.meta_.subscription_config,
                    HANDLER_CONFIG_KEYS,
                    f"the `subscription_config` of `{record.cls.__name__}`",
                )

    def _warn_published_events_without_external_brokers(self) -> None:
        """Warn when events are published but ``outbox.external_brokers`` is empty."""
        external_brokers = self._domain.config.get("outbox", {}).get(
            "external_brokers", []
        )
        if external_brokers:
            return

        registry = self._domain.registry
        has_published = any(
            getattr(record.cls.meta_, "published", False)
            for record in registry._elements.get(DomainObjects.EVENT.value, {}).values()
        )
        if has_published:
            message = (
                "Domain has published events but no external_brokers "
                "configured in outbox settings. Published events will "
                "only be dispatched internally."
            )
            self._warnings.append(
                {
                    "code": DiagnosticCode.PUBLISHED_NO_EXTERNAL_BROKER.value,
                    "element": self._domain.name,
                    "level": "warning",
                    "message": message,
                }
            )
            logger.warning(message)


def _warn_unknown_keys(section: Any, known: frozenset[str], location: str) -> None:
    """Log a warning for each key of ``section`` outside ``known``.

    A section that is not a dict logs nothing.
    """
    if not isinstance(section, dict):
        return
    # A config built in code can mix key types, which ``sorted`` cannot order.
    for key in sorted(str(key) for key in section if key not in known):
        logger.warning(
            "Unknown key `%s` in %s is ignored. Known keys: %s",
            key,
            location,
            ", ".join(sorted(known)),
        )


def _check_association_target(owner_cls: Any, field_obj: Any) -> None:
    """Raise unless ``field_obj`` targets a resolved entity in the owner's cluster."""
    if isinstance(field_obj.to_cls, str):
        raise IncorrectUsageError(
            f"Unresolved target `{field_obj.to_cls}` for field "
            f"`{owner_cls.__name__}:{field_obj.field_name}`"
        )
    if field_obj.to_cls.element_type != DomainObjects.ENTITY:
        raise IncorrectUsageError(
            f"Field `{field_obj.field_name}` in `{owner_cls.__name__}` "
            "is not linked to an Entity class"
        )
    if field_obj.to_cls.meta_.aggregate_cluster != owner_cls.meta_.aggregate_cluster:
        raise IncorrectUsageError(
            f"Field `{field_obj.field_name}` in `{owner_cls.__name__}` "
            f"points to `{field_obj.to_cls.__name__}` which belongs to "
            f"a different aggregate "
            f"`{field_obj.to_cls.meta_.aggregate_cluster.__name__}`. "
            f"HasOne/HasMany associations must target entities within "
            f"the same aggregate cluster."
        )


def check_created_classes(domain: Domain, created: list[type]) -> None:
    """Raise for each concrete class with no domain that the traversal created.

    The check covers the domain's own classes only (ADR-0051 decision 4). A
    class in the domain's root folder or below it is left alone, including one
    in a skipped folder or in a subfolder with its own config file. A class
    that the folder rules place in another live domain's folder is left alone
    too, and that domain assigns it when its own traversal ends. A value
    object with no ``part_of``, a mapped external event and a class the
    framework built for its own use build with no domain.

    Raises:
        ConfigurationError: Naming each such class.
    """
    root = domain._root_dir().resolve()
    names = [
        f"`{cls.__name__}` ({cls.__module__})"
        for cls in created
        if cls.__dict__.get(HELD_BY) is None
        and not is_exempt_from_holding(cls)
        and not _under_root(cls, root)
        # A nested ``init()`` can import a class from the folder of a domain
        # whose traversal is still running.
        and folders.domain_of_file(folders.class_file(cls)) is None
    ]
    if names:
        raise ConfigurationError(
            f"Domain `{domain.name}` imported {', '.join(names)} while it loaded "
            f"its folder `{root}`. Each class lies outside every domain folder "
            f"and belongs to no domain. Move it into the folder, register it "
            f"with `domain.register()`, or declare a base class that domains "
            f"share with `abstract=True`."
        )


def _under_root(cls: type, root: Path) -> bool:
    file = folders.module_file(cls.__module__)
    if file is None:
        return False
    # A module imported through a symlinked folder below the root resolves
    # outside it, so the path as imported counts too.
    return any(
        directory == root or root in directory.parents
        for directory in (Path(file).absolute().parent, Path(file).resolve().parent)
    )


def _refuse_stored_column_clash(element_cls: type) -> None:
    """Raise when a value object field stores a column that another field stores.

    Two fields of one value object that store one column also raise, and so
    does a column named after an internal field such as ``_version``.

    Raises:
        IncorrectUsageError: Naming the column and both fields.
    """
    # A ``Reference`` may share its link column with a declared field on
    # purpose, so only a clash that involves a value object field raises.
    embedded = value_object_fields(element_cls)
    owners: dict[str, tuple[str, str | None]] = {}
    for field_name, field_obj in fields(element_cls).items():
        for column, inner_name in _stored_by(field_obj, field_name in embedded):
            owner = (field_name, inner_name)
            other = owners.setdefault(column, owner)
            if other != owner:
                _refuse_shared_column(element_cls, column, other, owner, embedded)


def _stored_by(field_obj: Any, is_embedded: bool) -> list[tuple[str, str | None]]:
    """Return each column the field stores, with the inner field that stores it."""
    if not is_embedded:
        return [(column, None) for column in _field_attributes(field_obj)]
    # ``_field_attributes`` keys by column, so two inner fields that store one
    # column would collapse into one entry there.
    return [
        (column.attribute_name, inner_name)
        for inner_name, column in stored_columns(field_obj).items()
        if column.attribute_name is not None
    ]


def _refuse_shared_column(
    element_cls: type,
    column: str,
    first: tuple[str, str | None],
    second: tuple[str, str | None],
    embedded: dict[str, Any],
) -> None:
    """Raise when two owners of ``column`` include a value object field."""
    (first_field, first_inner), (second_field, second_inner) = first, second
    if first_field == second_field:
        raise IncorrectUsageError(
            f"Fields `{first_inner}` and `{second_inner}` of the value "
            f"object in `{element_cls.__name__}.{second_field}` both store "
            f"a column named `{column}`. Give them distinct "
            f"`referenced_as` names."
        )
    if first_field in embedded or second_field in embedded:
        raise IncorrectUsageError(
            f"Fields `{first_field}` and `{second_field}` of "
            f"`{element_cls.__name__}` both store a column named "
            f"`{column}`. Rename one of the fields, or change the "
            f"column name with `referenced_as`."
        )


def _refuse_query_name_clash(element_cls: type) -> None:
    """Raise when a query on ``element_cls`` would name two attributes by one name.

    Raises:
        IncorrectUsageError: Naming the query name and both fields.
    """
    owners: dict[str, str] = {}
    for query_name, names in stored_name_pairs(element_cls):
        other = owners.setdefault(query_name, names.field)
        if other != names.field:
            raise IncorrectUsageError(
                f"Fields `{other}` and `{names.field}` of "
                f"`{element_cls.__name__}` both take the query name "
                f"`{query_name}`. Rename one of the fields."
            )


def _refuse_dashed_stored_name(element_cls: type) -> None:
    """Raise when a stored name of ``element_cls`` starts with ``-``.

    Raises:
        IncorrectUsageError: Naming the stored name and the attribute.
    """
    for query_name, names in stored_name_pairs(element_cls):
        if names.attribute.startswith("-"):
            raise IncorrectUsageError(
                f"`{query_name}` of `{element_cls.__name__}` stores under "
                f"`{names.attribute}`. A leading `-` in a sort key means "
                f"descending order, so give it a stored name that starts with "
                f"another character."
            )
