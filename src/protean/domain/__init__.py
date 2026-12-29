"""The ``Domain`` class, which registers domain elements and owns their adapters."""

import importlib.util
import logging
import os
import pathlib
import sys
import weakref
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Protocol,
    TypeVar,
    cast,
    dataclass_transform,
    overload,
    override,
)

if TYPE_CHECKING:
    from types import FrameType, ModuleType

    from protean.infra.cache import Cache
    from protean.utils.outbox import OutboxRepository
    from protean.utils.projection_rebuilder import RebuildResult
    from protean.utils.upcasting import UpcasterChain

from inflection import parameterize, titleize, transliterate, underscore

from protean.adapters import Caches, Databases
from protean.core.aggregate import aggregate_factory
from protean.core.application_service import application_service_factory
from protean.core.command import BaseCommand, command_factory
from protean.core.command_handler import BaseCommandHandler, command_handler_factory
from protean.core.database_model import (
    BaseDatabaseModel,
    check_fields_and_register_stored_names,
    check_target_takes_database_model,
    database_model_factory,
)
from protean.core.domain_service import domain_service_factory
from protean.core.entity import (
    _bind_reference_shadows,
    _ensure_part_of_reference,
    entity_factory,
)
from protean.core.event import BaseEvent, domain_event_factory
from protean.core.event_handler import event_handler_factory
from protean.core.event_sourced_repository import (
    BaseEventSourcedRepository,
    event_sourced_repository_factory,
)
from protean.core.process_manager import process_manager_factory
from protean.core.projection import BaseProjection, projection_factory
from protean.core.projector import projector_factory
from protean.core.query import BaseQuery, query_factory
from protean.core.query_handler import query_handler_factory
from protean.core.repository import (
    BaseRepository,
    check_state_based_part_of,
    repository_factory,
)
from protean.core.subscriber import subscriber_factory
from protean.core.upcaster import BaseUpcaster, upcaster_factory
from protean.core.value_object import value_object_factory
from protean.core.view import ReadView
from protean.domain.registry import DomainRecord, _DomainRegistry
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import (
    Auto,
    Boolean,
    Date,
    DateTime,
    Float,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    Reference,
    Status,
    String,
    Text,
    ValueObject,
    field,
)
from protean.fields import (
    Dict as DictField,
)
from protean.fields import (
    List as ListField,
)
from protean.fields.basic import ValueObjectList
from protean.fields.child import wire_child_links
from protean.infra.broker import Brokers
from protean.infra.causation import CausationNode
from protean.infra.event_store import EventStore
from protean.infra.name_translation import forget_query_names
from protean.integrations.logging import (
    OTelTraceContextFilter,
    ProteanCorrelationFilter,
    ProteanRedactionFilter,
    protean_correlation_processor,
    protean_otel_processor,
)
from protean.ir.builder import (
    IRBuilder,
    validate_lint_suppressions,
    validate_lint_table,
)
from protean.ir.diagnostics import DiagnosticCode
from protean.server.tracing import TraceEmitter
from protean.utils import (
    Clock,
    DomainObjects,
    SystemClock,
    folders,
    fqn,
)
from protean.utils import (
    Processing as Processing,
)
from protean.utils.class_form import (
    CLASS_DOMAIN,
    CLASS_KEYWORDS,
    EXTERNAL_EVENT,
    FRAMEWORK_BUILT,
    HELD_BY,
    PENDING_INIT,
    ClassSnapshot,
    fields_in_use_elsewhere,
    is_shared_value_object,
    restore_class,
    snapshot_class,
)
from protean.utils.container import Element
from protean.utils.idempotency import IdempotencyStore
from protean.utils.logging import (
    TailSamplingFilter,
    TailSamplingProcessor,
    _install_root_filter,
    _move_redaction_filter_last,
    access_logger,
    configure_logging,
    http_access_logger,
)
from protean.utils.projection_rebuilder import (
    rebuild_all_projections,
    rebuild_projection,
)
from protean.utils.reflection import declared_fields, has_fields
from protean.utils.telemetry import (
    get_meter,
    get_tracer,
    init_telemetry,
)

from .command_processor import CommandProcessor
from .config import Config2, ConfigAttribute, _find_config_file
from .config import logger as config_logger
from .context import DomainContext, _DomainContextGlobals
from .folder_assignment import claim_and_assign
from .handler_setup import HandlerConfigurator
from .infrastructure import InfrastructureManager
from .query_processor import QueryProcessor
from .resolver import ElementResolver
from .routing import MessageRouter
from .type_manager import TypeManager
from .validation import DomainValidator

logger = logging.getLogger(__name__)

# mypy requires the ``field_specifiers`` of ``@dataclass_transform()`` to be a
# tuple literal at each decorator. Every element decorator below repeats the
# tuple, because a module-level constant fails that check.

_T = TypeVar("_T")

# Binds a query's declared result type so ``dispatch`` returns it at the call
# site (see the ``dispatch`` overloads and ``BaseQuery``'s ``TResult``).
_QueryResult = TypeVar("_QueryResult")

# Binds the projection class passed to ``view_for`` so its reads return it.
_ProjectionT = TypeVar("_ProjectionT", bound=BaseProjection)

_sentinel = object()


class _Closeable(Protocol):
    def close(self) -> None: ...


class Domain:
    """The registry for a domain's elements and the access point to its adapters.

    Create one ``Domain`` in your main module or in your package's
    ``__init__.py``::

        from protean import Domain
        domain = Domain()

    You can also set the root path explicitly::

        domain = Domain(root_path="/path/to/domain")

    The root path is the first of these that is set:

    1. The ``root_path`` argument.
    2. The ``DOMAIN_ROOT_PATH`` environment variable.
    3. The folder of the file that created the domain.
    4. The current working directory.

    Args:
        root_path: The folder that holds the domain file.
        name: The domain's name. Defaults to the calling module's name.
        config: Configuration values that override the defaults.
        identity_function: A function that generates identities for domain
            objects.
    """

    from protean.utils import IdentityStrategy, IdentityType  # noqa: PLC0415

    config_class = Config2
    domain_context_globals_class = _DomainContextGlobals

    #: Environment the app runs in, from the :data:`ENV` config key. Protean and
    #: extensions may change behaviour by environment, such as enabling debug
    #: mode. The :envvar:`PROTEAN_ENV` environment variable sets it. A value set
    #: in code may not take effect.
    #:
    #: **Do not enable development when deploying in production.**
    #:
    #: Default: ``'development'``
    env = ConfigAttribute("env")

    #: Test mode flag for Protean extensions, from the ``testing`` config key.
    #: Test mode can turn on test helpers that cost extra at run time. Defaults
    #: to ``False``.
    testing = ConfigAttribute("testing")

    #: Key that cryptographic components use to sign cookies and other values,
    #: from the :data:`secret_key` config key. Set it to a long random value to
    #: use secure cookies. Defaults to ``None``.
    secret_key = ConfigAttribute("secret_key")

    def _is_interactive_context(self, filename: str | None) -> bool:
        if filename is None:
            return False
        return filename in {"<stdin>", "<ipython-input>", "<string>", "<console>"}

    def _guess_caller_path(self) -> str:
        """Return the folder of the file that called the ``Domain`` constructor.

        A frozen PyInstaller app returns its ``_MEIPASS`` folder. An interactive
        shell, a notebook and a path that cannot be found return the current
        working directory.
        """
        try:
            # Two frames up is the caller of the ``Domain`` constructor.
            frame = sys._getframe(2)
        except ValueError:
            # The call stack is not that deep
            return str(Path.cwd())
        filename = frame.f_code.co_filename

        if self._is_interactive_context(filename):
            return str(Path.cwd())

        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            # PyInstaller unpacks the app into a temp folder named by ``_MEIPASS``.
            return str(sys._MEIPASS)

        try:
            return str(Path(filename).resolve().parent)
        # A NUL byte in the filename raises ValueError. A symlink loop raises
        # RuntimeError before Python 3.13. OSError is left out: a deleted working
        # directory raises it here and in Path.cwd() alike, so no fallback works.
        except (TypeError, ValueError, RuntimeError):
            return str(Path.cwd())

    def __init__(
        self,
        root_path: str | None = None,
        name: str = "",
        config: dict[str, Any] | None = None,
        identity_function: Callable[..., Any] | None = None,
    ) -> None:
        self.root_path: str
        if root_path is None:
            env_root_path = os.environ.get("DOMAIN_ROOT_PATH")
            if env_root_path:
                self.root_path = env_root_path
            else:
                self.root_path = self._guess_caller_path()
        else:
            self.root_path = root_path

        # ``inspect.stack()`` reads the source of every frame on the stack.
        caller_frame = sys._getframe(1)
        # This file already ran, also when ``sys.modules`` holds no module from
        # it, as after IPython's ``%run`` or ``runpy.run_path()``.
        self._created_in: str = os.path.realpath(caller_frame.f_code.co_filename)
        caller_module = caller_frame.f_globals["__name__"]
        self._created_by = folders.record_module_load(caller_module)
        self.name = name if name else caller_module

        self._domain_registry = _DomainRegistry()

        # The directory searched for a config file when none was found; the
        # next ``init`` logs it once, after logging is configured.
        self._missing_config_dir: str | None = None

        #: Configuration, a dictionary that can also load config from files.
        self.config: Config2 = self.load_config(config)

        self._identity_function = identity_function

        # Injectable source of "now" for deadline, lock, and retry-backoff time
        # comparisons, and for the stamps those comparisons read later (such as
        # outbox and idempotency-marker timestamps). Defaults to real UTC; tests
        # assign a stub clock to make boundary behavior deterministic. See
        # :class:`protean.utils.Clock`.
        self.clock: Clock = SystemClock()

        self.databases: Databases = Databases(self)
        self.event_store: EventStore = EventStore(self)
        self.brokers: Brokers = Brokers(self)
        self.caches: Caches = Caches(self)
        # ``_initialize`` builds the router from the registry on every call. It
        # is empty until then.
        self._router: MessageRouter = MessageRouter()

        # Database models by element FQN, then by database type, the same keys
        # as ``Databases._repositories``. A model registered with
        # ``database_type=None`` is stored under the ``None`` key and serves any
        # database type.
        self._database_models: dict[str, dict[str | None, type[BaseDatabaseModel]]] = (
            defaultdict(dict)
        )
        self._constructed_models: dict[str, BaseDatabaseModel] = {}

        # Enrichers return a ``dict[str, Any]`` that is merged into
        # ``metadata.extensions``. An event enricher takes ``(event, aggregate)``,
        # and a command enricher takes ``(command,)``.
        self._event_enrichers: list[Callable[..., Any]] = []
        self._command_enrichers: list[Callable[..., Any]] = []
        # Aggregate pre-persist enrichers receive (aggregate,) and mutate it
        # in place to stamp cross-cutting lifecycle/audit fields on save.
        self._aggregate_enrichers: list[Callable[..., Any]] = []

        self._command_processor = CommandProcessor(self)
        self._handler_configurator = HandlerConfigurator(self)
        self._infrastructure = InfrastructureManager(self)
        self._query_processor = QueryProcessor(self)
        self._resolver = ElementResolver(self)
        self._type_manager = TypeManager(self)
        self._validator = DomainValidator(self)

        #: Functions that run when the domain context is destroyed, such as
        #: database disconnects.
        self.teardown_domain_context_functions: list[Callable[..., Any]] = []

        self._pending_class_resolutions: defaultdict[str, list[Any]] = defaultdict(list)
        # Pending references whose name matches more than one registered
        # element, as ``(name, pending entry, matching qualified names)``.
        self._ambiguous_class_resolutions: list[tuple[str, Any, list[str]]] = []

        # Partition-per-key routing map (ADR-0028): stream_category ->
        # partition-key field name. Built by ``HandlerConfigurator`` during
        # ``_prepare()`` from every handler that declares ``sequential_by``, and
        # read by the Unit of Work at commit to denormalize the key onto each
        # outbox row. Empty when no handler opts in.
        self._partition_keys: dict[str, str] = {}

        # Event classes that have already emitted a raise-time deprecation
        # warning, so a deprecated event warns once per type, not per instance.
        self._deprecated_events_warned: set[type] = set()

        # Set once ``init()`` has validated the elements registered before it,
        # so a later repository or database model is checked as it registers.
        self._validated = False

        # Set while ``init()`` runs. A class registered then is part of it and
        # waits for no later ``init()``.
        self._preparing = False

        # Set once ``init()`` or ``check()`` has assigned the classes of the
        # domain's folder. A class statement that runs in the folder after that
        # raises.
        self._folder_assigned = False

        # The classes registered after ``init()``, which wait for the next one.
        self._pending_init: list[type] = []

        # The child entities that hold every link their parents' fields give
        # them. An aggregate or an entity that the application registers empties
        # the set, because its fields can add a link to any child in its
        # cluster. ``close()`` empties it too, because it takes the links off the
        # classes. The classes Protean registers itself leave the set as it is.
        self._wired_entities: set[type] = set()

        # The classes that a later class of the same element type and
        # qualified name replaced in the registry.
        self._replaced_classes: weakref.WeakSet[type] = weakref.WeakSet()

        # The classes a failed ``init()`` imported, checked again at the next.
        self._unchecked_classes: list[type] = []

        self._closed = False

        # The classes the domain registered, in registration order.
        # ``close()`` releases them from here, because a test fixture can
        # empty the registry first.
        self._held: dict[type, _Holding] = {}

        # The event classes the domain mapped with ``register_external_event()``,
        # with their type strings.
        self._mapped_external: dict[type, str] = {}

        self._idempotency_store: IdempotencyStore | None = None

        self._trace_emitter: TraceEmitter | None = None

        # Lazy-initialized OpenTelemetry providers (set by init_telemetry)
        self._otel_tracer_provider: Any = None
        self._otel_meter_provider: Any = None
        self._otel_init_attempted = False

    # Existing tests and call sites still use these private proxies and the
    # one-line ``_setup_*`` delegates.
    @property
    def _events_and_commands(
        self,
    ) -> dict[str, type[BaseCommand] | type[BaseEvent]]:
        return self._type_manager.events_and_commands

    @property
    def _upcasters(self) -> list[type[BaseUpcaster]]:
        return self._type_manager.upcasters

    @property
    def _upcaster_chain(self) -> "UpcasterChain":
        return self._type_manager.upcaster_chain

    @property
    def _outbox_repos(self) -> dict[str, BaseRepository]:
        return self._infrastructure.outbox_repos

    @property
    def has_outbox(self) -> bool:
        """Whether the outbox is active.

        The outbox is active when ``server.default_subscription_type`` is
        ``"stream"``. An explicit ``enable_outbox = true`` also turns it on, for
        backward compatibility.
        """
        subscription_type = self.config.get("server", {}).get(
            "default_subscription_type", "event_store"
        )
        explicit_outbox = self.config.get("enable_outbox", False)
        return subscription_type == "stream" or explicit_outbox is True

    @property
    def has_idempotent_consumers(self) -> bool:
        """Whether a registered projector or subscriber sets ``idempotent=True``.

        Protean creates a ``ProcessedMessage`` table in each provider only when
        this is true.
        """
        return any(
            getattr(record.cls.meta_, "idempotent", False)
            for records in (self.registry.projectors, self.registry.subscribers)
            for record in records.values()
        )

    @property
    def idempotency_store(self) -> IdempotencyStore:
        """The store that records command outcomes by idempotency key.

        Protean creates it on first access, from the ``idempotency`` config
        section. It is inactive when no Redis URL is configured.
        """
        if self._idempotency_store is None:
            idem_config = self.config.get("idempotency", {})
            self._idempotency_store = IdempotencyStore(
                redis_url=idem_config.get("redis_url"),
                ttl=idem_config.get("ttl", 86400),
                error_ttl=idem_config.get("error_ttl", 60),
            )
        return self._idempotency_store

    @property
    def trace_emitter(self) -> TraceEmitter:
        """The trace emitter for command processing, created on first access.

        Synchronous command processing emits ``handler.started``,
        ``handler.completed`` and ``handler.failed`` traces through it, so the
        Observatory dashboard shows those commands.
        """
        if self._trace_emitter is None:
            observatory_config = self.config.get("observatory", {})
            try:
                trace_retention_days = int(
                    observatory_config.get("trace_retention_days", 7)
                )
            except (AttributeError, OverflowError, TypeError, ValueError):
                # ``AttributeError``: ``observatory`` is not a table.
                # ``OverflowError``: the retention is ``inf``.
                trace_retention_days = 7
            self._trace_emitter = TraceEmitter(
                self, trace_retention_days=trace_retention_days
            )
        return self._trace_emitter

    @property
    def tracer(self) -> Any:
        """The OpenTelemetry ``Tracer`` for this domain.

        The first access sets up the telemetry providers when telemetry is
        enabled. It is a no-op tracer when telemetry is disabled or the
        ``opentelemetry`` packages are not installed.
        """
        if not self._otel_init_attempted:
            init_telemetry(self)
        return get_tracer(self)

    @property
    def meter(self) -> Any:
        """The OpenTelemetry ``Meter`` for this domain.

        The first access sets up the telemetry providers when telemetry is
        enabled. It is a no-op meter when telemetry is disabled or the
        ``opentelemetry`` packages are not installed.
        """
        if not self._otel_init_attempted:
            init_telemetry(self)
        return get_meter(self)

    @property
    @lru_cache
    def camel_case_name(self) -> str:
        """The domain name in CamelCase, with only letters and digits.

        Examples:
        - `my_domain` -> `MyDomain`
        - `my_domain_1` -> `MyDomain1`
        - `my_domain_1_0` -> `MyDomain10`
        """
        formatted_string = titleize(transliterate(self.name).replace("-", " "))
        return "".join(filter(str.isalnum, formatted_string))

    @property
    @lru_cache
    def normalized_name(self) -> str:
        """The domain name in lowercase, with underscores between words.

        Examples:
        - `MyDomain` -> `my_domain`
        - `My Domain` -> `my_domain`
        - `My-Domain` -> `my_domain`
        - `My Domain 1` -> `my_domain_1`
        - `My Domain 1.0` -> `my_domain_1_0`
        """
        return underscore(parameterize(transliterate(self.name)))

    def _prepare(self, traverse: bool = True, validate: bool = True) -> None:
        """Resolve references, wire handlers, and optionally validate.

        [`init`][protean.domain.Domain.init] calls it. `check` runs the same
        steps and validates with ``validate_all()`` instead.

        Args:
            traverse: Whether to import domain elements from the domain's files.
            validate: Whether to run fail-fast validation.
        """
        self._prepare_elements(traverse)

        # The name check runs before the chain build, because two same-named
        # events pool their upcasters into one chain and the build would report
        # a misleading duplicate. ``check()`` builds a throwaway chain in
        # ``validate_all()`` instead, so it reports a malformed chain as an
        # error and does not crash.
        if validate:
            self._type_manager.validate_unique_type_names()
            self._build_upcaster_chains()

        self._prepare_handlers()

        if validate:
            self._validate_domain()

    def _prepare_elements(self, traverse: bool) -> None:
        """Load and resolve the elements, and set event and command types."""
        self._preparing = True
        try:
            self._load_elements(traverse)
        finally:
            self._preparing = False

    def _load_elements(self, traverse: bool) -> None:
        if traverse is True:
            claim_and_assign(self)

        self._validator.check_replaced_class_references()

        while True:
            self._resolver.register_shared_value_objects()
            self._resolver.resolve_computed_fields()

            # An aggregate builds the shadow fields of an embedded value object
            # from its fields, so value objects resolve their class names first.
            self._rebuild_value_objects()
            self._resolver.resolve_element_annotations()

            # Resolving an element's annotation can expose another shared value
            # object. Register it and repeat so its own references and deferred
            # fields resolve before initialization finishes.
            registered = set(self.registry.value_objects)
            self._resolver.register_shared_value_objects()
            if registered == self.registry.value_objects.keys():
                break

        self._resolver.check_computed_fields()

        # A string annotation names its class only once it resolves above.
        self._validator.check_replaced_class_references()

        self._resolve_references()

        # Later steps, such as ``_assign_aggregate_clusters``, need resolved
        # classes.
        self._check_for_unresolved_references()
        self._resolver.check_event_value_objects()

        # A class name can match two classes, so this step waits for resolved
        # classes. It runs before ``wire_child_links``, which looks up the parent
        # ``Reference`` of each child that a parent field holds.
        self._add_parent_references()

        # A child's link takes its name from the parent's field, so every
        # parent field is built and resolved first.
        wire_child_links(self)
        self._wired_entities = {
            record.cls for record in self.registry.entities.values()
        }

        # A repository registered before its aggregate was marked event
        # sourced passed the check at registration, and a string ``part_of``
        # was unchecked until it resolved above.
        self._check_repositories_are_state_based()

        # A model filed before its projection registered with a cache passed
        # the check at registration.
        self._check_database_models_target_databases()

        # A model whose target names a value object by a string waited for
        # the value object to resolve above. A model of an entity that
        # declares a name the entity lacked waited for ``wire_child_links``
        # to add the links. Any other model is already checked, and is checked
        # again because ``wire_child_links`` can rename its target's links.
        self._register_deferred_stored_names()

        self._assign_aggregate_clusters()

        self._set_aggregate_cluster_options()

        self._generate_fact_event_classes()

        self._set_and_record_event_and_command_type()

    def _prepare_handlers(self) -> None:
        """Wire the handlers of commands, events, process managers and queries."""
        self._setup_command_handlers()

        self._setup_event_handlers()

        self._setup_projectors()

        self._setup_process_managers()

        self._set_query_type()

        self._setup_query_handlers()

        # The broker capability check waits for ``init()``, where brokers are
        # live.
        self._handler_configurator.validate_sequential_by()

        self._command_processor.forget_subscription_types()

    def init(self, traverse: bool = True) -> None:
        """Load the domain's elements, validate them, and initialize its adapters.

        Before loading, ``init`` configures logging with ``configure_logging()``.
        It skips this when the root logger already has handlers or when the
        ``PROTEAN_NO_AUTO_LOGGING`` environment variable is ``1`` or ``true``
        in any case. A failure in this step does not stop ``init``.

        With ``traverse`` on, the domain claims its folder: the folder of the
        domain file and every subfolder, up to a subfolder that holds its own
        ``domain.toml``, ``.domain.toml`` or ``pyproject.toml``. The folder
        leaves out the folders that ``protean.utils.folders.is_skipped``
        names, such as ``__pycache__`` and a virtual environment. ``init``
        registers each concrete element class with no domain whose module
        lies in that folder. ``close()`` releases the claim. So does an
        ``init`` that raises while it imports the folder's modules, registers
        their classes or checks the classes it created.

        When a module file in the folder was loaded again, ``init`` leaves out
        the classes of the earlier load and emits one ``RuntimeWarning`` that
        names their modules.

        Args:
            traverse: Import every module in the domain file's folder and its
                subfolders, so their elements register. With ``False``, the
                domain claims no folder. A class then registers only through
                ``domain=``, a decorator or ``register()``, when your code
                imports its module, so import subscribers and event handlers
                where the domain runs.

        Raises:
            IncorrectUsageError: When the folder overlaps the folder of another
                domain that has not closed, or when that domain holds a class
                in this folder. A class statement that the traversal runs
                raises it when the class gets another domain from ``domain=``,
                a base class or a linked class. ``init`` raises it for an event
                with no ``part_of`` that no ``register_external_event()`` call
                mapped, and for an event the domain holds and mapped under a
                type string other than the one it sets. It also raises when a
                ``register_external_event()`` call on this domain gave another
                class any version of the type string of an event or command the
                domain holds or generates. After ``close()``, ``init``
                registers the domain's classes again, and raises when another
                live domain now holds one of them, or when another live domain
                mapped one of its events under another type string. It also raises when the
                domain, or a module in its folder that was not reloaded, still
                holds a class or a domain from an earlier load.
            ConfigurationError: When an imported module creates a concrete
                element class with no domain outside the domain's root folder.
                A value object with no ``part_of``, a mapped external event, an
                abstract class and a parametrized generic are exempt. Also when
                an aggregate or entity names, as a class, an entity that a
                later entity of the same name replaced.
        """
        self._init(traverse)

    def _init(self, traverse: bool = True, *, connect: bool = True) -> None:
        """Run ``init``, and with ``connect=False`` open no database connection.

        A command that only renders SQL uses ``connect=False``, so it works
        while the database is unreachable.
        """
        self._auto_configure_logging()

        if self._missing_config_dir is not None:
            config_logger.debug(
                "No configuration file found in %s or its immediate 2 parent "
                "directories. Using default configuration.",
                self._missing_config_dir,
            )
            self._missing_config_dir = None

        if self._closed:
            self._hold_again()
        self._closed = False
        self._prepare(traverse=traverse)
        self._validated = True
        self._release_pending()

        self._initialize(connect=connect)

        # An identity a SQL column cannot hold would otherwise fail only on the
        # first save. An integer under the uuid strategy overflows every SQL
        # integer column. The check needs live providers, so it runs after
        # ``_initialize()``.
        self.databases.validate_identity_capacity()

        # The ``STREAM_PARTITIONING`` check (ADR-0028) needs live brokers, so it
        # runs after ``_initialize()``.
        self._handler_configurator.validate_sequential_by_capabilities()

        if self.has_outbox:
            self._initialize_outbox()

        if self.has_idempotent_consumers:
            self._validate_idempotent_subscriber_providers()
            self._initialize_processed_messages()

    def _validate_idempotent_subscriber_providers(self) -> None:
        """Raise when an ``idempotent=True`` subscriber's provider cannot store markers.

        Only a configured, managed provider stores markers. ``init`` raises
        instead of running the subscriber without the deduplication it asked
        for.

        Raises:
            ConfigurationError: If the provider is not configured or not managed.
        """
        providers = self.databases._databases or {}
        for record in self.registry.subscribers.values():
            meta = record.cls.meta_
            if not meta.idempotent:
                continue
            provider = providers.get(meta.database)
            if provider is None:
                raise ConfigurationError(
                    f"Idempotent subscriber `{record.cls.__name__}` uses database "
                    f"`{meta.database}`, which is not configured"
                )
            if not provider._managed:
                raise ConfigurationError(
                    f"Idempotent subscriber `{record.cls.__name__}` uses database "
                    f"`{meta.database}`, which is not managed and so has no "
                    "marker store"
                )

    def _auto_configure_logging(self) -> None:
        """Configure logging for ``Domain.init()`` unless the user has.

        Skips when ``PROTEAN_NO_AUTO_LOGGING`` is ``1`` or ``true``, and when the
        root logger already has handlers. Reports any exception to stderr, so
        ``Domain.init()`` never fails on logging setup.
        """
        try:
            if os.environ.get("PROTEAN_NO_AUTO_LOGGING", "").lower() in (
                "1",
                "true",
            ):
                return

            root = logging.getLogger()
            if root.handlers:
                logger.debug(
                    "Skipping auto logging configuration: "
                    "root logger already has handlers"
                )
                return

            self.configure_logging()
        except Exception as exc:  # noqa: BLE001 - logging is broken, so warn on stderr
            print(
                f"Warning: auto-configuration of logging failed: {exc}",
                file=sys.stderr,
            )

    def check(self, traverse: bool = True) -> dict[str, Any]:
        """Validate the domain and return a diagnostic report.

        ``check`` loads and validates the domain without initializing adapters.
        It collects every validation error instead of stopping at the first.
        When there are no errors, it also reports the IR diagnostics, such as
        ``UNHANDLED_EVENT``.

        When ``traverse`` is true but ``root_path`` names neither a directory
        nor a file (``Domain(__name__)`` passes a module name), the domain is
        checked without traversal and a warning is logged.

        Args:
            traverse: Import every module under the domain folder, as
                [`init`][protean.domain.Domain.init] does.

        Returns:
            A dict of this shape::

                {
                    "domain": "<domain name>",
                    "status": "pass" | "warn" | "info" | "fail",
                    "errors": [...],
                    "diagnostics": [...],  # empty when there are errors
                    "counts": {
                        "errors": int,
                        "warnings": int,
                        "infos": int,
                    },
                }

            Each diagnostic has a ``level`` of ``"error"``, ``"warning"`` or
            ``"info"``, which sets the counts and the overall ``status``.
            ``counts["errors"]`` holds the entries in ``errors`` and the
            error-level diagnostics. Any error makes the status ``"fail"``. A failure to build the IR becomes one entry
            in ``errors``, with ``element`` set to ``"to_ir"`` and ``code`` set
            to the exception class name.

        Raises:
            ConfigurationError: If the ``[lint]`` table holds a value the IR
                builder rejects, such as ``rules = 5``. This holds even when
                validation errors skip the IR build. Also when a string
                reference is unresolved or matches more than one registered
                element, or when an aggregate or entity names a replaced
                entity, as in [`init`][protean.domain.Domain.init].
            IncorrectUsageError: After ``close()``, when another live domain
                now holds one of the domain's classes. Also when an event
                handler has two ``$any`` methods, or when a
                ``register_external_event()`` call on this domain gave another
                class any version of the type string of an event or command the
                domain holds or generates.
        """
        if traverse and not self._root_dir().is_dir():
            # ``Domain(__name__)`` passes a module name as ``root_path``, which
            # names no directory, so ``_traverse`` would fail on ``os.listdir``.
            logger.warning(
                "Root path '%s' of domain '%s' is not a directory or file; "
                "checking the domain without traversal",
                self.root_path,
                self.name,
            )
            traverse = False

        if self._closed:
            # Preparing the elements changes the classes, so a closed domain
            # holds them again first, and raises when another domain took one.
            self._hold_again()
            self._closed = False
        self._prepare_elements(traverse)

        # Handler wiring raises when one handler handles two same-named
        # commands or queries, so a name collision stops the check before it.
        self._validator.validate_type_names()
        if not self._validator.errors:
            self._prepare_handlers()
            self._validator.validate_all()

        errors = self._validator.errors
        diagnostics: list[dict[str, str]] = []

        # Check ``[lint]`` before the IR short-circuit below, so a malformed
        # value raises even when validation errors skip the IR build.
        lint_config = self.config.get("lint", {})
        lint_error = validate_lint_table(lint_config) or validate_lint_suppressions(
            lint_config.get("suppressions", {})
        )
        if lint_error:
            raise ConfigurationError(lint_error)

        if not errors:
            try:
                ir = self.to_ir()
                diagnostics = ir.get("diagnostics", [])
            # A failed IR build is a finding, so the check fails with it as an
            # error. No ``exc_info``: the CLI logs at DEBUG by default in
            # development, so even a DEBUG traceback would reach the user.
            except Exception as exc:  # noqa: BLE001 - IR build runs over user elements
                logger.warning(
                    "Could not build the IR for domain '%s': %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                errors.append(
                    {
                        "code": type(exc).__name__,
                        "element": "to_ir",
                        "level": "error",
                        "message": f"Could not build the IR: {type(exc).__name__}: {exc}",
                    }
                )

        # An error-level diagnostic stays in ``diagnostics`` and fails the check
        # as a validation error does.
        total_errors = len(errors) + sum(
            1 for d in diagnostics if d.get("level") == "error"
        )
        total_warnings = sum(1 for d in diagnostics if d.get("level") == "warning")
        total_infos = sum(1 for d in diagnostics if d.get("level") == "info")

        if total_errors > 0:
            status = "fail"
        elif total_warnings > 0:
            status = "warn"
        elif total_infos > 0:
            status = "info"
        else:
            status = "pass"

        return {
            "domain": self.name,
            "status": status,
            "errors": errors,
            "diagnostics": diagnostics,
            "counts": {
                "errors": total_errors,
                "warnings": total_warnings,
                "infos": total_infos,
            },
        }

    def _root_dir(self) -> Path:
        root_path = Path(self.root_path)
        return root_path.parent if root_path.is_file() else root_path

    def _traverse(self) -> None:
        root_dir = self._root_dir()

        # Module names start at the domain folder's name, so relative imports
        # work. Protean loads a file in subfolder ``auth`` of domain folder
        # ``test13`` as module ``test13.auth``.
        system_folder_path = pathlib.Path(root_dir).parent

        logger.debug(f"Loading domain from {root_dir}...")

        modules = []
        for directory in folders.directories_in(root_dir):
            package_path = directory[len(str(system_folder_path)) + 1 :]
            module_name = package_path.replace(os.sep, ".")
            for filename in sorted(os.listdir(directory)):
                full_file_path = os.path.join(directory, filename)
                if (
                    os.path.isfile(full_file_path)
                    and os.path.splitext(filename)[1] == ".py"
                    and not self._is_domain_file(full_file_path)
                ):
                    modules.append((full_file_path, directory, filename, module_name))

        # A module imported under another dotted name, such as ``src.shop.orders``
        # for ``shop.orders``, would otherwise run again and create a second copy
        # of each class. Each such module also takes the traversal's name before
        # any module loads, so a relative import in a loaded module finds it.
        imported = _ImportedFiles()
        for full_file_path, _, filename, module_name in modules:
            imported.alias(full_file_path, _file_module_name(filename, module_name))

        for full_file_path, directory, filename, module_name in modules:
            if not imported.holds(full_file_path) and not self._was_created_in(
                full_file_path
            ):
                _load_domain_module(directory, filename, module_name)
                logger.debug(f"Loaded {filename}")

    def _was_created_in(self, file_path: str) -> bool:
        """Return whether code in ``file_path`` created this domain."""
        return self._created_in == os.path.realpath(file_path)

    def _is_domain_file(self, file_path: str) -> bool:
        """Return whether a frame on the call stack runs code from ``file_path``.

        The domain file is such a file. ``_traverse`` skips it, so it never
        imports the file a second time.
        """
        if not Path(file_path).is_file():
            return False

        frame: FrameType | None = sys._getframe(0)
        while frame:
            if frame.f_code.co_filename == file_path:
                return True
            frame = frame.f_back

        return False

    def _initialize(self, connect: bool = True) -> None:
        """Initialize the adapters and build the message router.

        With ``connect=False``, the database providers are created without
        the connection check.
        """
        self.databases._initialize(connect=connect)
        self.caches._initialize()
        self.brokers._initialize()
        self.event_store._initialize()
        # A new router on every init, so a re-init never keeps stale routes.
        self._router = MessageRouter(self.registry)

    def close(self) -> None:
        """Close the domain's adapter connections, and release its folder and classes.

        Closes the adapters in reverse initialization order, so dependents close
        before their dependencies. A failure to close one adapter is logged, and
        the rest still close. A repeated call reaches the adapters again. Each
        registry guards against a double close, and the outcome then depends on
        the adapter.

        Another domain can then claim the folder. A later ``init()`` of this
        domain claims it again, and raises when another domain claimed it in
        between.

        Each class the domain registered gets back the attributes it had before
        its first registration, such as ``meta_`` and ``_handlers``, and the
        state of each field. The class loses the fields it gained and the
        attributes registration added, such as ``_deprecated_options_used``.
        A shared value object that another live domain also registered passes
        to that domain, and the last of them to close restores it. Another
        domain can then register the class. ``__type__`` stays while another
        live domain holds the class or maps it with
        ``register_external_event()``, and the last of them to close removes
        it. The classes stay in this domain's registry, so a later ``init()``
        registers them again.
        """
        folders.release(self)
        self._folder_assigned = False
        self._closed = True

        self._close_adapters()
        self._release_classes()

    def _close_adapters(self) -> None:
        """Close the domain's adapter connections, and keep its folder and classes.

        The Engine at shutdown and the CLI and supervisor checks that derive a
        domain call it, so code that reads the domain afterwards keeps working.
        """
        logger.info("Closing domain infrastructure...")

        closeables: list[tuple[str, _Closeable]] = [
            ("event store", self.event_store),
            ("brokers", self.brokers),
            ("caches", self.caches),
            ("databases", self.databases),
        ]
        for name, closeable in closeables:
            try:
                closeable.close()
            except Exception:  # one failed close must not skip the rest; logged
                logger.exception("Error closing %s", name)

        logger.info("Domain infrastructure closed")

    def _release_classes(self) -> None:
        """Give each class this domain holds or maps back its values before registration."""
        for element_cls, holding in self._held.items():
            self._release_held(element_cls, holding)
        for event_cls in self._mapped_external:
            self._release_mapped(event_cls)
        self._wired_entities.clear()

        self._held = {
            element_cls: holding
            for element_cls, holding in self._held.items()
            if holding.snapshot is not None
        }

    def _release_held(self, element_cls: type, holding: "_Holding") -> None:
        sharers = _shared_holders.get(element_cls, [])
        if self in sharers:
            sharers.remove(self)
        if element_cls.__dict__.get(HELD_BY) is not self:
            return
        sharer = next((domain for domain in sharers if not domain._closed), None)
        if sharer is not None:
            setattr(element_cls, HELD_BY, sharer)
        elif holding.snapshot is None:
            # The framework builds the class again at the next ``init()``.
            delattr(element_cls, HELD_BY)
            if PENDING_INIT in element_cls.__dict__:
                delattr(element_cls, PENDING_INIT)
            self._release_type(element_cls)
        else:
            restore_class(
                element_cls,
                holding.snapshot,
                keep=fields_in_use_elsewhere(element_cls, self),
            )
            self._release_type(element_cls)

    def _release_mapped(self, event_cls: type) -> None:
        mappers = event_cls.__dict__.get(EXTERNAL_EVENT, [])
        if self in mappers:
            mappers.remove(self)
        if not mappers and EXTERNAL_EVENT in event_cls.__dict__:
            delattr(event_cls, EXTERNAL_EVENT)
        self._release_type(event_cls)

    def _release_type(self, element_cls: type) -> None:
        """Remove ``__type__`` unless another live domain holds or maps the class."""
        own = element_cls.__dict__
        holder = own.get(HELD_BY)
        if holder is not None and holder is not self and not holder._closed:
            return
        if any(
            domain is not self and not domain._closed
            for domain in own.get(EXTERNAL_EVENT, ())
        ):
            return
        if "__type__" in own:
            delattr(element_cls, "__type__")

    def _reopen(self) -> None:
        """Make a closed domain live again, holding the classes ``close()`` released.

        A registration or an external event mapping calls it after its own
        checks pass, so a refused call leaves the domain closed.
        """
        if self._closed and not self._preparing:
            self._hold_again()
            self._closed = False

    def _hold_again(self) -> None:
        """Register again each class in the registry that ``close()`` released.

        A failure releases the classes held so far, so the domain stays closed.

        Raises:
            IncorrectUsageError: When another live domain holds one of the
                classes, or maps one of the mapped events with another type
                string. Also when a mapped event takes any version of the type
                string of a held event or command.
        """
        registered = {
            id(record.cls)
            for records in self._domain_registry._elements.values()
            for record in records.values()
        }
        held = [
            (element_cls, holding)
            for element_cls, holding in self._held.items()
            if id(element_cls) in registered
        ]
        for element_cls, holding in held:
            self._refuse_held_elsewhere(element_cls, holding.opts.get("part_of"))

        self._held = dict(held)
        self._preparing = True
        try:
            for element_cls, holding in held:
                self._register_element(
                    holding.element_type,
                    element_cls,
                    holding.internal,
                    holding.auto_generated,
                    **holding.opts,
                )
            for event_cls, type_string in list(self._mapped_external.items()):
                self._type_manager.register_external_event(event_cls, type_string)
        except BaseException:
            self._release_classes()
            raise
        finally:
            self._preparing = False

    def _refuse_held_elsewhere(self, element_cls: type, part_of: Any = None) -> None:
        """Raise when another live domain holds ``element_cls``.

        A value object outside every folder with no ``part_of`` raises nothing.
        Neither does one that the holder registered as such before this
        domain's folder took it in, so it moves to this domain. A ``part_of``
        option takes the value object out of that exception, because it
        changes the class the other domain uses. It raises even when this
        domain holds the value object and another live domain shares it.
        """
        holder = element_cls.__dict__.get(HELD_BY)
        if part_of is not None and (holder is None or holder is self or holder._closed):
            holder = next(
                (
                    domain
                    for domain in _shared_holders.get(element_cls, ())
                    if domain is not self and not domain._closed
                ),
                holder,
            )
        if holder is None or holder is self or holder._closed:
            return
        if part_of is None and (
            is_shared_value_object(element_cls)
            or holder in _shared_holders.get(element_cls, ())
        ):
            return
        raise IncorrectUsageError(
            f"`{element_cls.__name__}` is registered in domain `{holder.name}`, "
            f"so domain `{self.name}` cannot register it. A class belongs to "
            f"one live domain at a time. Close domain `{holder.name}` first.",
            location="Domain.register",
        )

    def load_config(self, config: dict[str, Any] | None = None) -> Config2:
        """Load configuration from a dict or a .toml file."""
        config_obj: Config2
        if config is not None:
            self._missing_config_dir = None
            config_obj = Config2.load_from_dict(config)
        else:
            found = _find_config_file(self.root_path)
            self._missing_config_dir = None if found else self.root_path
            config_obj = Config2.load_from_path(self.root_path)

        if "custom" in config_obj:
            for constant, value in config_obj["custom"].items():
                setattr(self, constant, value)

        return config_obj

    def domain_context(self, **kwargs: Any) -> DomainContext:
        """Return a ``DomainContext`` for this domain.

        A ``with`` block pushes the context, so ``current_domain`` points at
        this domain::

            with domain.domain_context():
                init_db()
        """
        return DomainContext(self, **kwargs)

    def teardown_domain_context(self, f: Callable[..., Any]) -> Callable[..., Any]:
        """Register a function to call when a domain context ends.

        The function runs when a ``with domain.domain_context():`` block exits,
        or when ``ctx.pop()`` is called, just before the context leaves the
        stack. It receives the unhandled exception that ended the context, or
        ``None``.

        Returns:
            The function unchanged, so this works as a decorator::

                @domain.teardown_domain_context
                def close_connections(exc):
                    ...
        """
        self.teardown_domain_context_functions.append(f)
        return f

    def do_teardown_domain_context(self, exc: Any = _sentinel) -> None:
        """Call each ``teardown_domain_context`` function, last registered first.

        ``DomainContext.pop()`` calls this just before the context leaves the
        stack. ``exc`` defaults to the exception being handled, or ``None``.
        """
        if exc is _sentinel:
            exc = sys.exc_info()[1]
        for func in reversed(self.teardown_domain_context_functions):
            func(exc)

    @override
    def __str__(self) -> str:
        return f"Domain: {self.name}"

    @property
    @lru_cache
    def registry(self) -> _DomainRegistry:
        """The registry of the domain's elements."""
        return self._domain_registry

    def factory_for(self, domain_object_type: DomainObjects) -> Callable[..., Any]:
        """Return the factory that builds elements of ``domain_object_type``."""
        # mypy 2.5 rejects a dict display of generic factories whose type
        # variables have different bounds, even with the annotation, so each
        # factory is assigned on its own line.
        factories: dict[str, Callable[..., Any]] = {}
        factories[DomainObjects.AGGREGATE.value] = aggregate_factory
        factories[DomainObjects.APPLICATION_SERVICE.value] = application_service_factory
        factories[DomainObjects.COMMAND.value] = command_factory
        factories[DomainObjects.COMMAND_HANDLER.value] = command_handler_factory
        factories[DomainObjects.EVENT.value] = domain_event_factory
        factories[DomainObjects.EVENT_HANDLER.value] = event_handler_factory
        factories[DomainObjects.EVENT_SOURCED_REPOSITORY.value] = (
            event_sourced_repository_factory
        )
        factories[DomainObjects.DOMAIN_SERVICE.value] = domain_service_factory
        factories[DomainObjects.ENTITY.value] = entity_factory
        factories[DomainObjects.DATABASE_MODEL.value] = database_model_factory
        factories[DomainObjects.PROCESS_MANAGER.value] = process_manager_factory
        factories[DomainObjects.REPOSITORY.value] = repository_factory
        factories[DomainObjects.SUBSCRIBER.value] = subscriber_factory
        factories[DomainObjects.VALUE_OBJECT.value] = value_object_factory
        factories[DomainObjects.PROJECTION.value] = projection_factory
        factories[DomainObjects.PROJECTOR.value] = projector_factory
        factories[DomainObjects.QUERY.value] = query_factory
        factories[DomainObjects.QUERY_HANDLER.value] = query_handler_factory
        factories[DomainObjects.UPCASTER.value] = upcaster_factory

        if domain_object_type.value not in factories:
            raise IncorrectUsageError(
                f"Unknown Element Type `{domain_object_type.value}`",
                code=DiagnosticCode.USAGE_UNKNOWN_ELEMENT_TYPE,
                location="Domain.factory_for",
            )

        return factories[domain_object_type.value]

    def _file_database_model(self, model_cls: type[BaseDatabaseModel]) -> None:
        """Record a database model against its target and database type.

        ``meta_.part_of`` must already be a class.

        Raises:
            IncorrectUsageError: When another model for the same target and
                database type is already recorded.
        """
        entity_key = fqn(model_cls.meta_.part_of)
        db_key = model_cls.meta_.database_type  # e.g., "postgresql", "sqlite", or None
        # A decorator on a class whose class statement already registered it
        # files the same class again.
        recorded = self._database_models[entity_key].get(db_key)
        if recorded is not None and recorded is not model_cls:
            raise IncorrectUsageError(
                f"A database model for `{model_cls.meta_.part_of.__name__}` "
                f"targeting database `{db_key}` is already registered",
                code=DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL,
                location="Domain._register_element",
            )
        self._database_models[entity_key][db_key] = model_cls

    def _register_element(
        self,
        element_type: DomainObjects,
        element_cls: type[_T],
        internal: bool = False,
        auto_generated: bool = False,
        *,
        framework: bool = False,
        **opts: Any,
    ) -> type[_T]:
        """Build an element class from ``element_cls`` and register it.

        The class keywords of a class statement join ``opts``. A class that
        registers after ``init()``, outside ``init()`` and not for the
        framework, waits for the next ``init()``.

        Raises:
            IncorrectUsageError: When the class statement gave ``element_cls``
                another domain, or when another live domain holds it.
            ConfigurationError: When an option in ``opts`` gives a class
                keyword another value.
        """
        registered_opts = dict(opts)
        opts = self._options_with_class_keywords(element_cls, opts)

        if not framework:
            self._refuse_held_elsewhere(element_cls, opts.get("part_of"))
            self._reopen()
        snapshot = None if framework else self._snapshot_for(element_cls)

        factory = self.factory_for(element_type)
        # ``type[_T]`` does not show the attributes the factory adds, such as
        # ``meta_`` and ``element_type``. ``new_cls`` is ``Any`` until the
        # return narrows it.
        new_cls: Any = factory(element_cls, self, **opts)

        if self._validated and element_type in (
            DomainObjects.REPOSITORY,
            DomainObjects.DATABASE_MODEL,
        ):
            self.databases.validate_database_types([new_cls])

        # A string ``part_of`` is filed once ``domain.init()`` resolves it.
        if element_type == DomainObjects.DATABASE_MODEL and not isinstance(
            new_cls.meta_.part_of, str
        ):
            self._file_database_model(new_cls)

        held = self._domain_registry._elements[new_cls.element_type.value].get(
            fqn(new_cls)
        )
        replaced = None if held is None or held.cls is new_cls else held.cls
        self._domain_registry.register_element(new_cls, internal, auto_generated)
        self._replaced_classes.discard(new_cls)
        if replaced is not None:
            # The registry no longer holds the replaced class. Resolving its
            # references would write it back into the record, and the
            # validator would report the names that only it declared.
            _forget_pending_resolutions(self._pending_class_resolutions, replaced)
            self._replaced_classes.add(replaced)
        if new_cls is not element_cls and snapshot is not None:
            # The factory built a new class. Its values after the factory are
            # the earliest ones it has.
            snapshot = self._snapshot_for(new_cls)
        self._held[new_cls] = _Holding(
            element_type, internal, auto_generated, registered_opts, snapshot
        )
        if not framework:
            self._record_sharer(new_cls)
            self._forget_wired_entities(element_type)
        self._hold(new_cls, wait=not framework)

        if has_fields(new_cls):
            _record_pending_field_resolutions(self._pending_class_resolutions, new_cls)

        _record_pending_meta_resolutions(
            self._pending_class_resolutions, element_type, new_cls
        )

        return cast("type[_T]", new_cls)

    def _forget_wired_entities(self, element_type: DomainObjects) -> None:
        """Empty ``_wired_entities`` when an element of ``element_type`` can add links to a child."""
        if element_type in (DomainObjects.AGGREGATE, DomainObjects.ENTITY):
            self._wired_entities.clear()

    def _options_with_class_keywords(
        self, element_cls: type, opts: dict[str, Any]
    ) -> dict[str, Any]:
        """Return ``opts`` joined with the class keywords of ``element_cls``.

        Raises:
            IncorrectUsageError: When the class statement gave ``element_cls``
                another domain.
            ConfigurationError: When an option in ``opts`` gives a class
                keyword another value.
        """
        class_domain = element_cls.__dict__.get(CLASS_DOMAIN)
        if class_domain is not None and class_domain is not self:
            raise IncorrectUsageError(
                f"`{element_cls.__name__}` belongs to domain `{class_domain.name}` "
                f"through its class statement, so domain `{self.name}` cannot "
                f"register it.",
                location="Domain.register",
            )
        class_keywords = element_cls.__dict__.get(CLASS_KEYWORDS, {})
        conflicts = sorted(
            name
            for name in set(opts) & set(class_keywords)
            if opts[name] != class_keywords[name]
        )
        if conflicts:
            names = ", ".join(f"`{name}`" for name in conflicts)
            raise ConfigurationError(
                f"`{element_cls.__name__}` sets {names} as a class keyword and "
                f"gets another value as an option. Set each option in one place."
            )
        return {**class_keywords, **opts}

    def _record_sharer(self, element_cls: type) -> None:
        """Record this domain as a holder of ``element_cls`` when it is a shared value object."""
        if is_shared_value_object(element_cls):
            sharers = _shared_holders.setdefault(element_cls, [])
            if self not in sharers:
                sharers.append(self)

    def _snapshot_for(self, element_cls: type) -> ClassSnapshot:
        """Return the values of ``element_cls`` before its first registration.

        A class that a live domain holds keeps the snapshot that domain took.
        """
        holder: Domain | None = element_cls.__dict__.get(HELD_BY)
        if holder is not None and not holder._closed:
            holding = holder._held.get(element_cls)
            if holding is not None and holding.snapshot is not None:
                return holding.snapshot
        return snapshot_class(element_cls)

    def _hold(self, element_cls: type, *, wait: bool) -> None:
        """Record that this domain holds ``element_cls``."""
        setattr(element_cls, HELD_BY, self)
        # A class that a closed domain registered after its ``init()`` now
        # waits for this domain's ``init()`` alone.
        pending = element_cls.__dict__.get(PENDING_INIT)
        if pending is not None and pending is not self:
            delattr(element_cls, PENDING_INIT)
        # Every domain builds a shared value object, so none makes it wait.
        if (
            wait
            and self._validated
            and not self._preparing
            and not is_shared_value_object(element_cls)
        ):
            setattr(element_cls, PENDING_INIT, self)
            self._pending_init.append(element_cls)

    def _release_pending(self) -> None:
        """Let the classes registered after the last ``init()`` build and run."""
        for element_cls in self._pending_init:
            if element_cls.__dict__.get(PENDING_INIT) is self:
                delattr(element_cls, PENDING_INIT)
        self._pending_init = []

    def _register_framework_element(
        self,
        element_cls: type[_T],
        *,
        internal: bool = False,
        auto_generated: bool = False,
        **options: Any,
    ) -> type[_T]:
        """Register a class the framework builds, with options authors may not use.

        Fact events, transition events, the outbox and inbox classes and the
        custom field conformance subject register here. Such a class never
        waits for a later ``init()``.
        """
        return self._register_element(
            element_cls.element_type,  # type: ignore[attr-defined]
            element_cls,
            internal,
            auto_generated,
            framework=True,
            **options,
        )

    def _rebuild_value_objects(self) -> None:
        self._resolver.rebuild_value_objects()

    def _resolve_references(self) -> None:
        self._resolver.resolve_references()

    def _check_database_models_target_databases(self) -> None:
        """Raise ``IncorrectUsageError`` for a model of a cache-backed projection."""
        for models in self._database_models.values():
            for model_cls in models.values():
                check_target_takes_database_model(model_cls, location="Domain.init")

    def _register_deferred_stored_names(self) -> None:
        """Check and read the renames of each model whose checks waited, and recheck the others.

        The links of every child entity must already be wired.
        """
        for models in self._database_models.values():
            for model_cls in models.values():
                check_fields_and_register_stored_names(model_cls, links_wired=True)
        # A query before ``init()`` kept names that a later step renamed.
        forget_query_names()

    def _check_repositories_are_state_based(self) -> None:
        """Raise ``IncorrectUsageError`` for a repository on an event-sourced aggregate."""
        for record in self.registry.repositories.values():
            check_state_based_part_of(record.cls, location="Domain.init")

    # _cls should never be specified by keyword, so start it with an
    # underscore.  The presence of _cls is used to detect if this
    # decorator is being called with parameters or not.
    def _domain_element(
        self,
        element_type: DomainObjects,
        _cls: type[_T] | None = None,
        internal: bool = False,
        **kwargs: Any,
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        def wrap(cls: type[_T]) -> type[_T]:
            return self._register_element(element_type, cls, internal, **kwargs)

        if _cls is None:
            return wrap

        return wrap(_cls)

    def register_database_model(
        self, database_model_cls: type[_T], internal: bool = False, **kwargs: Any
    ) -> type[_T]:
        """Register a database model class, with ``kwargs`` as options."""
        return self._register_element(
            DomainObjects.DATABASE_MODEL, database_model_cls, internal, **kwargs
        )

    def register(
        self,
        element_cls: Any,
        internal: bool = False,
        auto_generated: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Register an element with the domain.

        Returns the element class built from ``element_cls`` for its element type.
        With no options, a class from a class statement registers with the
        class keywords it was declared with.

        A class belongs to one live domain at a time. A domain is live from
        its first registration until ``close()``. A registration on a closed
        domain makes it live again and holds its classes again. A value object
        outside every folder with no ``part_of`` is the exception: every domain
        can register it. Registering a class again in the domain that holds it passes the
        one-live-domain check.

        Raises:
            NotSupportedError: When ``element_cls`` is no element class.
            IncorrectUsageError: When, with no options, ``element_cls`` is
                abstract or its class statement already gave it a domain, or
                when another live domain holds ``element_cls``. The message
                names that domain. On a closed domain, it also raises when the
                domain registers its classes and mappings again and one of them
                is refused, such as a mapped event under a version of the type
                string of a held class. The domain then stays closed.
        """
        if getattr(element_cls, "element_type", None) not in list(DomainObjects):
            raise NotSupportedError(
                f"Element `{element_cls.__name__}` is not a valid element class",
                code=DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS,
                location="Domain.register",
            )

        if not kwargs and not internal and not auto_generated:
            if getattr(element_cls.__dict__.get("meta_"), "abstract", False):
                raise IncorrectUsageError(
                    f"`{element_cls.__name__}` is abstract. Register a concrete "
                    f"subclass of it.",
                    location="Domain.register",
                )
            class_domain = element_cls.__dict__.get(CLASS_DOMAIN)
            if class_domain is not None:
                raise IncorrectUsageError(
                    f"`{element_cls.__name__}` already belongs to domain "
                    f"`{class_domain.name}` through its class statement.",
                    location="Domain.register",
                )

        return self._register_element(
            element_cls.element_type, element_cls, internal, auto_generated, **kwargs
        )

    def fetch_element_cls_from_registry(
        self, element: str, element_types: tuple[DomainObjects, ...]
    ) -> "type[Element]":
        """Return the class of the element named ``element``.

        ``element`` is a class name or a fully qualified name.

        Raises:
            ConfigurationError: If no element of ``element_types`` has that name,
                or more than one has the class name ``element``. The second
                error carries code ``CONFIG_AMBIGUOUS_ELEMENT_NAME`` and the
                matching qualified names in ``extra_info["matches"]``.
        """
        try:
            element_cls: type[Element] = self._get_element_by_name(
                element_types, element
            ).cls
            return element_cls
        except ConfigurationError as exc:
            if exc.code == DiagnosticCode.CONFIG_AMBIGUOUS_ELEMENT_NAME:
                raise
            fq_element_cls: type[Element] = self._get_element_by_fully_qualified_name(
                element_types, element
            ).cls
            return fq_element_cls

    def _get_element_by_name(
        self, element_types: tuple[DomainObjects, ...], element_name: str
    ) -> DomainRecord:
        """Return the record of the one element named ``element_name``.

        Raises:
            ConfigurationError: If no element of ``element_types`` has that name,
                or more than one has.
        """
        try:
            elements = self._domain_registry._elements_by_name[element_name]
            allowed_types = [o.value for o in element_types]

            matching = [e for e in elements if e.class_type in allowed_types]

            if len(matching) == 1:
                return matching[0]
            elif len(matching) > 1:
                fq_names = ", ".join(e.qualname for e in matching)
                raise ConfigurationError(
                    {
                        "element": (
                            f"Multiple elements with name '{element_name}' registered in "
                            f"domain {self.name}: {fq_names}. "
                            "Use the fully qualified name to disambiguate."
                        )
                    },
                    code=DiagnosticCode.CONFIG_AMBIGUOUS_ELEMENT_NAME,
                    location="Domain._get_element_by_name",
                    extra_info={"matches": [e.qualname for e in matching]},
                )
            else:
                raise ConfigurationError(
                    {
                        "element": f"Element {element_name} not registered in domain {self.name}"
                    },
                    code=DiagnosticCode.CONFIG_ELEMENT_NOT_REGISTERED,
                    location="Domain._get_element_by_name",
                )
        except KeyError as e:
            raise ConfigurationError(
                {
                    "element": f"Element {element_name} not registered in domain {self.name}"
                },
                code=DiagnosticCode.CONFIG_ELEMENT_NOT_REGISTERED,
                location="Domain._get_element_by_name",
            ) from e

    def _get_element_by_fully_qualified_name(
        self, element_types: tuple[DomainObjects, ...], element_fq_name: str
    ) -> DomainRecord:
        for element_type in element_types:
            if element_fq_name in self._domain_registry._elements[element_type.value]:
                return self._domain_registry._elements[element_type.value][
                    element_fq_name
                ]
        raise ConfigurationError(
            {
                "element": f"Element {element_fq_name} not registered in domain {self.name}"
            },
            code=DiagnosticCode.CONFIG_ELEMENT_NOT_REGISTERED,
            location="Domain._get_element_by_fully_qualified_name",
        )

    def _get_element_by_class(
        self, element_types: tuple[DomainObjects, ...], element_cls: type
    ) -> DomainRecord:
        element_qualname = fqn(element_cls)
        return self._get_element_by_fully_qualified_name(
            element_types, element_qualname
        )

    def _replace_element_by_class(self, new_element_cls: type) -> None:
        aggregate_record = self._get_element_by_class(
            (DomainObjects.AGGREGATE, DomainObjects.ENTITY), new_element_cls
        )

        self._domain_registry._elements[aggregate_record.class_type][
            aggregate_record.qualname
        ].cls = new_element_cls

    def _check_for_unresolved_references(self) -> None:
        """Raise a ``ConfigurationError`` if any string references remain unresolved."""
        self._validator.check_unresolved_references()

    def _add_parent_references(self) -> None:
        """Add the parent ``Reference`` to each concrete entity that needs one.

        An entity needs none when it declares a ``Reference`` to its resolved
        ``part_of`` class, or a field under the parent's name.
        """
        for record in self.registry.entities.values():
            if not record.cls.meta_.abstract:
                _ensure_part_of_reference(record.cls)
                _bind_reference_shadows(record.cls)

    def _validate_domain(self) -> None:
        self._validator.validate()

    def _assign_aggregate_clusters(self) -> None:
        self._resolver.assign_aggregate_clusters()

    def _set_aggregate_cluster_options(self) -> None:
        """Propagate aggregate-level options to child entities."""
        self._resolver.set_aggregate_cluster_options()

    def _set_and_record_event_and_command_type(self) -> None:
        self._type_manager.set_and_record_types()

    def _build_upcaster_chains(self) -> None:
        self._type_manager.build_upcaster_chains()

    def register_external_event(
        self, event_cls: type[BaseEvent], type_string: str
    ) -> None:
        """Register an external event with the domain.

        Maps an external event type string to an event class without
        adding it to the domain registry. Every live domain that holds or maps
        the class uses one type string for it.

        Raises:
            IncorrectUsageError: When ``event_cls`` is no event. Also when
                this domain mapped ``event_cls`` under another type string, or
                holds it and gives it another type string at ``init()``. The
                message names the domain and both strings. Also when a live
                domain that holds ``event_cls`` set another type string at its
                ``init()``, or another live domain mapped it under another type
                string. The message names both domains. Also when this domain
                mapped another class under ``type_string``, or when
                ``type_string`` is any version of the type string of an event or
                command it holds, or of a fact event or transition event it
                generates. The message names the domain, the string and both
                classes. In each case
                ``__type__`` keeps its value, and a closed domain stays closed.
        """
        self._type_manager.register_external_event(event_cls, type_string)

    def _setup_command_handlers(self) -> None:
        self._handler_configurator.setup_command_handlers()

    def _setup_event_handlers(self) -> None:
        self._handler_configurator.setup_event_handlers()

    def _setup_projectors(self) -> None:
        self._handler_configurator.setup_projectors()

    def _setup_process_managers(self) -> None:
        self._handler_configurator.setup_process_managers()

    def _set_query_type(self) -> None:
        """Set ``__type__`` on registered queries so HandlerMixin._handle() can route them."""
        self._handler_configurator.set_query_type()

    def _setup_query_handlers(self) -> None:
        self._handler_configurator.setup_query_handlers()

    def _generate_fact_event_classes(self) -> None:
        self._type_manager.generate_fact_event_classes()

    def to_ir(self) -> dict[str, Any]:
        """Return the Intermediate Representation (IR) of this domain.

        Call ``init()`` first.
        """
        return IRBuilder(self).build()

    # An ``@overload`` stub's ``...`` body is for type checkers and never runs,
    # so the stubs that coverage would report as missed carry ``pragma: no cover``.
    @overload
    def aggregate(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def aggregate(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def aggregate(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an aggregate, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.AGGREGATE,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def application_service(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def application_service(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def application_service(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an application service, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.APPLICATION_SERVICE,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def command(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def command(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def command(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a command, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.COMMAND,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def command_handler(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def command_handler(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def command_handler(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a command handler, with ``kwargs`` as options."""
        return self._domain_element(DomainObjects.COMMAND_HANDLER, _cls=_cls, **kwargs)

    @overload
    def event(self, _cls: type[_T], **kwargs: Any) -> type[_T]: ...  # pragma: no cover
    @overload
    def event(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def event(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an event, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.EVENT,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def event_handler(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def event_handler(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def event_handler(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an event handler, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.EVENT_HANDLER,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def domain_service(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def domain_service(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def domain_service(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a domain service, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.DOMAIN_SERVICE,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def entity(self, _cls: type[_T], **kwargs: Any) -> type[_T]: ...  # pragma: no cover
    @overload
    def entity(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def entity(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an entity, with ``kwargs`` as options."""
        return self._domain_element(DomainObjects.ENTITY, _cls=_cls, **kwargs)

    @overload
    def database_model(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def database_model(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def database_model(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a database model, with ``kwargs`` as options."""
        return self._domain_element(DomainObjects.DATABASE_MODEL, _cls=_cls, **kwargs)

    @overload
    def repository(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def repository(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def repository(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a repository, with ``kwargs`` as options."""
        return self._domain_element(DomainObjects.REPOSITORY, _cls=_cls, **kwargs)

    @overload
    def subscriber(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def subscriber(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def subscriber(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a subscriber, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.SUBSCRIBER,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def value_object(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def value_object(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def value_object(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a value object, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.VALUE_OBJECT,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def projection(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def projection(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def projection(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a projection, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.PROJECTION,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def projector(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def projector(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def projector(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a projector, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.PROJECTOR,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def query(self, _cls: type[_T], **kwargs: Any) -> type[_T]: ...  # pragma: no cover
    @overload
    def query(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def query(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a query, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.QUERY,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def query_handler(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def query_handler(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def query_handler(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a query handler, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.QUERY_HANDLER,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def process_manager(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def process_manager(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...
    @dataclass_transform(
        field_specifiers=(
            Auto,
            Boolean,
            Date,
            DateTime,
            DictField,
            Float,
            HasMany,
            HasOne,
            Identifier,
            Integer,
            ListField,
            Reference,
            Status,
            String,
            Text,
            ValueObject,
            field,
        )
    )
    def process_manager(
        self, _cls: type[_T] | None = None, **kwargs: Any
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as a process manager, with ``kwargs`` as options."""
        return self._domain_element(
            DomainObjects.PROCESS_MANAGER,
            _cls=_cls,
            **kwargs,
        )

    @overload
    def upcaster(
        self, _cls: type[_T], **kwargs: Any
    ) -> type[_T]: ...  # pragma: no cover
    @overload
    def upcaster(
        self, _cls: None = ..., **kwargs: Any
    ) -> Callable[[type[_T]], type[_T]]: ...  # pragma: no cover
    def upcaster(
        self,
        _cls: type[_T] | None = None,
        **kwargs: Any,
    ) -> type[_T] | Callable[[type[_T]], type[_T]]:
        """Register the class as an event upcaster.

        An upcaster turns a raw event payload of an old schema version into a
        newer one. Protean applies it lazily, during deserialization, so
        ``@apply`` handlers and event handlers always see the current schema.

        Args:
            **kwargs: Upcaster options.

                - ``event_type``: event class the upcaster targets, at its current
                  version.
                - ``from_version``: source version number, such as ``1``.
                - ``to_version``: target version number, such as ``2``.

        Example::

            @domain.upcaster(event_type=OrderPlaced, from_version=1, to_version=2)
            class UpcastOrderPlacedV1ToV2(BaseUpcaster):
                def upcast(self, data: dict) -> dict:
                    data["currency"] = "USD"
                    return data
        """
        return self._domain_element(
            DomainObjects.UPCASTER,
            _cls=_cls,
            **kwargs,
        )

    def register_event_enricher(self, fn: Callable[..., Any]) -> None:
        """Register a callable that adds metadata to every event.

        `raise_` calls the enricher with ``(event, aggregate)``. The enricher
        returns a ``dict[str, Any]``, which is merged into ``metadata.extensions``.

        Enrichers run in registration order, and a later enricher can overwrite
        a key an earlier one set. An exception from an enricher propagates, and
        the event is not appended. A value in the dict that JSON cannot hold,
        such as a ``datetime``, makes ``raise_`` raise ``ValidationError`` keyed
        on ``extensions``.

        Args:
            fn: Callable with signature ``(event, aggregate) -> dict[str, Any]``.

        Example::

            def add_user_context(event, aggregate):
                return {"user_id": get_current_user_id()}

            domain.register_event_enricher(add_user_context)
        """
        if not callable(fn):
            raise IncorrectUsageError(
                "Event enricher must be callable",
                code=DiagnosticCode.USAGE_ENRICHER_NOT_CALLABLE,
                location="Domain.register_event_enricher",
            )
        self._event_enrichers.append(fn)

    @property
    def event_enricher(self) -> Callable[..., Any]:
        """Decorator form of `register_event_enricher`.

        Example::

            @domain.event_enricher
            def add_tenant(event, aggregate):
                return {"tenant_id": get_current_tenant_id()}
        """

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register_event_enricher(fn)
            return fn

        return decorator

    def register_command_enricher(self, fn: Callable[..., Any]) -> None:
        """Register a callable that adds metadata to every command.

        `process` calls the enricher with ``(command,)``. The enricher returns a
        ``dict[str, Any]``, which is merged into ``metadata.extensions``.

        Enrichers run in registration order, and a later enricher can overwrite
        a key an earlier one set. An exception from an enricher propagates, and
        the command is not processed. A value in the dict that JSON cannot
        hold, such as a ``datetime``, makes ``process`` raise
        ``ValidationError`` keyed on ``extensions``.

        Args:
            fn: Callable with signature ``(command,) -> dict[str, Any]``.

        Example::

            def add_request_context(command):
                return {"request_id": get_request_id()}

            domain.register_command_enricher(add_request_context)
        """
        if not callable(fn):
            raise IncorrectUsageError(
                "Command enricher must be callable",
                code=DiagnosticCode.USAGE_ENRICHER_NOT_CALLABLE,
                location="Domain.register_command_enricher",
            )
        self._command_enrichers.append(fn)

    @property
    def command_enricher(self) -> Callable[..., Any]:
        """Decorator form of `register_command_enricher`.

        Example::

            @domain.command_enricher
            def add_request_id(command):
                return {"request_id": get_request_id()}
        """

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register_command_enricher(fn)
            return fn

        return decorator

    def register_aggregate_enricher(self, fn: Callable[..., Any]) -> None:
        """Register a callable that sets fields on an aggregate just before a save.

        The enricher receives the aggregate and changes it in place. Its return
        value is ignored. It runs inside the domain context, so it can read the
        acting user from ``g``. It runs on every create and update through a
        repository. It also runs for each row that ``query.update()`` saves. It
        does not run for event-sourced aggregates, for a save that passes
        ``apply_hooks=False``, or for the framework's internal aggregates
        (outbox rows and processed-message records).

        Enrichers run in registration order. If one raises, the exception
        propagates and the save is aborted. On an update, the version is
        rolled back.

        Use it only for lifecycle and audit fields such as ``updated_by`` and
        ``created_by``. Enforce invariants and raise events in the aggregate's
        own methods.

        Args:
            fn: Callable with signature ``(aggregate) -> None``.

        Example::

            @domain.aggregate_enricher
            def stamp_audit(aggregate):
                user = g.get("current_user")
                aggregate.updated_by = user
                if aggregate.created_by is None:
                    aggregate.created_by = user
        """
        if not callable(fn):
            raise IncorrectUsageError(
                "Aggregate enricher must be callable",
                code=DiagnosticCode.USAGE_ENRICHER_NOT_CALLABLE,
                location="Domain.register_aggregate_enricher",
            )
        self._aggregate_enrichers.append(fn)

    @property
    def aggregate_enricher(self) -> Callable[..., Any]:
        """Decorator form of `register_aggregate_enricher`.

        Example::

            @domain.aggregate_enricher
            def stamp_updated_at(aggregate):
                aggregate.updated_at = datetime.now(UTC)
        """

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register_aggregate_enricher(fn)
            return fn

        return decorator

    def _enrich_command(
        self,
        command: BaseCommand,
        asynchronous: bool,
        idempotency_key: str | None = None,
        priority: int = 0,
        correlation_id: str | None = None,
    ) -> BaseCommand:
        return self._command_processor.enrich(
            command,
            asynchronous,
            idempotency_key=idempotency_key,
            priority=priority,
            correlation_id=correlation_id,
        )

    def process(
        self,
        command: Any,
        asynchronous: bool | None = None,
        idempotency_key: str | None = None,
        raise_on_duplicate: bool = False,
        priority: int | None = None,
        correlation_id: str | None = None,
        deadline: datetime | None = None,
        timeout: timedelta | None = None,
    ) -> Any | None:
        """Store a command in the event store and handle it now or later.

        The command is handled synchronously when ``asynchronous`` is ``False``
        or when the ``command_processing`` config is ``"sync"``. Otherwise the
        engine handles it later. When the engine reads the command from the
        broker, the command also goes through the outbox. Its row is saved with
        the active unit of work, so a rollback means it is never handled.

        With ``command_processing`` set to ``"sync"``, Protean defers an
        asynchronous command that a caller processes inside an active unit of
        work. A handler, a ``@use_case`` method, a ``with UnitOfWork():`` block
        and an explicit ``UnitOfWork.start()`` each run in a unit of work.
        Protean stores a deferred command at once. It handles the command in a
        unit of work of its own, after the caller's unit of work commits. When
        the deferred command fails, the caller's commit raises
        ``TransactionError``. A deadline that passed before the commit is one
        such failure. When the caller rolls back, the command never runs. The
        memory and Message DB stores write outside the unit of work, and so
        does a SQL store on its own database. With those stores, the command
        stays stored and unhandled. A SQL store that shares the ``default``
        database writes inside the unit of work. The rollback then discards the
        command too.

        Args:
            command: Instance of a ``@domain.command``-decorated class.
            asynchronous: Whether to handle the command later. Defaults to the
                ``command_processing`` config.
            idempotency_key: Key for deduplicating submissions. When the
                idempotency store already holds a success for this key, the
                cached result is returned and the command is not stored again.
            raise_on_duplicate: Raise ``DuplicateCommandError`` on a duplicate
                key. When ``False``, the cached result is returned.
            priority: Processing priority for the events this command produces.
                Defaults to the current ``processing_priority()`` context.
            correlation_id: Correlation ID carried by every command and event
                in the causal chain. A new one is generated when omitted.
            deadline: Absolute time after which the command must not run.
                Passed on to downstream commands in the same causal chain.
            timeout: Relative deadline, converted to ``now + timeout`` on
                submission.

        Returns:
            The command handler's return value when the command is handled
            synchronously. ``None`` when the command is deferred, and for a
            repeat of a deferred command's idempotency key in the same unit of
            work. Otherwise, the command's position in the event store, or
            ``None`` when the store holds the command until the active unit
            of work commits.

        Raises:
            DuplicateCommandError: If ``raise_on_duplicate`` is ``True`` and the
                idempotency key was already processed.
            CommandExpiredError: If the deadline has passed when a synchronous
                handler is about to run.
            ValidationError: If the command goes through the outbox and its
                ``sequential_by`` value cannot name a partition. Nothing is
                stored.
            TransactionError: If the command goes through the outbox, no unit
                of work is active, and its outbox row cannot be saved. The
                command is then stored and never handled. After the commit of
                another domain's unit of work, this failure is only logged, as
                ``uow.queued_commands_lost``.
        """
        return self._command_processor.process(
            command,
            asynchronous=asynchronous,
            idempotency_key=idempotency_key,
            raise_on_duplicate=raise_on_duplicate,
            priority=priority,
            correlation_id=correlation_id,
            deadline=deadline,
            timeout=timeout,
        )

    def command_handler_for(self, command: Any) -> type[BaseCommandHandler] | None:
        """Return the handler class registered for ``command``, or ``None``."""
        return self._command_processor.handler_for(command)

    def handlers_for(self, event: Any) -> set[Any]:
        """Return the event handlers registered for ``event``."""
        return self._router.handlers_for(event)

    def projectors_for(self, projection_cls: type[BaseProjection]) -> set[Any]:
        """Return the projectors registered for ``projection_cls``."""
        return self._router.projectors_for(projection_cls)

    def repository_for(self, element_cls: Any) -> BaseRepository:
        """Return the repository for ``element_cls``.

        An event-sourced aggregate gets an event-sourced repository. A
        cache-backed projection has no repository. Use ``cache_for()`` to write
        it and ``view_for()`` to read it.
        """
        if isinstance(element_cls, str):
            raise IncorrectUsageError(
                f"Element {element_cls} is not registered in domain {self.name}",
                code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
                location="Domain.repository_for",
            )

        repository: BaseRepository
        if (
            element_cls.element_type == DomainObjects.AGGREGATE
            and element_cls.meta_.is_event_sourced
        ):
            # An event-sourced repository is not a ``BaseRepository`` subclass.
            # Callers use it through the same ``add``, ``get`` and ``find_by``
            # methods, so the cast keeps the declared return type.
            repository = cast(
                BaseRepository, self._event_sourced_repository_for(element_cls)
            )
        else:
            # Without this check, the provider lookup below fails with
            # ``No provider configured with name 'None'``. The caller would then
            # look for a fault in the projection's configuration, which has none.
            if (
                getattr(element_cls, "element_type", None) == DomainObjects.PROJECTION
                and getattr(element_cls.meta_, "cache", None) is not None
            ):
                raise IncorrectUsageError(
                    f"`{element_cls.__name__}` is cache-backed "
                    f"(cache={element_cls.meta_.cache!r}), so it has no "
                    f"repository. Use `domain.cache_for({element_cls.__name__})` "
                    f"to write and `domain.view_for({element_cls.__name__})` to "
                    f"read. `repository_for()` is for provider-backed elements.",
                    code=DiagnosticCode.USAGE_CACHE_BACKED_NO_REPOSITORY,
                    location="Domain.repository_for",
                )

            repository = self.databases.repository_for(element_cls)
        return repository

    def _event_sourced_repository_for(
        self, aggregate_cls: Any
    ) -> BaseEventSourcedRepository:
        """Return an event-sourced repository instance for the aggregate.

        The instance is of the ``BaseEventSourcedRepository`` subclass
        registered for the aggregate. When several are registered, it is the
        one registered last, and registering a class again does not change
        its place. A subclass registered with a string ``part_of`` is found
        only after ``domain.init()`` resolves the string. When none is found,
        a subclass is generated.
        """
        registered = [
            record.cls
            for record in self.registry.event_sourced_repositories.values()
            if record.cls.meta_.part_of is aggregate_cls
        ]
        if registered:
            return cast(BaseEventSourcedRepository, registered[-1](self))

        repository_cls: type[BaseEventSourcedRepository] = type(
            aggregate_cls.__name__ + "Repository",
            (BaseEventSourcedRepository,),
            {FRAMEWORK_BUILT: True},
        )
        repository_cls = event_sourced_repository_factory(
            repository_cls, self, part_of=aggregate_cls
        )
        return repository_cls(self)

    @overload
    def view_for(
        self, projection_cls: type[_ProjectionT]
    ) -> ReadView[_ProjectionT]: ...  # pragma: no cover
    # A checker without the Protean plugin sees a decorated projection as a
    # plain class, which the bound above rejects.
    @overload
    def view_for(self, projection_cls: type) -> ReadView[Any]: ...  # pragma: no cover
    def view_for(self, projection_cls: type) -> ReadView[Any]:
        """Return a read-only `ReadView` for querying a projection.

        Works with both database-backed and cache-backed projections.

        Args:
            projection_cls: A registered projection class.

        Returns:
            A ``ReadView`` bound to the projection's data store.

        Example::

            view = domain.view_for(OrderSummary)
            order = view.get("order-123")
            results = view.query.filter(status="shipped").all()
        """
        if isinstance(projection_cls, str):
            raise IncorrectUsageError(
                f"Element {projection_cls} is not registered in domain {self.name}",
                code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
                location="Domain.view_for",
            )

        # Registration adds the ``element_type`` class variable, which a plain
        # ``type`` does not declare.
        projection: Any = projection_cls
        if projection.element_type != DomainObjects.PROJECTION:
            raise IncorrectUsageError(
                f"`view_for` is only available for projections. "
                f"Received {projection.__name__} "
                f"({projection.element_type}).",
                code=DiagnosticCode.USAGE_NOT_A_PROJECTION,
                location="Domain.view_for",
            )

        return ReadView(self, projection_cls)

    # The ``...`` bodies of the overload stubs never run, so coverage reports
    # them as partial branches. ``codecov.yml`` excludes such lines with
    # ``pragma: no cover``.
    @overload
    def dispatch(
        self, query: BaseQuery[_QueryResult]
    ) -> _QueryResult: ...  # pragma: no cover
    @overload
    def dispatch(self, query: Any) -> Any: ...  # pragma: no cover
    def dispatch(self, query: Any) -> Any:
        """Dispatch a query to its registered query handler and return the result.

        A query that declares its result type as ``BaseQuery[Result]`` resolves
        to ``Result`` at the call site. Anything else resolves to ``Any``. That
        covers a bare ``BaseQuery`` subclass, which means ``BaseQuery[Any]``. It
        also covers a decorator-only query such as
        ``@domain.query(...) class GetOrders:``. The decorator returns the class
        unchanged, so a type checker sees a plain class. All of them dispatch
        the same way at run time. A missing or unregistered handler raises
        ``IncorrectUsageError`` at run time. The static return type does not
        show that error.
        """
        return self._query_processor.dispatch(query)

    def _query_handler_for(self, query: Any) -> type | None:
        return self._query_processor.handler_for(query)

    def cache_for(self, projection_cls: type[BaseProjection]) -> "Cache":
        """Return the cache that stores the cache-backed ``projection_cls``."""
        return self.caches.cache_for(projection_cls)

    def connection_for(self, projection_cls: type) -> Any:
        """Return the raw database or cache connection for a projection.

        Use it to run queries specific to the backing store. For a
        database-backed projection it returns the provider's connection, such
        as a SQLAlchemy session, an Elasticsearch client, or a
        ``MemorySession``. For a cache-backed projection it returns the cache
        client, such as a ``redis.Redis`` instance or a plain ``dict``.

        Args:
            projection_cls: A registered projection class.

        Raises:
            ConfigurationError: The projection's database or cache is not
                configured.
            IncorrectUsageError: ``projection_cls`` is a string or a
                non-projection element.

        Example::

            conn = domain.connection_for(OrderSummary)
        """
        if isinstance(projection_cls, str):
            raise IncorrectUsageError(
                f"Element {projection_cls} is not registered in domain {self.name}",
                code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
                location="Domain.connection_for",
            )

        # Registration adds ``element_type`` and ``meta_``, which the plain
        # ``type`` annotation does not show.
        projection: Any = projection_cls
        if projection.element_type != DomainObjects.PROJECTION:
            raise IncorrectUsageError(
                f"`connection_for` is only available for projections. "
                f"Received {projection.__name__} "
                f"({projection.element_type}).",
                code=DiagnosticCode.USAGE_NOT_A_PROJECTION,
                location="Domain.connection_for",
            )

        if projection.meta_.cache:
            return self.caches.get_connection(projection.meta_.cache)
        else:
            return self.databases.get_connection(projection.meta_.database)

    def _require_event_store(self) -> EventStore:
        """Return the `EventStore` service once its adapter is built.

        Raises:
            ConfigurationError: Before ``domain.init()`` builds the adapter,
                with the code ``CONFIG_EVENT_STORE_NOT_INITIALIZED``.
        """
        if self.event_store._adapter is None:
            raise ConfigurationError(
                "Event store is not initialized. Call `domain.init()` first.",
                code=DiagnosticCode.CONFIG_EVENT_STORE_NOT_INITIALIZED,
                location="Domain._require_event_store",
            )
        return self.event_store

    def create_snapshot(self, aggregate_cls: type, identifier: str) -> bool:
        """Create a snapshot of one instance of an event-sourced aggregate.

        Call it after ``domain.init()`` and inside ``domain.domain_context()``.

        Returns:
            True if a snapshot was created.

        Raises:
            ObjectNotFoundError: If the aggregate instance does not exist, or
                ``protean eventstore prune`` has trimmed its stream.
            ValidationError: If the identifier field holds a ``UUID`` and
                ``identifier`` is not a UUID, or the rebuilt aggregate fails a
                field check or a ``post`` invariant.
        """
        if (
            fqn(aggregate_cls)
            not in self.registry._elements[DomainObjects.AGGREGATE.value]
        ):
            raise IncorrectUsageError(
                f"`{aggregate_cls.__name__}` is not registered in domain {self.name}",
                code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
                location="Domain.create_snapshot",
            )

        created: bool = self._require_event_store().create_snapshot(
            aggregate_cls, identifier
        )
        return created

    def create_snapshots(self, aggregate_cls: type) -> int:
        """Create a snapshot of every instance of an event-sourced aggregate.

        Call it after ``domain.init()`` and inside ``domain.domain_context()``.

        Returns:
            Number of snapshots created. A stream that ``protean eventstore
            prune`` has trimmed keeps its snapshot and is not counted. Nor is a
            stream whose rebuilt aggregate fails a field check or a ``post``
            invariant.
        """
        if (
            fqn(aggregate_cls)
            not in self.registry._elements[DomainObjects.AGGREGATE.value]
        ):
            raise IncorrectUsageError(
                f"`{aggregate_cls.__name__}` is not registered in domain {self.name}",
                code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
                location="Domain.create_snapshots",
            )

        count: int = self._require_event_store().create_snapshots(aggregate_cls)
        return count

    def create_all_snapshots(self) -> dict[str, int]:
        """Create snapshots for every event-sourced aggregate in the domain.

        Call it after ``domain.init()`` and inside ``domain.domain_context()``.

        Returns:
            Number of snapshots created, keyed by aggregate class name. A
            stream that ``protean eventstore prune`` has trimmed keeps its
            snapshot and is not counted. Nor is a stream whose rebuilt aggregate
            fails a field check or a ``post`` invariant.
        """
        results: dict[str, int] = {}
        for record in self.registry._elements[DomainObjects.AGGREGATE.value].values():
            if record.cls.meta_.is_event_sourced and not record.internal:
                count = self._require_event_store().create_snapshots(record.cls)
                results[record.cls.__name__] = count

        return results

    def correlation_trace(self, correlation_id: str) -> list["CausationNode"]:
        """Return the messages in a correlation chain, in causal order.

        The list is in depth-first order. Each message appears before the
        messages it caused. Call it after ``domain.init()`` and inside
        ``domain.domain_context()``.

        Returns:
            [`CausationNode`][protean.infra.causation.CausationNode] objects, or
            an empty list when no messages are found.

        Example::

            chain = domain.correlation_trace(correlation_id)
            for node in chain:
                print(f"{node.kind}: {node.message_type}")
        """
        root = self._require_event_store().build_causation_tree(correlation_id)
        if root is None:
            return []

        result: list[CausationNode] = []

        def _walk(node: CausationNode) -> None:
            result.append(node)
            for child in node.children:
                _walk(child)

        _walk(root)
        return result

    def rebuild_projection(
        self, projection_cls: type, batch_size: int = 500
    ) -> "RebuildResult":
        """Rebuild a projection by replaying events through its projectors.

        Truncates the projection's data, then replays every event in the event
        store through each projector that targets the projection. Replay applies
        upcasters. Call it after ``domain.init()`` and inside
        ``domain.domain_context()``.

        Args:
            projection_cls: Projection class to rebuild.
            batch_size: Number of events read from the event store per batch.

        Returns:
            The counts and any errors of the rebuild.
        """
        return rebuild_projection(self, projection_cls, batch_size)

    def rebuild_all_projections(
        self, batch_size: int = 500
    ) -> dict[str, "RebuildResult"]:
        """Rebuild every projection registered in the domain.

        Call it after ``domain.init()`` and inside ``domain.domain_context()``.

        Args:
            batch_size: Number of events read from the event store per batch.

        Returns:
            The result of each rebuild, keyed by projection class name.
        """
        return rebuild_all_projections(self, batch_size)

    def make_shell_context(self) -> dict[str, Any]:
        """Return the shell variables: the domain, and each element class by name."""
        values: dict[str, Any] = {"domain": self}

        for element_type in DomainObjects:
            values.update(
                {
                    v.name: v.cls
                    for _, v in self._domain_registry._elements[
                        element_type.value
                    ].items()
                }
            )

        return values

    def _initialize_outbox(self) -> None:
        self._infrastructure.initialize_outbox()

    def _get_outbox_repo(self, provider_name: str) -> "OutboxRepository":
        # The infrastructure types the repository as ``BaseRepository``. The
        # cast lets callers reach ``OutboxRepository`` methods such as
        # ``count_by_status``.
        return cast(
            "OutboxRepository", self._infrastructure.get_outbox_repo(provider_name)
        )

    def _initialize_processed_messages(self) -> None:
        self._infrastructure.initialize_processed_messages()

    def _get_processed_message_repo(self, provider_name: str) -> BaseRepository:
        return self._infrastructure.get_processed_message_repo(provider_name)

    def setup_database(self) -> None:
        """Create the tables of aggregates, entities, projections and the outbox."""
        self._infrastructure.setup_database()

    def truncate_database(self) -> None:
        """Delete all rows from every table without dropping the tables."""
        self._infrastructure.truncate_database()

    def drop_database(self) -> None:
        """Drop the domain's tables in every managed database."""
        self._infrastructure.drop_database()

    def configure_logging(self, **kwargs: Any) -> None:
        """Set up structured logging with correlation context on every record.

        Calls `protean.utils.logging.configure_logging`. Standard library and
        structlog records alike then carry ``correlation_id`` and
        ``causation_id`` from the active domain context.

        Each setting comes from the first of these that sets it:

        1. Keyword arguments to this method.
        2. The ``PROTEAN_LOG_LEVEL`` environment variable, for the level only.
        3. The ``[logging]`` section of ``domain.toml``.
        4. Defaults based on the environment.

        ``[logging.per_logger]`` sets the level of individual loggers.

        Args:
            **kwargs: Forwarded to `protean.utils.logging.configure_logging`
                (``level``, ``format``, ``log_dir``, etc.). Explicit values
                override anything in ``domain.toml``.

        Example::

            domain.configure_logging()
            domain.configure_logging(level="DEBUG", format="json")
        """
        logging_config = self.config.get("logging", {})
        telemetry_enabled = bool(self.config.get("telemetry", {}).get("enabled"))
        config_kwargs = _logging_kwargs_from_config(logging_config)

        config_kwargs.update(kwargs)

        # The correlation and OTel processors run before the caller's
        # processors. Redaction, routing and enrichment then see the fields
        # those processors add. With telemetry off, Protean leaves the OTel
        # processor out, so no log call runs a no-op processor.
        extra_processors = config_kwargs.pop("extra_processors", None)
        extra: list[Any] = [protean_correlation_processor]
        if telemetry_enabled:
            extra.append(protean_otel_processor)
        extra.extend(list(extra_processors or []))

        # Sampling reads the event dict before redaction. ``status`` and
        # ``message_type`` are then still readable. ``configure_logging``
        # appends redaction later. Redaction masks the events that sampling
        # keeps.
        sampling_kwargs = _tail_sampling_kwargs(logging_config)
        if sampling_kwargs:
            extra.append(TailSamplingProcessor(**sampling_kwargs))

        configure_logging(extra_processors=extra, **config_kwargs)

        # A logger's filters skip records that propagate from child loggers.
        # The filter goes on each root handler too, for those records. A
        # repeated call adds no duplicate.
        _install_root_filter(ProteanCorrelationFilter())
        if telemetry_enabled:
            _install_root_filter(OTelTraceContextFilter())
        # The context filters are appended after any redaction filter already
        # installed. They write IDs that redaction may need to mask. Redaction
        # goes back to the end, on the root logger and on each root handler.
        _move_redaction_filter_last()

        # The access loggers are stdlib loggers, so their wide events need a
        # sampling filter of their own. Python skips a parent logger's filters
        # for a child's records, so ``protean.access.http`` gets its own copy.
        # Without it, HTTP wide events would reach the handlers unsampled.
        #
        # Logging configuration is process-wide. ``configure_logging`` rebuilt the
        # structlog chain from this call's settings, so the filters are rebuilt
        # from them too.
        for logger in (access_logger, http_access_logger):
            _replace_sampling_filters(logger, sampling_kwargs)


# The helpers below are module functions, because a subclass of ``Domain``
# could override a private method.

# Element types whose string ``part_of`` is recorded for later resolution.
# The resolver resolves it against the kinds ``PART_OF_KINDS`` allows.
_STRING_PART_OF_TYPES = (
    DomainObjects.APPLICATION_SERVICE,
    DomainObjects.ENTITY,
    DomainObjects.EVENT,
    DomainObjects.EVENT_HANDLER,
    DomainObjects.COMMAND,
    DomainObjects.COMMAND_HANDLER,
    DomainObjects.DATABASE_MODEL,
    DomainObjects.REPOSITORY,
    DomainObjects.EVENT_SOURCED_REPOSITORY,
    DomainObjects.VALUE_OBJECT,
)


@dataclass
class _Holding:
    """How a domain registered a class, and the class's values before that."""

    element_type: DomainObjects
    internal: bool
    auto_generated: bool
    opts: dict[str, Any]
    # ``None`` for a class the framework builds, which needs no restore.
    snapshot: ClassSnapshot | None


# The live domains that registered each shared value object, in order. A
# domain that closes hands the class to the next one.
_shared_holders: "weakref.WeakKeyDictionary[type, list[Domain]]" = (
    weakref.WeakKeyDictionary()
)


def _record_pending_field_resolutions(
    pending: defaultdict[str, list[Any]], new_cls: Any
) -> None:
    """Record each string class reference in ``new_cls``'s fields in ``pending``.

    ``pending`` is keyed by class name. ``domain.init()`` resolves its entries.
    """
    for field_obj in declared_fields(new_cls).values():
        if isinstance(field_obj, (HasOne, HasMany, Reference)) and isinstance(
            field_obj.to_cls, str
        ):
            pending[field_obj.to_cls].append(("Association", (field_obj, new_cls)))

        if isinstance(field_obj, ValueObject) and isinstance(
            field_obj.value_object_cls, str
        ):
            pending[field_obj.value_object_cls].append(
                ("ValueObject", (field_obj, new_cls))
            )

        if (
            isinstance(field_obj, ValueObjectList)
            and isinstance(field_obj.content_type, ValueObject)
            and isinstance(field_obj.content_type.value_object_cls, str)
        ):
            pending[field_obj.content_type.value_object_cls].append(
                ("ValueObject", (field_obj.content_type, new_cls))
            )

    # A ``Dict`` or ``List`` whose values are a ``ValueObject`` appears only in
    # the ``FieldSpec`` metadata.
    field_meta = getattr(new_cls, "__protean_field_meta__", {})
    for field_name, spec in field_meta.items():
        ct = getattr(spec, "content_type", None)
        if isinstance(ct, ValueObject) and isinstance(ct.value_object_cls, str):
            # The inner descriptor has no field name, so the entry carries it.
            pending[ct.value_object_cls].append(
                ("ContainerValueObject", (ct, new_cls, field_name))
            )


def _pending_owner(resolution_type: str, params: Any) -> Any:
    """Return the class whose field, option or annotation a pending entry stands for.

    Raises:
        NotSupportedError: ``resolution_type`` is not a known entry type.
    """
    match resolution_type:
        case (
            "Association"
            | "ValueObject"
            | "ContainerValueObject"
            | "ValueObjectName"
            | "ValueObjectAnnotation"
            | "ElementAnnotation"
        ):
            return params[1]
        case (
            "AggregateCls"
            | "ProjectionCls"
            | "QueryProjectionCls"
            | "QueryHandlerProjectionCls"
        ):
            return params
    raise NotSupportedError(f"Resolution Type {resolution_type} not supported")


def _forget_pending_resolutions(
    pending: defaultdict[str, list[Any]], owner_cls: type
) -> None:
    """Remove from ``pending`` every entry that stands for a field, option or annotation of ``owner_cls``.

    Raises:
        NotSupportedError: An entry has an unknown entry type.
    """
    for name in list(pending.keys()):
        kept = [
            entry for entry in pending[name] if _pending_owner(*entry) is not owner_cls
        ]
        if kept:
            pending[name] = kept
        else:
            del pending[name]


def _record_pending_meta_resolutions(
    pending: defaultdict[str, list[Any]],
    element_type: DomainObjects,
    new_cls: Any,
) -> None:
    """Record a string ``part_of`` or ``projector_for`` of ``new_cls``.

    ``pending`` holds it under the class name. ``domain.init()`` resolves its
    entries.
    """
    if element_type in _STRING_PART_OF_TYPES and isinstance(new_cls.meta_.part_of, str):
        pending[new_cls.meta_.part_of].append(("AggregateCls", (new_cls)))

    if element_type == DomainObjects.PROJECTOR and isinstance(
        new_cls.meta_.projector_for, str
    ):
        pending[new_cls.meta_.projector_for].append(("ProjectionCls", (new_cls)))

    if element_type == DomainObjects.QUERY and isinstance(new_cls.meta_.part_of, str):
        pending[new_cls.meta_.part_of].append(("QueryProjectionCls", (new_cls)))

    if element_type == DomainObjects.QUERY_HANDLER and isinstance(
        new_cls.meta_.part_of, str
    ):
        pending[new_cls.meta_.part_of].append(("QueryHandlerProjectionCls", (new_cls)))


class _ImportedFiles:
    """The resolved file of each module in ``sys.modules``."""

    def __init__(self) -> None:
        self._files: dict[Path | None, ModuleType] = {}
        self._names: set[str] = set()

    def holds(self, file: str) -> bool:
        """Return whether a module in ``sys.modules`` was loaded from ``file``."""
        return self._module(file) is not None

    def alias(self, file: str, name: str) -> None:
        """Add the module loaded from ``file`` to ``sys.modules`` as ``name`` too."""
        module = self._module(file)
        if module is not None and name not in sys.modules:
            sys.modules[name] = module

    def _module(self, file: str) -> "ModuleType | None":
        # Each module the traversal loads can import others, so the modules
        # added since the last call join the map.
        for name, module in list(sys.modules.items()):
            if name in self._names:
                continue
            self._names.add(name)
            module_file = folders.real_module_file(module)
            if module_file is not None:
                self._files.setdefault(module_file, module)
        return self._files.get(folders.real_file(file))


def _file_module_name(filename: str, module_name: str) -> str:
    if filename == "__init__.py":
        return module_name
    return module_name + "." + os.path.splitext(filename)[0]


def _load_domain_module(directory: str, filename: str, module_name: str) -> None:
    """Import ``filename`` from ``directory`` as a submodule of ``module_name``."""
    file_module_name = _file_module_name(filename, module_name)
    spec = importlib.util.spec_from_file_location(
        file_module_name, os.path.join(directory, filename)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    # A circular or relative import during execution would otherwise load the
    # module a second time.
    if module.__name__ not in sys.modules:
        sys.modules[module.__name__] = module
        spec.loader.exec_module(module)


def _logging_kwargs_from_config(logging_config: dict[str, Any]) -> dict[str, Any]:
    """Return the ``configure_logging`` keyword arguments set in ``[logging]``."""
    config_kwargs: dict[str, Any] = {}

    # ``PROTEAN_LOG_LEVEL`` overrides the config level.
    # ``Domain.configure_logging`` then applies its own kwargs over both.
    cfg_level = logging_config.get("level", "")
    if cfg_level and "PROTEAN_LOG_LEVEL" not in os.environ:
        config_kwargs["level"] = cfg_level

    # An empty string means "use the default".
    for key in ("format", "log_dir", "log_file_prefix"):
        val = logging_config.get(key, "")
        if val:
            config_kwargs[key] = val

    for key in ("max_bytes", "backup_count"):
        val = logging_config.get(key)
        if val is not None:
            config_kwargs[key] = int(val)

    per_logger = logging_config.get("per_logger")
    if per_logger:
        config_kwargs["per_logger"] = per_logger

    # An empty list still masks the default keys, so only None is left out. Any
    # other empty value, such as ``false``, counts as an empty list.
    redact = logging_config.get("redact")
    if redact is not None:
        config_kwargs["redact"] = list(redact or [])

    return config_kwargs


def _replace_sampling_filters(
    logger: logging.Logger, sampling_kwargs: dict[str, Any]
) -> None:
    """Replace every ``TailSamplingFilter`` on *logger* with one new filter.

    The new filter takes the position of the first one removed. When there was none,
    it goes before the first ``ProteanRedactionFilter``, or at the end of the list.
    Empty *sampling_kwargs* add no filter. The logger gets a new list, and the old
    list is left unchanged.
    """
    current = list(logger.filters)
    filters = [f for f in current if not isinstance(f, TailSamplingFilter)]
    if sampling_kwargs:
        # A filter after the sampling filter can change the fields that sampling
        # reads, such as ``message_type``, so the order has to hold.
        position = next(
            (
                i
                for filter_cls in (TailSamplingFilter, ProteanRedactionFilter)
                for i, f in enumerate(current)
                if isinstance(f, filter_cls)
            ),
            len(current),
        )
        filters.insert(position, TailSamplingFilter(**sampling_kwargs))
    # Bind a new list instead of mutating the old one, so a record being
    # filtered on another thread finishes its pass over the old list.
    logger.filters = filters


def _tail_sampling_kwargs(logging_config: dict[str, Any]) -> dict[str, Any]:
    sampling_config = logging_config.get("sampling", {}) or {}
    if not bool(sampling_config.get("enabled", False)):
        return {}
    return {
        "default_rate": sampling_config.get("default_rate", 0.05),
        "always_keep_errors": sampling_config.get("always_keep_errors", True),
        "always_keep_slow": sampling_config.get("always_keep_slow", True),
        "critical_streams": sampling_config.get("critical_streams", []),
    }
