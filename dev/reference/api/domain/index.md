# Domain

The central registry object. Create one per bounded context to register all domain elements, load configuration, and initialize and shut down infrastructure adapters.

See [Compose a Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md) for a practical guide.

`current_domain`, `current_uow` and `g` use Python's `contextvars`. Each OS thread starts with no domain context. A new asyncio task copies the context of the code that creates it, so a task created inside a Unit of Work sees the same `current_uow`. The context holds across an `await`.

The registry for a domain's elements and the access point to its adapters.

Create one `Domain` in your main module or in your package's `__init__.py`::

```
from protean import Domain
domain = Domain()
```

You can also set the root path explicitly::

```
domain = Domain(root_path="/path/to/domain")
```

The root path is the first of these that is set:

1. The `root_path` argument.
1. The `DOMAIN_ROOT_PATH` environment variable.
1. The folder of the file that created the domain.
1. The current working directory.

| PARAMETER           | DESCRIPTION                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------- |
| `root_path`         | The folder that holds the domain file. **TYPE:** \`str                                      |
| `name`              | The domain's name. Defaults to the calling module's name. **TYPE:** `str` **DEFAULT:** `''` |
| `config`            | Configuration values that override the defaults. **TYPE:** \`dict[str, Any]                 |
| `identity_function` | A function that generates identities for domain objects. **TYPE:** \`Callable[..., Any]     |

Source code in `src/protean/domain/__init__.py`

```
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
    self._database_models: dict[str, dict[str | None, type[DatabaseModel]]] = (
        defaultdict(dict)
    )
    self._constructed_models: dict[str, DatabaseModel] = {}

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
```

## has_outbox

```
has_outbox: bool
```

Whether the outbox is active.

`[outbox] enabled` decides. When it is not set, the outbox is active if `enable_outbox` is on or `server.default_subscription_type` is `"stream"`. Both of those switches are deprecated. `enable_outbox` is on for a string that spells true and for any other truthy value that is not a string.

| RAISES               | DESCRIPTION                                                                                                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError` | [outbox] is not a table, or enabled in it is not a boolean or an accepted spelling of one. Also when enabled is not set and enable_outbox is a string that spells no boolean. |

## camel_case_name

```
camel_case_name: str
```

The domain name in CamelCase, with only letters and digits.

Examples:

- `my_domain` -> `MyDomain`
- `my_domain_1` -> `MyDomain1`
- `my_domain_1_0` -> `MyDomain10`

## normalized_name

```
normalized_name: str
```

The domain name in lowercase, with underscores for spaces and punctuation.

CamelCase words are not separated.

Examples:

- `MyDomain` -> `mydomain`
- `My Domain` -> `my_domain`
- `My-Domain` -> `my_domain`
- `My Domain 1` -> `my_domain_1`
- `My Domain 1.0` -> `my_domain_1_0`

## event_enricher

```
event_enricher: Callable[..., Any]
```

Decorator form of `register_event_enricher`.

Example::

```
@domain.event_enricher
def add_tenant(event, aggregate):
    return {"tenant_id": get_current_tenant_id()}
```

## command_enricher

```
command_enricher: Callable[..., Any]
```

Decorator form of `register_command_enricher`.

Example::

```
@domain.command_enricher
def add_request_id(command):
    return {"request_id": get_request_id()}
```

## aggregate_enricher

```
aggregate_enricher: Callable[..., Any]
```

Decorator form of `register_aggregate_enricher`.

Example::

```
@domain.aggregate_enricher
def stamp_updated_at(aggregate):
    aggregate.updated_at = datetime.now(UTC)
```

## init

```
init(traverse: bool = True) -> None
```

Load the domain's elements, validate them, and initialize its adapters.

Before loading, `init` configures logging with `configure_logging()`. It skips this when the root logger already has handlers or when the `PROTEAN_NO_AUTO_LOGGING` environment variable is `1` or `true` in any case. A failure in this step does not stop `init`.

With `traverse` on, the domain claims its folder: the folder of the domain file and every subfolder, up to a subfolder that holds its own `domain.toml`, `.domain.toml` or `pyproject.toml`. The folder leaves out the folders that `protean.utils.folders.is_skipped` names, such as `__pycache__` and a virtual environment. `init` registers each concrete element class with no domain whose module lies in that folder. `close()` releases the claim. So does an `init` that raises while it imports the folder's modules, registers their classes or checks the classes it created.

When a module file in the folder was loaded again, `init` leaves out the classes of the earlier load and emits one `RuntimeWarning` that names their modules.

| PARAMETER  | DESCRIPTION                                                                                                                                                                                                                                                                                                                                 |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `traverse` | Import every module in the domain file's folder and its subfolders, so their elements register. With False, the domain claims no folder. A class then registers only through domain= or register(), when your code imports its module, so import subscribers and event handlers where the domain runs. **TYPE:** `bool` **DEFAULT:** `True` |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | When the folder overlaps the folder of another domain that has not closed, or when that domain holds a class in this folder. A class statement that the traversal runs raises it when the class gets another domain from domain=, a base class or a linked class. init raises it for an event with no part_of that no register_external_event() call mapped, and for an event the domain holds and mapped under a type string other than the one it sets. It also raises when a register_external_event() call on this domain gave another class any version of the type string of an event or command the domain holds or generates. After close(), init registers the domain's classes again, and raises when another live domain now holds one of them, or when another live domain mapped one of its events under another type string. It also raises when the domain, or a module in its folder that was not reloaded, still holds a class or a domain from an earlier load. |
| `ConfigurationError`  | When an imported module creates a concrete element class with no domain outside the domain's root folder. A value object with no part_of, a mapped external event, an abstract class and a parametrized generic are exempt. Also when an aggregate or entity names, as a class, an entity that a later entity of the same name replaced. Also when a handler uses a stream subscription and no setting turns the outbox on or off, or [outbox] enabled is False while the handler's messages are asynchronous. Also when the outbox is on and nothing reads it, and when the outbox or subscription settings are invalid, such as an unknown subscription profile.                                                                                                                                                                                                                                                                                                                |
| `PermissionError`     | When traverse is on and the process cannot list or search the domain's folder, or a subfolder that the traversal does not skip. The error names the folder whose permissions to correct, which can be a folder above the domain's folder. Also when a subfolder that nothing else marks as skipped holds a marker file, such as domain.toml, that is a link whose target the process cannot reach. The error names the link.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |

Source code in `src/protean/domain/__init__.py`

```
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
            ``domain=`` or ``register()``, when your code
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
            later entity of the same name replaced. Also when a handler
            uses a stream subscription and no setting turns the outbox on
            or off, or ``[outbox] enabled`` is ``False`` while the
            handler's messages are asynchronous. Also when the outbox is on
            and nothing reads it, and when the outbox or subscription
            settings are invalid, such as an unknown subscription profile.
        PermissionError: When ``traverse`` is on and the process cannot list
            or search the domain's folder, or a subfolder that the traversal
            does not skip. The error names the folder whose permissions to
            correct, which can be a folder above the domain's folder. Also
            when a subfolder that nothing else marks as skipped holds a
            marker file, such as ``domain.toml``, that is a link whose
            target the process cannot reach. The error names the link.
    """
    self._init(traverse)
```

## domain_context

```
domain_context(**kwargs: Any) -> DomainContext
```

Return a `DomainContext` for this domain.

A `with` block pushes the context, so `current_domain` points at this domain::

```
with domain.domain_context():
    init_db()
```

Source code in `src/protean/domain/__init__.py`

```
def domain_context(self, **kwargs: Any) -> DomainContext:
    """Return a ``DomainContext`` for this domain.

    A ``with`` block pushes the context, so ``current_domain`` points at
    this domain::

        with domain.domain_context():
            init_db()
    """
    return DomainContext(self, **kwargs)
```

## register

```
register(element_cls: type[_T]) -> type[_T]
```

Register an element with the class keywords of its class statement.

Returns `element_cls`.

A class belongs to one live domain at a time. A domain is live from its first registration until `close()`. A registration on a closed domain makes it live again and holds its classes again. A value object outside every folder with no `part_of` is the exception: every domain can register it. Registering a class again in the domain that holds it passes the one-live-domain check.

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                            |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NotSupportedError`   | When element_cls is no element class.                                                                                                                                                                                                                                                                                                                                                  |
| `IncorrectUsageError` | When element_cls is abstract, when its class statement already gave it a domain, or when another live domain holds it. The message names that domain. On a closed domain, it also raises when the domain registers its classes and mappings again and one of them is refused, such as a mapped event under a version of the type string of a held class. The domain then stays closed. |

Source code in `src/protean/domain/__init__.py`

```
def register(self, element_cls: type[_T]) -> type[_T]:
    """Register an element with the class keywords of its class statement.

    Returns ``element_cls``.

    A class belongs to one live domain at a time. A domain is live from
    its first registration until ``close()``. A registration on a closed
    domain makes it live again and holds its classes again. A value object
    outside every folder with no ``part_of`` is the exception: every domain
    can register it. Registering a class again in the domain that holds it passes the
    one-live-domain check.

    Raises:
        NotSupportedError: When ``element_cls`` is no element class.
        IncorrectUsageError: When ``element_cls`` is abstract, when its
            class statement already gave it a domain, or when another live
            domain holds it. The message names that domain. On a closed
            domain, it also raises when the domain registers its classes and
            mappings again and one of them is refused, such as a mapped event
            under a version of the type string of a held class. The domain
            then stays closed.
    """
    element_type = getattr(element_cls, "element_type", None)
    if element_type not in list(DomainObjects) or not issubclass(
        element_cls, OptionsMixin
    ):
        raise NotSupportedError(
            f"Element `{element_cls.__name__}` is not a valid element class",
            code=DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS,
            location="Domain.register",
        )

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

    return self._register_element(element_type, element_cls)
```

## close

```
close() -> None
```

Close the domain's adapter connections, and release its folder and classes.

Closes the adapters in reverse initialization order, so dependents close before their dependencies. A failure to close one adapter is logged, and the rest still close. A repeated call reaches the adapters again. Each registry guards against a double close, and the outcome then depends on the adapter.

Another domain can then claim the folder. A later `init()` of this domain claims it again, and raises when another domain claimed it in between.

Each class the domain registered gets back the attributes it had before its first registration, such as `meta_` and `_handlers`, and the state of each field. The class loses the fields it gained and the attributes registration added, such as `_deprecated_options_used`. A shared value object that another live domain also registered passes to that domain, and the last of them to close restores it. Another domain can then register the class. `__type__` stays while another live domain holds the class or maps it with `register_external_event()`, and the last of them to close removes it. The classes stay in this domain's registry, so a later `init()` registers them again.

Source code in `src/protean/domain/__init__.py`

```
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
```

## process

```
process(command: Any, asynchronous: bool | None = None, idempotency_key: str | None = None, raise_on_duplicate: bool = False, priority: int | None = None, correlation_id: str | None = None, deadline: datetime | None = None, timeout: timedelta | None = None) -> Any | None
```

Store a command in the event store and handle it now or later.

The command is handled synchronously when `asynchronous` is `False` or when the `command_processing` config is `"sync"`. Otherwise the engine handles it later. When the engine reads the command from the broker, the command also goes through the outbox. Its row is saved with the active unit of work, so a rollback means it is never handled.

With `command_processing` set to `"sync"`, Protean defers an asynchronous command that a caller processes inside an active unit of work. A handler, a `@use_case` method, a `with UnitOfWork():` block and an explicit `UnitOfWork.start()` each run in a unit of work. Protean stores a deferred command at once. It handles the command in a unit of work of its own, after the caller's unit of work commits. When the deferred command fails, the caller's commit raises `TransactionError`. A deadline that passed before the commit is one such failure. When the caller rolls back, the command never runs. The memory and Message DB stores write outside the unit of work, and so does a SQL store on its own database. With those stores, the command stays stored and unhandled. A SQL store that shares the `default` database writes inside the unit of work. The rollback then discards the command too.

| PARAMETER            | DESCRIPTION                                                                                                                                                                                                                                                                       |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `command`            | An instance of a Command subclass. **TYPE:** `Any`                                                                                                                                                                                                                                |
| `asynchronous`       | Whether to handle the command later. Defaults to the command_processing config. **TYPE:** \`bool                                                                                                                                                                                  |
| `idempotency_key`    | Key for deduplicating submissions. When the idempotency store already holds a success for this key, the cached result is returned and the command is not stored again. **TYPE:** \`str                                                                                            |
| `raise_on_duplicate` | Raise DuplicateCommandError on a duplicate key. When False, the cached result is returned. **TYPE:** `bool` **DEFAULT:** `False`                                                                                                                                                  |
| `priority`           | Processing priority for the events this command produces. Defaults to the current processing_priority() context. With priority lanes on, an event below the threshold goes to the backfill stream of the internal broker. Lanes do not apply to external brokers. **TYPE:** \`int |
| `correlation_id`     | Correlation ID carried by every command and event in the causal chain. A new one is generated when omitted. **TYPE:** \`str                                                                                                                                                       |
| `deadline`           | Absolute time after which the command must not run. Passed on to downstream commands in the same causal chain. **TYPE:** \`datetime                                                                                                                                               |
| `timeout`            | Relative deadline, converted to now + timeout on submission. **TYPE:** \`timedelta                                                                                                                                                                                                |

| RETURNS | DESCRIPTION |
| ------- | ----------- |
| \`Any   | None\`      |
| \`Any   | None\`      |
| \`Any   | None\`      |
| \`Any   | None\`      |
| \`Any   | None\`      |
| \`Any   | None\`      |

| RAISES                  | DESCRIPTION                                                                                                                                                                                                                                                       |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DuplicateCommandError` | If raise_on_duplicate is True and the idempotency key was already processed.                                                                                                                                                                                      |
| `ConfigurationError`    | If the command is asynchronous, its subscription is a stream subscription and the outbox is off. Nothing is stored.                                                                                                                                               |
| `IncorrectUsageError`   | If the command is not registered in this domain, or both deadline and timeout are given. Also if deadline is not a datetime, or timeout is not a timedelta.                                                                                                       |
| `CommandExpiredError`   | If the deadline has passed when a synchronous handler is about to run.                                                                                                                                                                                            |
| `ValidationError`       | If the command goes through the outbox and its sequential_by value cannot name a partition. Nothing is stored.                                                                                                                                                    |
| `TransactionError`      | If the command goes through the outbox, no unit of work is active, and its outbox row cannot be saved. The command is then stored and never handled. After the commit of another domain's unit of work, this failure is only logged, as uow.queued_commands_lost. |

Source code in `src/protean/domain/__init__.py`

```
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
        command: An instance of a ``Command`` subclass.
        asynchronous: Whether to handle the command later. Defaults to the
            ``command_processing`` config.
        idempotency_key: Key for deduplicating submissions. When the
            idempotency store already holds a success for this key, the
            cached result is returned and the command is not stored again.
        raise_on_duplicate: Raise ``DuplicateCommandError`` on a duplicate
            key. When ``False``, the cached result is returned.
        priority: Processing priority for the events this command produces.
            Defaults to the current ``processing_priority()`` context. With
            priority lanes on, an event below the threshold goes to the
            backfill stream of the internal broker. Lanes do not apply to
            external brokers.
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
        ConfigurationError: If the command is asynchronous, its
            subscription is a stream subscription and the outbox is off.
            Nothing is stored.
        IncorrectUsageError: If the command is not registered in this
            domain, or both ``deadline`` and ``timeout`` are given. Also if
            ``deadline`` is not a ``datetime``, or ``timeout`` is not a
            ``timedelta``.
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
```

## dispatch

```
dispatch(query: Query[_QueryResult]) -> _QueryResult
```

```
dispatch(query: Any) -> Any
```

```
dispatch(query: Any) -> Any
```

Dispatch a query to its registered query handler and return the result.

A query that declares its result type as `Query[Result]` resolves to `Result` at the call site. Anything else resolves to `Any`, such as a bare `Query` subclass, which means `Query[Any]`. Both dispatch the same way at run time.

| RAISES                | DESCRIPTION                                                                                  |
| --------------------- | -------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | query is no query, its class is not registered in this domain, or no query handler reads it. |

Source code in `src/protean/domain/__init__.py`

```
def dispatch(self, query: Any) -> Any:
    """Dispatch a query to its registered query handler and return the result.

    A query that declares its result type as ``Query[Result]`` resolves
    to ``Result`` at the call site. Anything else resolves to ``Any``, such
    as a bare ``Query`` subclass, which means ``Query[Any]``. Both dispatch
    the same way at run time.

    Raises:
        IncorrectUsageError: ``query`` is no query, its class is not
            registered in this domain, or no query handler reads it.
    """
    return self._query_processor.dispatch(query)
```

## repository_for

```
repository_for(element_cls: Any) -> Repository
```

Return the repository for `element_cls`.

An event-sourced aggregate gets an event-sourced repository. A state-based aggregate, an entity and a projection get one backed by their database. Protean uses the repository class registered for the element, or a generated one when there is none.

Call `init()` first when a repository names its aggregate by a string in `part_of`. Before that, an `EventSourcedRepository` is not found, and a `Repository` makes this call raise `AttributeError`.

| RAISES                | DESCRIPTION                                                                                                                                                         |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | When element_cls is a string, or when it is a cache-backed projection, which has no repository. Use cache_for() to write that projection and view_for() to read it. |
| `ConfigurationError`  | When element_cls has no database, such as a value object, an event or a command.                                                                                    |

Source code in `src/protean/domain/__init__.py`

```
def repository_for(self, element_cls: Any) -> Repository:
    """Return the repository for ``element_cls``.

    An event-sourced aggregate gets an event-sourced repository. A
    state-based aggregate, an entity and a projection get one backed by
    their database. Protean uses the repository class registered for the
    element, or a generated one when there is none.

    Call ``init()`` first when a repository names its aggregate by a string
    in ``part_of``. Before that, an ``EventSourcedRepository`` is not
    found, and a ``Repository`` makes this call raise ``AttributeError``.

    Raises:
        IncorrectUsageError: When ``element_cls`` is a string, or when it is
            a cache-backed projection, which has no repository. Use
            ``cache_for()`` to write that projection and ``view_for()`` to
            read it.
        ConfigurationError: When ``element_cls`` has no database, such as a
            value object, an event or a command.
    """
    if isinstance(element_cls, str):
        raise IncorrectUsageError(
            f"Element {element_cls} is not registered in domain {self.name}",
            code=DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED,
            location="Domain.repository_for",
        )

    repository: Repository
    if (
        element_cls.element_type == DomainObjects.AGGREGATE
        and element_cls.meta_.is_event_sourced
    ):
        # An event-sourced repository is not a ``Repository`` subclass.
        # Callers use it through the same ``add``, ``get`` and ``find_by``
        # methods, so the cast keeps the declared return type.
        repository = cast(
            Repository, self._event_sourced_repository_for(element_cls)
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
```

## view_for

```
view_for(projection_cls: type[_ProjectionT]) -> ReadView[_ProjectionT]
```

```
view_for(projection_cls: type) -> ReadView[Any]
```

```
view_for(projection_cls: type) -> ReadView[Any]
```

Return a read-only `ReadView` for querying a projection.

Works with both database-backed and cache-backed projections.

| PARAMETER        | DESCRIPTION                                     |
| ---------------- | ----------------------------------------------- |
| `projection_cls` | A registered projection class. **TYPE:** `type` |

| RETURNS         | DESCRIPTION                                      |
| --------------- | ------------------------------------------------ |
| `ReadView[Any]` | A ReadView bound to the projection's data store. |

| RAISES                | DESCRIPTION                                             |
| --------------------- | ------------------------------------------------------- |
| `IncorrectUsageError` | projection_cls is a string or a non-projection element. |

Example::

```
view = domain.view_for(OrderSummary)
order = view.get("order-123")
results = view.query.filter(status="shipped").all()
```

Source code in `src/protean/domain/__init__.py`

```
def view_for(self, projection_cls: type) -> ReadView[Any]:
    """Return a read-only `ReadView` for querying a projection.

    Works with both database-backed and cache-backed projections.

    Args:
        projection_cls: A registered projection class.

    Returns:
        A ``ReadView`` bound to the projection's data store.

    Raises:
        IncorrectUsageError: ``projection_cls`` is a string or a
            non-projection element.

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
```

## connection_for

```
connection_for(projection_cls: type) -> Any
```

Return the raw database or cache connection for a projection.

Use it to run queries specific to the backing store. For a database-backed projection it returns the provider's connection, such as a SQLAlchemy session, an Elasticsearch client, or a `MemorySession`. For a cache-backed projection it returns the cache client, such as a `redis.Redis` instance or a plain `dict`.

| PARAMETER        | DESCRIPTION                                     |
| ---------------- | ----------------------------------------------- |
| `projection_cls` | A registered projection class. **TYPE:** `type` |

| RAISES                | DESCRIPTION                                             |
| --------------------- | ------------------------------------------------------- |
| `ConfigurationError`  | The projection's database or cache is not configured.   |
| `IncorrectUsageError` | projection_cls is a string or a non-projection element. |

Example::

```
conn = domain.connection_for(OrderSummary)
```

Source code in `src/protean/domain/__init__.py`

```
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
```

## register_external_event

```
register_external_event(event_cls: type[Event], type_string: str) -> None
```

Register an external event with the domain.

Maps an external event type string to an event class without adding it to the domain registry. Every live domain that holds or maps the class uses one type string for it.

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | When event_cls is no event. Also when this domain mapped event_cls under another type string, or holds it and gives it another type string at init(). The message names the domain and both strings. Also when a live domain that holds event_cls set another type string at its init(), or another live domain mapped it under another type string. The message names both domains. Also when this domain mapped another class under type_string, or when type_string is any version of the type string of an event or command it holds, or of a fact event or transition event it generates. The message names the domain, the string and both classes. In each case __type__ keeps its value, and a closed domain stays closed. |

Source code in `src/protean/domain/__init__.py`

```
def register_external_event(self, event_cls: type[Event], type_string: str) -> None:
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
```

## register_event_enricher

```
register_event_enricher(fn: Callable[..., Any]) -> None
```

Register a callable that adds metadata to every event.

`raise_` calls the enricher with `(event, aggregate)`. The enricher returns a `dict[str, Any]`, which is merged into `metadata.extensions`. A result of `None` or `{}` adds nothing.

Enrichers run in registration order, and a later enricher can overwrite a key an earlier one set. An exception from an enricher propagates, and the event is not appended. A value in the dict that JSON cannot hold, such as a `datetime`, makes `raise_` raise `ValidationError` keyed on `extensions`.

Enrichers run on fact events too. A repository raises the fact event of a state-stored aggregate after it saves the child entities. A change that the enricher makes to a child entity is therefore not stored by that save. The next `add()` of the same object stores it.

When the enricher raises on a fact event, and the caller catches the error inside a Unit of Work that commits, the child entities stay stored without a fact event. The next `add()` of the same object that succeeds raises it.

| PARAMETER | DESCRIPTION                                                                                  |
| --------- | -------------------------------------------------------------------------------------------- |
| `fn`      | Callable with signature (event, aggregate) -> dict[str, Any]. **TYPE:** `Callable[..., Any]` |

Example::

```
def add_user_context(event, aggregate):
    return {"user_id": get_current_user_id()}

domain.register_event_enricher(add_user_context)
```

Source code in `src/protean/domain/__init__.py`

```
def register_event_enricher(self, fn: Callable[..., Any]) -> None:
    """Register a callable that adds metadata to every event.

    `raise_` calls the enricher with ``(event, aggregate)``. The enricher
    returns a ``dict[str, Any]``, which is merged into ``metadata.extensions``.
    A result of ``None`` or ``{}`` adds nothing.

    Enrichers run in registration order, and a later enricher can overwrite
    a key an earlier one set. An exception from an enricher propagates, and
    the event is not appended. A value in the dict that JSON cannot hold,
    such as a ``datetime``, makes ``raise_`` raise ``ValidationError`` keyed
    on ``extensions``.

    Enrichers run on fact events too. A repository raises the fact event of a
    state-stored aggregate after it saves the child entities. A change that
    the enricher makes to a child entity is therefore not stored by that save.
    The next ``add()`` of the same object stores it.

    When the enricher raises on a fact event, and the caller catches the error
    inside a Unit of Work that commits, the child entities stay stored
    without a fact event. The next ``add()`` of the same object that succeeds
    raises it.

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
```

## register_command_enricher

```
register_command_enricher(fn: Callable[..., Any]) -> None
```

Register a callable that adds metadata to every command.

`process` calls the enricher with `(command,)`. The enricher returns a `dict[str, Any]`, which is merged into `metadata.extensions`. A result of `None` or `{}` adds nothing.

Enrichers run in registration order, and a later enricher can overwrite a key an earlier one set. An exception from an enricher propagates, and the command is not processed. A value in the dict that JSON cannot hold, such as a `datetime`, makes `process` raise `ValidationError` keyed on `extensions`.

| PARAMETER | DESCRIPTION                                                                          |
| --------- | ------------------------------------------------------------------------------------ |
| `fn`      | Callable with signature (command,) -> dict[str, Any]. **TYPE:** `Callable[..., Any]` |

Example::

```
def add_request_context(command):
    return {"request_id": get_request_id()}

domain.register_command_enricher(add_request_context)
```

Source code in `src/protean/domain/__init__.py`

```
def register_command_enricher(self, fn: Callable[..., Any]) -> None:
    """Register a callable that adds metadata to every command.

    `process` calls the enricher with ``(command,)``. The enricher returns a
    ``dict[str, Any]``, which is merged into ``metadata.extensions``. A
    result of ``None`` or ``{}`` adds nothing.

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
```

## register_aggregate_enricher

```
register_aggregate_enricher(fn: Callable[..., Any]) -> None
```

Register a callable that sets fields on an aggregate just before a save.

The enricher receives the aggregate and changes it in place. Its return value is ignored. It runs inside the domain context, so it can read the acting user from `g`. It runs on every create and update through a repository. It also runs for each row that `query.update()` saves. It does not run for event-sourced aggregates, for a save that passes `apply_hooks=False`, for a child entity, or for the framework's internal aggregates (outbox rows and processed-message records).

Enrichers run in registration order. If one raises, its changes to the aggregate are undone, the exception propagates and the save is aborted. On an update, the version is rolled back.

The aggregate's `pre` invariants do not run on the changes of an enricher. The `post` invariants and the transitions of each status field are checked after each enricher. When a check fails, the changes of that enricher are undone, and the save is aborted with the error of the check. The `location` of a `ValidationError` names the enricher and the aggregate, such as `aggregate enricher myapp.audit.stamp_audit on Account`.

Use it only for lifecycle and audit fields such as `updated_by` and `created_by`. Enforce invariants and raise events in the aggregate's own methods.

| PARAMETER | DESCRIPTION                                                                 |
| --------- | --------------------------------------------------------------------------- |
| `fn`      | Callable with signature (aggregate) -> None. **TYPE:** `Callable[..., Any]` |

Example::

```
@domain.aggregate_enricher
def stamp_audit(aggregate):
    user = g.get("current_user")
    aggregate.updated_by = user
    if aggregate.created_by is None:
        aggregate.created_by = user
```

Source code in `src/protean/domain/__init__.py`

```
def register_aggregate_enricher(self, fn: Callable[..., Any]) -> None:
    """Register a callable that sets fields on an aggregate just before a save.

    The enricher receives the aggregate and changes it in place. Its return
    value is ignored. It runs inside the domain context, so it can read the
    acting user from ``g``. It runs on every create and update through a
    repository. It also runs for each row that ``query.update()`` saves. It
    does not run for event-sourced aggregates, for a save that passes
    ``apply_hooks=False``, for a child entity, or for the framework's
    internal aggregates (outbox rows and processed-message records).

    Enrichers run in registration order. If one raises, its changes to the
    aggregate are undone, the exception propagates and the save is aborted.
    On an update, the version is rolled back.

    The aggregate's ``pre`` invariants do not run on the changes of an
    enricher. The ``post`` invariants and the transitions of each status
    field are checked after each enricher. When a check fails, the changes of
    that enricher are undone, and the save is aborted with the error of the
    check. The ``location`` of a ``ValidationError`` names the enricher and
    the aggregate, such as
    ``aggregate enricher myapp.audit.stamp_audit on Account``.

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
```
