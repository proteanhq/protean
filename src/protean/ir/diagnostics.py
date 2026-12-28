"""Typed diagnostics and the registry of stable diagnostic codes.

This module registers every rule-based diagnostic code that Protean emits from
the IR build, ``protean check`` and validation warnings. Each code is a stable
public identifier. Renaming or removing one is a breaking change. A test compares
the codes with a frozen list and fails on such a change. Producers
(``ir.builder``, ``domain.validation``, ``_deprecation``) reference
:class:`DiagnosticCode` members and never bare string literals. They build their
wire records through :func:`build_diagnostic`, so each code string and its
metadata are defined only here.

The ``_errors`` channel is out of scope. It emits a diagnostic whose ``code`` is
the raised exception's class name (``domain.validation``) and is no rule code.
Those codes are computed at run time. The registry never holds them, and the
no-bare-literal linter does not flag them.

:func:`build_diagnostic` returns a plain ``dict`` with exactly the keys that the
IR JSON, SARIF and ``check`` output carry. :class:`Diagnostic` names that shape
for type checking.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, TypedDict


class DiagnosticCode(StrEnum):
    """Stable identifier for every diagnostic Protean can emit.

    A member serializes to its plain code string in JSON and compares equal to
    that string. Call sites reference the member and never a bare literal.
    """

    ADAPTER_CALL_IN_DOMAIN = "ADAPTER_CALL_IN_DOMAIN"
    AGGREGATE_NOT_NOUN = "AGGREGATE_NOT_NOUN"
    AGGREGATE_NO_INVARIANTS = "AGGREGATE_NO_INVARIANTS"
    AGGREGATE_TOO_LARGE = "AGGREGATE_TOO_LARGE"
    AGGREGATE_WITHOUT_COMMAND_HANDLER = "AGGREGATE_WITHOUT_COMMAND_HANDLER"
    CIRCULAR_CLUSTER_DEPENDENCY = "CIRCULAR_CLUSTER_DEPENDENCY"
    COMMAND_HANDLER_CROSS_CLUSTER = "COMMAND_HANDLER_CROSS_CLUSTER"
    COMMAND_NOT_IMPERATIVE = "COMMAND_NOT_IMPERATIVE"
    CONFIG_AMBIGUOUS_ELEMENT_NAME = "CONFIG_AMBIGUOUS_ELEMENT_NAME"
    CONFIG_ELEMENT_NOT_REGISTERED = "CONFIG_ELEMENT_NOT_REGISTERED"
    CONFIG_EVENT_STORE_NOT_INITIALIZED = "CONFIG_EVENT_STORE_NOT_INITIALIZED"
    CONFIG_INVALID_FIELD_DEFAULTS = "CONFIG_INVALID_FIELD_DEFAULTS"
    CONFIG_UNRESOLVED_ENV_VAR = "CONFIG_UNRESOLVED_ENV_VAR"
    CROSS_AGGREGATE_REFERENCE = "CROSS_AGGREGATE_REFERENCE"
    DEPRECATED_ELEMENT = "DEPRECATED_ELEMENT"
    DEPRECATED_FIELD = "DEPRECATED_FIELD"
    ENUM_COMPARED_WITH_RAW_VALUE = "ENUM_COMPARED_WITH_RAW_VALUE"
    ES_AGGREGATE_NO_EVENTS = "ES_AGGREGATE_NO_EVENTS"
    ES_APPEND_MIXED_WITH_DATABASE_WRITE = "ES_APPEND_MIXED_WITH_DATABASE_WRITE"
    ES_EVENT_MISSING_APPLY = "ES_EVENT_MISSING_APPLY"
    ES_STATE_CHANGED_OUTSIDE_APPLY = "ES_STATE_CHANGED_OUTSIDE_APPLY"
    EVENT_HANDLER_FOREIGN_EVENT = "EVENT_HANDLER_FOREIGN_EVENT"
    EVENT_NOT_PAST_TENSE = "EVENT_NOT_PAST_TENSE"
    EVENT_WITHOUT_DATA = "EVENT_WITHOUT_DATA"
    HANDLER_TOO_BROAD = "HANDLER_TOO_BROAD"
    HANDLER_PERSISTS_AND_CALLS_OUT = "HANDLER_PERSISTS_AND_CALLS_OUT"
    INFRA_IMPORT_IN_DOMAIN = "INFRA_IMPORT_IN_DOMAIN"
    INVARIANT_POST_FAILED = "INVARIANT_POST_FAILED"
    INVARIANT_PRE_FAILED = "INVARIANT_PRE_FAILED"
    IR_STALE = "IR_STALE"
    LOW_POOL_SIZE = "LOW_POOL_SIZE"
    PLAIN_ALIAS_FIELD_TYPE = "PLAIN_ALIAS_FIELD_TYPE"
    POST_INIT_NEVER_CALLED = "POST_INIT_NEVER_CALLED"
    PROCESS_MANAGER_UNCLOSED = "PROCESS_MANAGER_UNCLOSED"
    PROJECTION_WITHOUT_PROJECTOR = "PROJECTION_WITHOUT_PROJECTOR"
    PROJECTOR_HANDLES_ORPHANED_EVENT = "PROJECTOR_HANDLES_ORPHANED_EVENT"
    PUBLISHED_NO_EXTERNAL_BROKER = "PUBLISHED_NO_EXTERNAL_BROKER"
    QUERY_HANDLER_WITHOUT_QUERY = "QUERY_HANDLER_WITHOUT_QUERY"
    SUBSCRIBER_NO_STREAMS = "SUBSCRIBER_NO_STREAMS"
    UNBOUNDED_INDEXED_STRING = "UNBOUNDED_INDEXED_STRING"
    UNHANDLED_EVENT = "UNHANDLED_EVENT"
    UNINDEXED_FILTER_PATH = "UNINDEXED_FILTER_PATH"
    UNRAISED_EVENT = "UNRAISED_EVENT"
    UNSOURCED_PROJECTION_FIELD = "UNSOURCED_PROJECTION_FIELD"
    UNSUPPORTED_ELEMENT_CLASS = "UNSUPPORTED_ELEMENT_CLASS"
    UNUSED_COMMAND = "UNUSED_COMMAND"
    UPCASTER_GAP = "UPCASTER_GAP"
    USAGE_CACHE_BACKED_NO_REPOSITORY = "USAGE_CACHE_BACKED_NO_REPOSITORY"
    USAGE_DUPLICATE_DATABASE_MODEL = "USAGE_DUPLICATE_DATABASE_MODEL"
    USAGE_ELEMENT_NOT_REGISTERED = "USAGE_ELEMENT_NOT_REGISTERED"
    USAGE_ENRICHER_NOT_CALLABLE = "USAGE_ENRICHER_NOT_CALLABLE"
    USAGE_NOT_A_PROJECTION = "USAGE_NOT_A_PROJECTION"
    USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE = (
        "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE"
    )
    USAGE_UNKNOWN_ELEMENT_TYPE = "USAGE_UNKNOWN_ELEMENT_TYPE"
    VALUE_OBJECT_ENTITY_MISMATCH = "VALUE_OBJECT_ENTITY_MISMATCH"
    VALUE_OBJECT_INVARIANT_FAILED = "VALUE_OBJECT_INVARIANT_FAILED"


class DiagnosticRule(TypedDict):
    """The ``rule`` block on a diagnostic: why it fires and how to fix it."""

    rationale: str
    fix: str


class ResolvingOperationDict(TypedDict):
    """The ``resolving_operation`` block on a diagnostic: the command that clears it.

    ``command`` is the console script to run and ``args`` its fixed arguments,
    the structured form an agent dispatches directly. ``display`` is the same
    command as one string for a human to read. It is not quoted for a shell.
    """

    command: str
    args: list[str]
    display: str


class _DiagnosticRequired(TypedDict):
    code: str
    category: str
    element: str
    level: str
    message: str
    rule: DiagnosticRule
    suggestion: str


class Diagnostic(_DiagnosticRequired, total=False):
    """The wire shape of a diagnostic built by :func:`build_diagnostic`.

    The required keys are always present. The optional keys appear only when
    they apply:

    - ``field``: on a field-scoped diagnostic.
    - ``location``: when the producer passes one.
    - ``resolving_operation``: when :data:`REGISTRY` maps the code to a
      deterministic ``protean`` command.
    - ``teaching_skills``: when a DX-pack skill lists the code in its
      ``metadata.diagnostic_codes`` (the codes it teaches). The key holds the
      skill names, sorted.

    Not every entry in ``ir["diagnostics"]`` has this shape. Custom lint rules
    contribute dicts that require only ``code``, ``element``, ``level`` and
    ``message``. In those dicts ``rule`` and ``suggestion`` are optional.
    """

    field: str
    location: str
    resolving_operation: ResolvingOperationDict
    teaching_skills: list[str]


@dataclass(frozen=True)
class ResolvingOperation:
    """A deterministic command that clears a diagnostic.

    ``command`` is the console script an agent runs (such as
    ``"protean-check-staleness"``). ``args`` are the fixed arguments that make it
    resolve the failure (such as ``("--fix",)``). An agent runs ``command``
    directly with ``args`` and its own context arguments (``--domain``,
    ``--dir``). A human reads :meth:`render`.
    """

    command: str
    args: tuple[str, ...] = ()

    def render(self) -> str:
        """Return ``command`` and ``args`` joined by spaces, for a human to read.

        The result is for display only and is not shell-quoted.
        """
        return " ".join((self.command, *self.args))

    def as_wire(self) -> ResolvingOperationDict:
        """Return the wire record for a diagnostic's ``resolving_operation``."""
        return {
            "command": self.command,
            "args": list(self.args),
            "display": self.render(),
        }


@dataclass(frozen=True)
class CodeMeta:
    """Metadata for one diagnostic code, looked up by code.

    The metadata is not stored on each diagnostic.

    Attributes:
        category: The code's category, the same for every emission.
        level: Default severity. An emission site may override it.
        meaning: One-line human summary of the code.
        rationale: Default rationale. An emission site may override it.
        fix: Default fix. An emission site may override it.
        kind: How the code reaches a user. ``"lint"`` is a static rule that
            ``protean check`` runs over the IR. ``"raise"`` is a code carried
            on an exception raised at init or runtime. ``"staleness"`` is a
            code produced by :func:`~protean.ir.staleness.staleness_diagnostic`.
        resolution: The deterministic command that clears the failure, or
            ``None`` when there is none. :func:`build_diagnostic` puts it on
            the wire as ``resolving_operation``.
    """

    category: str
    level: str
    meaning: str
    rationale: str
    fix: str
    kind: Literal["lint", "raise", "staleness"] = "lint"
    resolution: ResolvingOperation | None = None


REGISTRY: dict[DiagnosticCode, CodeMeta] = {
    DiagnosticCode.ADAPTER_CALL_IN_DOMAIN: CodeMeta(
        category="bounded_context",
        level="warning",
        meaning="A domain element's method calls a concrete infrastructure adapter.",
        rationale=(
            "Domain elements must not depend on concrete infrastructure "
            "adapters; calling into `protean.adapters` from a domain method "
            "couples the domain layer to a specific adapter at runtime and "
            "breaks the ports-and-adapters boundary."
        ),
        fix=(
            "Remove the `protean.adapters` call from the domain method. Depend "
            "on domain-layer abstractions and let the adapter be wired through "
            "the domain's provider configuration instead."
        ),
    ),
    DiagnosticCode.AGGREGATE_NOT_NOUN: CodeMeta(
        category="naming_conventions",
        level="info",
        meaning="An aggregate is not named as a noun.",
        rationale=(
            "An aggregate models a thing in the domain, so a noun name "
            "(`Order`) reads truthfully; a gerund, verb, or adjective "
            "(`OrderProcessing`) reads like a process or capability rather "
            "than an entity."
        ),
        fix=(
            "Rename the aggregate to the domain-concept noun it represents "
            "(e.g. `Order` rather than `OrderProcessing`)."
        ),
    ),
    DiagnosticCode.AGGREGATE_NO_INVARIANTS: CodeMeta(
        category="aggregate_design",
        level="info",
        meaning="An aggregate declares no invariants.",
        rationale=(
            "An aggregate is a consistency boundary. With no pre- or "
            "post-invariants it enforces no business rules and is usually an "
            "anemic data holder rather than a true aggregate."
        ),
        fix=(
            "Add one or more `@invariant.pre` or `@invariant.post` methods "
            "expressing the business rules the aggregate must always satisfy, "
            "or reconsider whether this concept is an aggregate at all."
        ),
    ),
    DiagnosticCode.AGGREGATE_TOO_LARGE: CodeMeta(
        category="aggregate_design",
        level="info",
        meaning="An aggregate's cluster has more entities than the configured size limit.",
        rationale=(
            "A large aggregate is a consistency boundary and contention "
            "hotspot; oversized clusters are hard to keep transactionally "
            "consistent."
        ),
        fix=(
            "Split the aggregate into smaller aggregates, or raise `[lint] "
            "aggregate_size_limit` if the size is intentional."
        ),
    ),
    DiagnosticCode.AGGREGATE_WITHOUT_COMMAND_HANDLER: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="An aggregate has no command handler, so no write path.",
        rationale=(
            "An aggregate with no command handler has no write path, so nothing "
            "can change its state."
        ),
        fix=(
            "Add a command handler for the aggregate, or model it as a "
            "read-only projection if no writes are expected."
        ),
    ),
    DiagnosticCode.CIRCULAR_CLUSTER_DEPENDENCY: CodeMeta(
        category="bounded_context",
        level="warning",
        meaning="Aggregate clusters reference each other in a cycle.",
        rationale=(
            "Circular identity references between aggregate clusters prevent "
            "independent decomposition, deployment, and event sourcing of the "
            "aggregates."
        ),
        fix=(
            "Break the cycle by replacing one direction of the reference with "
            "a domain event or a process manager that coordinates the two "
            "aggregates asynchronously."
        ),
    ),
    DiagnosticCode.COMMAND_HANDLER_CROSS_CLUSTER: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="A command handler processes another cluster's command.",
        rationale=(
            "A command handler that processes another cluster's command puts "
            "that aggregate's write path outside its consistency boundary."
        ),
        fix=(
            "Move the command handler into the owning cluster, or model the "
            "interaction as an event reaction across the boundary."
        ),
    ),
    DiagnosticCode.COMMAND_NOT_IMPERATIVE: CodeMeta(
        category="naming_conventions",
        level="info",
        meaning="A command is not named in the imperative mood.",
        rationale=(
            "A command expresses an intent to act, so a verb-first imperative "
            "name (`PlaceOrder`) reads truthfully; a noun-like name "
            "(`OrderCreation`) obscures the intent."
        ),
        fix=(
            "Rename the command to a verb-first imperative phrase (e.g. `PlaceOrder`). "
            "If the name already starts with a verb Protean does not know "
            "(`AdjustStock`), add the verb to `[lint].command_verbs` in "
            "`domain.toml`."
        ),
    ),
    DiagnosticCode.CONFIG_AMBIGUOUS_ELEMENT_NAME: CodeMeta(
        category="configuration",
        level="error",
        kind="raise",
        meaning="A short element name matches more than one registered element.",
        rationale=(
            "A short element name that matches more than one registered element "
            "cannot be resolved to a single element, so the lookup is ambiguous."
        ),
        fix=(
            "Use the fully qualified name in the lookup or the string reference, "
            'such as `HasMany("shop.billing.Line")`, or rename one of the '
            "colliding elements."
        ),
    ),
    DiagnosticCode.CONFIG_ELEMENT_NOT_REGISTERED: CodeMeta(
        category="configuration",
        level="error",
        kind="raise",
        meaning="A lookup names an element the domain has not registered.",
        rationale=(
            "Resolving an element by name requires it to be registered with the "
            "domain; an unregistered name has nothing to resolve to."
        ),
        fix=(
            "Register the element with the domain before it is looked up, or "
            "correct the name to one that is registered."
        ),
    ),
    DiagnosticCode.CONFIG_EVENT_STORE_NOT_INITIALIZED: CodeMeta(
        category="configuration",
        level="error",
        kind="raise",
        meaning="The event store is used before the domain is initialized.",
        rationale=(
            "The event store is wired during `domain.init()`; using it before "
            "then leaves the store unset."
        ),
        fix="Call `domain.init()` before using the event store.",
    ),
    DiagnosticCode.CONFIG_INVALID_FIELD_DEFAULTS: CodeMeta(
        category="configuration",
        level="error",
        kind="raise",
        meaning="The `[field_defaults]` config section is malformed.",
        rationale=(
            "`field_defaults.sanitize` decides whether String and Text fields "
            "that leave `sanitize` unset are cleaned. Reading a malformed value "
            "as `false` would turn a typo into a silent fail-open, so the value "
            "is rejected at load time instead."
        ),
        fix=(
            "Write `[field_defaults]` as a table and give `sanitize` a boolean, "
            "or one of the strings `true`/`1`/`yes`/`on`/`false`/`0`/`no`/`off`, "
            "or the empty string, which reads as false and is what `${VAR|}` "
            "resolves to when the variable is unset."
        ),
    ),
    DiagnosticCode.CONFIG_UNRESOLVED_ENV_VAR: CodeMeta(
        category="configuration",
        level="error",
        kind="raise",
        meaning="A `${VAR}` reference in configuration resolves to no value.",
        rationale=(
            "A `${VAR}` placeholder in configuration is substituted from the "
            "environment at load time; with the variable unset and no default "
            "given, it resolves to nothing."
        ),
        fix=(
            "Set the environment variable in the runtime environment, or give "
            "the placeholder a default with `${VAR|default}`."
        ),
    ),
    DiagnosticCode.CROSS_AGGREGATE_REFERENCE: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning="A field holds a direct reference to another aggregate root.",
        rationale=(
            "Aggregates coordinate other aggregates by identity, not by object "
            "reference (Vernon's Rule 3). A `Reference` to another aggregate's "
            "root couples the two into one object graph and invites a single "
            "transaction to span both clusters. The compliant reference is a "
            "child entity pointing back at its own aggregate root, where the "
            "target is the element's own cluster."
        ),
        fix=(
            "Hold the other aggregate by its identifier instead of a "
            "`Reference`. Replace the `Reference` with a field of the other "
            "aggregate's shared identity type (for example "
            "`<other>_id: <Other>Id`) and load the other aggregate through its "
            "own repository when needed."
        ),
    ),
    DiagnosticCode.DEPRECATED_ELEMENT: CodeMeta(
        category="deprecation",
        level="info",
        meaning="A registered element is deprecated.",
        rationale=(
            "A deprecated element is scheduled for removal; code depending on "
            "it will break at the removal version."
        ),
        fix=(
            "Migrate to the replacement element before the scheduled removal version."
        ),
    ),
    DiagnosticCode.DEPRECATED_FIELD: CodeMeta(
        category="deprecation",
        level="info",
        meaning="A field is deprecated.",
        rationale=(
            "A deprecated field is scheduled for removal; code reading or "
            "writing it will break at the removal version."
        ),
        fix=("Migrate to the replacement field before the scheduled removal version."),
    ),
    DiagnosticCode.ENUM_COMPARED_WITH_RAW_VALUE: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning="A method compares an Enum field with a raw value.",
        rationale=(
            "A field annotated with an Enum class holds an Enum member. A plain "
            "Enum member never equals its value, so a comparison such as "
            '`self.status == "shipped"` is always false. A `StrEnum` or '
            "`IntEnum` member equals its value, and the check reports it too, "
            "so every Enum field is compared in one form."
        ),
        fix=(
            "Compare the field with the Enum member, such as "
            "`self.status == OrderStatus.SHIPPED`. When no member holds the "
            "value, add the member or correct the value."
        ),
    ),
    DiagnosticCode.ES_AGGREGATE_NO_EVENTS: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning="An event-sourced aggregate registers no events.",
        rationale=(
            "An event-sourced aggregate reconstitutes its state by replaying "
            "its events. With no events registered it can record no state "
            "changes and cannot be rebuilt from its stream."
        ),
        fix=(
            "Declare at least one domain event with `part_of=<Aggregate>` and "
            "raise it from the aggregate's behaviour, or drop "
            "`event_sourced=True` if the aggregate is not meant to be "
            "event-sourced."
        ),
    ),
    DiagnosticCode.ES_APPEND_MIXED_WITH_DATABASE_WRITE: CodeMeta(
        category="persistence",
        level="error",
        meaning=(
            "One Unit of Work appends an event-sourced aggregate's events and "
            "writes to a database, while the event store commits on its own "
            "connection."
        ),
        rationale=(
            "The memory store, Message DB and a SQL event store with its own "
            "`database_uri` commit the append on a connection of their own. The "
            "append and the database write then cannot commit together, so the "
            "Unit of Work refuses the mix at commit and raises "
            "`IncorrectUsageError` when the handler runs."
        ),
        fix=(
            "In a handler, keep one aggregate per Unit of Work: change the "
            "state-based aggregate or the projection in a handler of the event "
            "the event-sourced aggregate raises. In a subscriber, drop "
            "`idempotent=True` and pass the subscriber's name and the broker "
            "message's id as the command's `idempotency_key`."
        ),
    ),
    DiagnosticCode.ES_EVENT_MISSING_APPLY: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="An event on an event-sourced aggregate has no @apply handler.",
        rationale=(
            "An event-sourced aggregate rebuilds its state by applying events; "
            "an event without an @apply handler cannot be applied. Raising or "
            "replaying it raises IncorrectUsageError at runtime."
        ),
        fix="Add an @apply method on the aggregate for this event.",
    ),
    DiagnosticCode.ES_STATE_CHANGED_OUTSIDE_APPLY: CodeMeta(
        category="aggregate_design",
        level="error",
        meaning=(
            "A method of an event-sourced aggregate, or of an entity inside one, "
            "changes a field outside an `@apply` method."
        ),
        rationale=(
            "An event-sourced repository stores only the aggregate's events and "
            "rebuilds its state by replaying them through the `@apply` methods. "
            "A field change made anywhere else would never reach the event "
            "store, so Protean raises `IncorrectUsageError` if the method runs "
            "outside an `@apply` method."
        ),
        fix=(
            "Raise an event that carries the new value, and change the field in "
            "that event's `@apply` method."
        ),
    ),
    DiagnosticCode.EVENT_HANDLER_FOREIGN_EVENT: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="An event handler reacts to another cluster's event.",
        rationale=(
            "An event handler should react to events of its own aggregate "
            "cluster. Handling another cluster's event couples two aggregates "
            "through the handler and is often better expressed as a Process "
            "Manager coordinating the two."
        ),
        fix=(
            "Move the handler into the owning cluster, or introduce a "
            "ProcessManager that reacts to the source event and issues a "
            "command into this cluster."
        ),
    ),
    DiagnosticCode.EVENT_NOT_PAST_TENSE: CodeMeta(
        category="naming_conventions",
        level="info",
        meaning="An event is not named in the past tense.",
        rationale=(
            "A domain event records a fact that has already happened, so a "
            "past-tense name (`OrderPlaced`) reads truthfully; a gerund "
            "(`OrderPlacing`) describes an in-flight action and reads like a "
            "command."
        ),
        fix="Rename the event to the past tense (e.g. `OrderPlaced`).",
    ),
    DiagnosticCode.EVENT_WITHOUT_DATA: CodeMeta(
        category="aggregate_design",
        level="info",
        meaning="An event declares no fields.",
        rationale=(
            "An event with no fields carries no information beyond its name, "
            "so consumers cannot react to what actually changed."
        ),
        fix=(
            "Add fields capturing the state change, or confirm the event is "
            "intentionally a bare signal."
        ),
    ),
    DiagnosticCode.HANDLER_PERSISTS_AND_CALLS_OUT: CodeMeta(
        category="persistence",
        level="info",
        meaning=(
            "One run of a handler method persists through a repository and then "
            "calls an external system."
        ),
        rationale=(
            "A handler method runs inside a Unit of Work, and the transaction "
            "opens at the first repository access. An external call after that "
            "point holds row locks and a pooled connection for as long as the "
            "call takes, and a retry re-runs the whole method, re-issuing the "
            "call (ADR-0031)."
        ),
        fix=(
            "Split the method: one that persists, and one that calls out. When "
            "the call must follow the write, have the persisting method raise "
            "an event and handle that. On a process manager, prefer raising an "
            "event for a plain handler to act on, because splitting a "
            "transition in two records two transitions where you wanted one. "
            "When the method genuinely needs the call's result to compute its "
            "write, keep both and pass the remote system's idempotency key so a "
            "retry does not duplicate the effect."
        ),
    ),
    DiagnosticCode.HANDLER_TOO_BROAD: CodeMeta(
        category="aggregate_design",
        level="info",
        meaning="A handler handles more message types than the breadth limit.",
        rationale=(
            "A handler that handles many message types accretes unrelated "
            "responsibilities and becomes hard to reason about."
        ),
        fix=(
            "Split the handler into focused handlers, or raise `[lint] "
            "handler_breadth_limit` if the breadth is intentional."
        ),
    ),
    DiagnosticCode.INFRA_IMPORT_IN_DOMAIN: CodeMeta(
        category="bounded_context",
        level="warning",
        meaning="A domain module imports from protean.adapters.",
        rationale=(
            "Domain elements must not depend on concrete infrastructure "
            "adapters; importing from `protean.adapters` couples the domain "
            "layer to a specific adapter and breaks the ports-and-adapters "
            "boundary."
        ),
        fix=(
            "Remove the `protean.adapters` import from the domain module. "
            "Depend on domain-layer abstractions and let the adapter be wired "
            "through the domain's provider configuration instead."
        ),
    ),
    DiagnosticCode.INVARIANT_POST_FAILED: CodeMeta(
        category="invariants",
        level="error",
        kind="raise",
        meaning=(
            "A post-condition invariant on an aggregate, entity, or domain "
            "service did not hold."
        ),
        rationale=(
            "An `@invariant.post` states a condition that must hold once an "
            "aggregate, entity, or domain service is built, changed, or run; the "
            "resulting state broke that condition. An entity's condition is checked "
            "once an aggregate holds the entity."
        ),
        fix=(
            "Correct the state so the post-condition holds, or catch the "
            "`ValidationError`. The error messages name what failed."
        ),
    ),
    DiagnosticCode.INVARIANT_PRE_FAILED: CodeMeta(
        category="invariants",
        level="error",
        kind="raise",
        meaning=(
            "A pre-condition invariant on an aggregate, entity, or domain "
            "service did not hold."
        ),
        rationale=(
            "An `@invariant.pre` guards the state required before an aggregate, "
            "entity, or domain service is changed or run; the change was "
            "attempted while that guard did not hold. An entity's guard runs once an "
            "aggregate holds the entity."
        ),
        fix=(
            "Satisfy the pre-condition first, or catch the `ValidationError` and "
            "correct the input. The error messages name what failed."
        ),
    ),
    DiagnosticCode.IR_STALE: CodeMeta(
        category="versioning",
        level="warning",
        kind="staleness",
        meaning="The materialized IR baseline is out of date with the live domain.",
        rationale=(
            "The materialized `.protean/ir.json` baseline no longer matches the "
            "live domain's checksum, so anything reading the baseline (a "
            "compatibility diff, or an agent inspecting the contract) sees a "
            "stale view of the domain."
        ),
        fix=(
            "Regenerate the baseline with `protean-check-staleness --fix` (or "
            "`protean ir show --domain <domain> --canonical`) and commit the "
            "updated file."
        ),
        resolution=ResolvingOperation("protean-check-staleness", ("--fix",)),
    ),
    DiagnosticCode.LOW_POOL_SIZE: CodeMeta(
        category="persistence",
        level="warning",
        meaning="A database provider's pool_size is below the production default.",
        rationale=(
            "A connection pool smaller than the production default starves "
            "concurrent requests under load, so operations queue or fail while "
            "waiting for a free connection."
        ),
        fix=(
            "Raise the provider's `pool_size` to at least the production "
            "default for production workloads."
        ),
    ),
    DiagnosticCode.PLAIN_ALIAS_FIELD_TYPE: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning=(
            "A field's type uses a plain alias that a module in the domain's folder "
            "assigns. Apart from `dict` keys, the alias is built only from simple "
            "types and collections."
        ),
        rationale=(
            "Python replaces a plain alias such as `CustomerId = str` with its "
            "value. The field is then a `str`, and the IR cannot record that it "
            "holds a customer's identity. A `type` statement keeps the name."
        ),
        fix="Declare the alias with a `type` statement, such as `type CustomerId = str`.",
    ),
    DiagnosticCode.POST_INIT_NEVER_CALLED: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning=(
            "An aggregate, entity, value object, command, event, query, "
            "projection or process manager defines or inherits `__post_init__`."
        ),
        rationale=(
            "Protean builds these elements on Pydantic models, and Pydantic "
            "never calls `__post_init__` on a model. The method and every check "
            "in it never run, so invalid objects pass without an error."
        ),
        fix=(
            "On an aggregate, entity or value object, move a validation rule "
            "into an `@invariant.post` method. On a command, event, query, "
            "projection or process manager, state the rule as a field option "
            "such as `required` or `max_length`. Move other setup into a field "
            "default or into the code that creates the element."
        ),
    ),
    DiagnosticCode.PROCESS_MANAGER_UNCLOSED: CodeMeta(
        category="handler_completeness",
        level="info",
        meaning="A process manager has no end=True handler to close instances.",
        rationale=(
            "A process manager with no `end=True` handler never signals "
            "completion, so its instances accumulate without being retired."
        ),
        fix=(
            "Mark the terminating handler with `end=True` so the process "
            "manager closes its instances."
        ),
    ),
    DiagnosticCode.PROJECTION_WITHOUT_PROJECTOR: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="A projection has no projector to populate it.",
        rationale=(
            "A projection with no projector is never populated, so queries "
            "against it will always return empty."
        ),
        fix=(
            "Add a projector for the projection, or set "
            "`externally_populated=True` if it is filled by a subscriber."
        ),
    ),
    DiagnosticCode.PROJECTOR_HANDLES_ORPHANED_EVENT: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="A projector handles an event the domain does not register.",
        rationale=(
            "A projector handling an event the domain does not register is "
            "wired to a type that can never be dispatched. It is usually a stale "
            "reference after a rename or removal."
        ),
        fix=(
            "Register the event, or remove the handler for the orphaned type "
            "from the projector."
        ),
    ),
    DiagnosticCode.PUBLISHED_NO_EXTERNAL_BROKER: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="Published events exist but no external broker is configured.",
        rationale=(
            "Events marked published are meant to leave the bounded context, "
            "but with no external broker configured they are only dispatched "
            "internally."
        ),
        fix=(
            "Configure `outbox.external_brokers`, or remove `published=True` "
            "if the events are internal."
        ),
    ),
    DiagnosticCode.QUERY_HANDLER_WITHOUT_QUERY: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="A projection has a query handler but no query to serve.",
        rationale=(
            "A projection with a query handler but no query has a read path "
            "that nothing can invoke, because no query is registered for the handler "
            "to serve."
        ),
        fix=(
            "Register a `Query(part_of=<projection>)` for the handler to "
            "serve, or remove the query handler if the projection needs no "
            "read path."
        ),
    ),
    DiagnosticCode.SUBSCRIBER_NO_STREAMS: CodeMeta(
        category="handler_completeness",
        level="info",
        meaning="A subscriber declares no stream to consume.",
        rationale=(
            "A subscriber with no stream has nothing to consume, so it is "
            "registered but can never be invoked."
        ),
        fix=(
            "Set the subscriber's `stream`, or remove the subscriber if it is unused."
        ),
    ),
    DiagnosticCode.UNBOUNDED_INDEXED_STRING: CodeMeta(
        category="persistence",
        level="warning",
        meaning="An indexed string or bytes field has no max_length.",
        rationale=(
            "An index over an unbounded string or bytes field is unportable: the DDL "
            "fails on SQL Server, needs a prefix length on MySQL, and is "
            "inefficient on PostgreSQL."
        ),
        fix=(
            "Give the field a bounded length (`field(max_length=N)`) sized to "
            "its domain, or remove it from the index if it does not need to be "
            "indexed. A bytes field takes no max_length, so remove it from the "
            "index or declare a sized column for it in a custom database model."
        ),
    ),
    DiagnosticCode.UNHANDLED_EVENT: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="An event has no registered handler.",
        rationale=(
            "An event with no registered handler is published but never "
            "consumed, so a state change goes unobserved."
        ),
        fix=(
            "Register an event handler, projector, or process manager for this "
            "event, or mark it `published=True` if it is intentionally "
            "external."
        ),
    ),
    DiagnosticCode.UNINDEXED_FILTER_PATH: CodeMeta(
        category="persistence",
        level="warning",
        meaning="A repository filter path has no covering index.",
        rationale=(
            "A repository filter on a field with no covering index forces a "
            "full table scan on a relational backend. The cost is invisible on "
            "small development data and grows with the production table."
        ),
        fix=(
            "Add an index led by this field to the aggregate "
            '(`indexes=[Index("field")]`), or suppress the check when the '
            "table is small or the query is a one-off (admin/reporting)."
        ),
    ),
    DiagnosticCode.UNRAISED_EVENT: CodeMeta(
        category="handler_completeness",
        level="info",
        meaning="An event is raised by no aggregate or entity method.",
        rationale=(
            "An event that no aggregate or entity method raises is declared and "
            "wired but produced by none of them. The check reads only aggregate "
            "and entity method bodies, so an event raised from a command "
            "handler, subscriber, or module-level factory is outside its scope "
            "and still shows here."
        ),
        fix=(
            "Raise the event from the aggregate or entity method that makes the "
            "change it records, or remove the event if nothing produces it."
        ),
    ),
    DiagnosticCode.UNSOURCED_PROJECTION_FIELD: CodeMeta(
        category="handler_completeness",
        level="info",
        meaning="A projection field no observed projector write fills.",
        rationale=(
            "A projection field that no projector method writes is a dead "
            "column, unless a `@computed` method fills it: it renders in the "
            "read model and carries a type, but nothing ever fills it. The "
            "check skips `@computed` fields. It reads what projector methods "
            "write. A construction whose field set it cannot read disables it "
            "for the whole projection (a `**kwargs` splat, or a positional "
            "argument, which raises `TypeError` at runtime), and when no "
            "projector write is observed at all the whole projection is "
            "skipped. It works from "
            "observed writes, so it is advisory: when the projector writes "
            "some fields, a sibling field filled only through a path the check "
            "cannot follow (a helper, a dict splat) can still be flagged."
        ),
        fix=(
            "Write the field from the projector method that handles the event "
            "carrying it, or drop the field from the projection if nothing "
            "sources it."
        ),
    ),
    DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS: CodeMeta(
        category="unsupported",
        level="error",
        kind="raise",
        meaning="Registration was given a class that is not a domain element.",
        rationale=(
            "Only classes carrying a domain `element_type` can be registered; a "
            "plain class has no element type for the domain to register."
        ),
        fix=(
            "Decorate the class as a domain element (e.g. `@domain.aggregate`) "
            "before registering it, or register a valid element class."
        ),
    ),
    DiagnosticCode.UNUSED_COMMAND: CodeMeta(
        category="handler_completeness",
        level="warning",
        meaning="A command has no registered handler.",
        rationale=(
            "A command with no handler cannot be processed, so the intent it "
            "represents can never be fulfilled."
        ),
        fix=(
            "Add a command handler method for this command, or remove the "
            "command if it is unused."
        ),
    ),
    DiagnosticCode.UPCASTER_GAP: CodeMeta(
        category="versioning",
        level="warning",
        meaning=("A stored event version has no upcaster path to the current version."),
        rationale=(
            "Stored payloads at older versions with no upcaster path to the "
            "current version fail to deserialize at read time."
        ),
        fix="Add upcasters covering the missing source versions.",
    ),
    DiagnosticCode.USAGE_CACHE_BACKED_NO_REPOSITORY: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="A repository was requested for a cache-backed projection.",
        rationale=(
            "A cache-backed projection is served from a cache, not a provider, "
            "so it has no repository."
        ),
        fix=(
            "Use `cache_for()` to write and `view_for()` to read a cache-backed "
            "projection; `repository_for()` is for provider-backed elements."
        ),
    ),
    DiagnosticCode.USAGE_DUPLICATE_DATABASE_MODEL: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="Two database models target the same aggregate and database.",
        rationale=(
            "An aggregate maps to one database model per database; registering a "
            "second model for the same aggregate and database makes the mapping "
            "ambiguous."
        ),
        fix=(
            "Register one database model per aggregate per database, or target a "
            "different database on the duplicate model."
        ),
    ),
    DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning=(
            "An accessor was asked for an element the domain has not registered, "
            "code built an element no domain holds, or code built or dispatched "
            "to an element registered after `init()` before the next `init()`."
        ),
        rationale=(
            "A runtime accessor resolves the element it is given against the "
            "registry; an unregistered element, or a name string instead of the "
            "class, has no entry to resolve. An element instance needs the domain "
            "that holds its class, and a class registered after `init()` waits "
            "for the next `init()` before it builds or runs."
        ),
        fix=(
            "Pass a registered element class to the accessor, and register the "
            "element with the domain first. For a class registered after "
            "`init()`, call `init()` again."
        ),
    ),
    DiagnosticCode.USAGE_ENRICHER_NOT_CALLABLE: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="A registered enricher is not callable.",
        rationale=(
            "An enricher is invoked to augment a message or aggregate, so it has "
            "to be callable; a non-callable value cannot be invoked."
        ),
        fix="Register a callable (a function or a callable object) as the enricher.",
    ),
    DiagnosticCode.USAGE_NOT_A_PROJECTION: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="A projection-only accessor was given a non-projection element.",
        rationale=(
            "`view_for` and `connection_for` operate on projections; an element "
            "of another type has no read view or projection connection."
        ),
        fix=(
            "Call the accessor with a projection, or use the accessor that "
            "matches the element's type."
        ),
    ),
    DiagnosticCode.USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="A standard repository was registered for an event-sourced aggregate.",
        rationale=(
            "An event-sourced aggregate is loaded and saved through an "
            "event-sourced repository, so a standard repository registered for "
            "it would never be used."
        ),
        fix=(
            "Subclass `BaseEventSourcedRepository` and register it with "
            "`domain.register(<Repository>, part_of=<Aggregate>)`."
        ),
    ),
    DiagnosticCode.USAGE_UNKNOWN_ELEMENT_TYPE: CodeMeta(
        category="usage",
        level="error",
        kind="raise",
        meaning="An element factory was requested for an unknown element type.",
        rationale=(
            "The domain builds elements through a fixed set of type factories; a "
            "type outside that set has no factory to build it."
        ),
        fix="Use one of the supported domain element types.",
    ),
    DiagnosticCode.VALUE_OBJECT_ENTITY_MISMATCH: CodeMeta(
        category="aggregate_design",
        level="warning",
        meaning=(
            "A value object lacks a field of the entity it is converted to, or "
            "declares a different type or limit for one."
        ),
        rationale=(
            "`from_value_object()` passes the value object's values to the "
            "entity and compares no fields. The entity takes the default of a "
            "field that gets no value, or raises `ValidationError` when the field "
            "is required. A value that only the value object accepts raises "
            "`ValidationError` when a handler runs."
        ),
        fix=(
            "Declare the field on the value object with the entity's type and "
            "limits, or suppress the finding when the difference is intended."
        ),
    ),
    DiagnosticCode.VALUE_OBJECT_INVARIANT_FAILED: CodeMeta(
        category="invariants",
        level="error",
        kind="raise",
        meaning="An invariant on a value object did not hold when it was built.",
        rationale=(
            "A value object validates its invariants at construction and is "
            "immutable afterward; the values it was built from broke one of those "
            "invariants."
        ),
        fix=(
            "Build the value object from values that satisfy its invariants, or "
            "catch the `ValidationError`. The error messages name what failed."
        ),
    ),
}


def resolve(code: DiagnosticCode) -> CodeMeta:
    """Return the registry metadata for ``code``.

    The ``_warnings`` channel stores only ``code`` and per-instance context.
    Callers resolve the category, level, rationale and fix through this
    function.
    """
    return REGISTRY[code]


def _teaching_skills_for(code: str) -> list[str]:
    """Return the DX-pack skills that teach ``code``, sorted, or ``[]``.

    An install can strip the optional DX pack. Core IR must not gain a hard
    dependency on ``protean.dx`` or an import cycle. The reverse index is
    therefore reached through a guarded import inside the function. When
    ``protean.dx.pack`` is missing, the function returns ``[]``. A pack whose
    data is stripped or unreadable also yields ``[]``. In that case :func:`protean.dx.pack.diagnostic_code_skills`
    falls back to an empty index on its own. That function also caches the index.
    """
    try:
        from protean.dx.pack import diagnostic_code_skills  # noqa: PLC0415
    except ImportError:
        return []
    return list(diagnostic_code_skills().get(code, []))


def build_diagnostic(
    code: DiagnosticCode,
    *,
    element: str,
    message: str,
    level: str | None = None,
    field: str | None = None,
    location: str | None = None,
    rationale: str | None = None,
    fix: str | None = None,
    suggestion: str | None = None,
) -> Diagnostic:
    """Build one ``_diagnostics`` wire record for ``code``.

    ``category``, ``level``, ``rationale`` and ``fix`` come from the code's
    :data:`REGISTRY` entry.

    Args:
        code: The registered code to emit.
        element: The element the diagnostic is about.
        message: The text that describes this instance.
        level: Overrides the registry's default severity.
        field: Added as ``field`` when given.
        location: Added as ``location`` when given.
        rationale: Overrides the registry's default rationale.
        fix: Overrides the registry's default fix.
        suggestion: Defaults to the resolved fix.

    Returns:
        The diagnostic. ``resolving_operation`` is added when the registry maps
        the code to a resolving command. ``teaching_skills`` lists the DX-pack
        skills that teach the code. It is left out when no skill teaches the code
        or the pack is not installed.
    """
    meta = REGISTRY[code]
    resolved_rationale = rationale if rationale is not None else meta.rationale
    resolved_fix = fix if fix is not None else meta.fix
    diagnostic: Diagnostic = {
        "code": code.value,
        "category": meta.category,
        "element": element,
        "level": level if level is not None else meta.level,
        "message": message,
        "rule": {"rationale": resolved_rationale, "fix": resolved_fix},
        "suggestion": suggestion if suggestion is not None else resolved_fix,
    }
    if field is not None:
        diagnostic["field"] = field
    if location is not None:
        diagnostic["location"] = location
    if meta.resolution is not None:
        diagnostic["resolving_operation"] = meta.resolution.as_wire()
    teaching_skills = _teaching_skills_for(code.value)
    if teaching_skills:
        diagnostic["teaching_skills"] = teaching_skills
    return diagnostic
