"""Generate the files of a vertical slice from a slice-shaped IR fragment."""

from __future__ import annotations

import keyword
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from protean import Aggregate, Command, Event, Projection
from protean.domain.config import Config2
from protean.exceptions import ConfigurationError
from protean.scaffold.change_plan import (
    OWNERSHIP_GENERATED,
    OWNERSHIP_HAND_OWNED,
    ChangePlan,
    CreateFileOperation,
)
from protean.utils import IdentityStrategy, IdentityType

__all__ = [
    "IRField",
    "SliceElement",
    "SliceFragment",
    "SliceGeneratorError",
    "SliceProjector",
    "generate_slice_plan",
    "split_words",
]

# The keys are the grammar's full primitive-type vocabulary (ADR-0041's vocabulary
# table), and ``_validate_field_type`` uses this dict as the list of supported types.
# The generated ``create`` factory annotates its parameters with the values. A field
# with no rendered constraint, such as a plain ``String``, declares itself with one
# directly.
_BASE_ANNOTATION: dict[str, str] = {
    "String": "str",
    "Integer": "int",
    "Float": "float",
    "Boolean": "bool",
    "Date": "date",
    "DateTime": "datetime",
}


# A field named like a public member of its element's base class shadows that
# member. Pydantic then warns "shadows an attribute in parent". The framework often
# needs the shadowed member: an aggregate field named ``raise_`` leaves the generated
# create factory unable to raise its event.
_BASE_CLASSES: dict[str, type] = {
    "aggregate": Aggregate,
    "command": Command,
    "event": Event,
    "projection": Projection,
}

# Protean refuses any class attribute of this name as an inner options class. The
# generated annotation binds no attribute, but the field fails at class creation
# once a developer writes it as an assignment (``Meta = String()``) or gives it a
# default.
_OPTIONS_CLASS = "Meta"

# The generated aggregate base binds the create factory and its first parameter. A
# field named ``create`` replaces the factory. A field named ``cls`` gives the
# factory two parameters of that name.
_AGGREGATE_GENERATED_NAMES = frozenset({"create", "cls"})

# Each generated method binds these names, as parameters or by assignment. Python
# treats a name as local in the whole function once the function assigns it. A
# module-level name that the method reads cannot be one of these names. The read
# would resolve to the local and raise ``UnboundLocalError``, or get the wrong object.
_HANDLER_LOCALS = frozenset({"self", "command", "repo"})
_PROJECTOR_LOCALS = frozenset({"self", "event", "summary", "repo"})
_AGGREGATE_BASE_LOCALS = frozenset({"cls"})

# The handler holds its repository in ``repo`` and adds the aggregate through it. A
# slug of ``repo`` would make the handler add the repository to itself. The handler's
# other locals are parameters. They are bound before the slug line reads them, so a
# slug may take those names.
_HANDLER_LOCAL = "repo"

# The generated handler and projector import the active domain under this name and
# read it inside their methods.
_DOMAIN_PROXY = "current_domain"


# Each IR field ``type`` pairs with exactly one ``kind`` (ADR-0041). Every supported
# type pairs with ``standard``, so the validator refuses any other kind.
_KIND_FOR_TYPE: dict[str, str] = {
    "String": "standard",
    "Integer": "standard",
    "Float": "standard",
    "Boolean": "standard",
    "Date": "standard",
    "DateTime": "standard",
}

# ``max_length`` applies to ``String`` only (ADR-0050, decision 15). The renderers
# drop it on any other type.
_BOUNDED_TYPES = frozenset({"String"})

# The length of the UUID text that the ``uuid`` strategy generates under the
# ``string`` identity type. A bounded string holds it only from this bound up.
_IDENTITY_LENGTH = 36

# The type that the generated ``identity.py`` gives the aggregate's shared identity
# type, for each ``identity_type`` in ``domain.toml``.
_IDENTITY_ANNOTATION: dict[str, str] = {
    IdentityType.STRING.value: "str",
    IdentityType.INTEGER.value: "int",
    IdentityType.UUID.value: "uuid.UUID",
}


class SliceGeneratorError(Exception):
    """Signal a fragment that the generator cannot promote to a slice.

    The message names the problem, so the CLI, the MCP tool or the model parser can
    show it to a person.
    """


@dataclass(frozen=True)
class IRField:
    """Hold one field's IR entry in ADR-0041's field vocabulary.

    Attributes:
        kind: ``"standard"``, the kind every type in ``_BASE_ANNOTATION`` pairs
            with.
        type: A primitive type name from ``_BASE_ANNOTATION``, such as ``"String"``
            or ``"Integer"``.
        required: True on every authored field. False on the projection's identity
            key, which the framework requires because it is the identifier.
            :func:`generate_slice_plan` raises on any other combination.
        max_length: Set only on ``String``.
        identifier: Marks the projection's identity key.
    """

    kind: str
    type: str
    required: bool = False
    max_length: int | None = None
    identifier: bool = False


@dataclass(frozen=True)
class SliceElement:
    """Hold one aggregate, command, event or projection of a slice."""

    name: str
    fields: Mapping[str, IRField]


@dataclass(frozen=True)
class SliceProjector:
    """Hold the read-side wiring of a slice.

    The grammar's ``for`` term names the projection the projector writes, and
    ``consumes`` names the event it reads.
    """

    name: str
    for_: str
    consumes: str


@dataclass(frozen=True)
class SliceFragment:
    """Hold one slice: one aggregate, command and event, and an optional read side.

    A fragment carries both the projection and the projector, or neither. When the
    fragment omits them, the generator derives a projection that mirrors the event.
    The surfaced ``<slug>_id`` becomes its identifier. The generator also
    derives a projector that consumes the event.
    """

    aggregate: SliceElement
    command: SliceElement
    event: SliceElement
    projection: SliceElement | None = None
    projector: SliceProjector | None = None
    slug: str | None = None
    """The aggregate's snake_case slug, when the caller normalized the name upstream.

    Normalization happens upstream (ADR-0041). A name can normalize to a class and a
    slug that do not round-trip: ``aB`` gives the class ``AB`` and the slug ``a_b``,
    while ``AB`` is one word and gives ``ab``. A caller that normalized passes its
    slug, so the generator uses the same one. Otherwise the generator derives the slug
    from the aggregate name.
    """

    @classmethod
    def from_mapping(cls, fragment: Mapping[str, Any]) -> SliceFragment:
        """Read the nested mapping that :func:`~protean.scaffold.parse_model` returns.

        Each element is ``{"name": ..., "fields": {<name>: <IR field entry>}}``.
        The projector is ``{"name": ..., "for": ..., "consumes": ...}``. The mapping
        carries no slug, so the generator derives the slug from the aggregate name.

        This method checks the shape of the mapping only. The generator checks the
        content later, in :func:`generate_slice_plan`.

        Raises:
            SliceGeneratorError: An element is missing or misshapen, a field entry
                is not an IR field entry, or the mapping has a key a fragment does
                not have.
        """
        if not isinstance(fragment, Mapping):
            raise SliceGeneratorError(
                f"A fragment is a mapping of element name to element, not "
                f"{type(fragment).__name__}."
            )
        unknown = sorted(str(key) for key in set(fragment) - _FRAGMENT_KEYS)
        if unknown:
            raise SliceGeneratorError(
                f"The fragment carries {', '.join(repr(key) for key in unknown)}, "
                f"which a slice-shaped fragment does not have. Its keys are "
                f"{', '.join(sorted(_FRAGMENT_KEYS))}."
            )
        missing = [
            key for key in ("aggregate", "command", "event") if key not in fragment
        ]
        if missing:
            raise SliceGeneratorError(
                f"The fragment has no {', '.join(repr(key) for key in missing)}. A "
                "slice is exactly one aggregate, one command and one event, with an "
                "optional read side."
            )

        projection = fragment.get("projection")
        projector = fragment.get("projector")
        return cls(
            aggregate=_element_from_mapping("aggregate", fragment["aggregate"]),
            command=_element_from_mapping("command", fragment["command"]),
            event=_element_from_mapping("event", fragment["event"]),
            projection=(
                None
                if projection is None
                else _element_from_mapping("projection", projection)
            ),
            projector=(
                None if projector is None else _projector_from_mapping(projector)
            ),
        )


_FRAGMENT_KEYS = frozenset({"aggregate", "command", "event", "projection", "projector"})


# The generator has no renderer for any other key. Dropping such a key would promote
# a fragment that says less than the caller's mapping.
_ELEMENT_KEYS = frozenset({"name", "fields"})
_PROJECTOR_KEYS = frozenset({"name", "for", "consumes"})


def _element_from_mapping(role: str, data: object) -> SliceElement:
    if not isinstance(data, Mapping):
        raise SliceGeneratorError(
            f"The fragment's {role} is {type(data).__name__}, not an element. Each "
            "element is a mapping with a 'name' and a 'fields' map."
        )
    unknown = sorted(str(key) for key in set(data) - _ELEMENT_KEYS)
    if unknown:
        raise SliceGeneratorError(
            f"The fragment's {role} carries "
            f"{', '.join(repr(key) for key in unknown)}, which an element does not "
            "have. An element is a mapping with a 'name' and a 'fields' map."
        )
    missing = [key for key in ("name", "fields") if key not in data]
    if missing:
        raise SliceGeneratorError(
            f"The fragment's {role} has no "
            f"{', '.join(repr(key) for key in missing)}. Each element is a mapping "
            "with a 'name' and a 'fields' map."
        )
    name = data["name"]
    if not isinstance(name, str):
        raise SliceGeneratorError(
            f"The fragment's {role} is named {name!r}, which is not a string. The "
            "generator writes the name into the generated code as a class name."
        )
    fields = data["fields"]
    if not isinstance(fields, Mapping):
        raise SliceGeneratorError(
            f"The {role} {name!r} carries a 'fields' of {type(fields).__name__}, not "
            "a map of field name to IR field entry."
        )
    for field_name in fields:
        if not isinstance(field_name, str):
            raise SliceGeneratorError(
                f"The {role} {name!r} carries a field keyed by {field_name!r}, which "
                "is not a string. The generator writes a field name into the "
                "generated code as written, and coercing the key would promote a "
                "field the fragment does not name."
            )
    return SliceElement(
        name=name,
        fields={
            field_name: _field_from_mapping(name, field_name, entry)
            for field_name, entry in fields.items()
        },
    )


def _field_from_mapping(element: str, field_name: object, entry: object) -> IRField:
    """Build an :class:`IRField`, and reject any key the field does not have.

    Dropping an unknown key would render a field the fragment does not describe.
    """
    if not isinstance(entry, Mapping):
        raise SliceGeneratorError(
            f"The field {field_name!r} on {element!r} carries "
            f"{type(entry).__name__}, not an IR field entry."
        )
    # A non-string key can print as a field name. Coercing it with ``str`` would then
    # overwrite the entry the mapping carries under that name.
    attributes: dict[str, Any] = {}
    for key, value in entry.items():
        if not isinstance(key, str):
            raise SliceGeneratorError(
                f"The field {field_name!r} on {element!r} carries an entry keyed by "
                f"{key!r}, which is not a string. An entry's keys are the field's "
                "own, and reading this one as a name it is not would describe a "
                "field the fragment does not."
            )
        attributes[key] = value
    try:
        return IRField(**attributes)
    except TypeError as exc:
        raise SliceGeneratorError(
            f"The field {field_name!r} on {element!r} does not carry an IR field "
            f"entry ({exc}). An entry is a 'kind' and a 'type', with the optional "
            "'required', 'max_length' and 'identifier'."
        ) from exc


def _projector_from_mapping(data: object) -> SliceProjector:
    if not isinstance(data, Mapping):
        raise SliceGeneratorError(
            f"The fragment's projector is {type(data).__name__}, not a projector. A "
            "projector is a mapping with a 'name', a 'for' and a 'consumes'."
        )
    unknown = sorted(str(key) for key in set(data) - _PROJECTOR_KEYS)
    if unknown:
        raise SliceGeneratorError(
            f"The fragment's projector carries "
            f"{', '.join(repr(key) for key in unknown)}, which a projector does not "
            "have. A projector is a mapping with a 'name', a 'for' and a 'consumes'."
        )
    missing = [key for key in ("name", "for", "consumes") if key not in data]
    if missing:
        raise SliceGeneratorError(
            f"The fragment's projector has no "
            f"{', '.join(repr(key) for key in missing)}. A projector names itself, "
            "the projection it writes ('for') and the event it reads ('consumes')."
        )
    for key in ("name", "for", "consumes"):
        if not isinstance(data[key], str):
            raise SliceGeneratorError(
                f"The fragment's projector carries {key!r} as {data[key]!r}, which "
                "is not a string. The generator writes it into the generated code as "
                "a class name."
            )
    return SliceProjector(
        name=data["name"], for_=data["for"], consumes=data["consumes"]
    )


@dataclass(frozen=True)
class _Identity:
    """Describe the aggregate's identifier and the shared type every module names.

    Attributes:
        field_name: The identifier's name, ``<slug>_id``.
        type_name: The shared identity type's name, ``<Name>Id``.
        identity_type: The project's ``identity_type``.
    """

    field_name: str
    type_name: str
    identity_type: str

    @property
    def holds_text(self) -> bool:
        return self.identity_type == IdentityType.STRING.value

    @property
    def declaration(self) -> str:
        """The identifier's line in the generated aggregate base."""
        return f"{self.field_name}: {self.type_name} = auto(identifier=True)"

    def key_length(self, stated: int | None) -> int | None:
        """Return the ``max_length`` of the projection key, given the one the model states."""
        if not self.holds_text:
            return None
        return _IDENTITY_LENGTH if stated is None else stated


def _read_identity(
    project_root: str | os.PathLike[str], package: str, name: str, slug: str
) -> _Identity:
    """Return the identity the project's configuration gives the aggregate.

    A project with no config file takes the framework defaults.

    Raises:
        SliceGeneratorError: The config file cannot be read, names an unknown
            identity type or strategy, or generates string identities with an
            ``identity_function``.
    """
    config_folder = os.path.join(project_root, "src", package)
    try:
        config = Config2.load_from_path(config_folder)
    # ``tomllib`` raises ``TOMLDecodeError`` and ``UnicodeDecodeError``, which are
    # both ``ValueError``.
    except (ConfigurationError, OSError, ValueError) as exc:
        raise SliceGeneratorError(
            f"The generator reads the identity settings from the configuration of "
            f"{config_folder!r}, and it could not be loaded: {exc}"
        ) from exc

    strategy = config["identity_strategy"]
    identity_type = config["identity_type"]
    for key, value, known in (
        ("identity_strategy", strategy, [item.value for item in IdentityStrategy]),
        ("identity_type", identity_type, [item.value for item in IdentityType]),
    ):
        if value not in known:
            raise SliceGeneratorError(
                f"The project's configuration sets {key} to {value!r}. It takes "
                f"{', '.join(repr(item) for item in known)}."
            )

    identity = _Identity(
        field_name=f"{slug}_id", type_name=f"{name}Id", identity_type=identity_type
    )
    if strategy == IdentityStrategy.FUNCTION.value and identity.holds_text:
        raise SliceGeneratorError(
            "The project generates string identities with an identity_function, and "
            "only you know how long they are. The generator cannot give the "
            f"identifier of {name!r} the max_length it needs. Write the slice by "
            f"hand and declare the identifier as {identity.field_name}: "
            f"{identity.type_name} = field(identifier=True, max_length=N, "
            "default_factory=...)."
        )
    return identity


def generate_slice_plan(
    fragment: SliceFragment, package: str, *, project_root: str | os.PathLike[str]
) -> ChangePlan:
    """Promote *fragment* to a create-only :class:`ChangePlan` for one slice.

    The slice holds the aggregate's shared identity type, the aggregate, its create
    command, its created event, the command handler, a projector and its read-model
    projection. The aggregate follows the
    generation-gap pattern: a generated base class and a hand-owned subclass
    (ADR-0035). ``protean verify`` passes on the applied slice. ``protean add`` also
    builds a default fragment and calls this function. Both authoring tools therefore
    share one set of renderers.

    The slice directory takes the aggregate's snake_case ``<slug>`` as its name. The
    id field takes the slug as its prefix. The generator derives the slug from the
    aggregate name the way ``protean add`` does, unless ``fragment.slug`` is set. The
    generator sorts fields by name and puts the surfaced ``<slug>_id`` first where it
    appears. Field order is not part of the contract (ADR-0041).

    The project's ``identity_type`` and ``identity_strategy`` decide the type of the
    aggregate's identifier and the length of the projection's key.

    Args:
        fragment: The slice-shaped IR fragment, from a parsed event model or from
            ``protean add``.
        package: The project's import-root package.
        project_root: The folder that holds ``src/<package>/``. The generator reads
            the project's configuration from there.

    Returns:
        A plan of :class:`CreateFileOperation` entries under
        ``src/<package>/<slug>/``, at the paths the project layout sets (ADR-0030).
        Building it writes no files.

    Raises:
        SliceGeneratorError: A name in the generated code would not work:

            - an element name, field name, slug or package is not a usable
              Python name;
            - two of the slice's classes share a name, counting the read side
              the generator derives;
            - a name collides with a symbol that its module imports, or with a
              local that the generated methods read;
            - a field takes a name that the framework or the generated code
              reserves, or a bounded field takes a name that its own class body
              reads.

            Or the project's configuration does not give a usable identity:

            - it cannot be loaded, or names an unknown identity type or strategy;
            - the ``function`` strategy generates ``string`` identities, whose
              length the generator does not know.

            Or the fragment does not line up:

            - a field has an unsupported type;
            - a field's required flag differs from ADR-0041, which makes every
              authored field required and the projection's key optional;
            - the aggregate declares ``id`` or ``<slug>_id``, because the generator
              writes the identifier;
            - the event or the projection bounds ``<slug>_id`` below the length of
              a generated identity, or bounds it at all under an ``integer`` or
              ``uuid`` identity type;
            - the event lacks a surfaced ``<slug>_id`` field that can hold the
              aggregate's id;
            - the command's fields differ from the aggregate's;
            - the event carries a non-id field that the aggregate lacks;
            - a shared field has one shape on the aggregate and another on the
              command or the event;
            - an explicit projection is not keyed on ``<slug>_id``, or carries a
              field that the event lacks;
            - the read side is half present, or names a projection or an event
              that the slice does not define.
    """
    # ``_slug_for`` reads the aggregate name character by character before
    # ``_validate`` runs. A caller can build a ``SliceElement`` directly, and a
    # non-string name would then raise from the split instead of as the generator's
    # own error.
    name = _check_string(fragment.aggregate.name, "The aggregate name")
    # An empty override fails validation instead of asking for a derived slug,
    # because the slug goes into paths, locals and field names.
    slug = _slug_for(name) if fragment.slug is None else fragment.slug
    _validate_package(package)
    _validate_slug(fragment, slug)
    identity = _read_identity(project_root, package, name, slug)
    _validate(fragment, slug, identity)

    projection = fragment.projection or _derive_projection(fragment.event, name, slug)
    projector = fragment.projector or _derive_projector(
        name, projection.name, fragment.event.name
    )

    files: tuple[tuple[str, str, str], ...] = (
        ("__init__.py", _render_init(name), OWNERSHIP_HAND_OWNED),
        ("identity.py", _render_identity(name, identity), OWNERSHIP_HAND_OWNED),
        (
            "aggregate_base.py",
            _render_aggregate_base(
                name, slug, fragment.aggregate, fragment.event, identity
            ),
            OWNERSHIP_GENERATED,
        ),
        (
            "aggregate.py",
            _render_aggregate(name),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "commands.py",
            _render_commands(name, fragment.command, identity),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "events.py",
            _render_events(name, fragment.event, identity),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "command_handlers.py",
            _render_command_handlers(
                name, slug, fragment.aggregate, fragment.command, identity
            ),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "projection.py",
            _render_projection(name, projection, identity),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "projectors.py",
            _render_projectors(name, slug, projection, projector, fragment.event),
            OWNERSHIP_HAND_OWNED,
        ),
    )

    base = f"src/{package}/{slug}"
    operations = tuple(
        CreateFileOperation(
            path=f"{base}/{filename}", content=content, ownership=ownership
        )
        for filename, content, ownership in files
    )

    return ChangePlan(
        operations=operations,
        description=(
            f"Add the {name} aggregate slice "
            f"(aggregate, command, event, command handler, projector, projection)"
        ),
    )


def split_words(name: str) -> list[str]:
    """Split an identifier into the words its generated names are built from.

    Underscores and case changes separate words, so ``order_item``, ``orderItem`` and
    ``OrderItem`` all render the class ``OrderItem`` and the slug ``order_item``. A
    run of capitals stays one word except for its last capital, which starts the next
    word: ``XMLHttp`` gives ``["XML", "Http"]``. The rest of each word keeps its
    casing, so ``HTTPServer`` keeps its capitals and never becomes ``HttpServer``.

    ``add`` splits its name with this function, so its class name and slug match the
    ones the generator derives.
    """
    words: list[str] = []
    current = ""
    for index, char in enumerate(name):
        if char == "_":
            if current:
                words.append(current)
                current = ""
            continue
        if char.isupper() and current:
            follows_lower = not current[-1].isupper()
            starts_word = index + 1 < len(name) and name[index + 1].islower()
            if follows_lower or starts_word:
                words.append(current)
                current = ""
        current += char
    if current:
        words.append(current)
    return words


def _slug_for(name: str) -> str:
    return "_".join(word.lower() for word in split_words(name))


# The base classes are fixed at import, so the cached set for a role never changes.
# ``_validate`` calls this function once per role per element.
@cache
def _reserved_field_names(role: str) -> frozenset[str]:
    reserved = {_OPTIONS_CLASS} | {
        member for member in dir(_BASE_CLASSES[role]) if not member.startswith("_")
    }
    if role == "aggregate":
        reserved |= _AGGREGATE_GENERATED_NAMES
    return frozenset(reserved)


def _check_string(value: object, what: str) -> str:
    """Return *value*, and raise :class:`SliceGeneratorError` when it is not a string.

    A direct caller of the exported generator can pass any object as a name. Without
    this check, a string method would raise ``AttributeError`` or ``TypeError`` on it.
    """
    if not isinstance(value, str):
        raise SliceGeneratorError(
            f"{what} {value!r} is not a string. The generator writes it into the "
            "generated code as written, so it has to be a valid Python identifier "
            "that is not a keyword."
        )
    return value


def _check_python_name(value: object, what: str) -> str:
    """Reject a name the generator cannot write into the generated code verbatim.

    Returns:
        The name, narrowed to a string for a caller that checks it further.
    """
    name = _check_string(value, what)
    if not name.isidentifier() or keyword.iskeyword(name):
        raise SliceGeneratorError(
            f"{what} {name!r} is not a usable Python name. The generator writes it "
            "into the generated code as written, so it must be a valid Python "
            "identifier that is not a keyword."
        )
    return name


def _is_positive_int(value: object) -> bool:
    """Return whether a constraint value is a positive integer.

    :class:`IRField` does not enforce its annotations, so a fragment can carry a float
    or a string bound. ``bool`` is an ``int`` that would render as
    ``max_length=True``.
    """
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _check_identity_length(
    ir_field: IRField, owner: str, form: str, identity: _Identity
) -> None:
    """Reject a ``<slug>_id`` whose shape cannot hold the aggregate's identity.

    Args:
        ir_field: The ``<slug>_id`` field to check.
        owner: The element as the error message names it, such as
            ``"The event 'OrderCreated'"``.
        form: The grammar form the message tells the author to write.
        identity: The aggregate's identity.
    """
    bound = ir_field.max_length
    if bound is not None and not identity.holds_text:
        raise SliceGeneratorError(
            f"{owner} sets max_length on {identity.field_name!r}. The project's "
            f"identity_type is {identity.identity_type!r}, which takes no length. "
            "Drop max_length."
        )
    if ir_field.type != "String" or (bound is not None and bound < _IDENTITY_LENGTH):
        raise SliceGeneratorError(
            f"{owner} declares {identity.field_name!r} as a field that cannot hold "
            f"the aggregate's id. Declare {identity.field_name!r} as {form} with no "
            f"max_length or a max_length of {_IDENTITY_LENGTH} or more."
        )


def _validate(fragment: SliceFragment, slug: str, identity: _Identity) -> None:
    """Reject a fragment that would render code that does not compile or verify."""
    id_name = identity.field_name

    elements = _slice_elements(fragment)
    for role, element, label in _field_checks(fragment, elements):
        _validate_element_fields(role, element, label)
        _validate_rebound_names(role, element, label, identity)

    if (fragment.projection is None) != (fragment.projector is None):
        raise SliceGeneratorError(
            "A slice's read side is a projection and a projector together, or "
            "neither. Provide both or omit both; when both are omitted the generator "
            "derives the default read side from the event."
        )

    modules = _generated_modules(fragment, slug, identity)
    _validate_names(fragment, elements, modules, slug)

    _validate_aggregate_id(fragment, identity)
    _validate_event_id(fragment, identity)
    _validate_write_side(fragment, id_name)
    _validate_read_side(fragment, identity)


def _validate_slug(fragment: SliceFragment, slug: str) -> None:
    """Reject a slug that is not a name or that collides with a handler binding."""
    slug_label = (
        "The slug supplied for the aggregate"
        if fragment.slug is not None
        else "The slug derived from the aggregate name"
    )
    _check_python_name(slug, f"{slug_label} {fragment.aggregate.name!r}:")
    if slug == fragment.aggregate.name:
        raise SliceGeneratorError(
            f"The aggregate is named {fragment.aggregate.name!r}, which is also the "
            f"slug it derives. The generated command handler then reads the aggregate "
            f"class and binds the local on one line, {slug!r} = {slug!r}.create(...), "
            "so the read resolves to the local. Give the aggregate its class name "
            f"({''.join(word[:1].upper() + word[1:] for word in split_words(fragment.aggregate.name))!r})."
        )
    if slug in {_HANDLER_LOCAL, _DOMAIN_PROXY}:
        raise SliceGeneratorError(
            f"The aggregate name {fragment.aggregate.name!r} derives the slug "
            f"{slug!r}, which the generated command handler already binds: it holds "
            f"the repository in {_HANDLER_LOCAL!r} and reaches the domain through "
            f"{_DOMAIN_PROXY!r}. The handler would then call the wrong object. Choose "
            "another aggregate name."
        )


def _slice_elements(fragment: SliceFragment) -> list[tuple[str, SliceElement]]:
    elements: list[tuple[str, SliceElement]] = [
        ("aggregate", fragment.aggregate),
        ("command", fragment.command),
        ("event", fragment.event),
    ]
    if fragment.projection is not None:
        elements.append(("projection", fragment.projection))
    return elements


def _field_checks(
    fragment: SliceFragment, elements: list[tuple[str, SliceElement]]
) -> list[tuple[str, SliceElement, str]]:
    """Return ``(role, element, label)`` for each element whose fields are checked.

    The label is what the error message calls the element. When the fragment omits
    its read side, the derived projection mirrors the event's fields. The event's
    field names then have to avoid the projection's reserved names as well.
    ``state_`` is free on an event and a member of ``Projection``.
    """
    checks = [(role, element, f"generated {role}") for role, element in elements]
    if fragment.projection is None:
        checks.append(
            ("projection", fragment.event, "projection the generator derives from it")
        )
    return checks


def _validate_element_fields(role: str, element: SliceElement, label: str) -> None:
    """Reject the first field on *element* that the *role* cannot render."""
    reserved = _reserved_field_names(role)
    for field_name, ir_field in element.fields.items():
        _validate_field_name(field_name, element, label, reserved)
        _validate_field_flags(field_name, ir_field, element, role)
        _validate_field_type(field_name, ir_field, element)


def _validate_field_name(
    field_name: str, element: SliceElement, label: str, reserved: frozenset[str]
) -> None:
    """Reject a field name that is not a Python name, is private or is reserved."""
    _check_python_name(field_name, f"Field name on {element.name!r}:")
    if field_name.startswith("_"):
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} starts with an "
            "underscore. The framework and pydantic keep that namespace for "
            "their own attributes, so a field cannot use it."
        )
    if field_name in reserved:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} is a reserved name: "
            f"the {label} already uses it, so the field would shadow it and "
            "the slice would not work. Rename the field."
        )


def _validate_rebound_names(
    role: str, element: SliceElement, label: str, identity: _Identity
) -> None:
    """Reject a bounded field named like something its class body reads.

    A bounded field renders as an assignment, ``field: str = field(max_length=50)``,
    which rebinds its name for the rest of the class body. The projection key also
    renders as an assignment. Its name is always ``<slug>_id``, and no generated
    class body reads that name.
    """
    names = _field_level_names(role, element.fields, identity)
    if role == "aggregate":
        names |= _create_factory_names(element.fields)
    for field_name, ir_field in element.fields.items():
        if ir_field.max_length is not None and field_name in names:
            raise SliceGeneratorError(
                f"Field {field_name!r} on {element.name!r} is a reserved name: the "
                f"{label} reads {field_name!r} to declare its fields, and a field "
                "with a max_length takes the name over. Rename the field."
            )


def _validate_field_flags(
    field_name: str, ir_field: IRField, element: SliceElement, role: str
) -> None:
    """Reject ``required`` and ``identifier`` flags the generator cannot render."""
    # The guards below and ``_declare`` read both flags. ``IRField`` does not enforce
    # its annotations, so a flag can have any type. The type check runs first, so
    # ``required="false"`` never renders a required field and a truthy non-boolean
    # ``identifier`` never becomes the projection's key.
    for flag_name, flag in (
        ("required", ir_field.required),
        ("identifier", ir_field.identifier),
    ):
        if not isinstance(flag, bool):
            raise SliceGeneratorError(
                f"Field {field_name!r} on {element.name!r} sets {flag_name} "
                f"to {flag!r}. ADR-0041 takes a true or false flag, and the "
                "generator reads it to decide the field's declaration form, "
                f"so a {type(flag).__name__} would render a field the "
                "fragment does not describe."
            )
    if ir_field.identifier and role != "projection":
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} is marked as an "
            "identity key, which only a projection has (ADR-0041). On any "
            "other element the flag has no meaning, and when the generator "
            "derives the read side it would carry across and give the "
            "projection a second key. Drop the flag."
        )
    if ir_field.identifier and ir_field.required:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} is the projection's "
            "identity key and is also marked required. The framework "
            "requires a key because it is the identifier, so ADR-0041 leaves it "
            "without the flag. Drop the flag."
        )
    if not ir_field.identifier and not ir_field.required:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} is not marked "
            "required. Every authored field is required (ADR-0041), and the "
            "generator renders it that way, so an optional field would come "
            "out required without a word. Mark it required."
        )


def _validate_field_type(
    field_name: str, ir_field: IRField, element: SliceElement
) -> None:
    """Reject a field type, kind or ``max_length`` the generator does not render."""
    # ``IRField`` does not enforce its annotations, so the type can be unhashable.
    # The string check runs first, so the lookup never raises ``TypeError``.
    if not isinstance(ir_field.type, str) or ir_field.type not in _BASE_ANNOTATION:
        supported = ", ".join(sorted(_BASE_ANNOTATION))
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} has unsupported type "
            f"{ir_field.type!r}. Supported types: {supported}."
        )
    expected_kind = _KIND_FOR_TYPE[ir_field.type]
    if ir_field.kind != expected_kind:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} pairs kind "
            f"{ir_field.kind!r} with type {ir_field.type!r}. ADR-0041 pairs "
            f"{ir_field.type!r} with kind {expected_kind!r}, and the "
            "generator renders no other kind."
        )
    if ir_field.max_length is not None and ir_field.type not in _BOUNDED_TYPES:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} sets max_length on a "
            f"{ir_field.type!r}, which takes no length bound. The renderers "
            "would drop it. Remove it, or declare the field as a String."
        )
    if ir_field.max_length is not None and not _is_positive_int(ir_field.max_length):
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} sets max_length to "
            f"{ir_field.max_length!r}. ADR-0041 takes a positive integer, "
            "which is what the renderers write into the generated field."
        )


def _validate_aggregate_id(fragment: SliceFragment, identity: _Identity) -> None:
    """Reject an aggregate that declares the identifier the generator writes."""
    for field_name in ("id", identity.field_name):
        if field_name in fragment.aggregate.fields:
            raise SliceGeneratorError(
                f"The aggregate {fragment.aggregate.name!r} declares {field_name!r}. "
                "The generator writes the aggregate's identifier as "
                f"{identity.declaration}. Drop {field_name!r} from the model."
            )


def _validate_event_id(fragment: SliceFragment, identity: _Identity) -> None:
    """Reject an event whose id field cannot carry the aggregate's identity."""
    id_name = identity.field_name
    event_id_field = fragment.event.fields.get(id_name)
    if event_id_field is None:
        raise SliceGeneratorError(
            f"The event {fragment.event.name!r} must declare the {id_name!r} field "
            "that carries the aggregate's identity, so the generated create factory "
            f"can set it from the aggregate's id. Add a {id_name!r} field to the event."
        )
    _check_identity_length(
        event_id_field, f"The event {fragment.event.name!r}", "a string", identity
    )


def _validate_write_side(fragment: SliceFragment, id_name: str) -> None:
    """Reject a command, aggregate and event whose fields do not line up."""
    # The generated handler calls ``create()`` with every aggregate field read off the
    # command. The create factory raises the event with every event field read off the
    # aggregate. A field name on only one side renders an attribute read. That read
    # fails when the slice runs.
    missing = sorted(set(fragment.aggregate.fields) - set(fragment.command.fields))
    if missing:
        raise SliceGeneratorError(
            f"The command {fragment.command.name!r} does not carry "
            f"{', '.join(repr(key) for key in missing)}, which the aggregate "
            f"{fragment.aggregate.name!r} declares. The generated handler calls "
            f"{fragment.aggregate.name}.create() with every aggregate field read off "
            "the command, so the slice would fail the moment the command is "
            "dispatched. Add the field to the command, or drop it from the aggregate."
        )
    unused = sorted(set(fragment.command.fields) - set(fragment.aggregate.fields))
    if unused:
        raise SliceGeneratorError(
            f"The command {fragment.command.name!r} carries "
            f"{', '.join(repr(key) for key in unused)}, which the aggregate "
            f"{fragment.aggregate.name!r} does not declare. The generated handler "
            f"passes only the aggregate's fields to {fragment.aggregate.name}"
            ".create(), so the value the command carries would be dropped without a "
            "word. Add the field to the aggregate, or drop it from the command."
        )
    _validate_shared_shapes(
        fragment.command,
        fragment.aggregate,
        fragment.command.fields,
        "The generated handler reads the field off the command and passes it to "
        f"{fragment.aggregate.name}.create(), which takes the shape the aggregate "
        "declares.",
    )
    unknown_on_event = sorted(
        key
        for key in fragment.event.fields
        if key != id_name and key not in fragment.aggregate.fields
    )
    if unknown_on_event:
        raise SliceGeneratorError(
            f"The event {fragment.event.name!r} carries "
            f"{', '.join(repr(key) for key in unknown_on_event)}, which the aggregate "
            f"{fragment.aggregate.name!r} does not declare. The generated create "
            "factory raises the event with every field other than "
            f"{id_name!r} read off the aggregate, so the slice would fail the moment "
            "the aggregate is created. Add the field to the aggregate, or drop it "
            "from the event."
        )
    _validate_shared_shapes(
        fragment.event,
        fragment.aggregate,
        (key for key in fragment.event.fields if key != id_name),
        "The generated create factory reads the field off the aggregate and raises "
        "the event with it, so the event takes whatever the aggregate holds.",
    )


def _validate_read_side(fragment: SliceFragment, identity: _Identity) -> None:
    """Reject an authored projection and projector that do not fit the slice."""
    if fragment.projector is not None and fragment.projection is not None:
        _validate_projection_key(fragment.projection, identity)
        _validate_projection_fields(
            fragment.projection, fragment.event, identity.field_name
        )
        if fragment.projector.for_ != fragment.projection.name:
            raise SliceGeneratorError(
                f"The projector's 'for' names {fragment.projector.for_!r}, but the "
                f"slice's projection is {fragment.projection.name!r}. They must match."
            )
        if fragment.projector.consumes != fragment.event.name:
            raise SliceGeneratorError(
                f"The projector 'consumes' {fragment.projector.consumes!r}, but the "
                f"slice's event is {fragment.event.name!r}. They must match."
            )


@dataclass(frozen=True)
class _GeneratedModule:
    """Describe one generated module by the names it binds at module level.

    Attributes:
        imported: The names the module reads from outside the slice. These are its
            imports, the annotations it writes on fields and methods, and the
            builtins it reads by bare name.
        classes: The slice's classes the module defines or imports, each as
            ``(role, name)``. The role is what the error messages call the class.
    """

    filename: str
    imported: frozenset[str]
    classes: tuple[tuple[str, str], ...]


def _field_level_names(
    role: str, fields: Mapping[str, IRField], identity: _Identity
) -> frozenset[str]:
    """Return the names a module imports or reads to declare the fields of *role*.

    Each field adds only the names its own form in :func:`_declare` writes. A module
    whose only field is ``<slug>_id`` never mentions ``str`` and leaves that name
    free.
    """
    names: set[str] = set()
    if role == "aggregate":
        names.update({"auto", identity.type_name})
    for field_name, ir_field in fields.items():
        if field_name == identity.field_name:
            names.add(identity.type_name)
        else:
            names.add(_BASE_ANNOTATION[ir_field.type])
        if ir_field.max_length is not None or ir_field.identifier:
            names.add("field")
    return frozenset(names)


def _create_factory_names(fields: Mapping[str, IRField]) -> frozenset[str]:
    """Return the names the class body reads to define the ``create`` factory.

    The factory takes every field as a plain value with its base annotation.
    """
    annotations = {_BASE_ANNOTATION[ir_field.type] for ir_field in fields.values()}
    return frozenset({"Self", "classmethod"} | annotations)


def _generated_modules(
    fragment: SliceFragment, slug: str, identity: _Identity
) -> tuple[_GeneratedModule, ...]:
    """Return the slice's modules and the names each one binds.

    A module-level binding replaces another binding of the same name only in its own
    module, so the collision check runs per module. ``commands.py`` imports
    ``Command``, so a command of that name is refused. An aggregate named ``Command``
    renders, because no module that carries the aggregate imports ``Command``.

    The names also depend on the fragment. A slice with no date field imports no
    ``date``, so an event named ``date`` renders.
    """
    name = fragment.aggregate.name
    projection = fragment.projection or _derive_projection(fragment.event, name, slug)
    aggregate_entry = ("aggregate", name)
    base_entry = ("aggregate base", f"{name}Base")
    command_entry = ("command", fragment.command.name)
    event_entry = ("event", fragment.event.name)
    handler_entry = ("command handler", f"{name}CommandHandler")
    projection_entry = (
        ("projection" if fragment.projection is not None else "derived projection"),
        projection.name,
    )
    projector_entry = (
        ("projector", fragment.projector.name)
        if fragment.projector is not None
        else ("derived projector", _derived_projector_name(name))
    )

    return (
        _GeneratedModule(
            "aggregate_base.py",
            # The module reads the builtin ``classmethod`` by bare name to decorate
            # the create factory. ``from .events import classmethod`` would rebind
            # the name. ``@classmethod`` would then call the event class, and
            # importing the generated base would raise.
            frozenset({"Aggregate"})
            | _field_level_names("aggregate", fragment.aggregate.fields, identity)
            | _create_factory_names(fragment.aggregate.fields),
            (base_entry, event_entry),
        ),
        _GeneratedModule(
            "aggregate.py",
            frozenset(),
            (aggregate_entry, base_entry),
        ),
        _GeneratedModule(
            "commands.py",
            frozenset({"Command"})
            | _field_level_names("command", fragment.command.fields, identity),
            (command_entry,),
        ),
        _GeneratedModule(
            "events.py",
            frozenset({"Event"})
            | _field_level_names("event", fragment.event.fields, identity),
            (event_entry,),
        ),
        _GeneratedModule(
            "command_handlers.py",
            # The handler method annotates its return, the new aggregate's id, with
            # the shared identity type.
            frozenset({"CommandHandler", _DOMAIN_PROXY, "handle", identity.type_name}),
            (handler_entry, aggregate_entry, command_entry),
        ),
        _GeneratedModule(
            "projection.py",
            frozenset({"Projection"})
            | _field_level_names("projection", projection.fields, identity),
            (projection_entry,),
        ),
        _GeneratedModule(
            "projectors.py",
            frozenset({"Projector", _DOMAIN_PROXY, "on"}),
            (projector_entry, aggregate_entry, event_entry, projection_entry),
        ),
    )


def _check_public_name(value: object, what: str) -> None:
    """Reject a class name that the generated code cannot read.

    ``str.isidentifier`` accepts a double-underscore name. The generated code reads
    these names inside a class body. There Python mangles a ``__name`` reference to
    ``_Class__name``, and the read misses. The compiler also binds ``__class__`` in
    any method that mentions it. An event named ``__class__`` therefore makes the
    create factory raise the enclosing aggregate class instead of the event.

    A single leading underscore stays allowed. ``class _Order(Aggregate)`` renders
    and runs.
    """
    name = _check_python_name(value, what)
    if name.startswith("__"):
        raise SliceGeneratorError(
            f"{what} {name!r} starts with two underscores. The generated code reads "
            "it inside a class body, where Python mangles the reference to "
            f"``_Class{name}`` and never finds it, and where a name such as "
            "``__class__`` is already bound to something else."
        )


def _validate_package(package: object) -> None:
    """Reject a package that is not one usable Python name.

    The generator writes the slice under ``src/<package>/``. ``add`` takes the
    package from the single ``src/<package>/domain.py`` file it finds, and that value
    is always one name. A direct caller can pass anything. A value such as
    ``../outside`` would plan files outside the package, and ``a.b`` would plan a
    folder that Python cannot import as a package.
    """
    _check_python_name(package, "This project's package")


def _validate_names(
    fragment: SliceFragment,
    elements: list[tuple[str, SliceElement]],
    modules: tuple[_GeneratedModule, ...],
    slug: str,
) -> None:
    """Reject a class name in the slice that the generated code cannot use.

    Each name must be a usable Python name, stay clear of the names imported by the
    modules that carry it, and differ from the others. The generator writes all the
    classes into one package. The command handler and projector import several of
    them into one module. The check covers the read side even when the fragment omits
    it. The generator then derives a projection and a projector with names of their
    own.
    """
    for role, element in elements:
        _check_public_name(element.name, f"The {role} name")
    if fragment.projector is not None:
        _check_public_name(fragment.projector.name, "The projector name")

    defined = _defined_class_names(fragment, elements)

    _validate_import_collisions(modules)
    _validate_local_collisions(fragment, slug)

    seen: dict[str, str] = {}
    for role, class_name in defined:
        if class_name in seen:
            raise SliceGeneratorError(
                f"The slice defines {class_name!r} twice, as its {seen[class_name]} "
                f"and as its {role}. Each of the slice's classes needs its own name."
            )
        seen[class_name] = role


def _defined_class_names(
    fragment: SliceFragment, elements: list[tuple[str, SliceElement]]
) -> list[tuple[str, str]]:
    """Return ``(role, class name)`` for every class the slice defines or derives."""
    defined = [(role, element.name) for role, element in elements]
    defined.append(("aggregate base", f"{fragment.aggregate.name}Base"))
    defined.append(("command handler", f"{fragment.aggregate.name}CommandHandler"))
    if fragment.projector is not None:
        defined.append(("projector", fragment.projector.name))
    if fragment.projection is None and fragment.projector is None:
        defined.append(
            ("derived projection", _derived_projection_name(fragment.aggregate.name))
        )
        defined.append(
            ("derived projector", _derived_projector_name(fragment.aggregate.name))
        )
    return defined


def _validate_import_collisions(modules: tuple[_GeneratedModule, ...]) -> None:
    """Reject a slice class named like an import in the module that carries it."""
    for module in modules:
        for role, class_name in module.classes:
            if class_name in module.imported:
                raise SliceGeneratorError(
                    f"The slice's {role} is named {class_name!r}, which the generated "
                    f"{module.filename} already reads under that name, as an "
                    "import, an annotation or a builtin. The class would take the "
                    "name over in that module, so the slice would inherit from, "
                    "be keyed on, be typed as, or call the wrong object. Rename it."
                )


def _validate_local_collisions(fragment: SliceFragment, slug: str) -> None:
    """Reject an aggregate, projection or event named like a local.

    The local is one that the generated method reading the class binds.
    """
    if fragment.aggregate.name in _HANDLER_LOCALS:
        raise SliceGeneratorError(
            f"The slice's aggregate is named {fragment.aggregate.name!r}, which the "
            "generated command handler binds inside the method that creates it. The "
            "method reads the aggregate class by that name, to call ``create`` on it "
            "and to ask the domain for its repository, so it would get the local "
            "instead. Rename the aggregate."
        )

    projection_name = (
        fragment.projection.name
        if fragment.projection is not None
        else _derived_projection_name(fragment.aggregate.name)
    )
    if projection_name in _PROJECTOR_LOCALS:
        raise SliceGeneratorError(
            f"The slice's projection is named {projection_name!r}, which the "
            "generated projector binds inside the method that builds the projection. "
            "The method reads the projection class by that name, so it would get the "
            "local instead. Rename the projection."
        )

    aggregate_base_locals = (
        _AGGREGATE_BASE_LOCALS | {slug} | set(fragment.aggregate.fields)
    )
    if fragment.event.name in aggregate_base_locals:
        raise SliceGeneratorError(
            f"The slice's event is named {fragment.event.name!r}, which the generated "
            "create factory already binds as a local or a parameter. The factory "
            "reads the event class by that name to raise it, so it would get the "
            "local instead. Rename the event."
        )


def _validate_shared_shapes(
    element: SliceElement,
    aggregate: SliceElement,
    field_names: Iterable[str],
    copies: str,
) -> None:
    """Reject a field two write-side elements share by name but declare differently.

    The generated code copies the value across without converting it. When the two
    declarations differ in type or bound, the receiving element rejects the value at
    run time. It can also coerce the value into a shape the fragment does not
    describe.
    """
    for field_name in sorted(field_names):
        if element.fields[field_name] != aggregate.fields[field_name]:
            raise SliceGeneratorError(
                f"{element.name!r} declares {field_name!r} in a different shape from "
                f"the aggregate {aggregate.name!r}. {copies} Declare the field the "
                "same way on both."
            )


def _validate_projection_fields(
    projection: SliceElement, event: SliceElement, id_name: str
) -> None:
    """Reject a projection field that the event does not carry in the same shape.

    A projection's non-key fields come from the event by name, with the event field's
    type and constraints (ADR-0041). The generated projector copies each one off the
    event, so a missing or different field fails when the projector handles the event.
    """
    for field_name, ir_field in projection.fields.items():
        if field_name == id_name:
            continue
        event_field = event.fields.get(field_name)
        if event_field is None:
            raise SliceGeneratorError(
                f"The projection {projection.name!r} declares {field_name!r}, which "
                f"the event {event.name!r} does not carry. The generated projector "
                f"reads every projection field off the event, so handling "
                f"{event.name!r} would fail. Drop the field or add it to the event."
            )
        if ir_field != event_field:
            raise SliceGeneratorError(
                f"The projection {projection.name!r} declares {field_name!r} in a "
                f"different shape from the event {event.name!r}, which the projector "
                "copies it from. Declare it the way the event does."
            )


def _validate_projection_key(projection: SliceElement, identity: _Identity) -> None:
    """Reject a projection not keyed on exactly the surfaced ``<slug>_id`` (ADR-0041).

    The framework adds an ``id`` key to a projection that marks none. That key, or a
    key of any other name, keys the projection on the wrong field.
    """
    id_name = identity.field_name
    keys = sorted(
        field_name
        for field_name, ir_field in projection.fields.items()
        if ir_field.identifier
    )
    if keys != [id_name]:
        found = (
            f"marks {', '.join(repr(key) for key in keys)}" if keys else "marks none"
        )
        raise SliceGeneratorError(
            f"The projection {projection.name!r} must mark exactly one identity key, "
            f"its {id_name!r} field, but {found}. The framework adds an 'id' key to a "
            "projection that marks none. The framework then reads the projection "
            "by that 'id' or by the other key, which is the wrong field."
        )

    _check_identity_length(
        projection.fields[id_name],
        f"The projection {projection.name!r}",
        "string(key)",
        identity,
    )


def _derived_projection_name(aggregate_name: str) -> str:
    return f"{aggregate_name}Summary"


def _derived_projector_name(aggregate_name: str) -> str:
    return f"{aggregate_name}Projector"


def _derive_projection(event: SliceElement, name: str, slug: str) -> SliceElement:
    id_name = f"{slug}_id"
    fields: dict[str, IRField] = {}
    for field_name, ir_field in event.fields.items():
        if field_name == id_name:
            fields[field_name] = IRField(
                kind="standard", type="String", identifier=True
            )
        else:
            fields[field_name] = ir_field
    return SliceElement(name=_derived_projection_name(name), fields=fields)


def _derive_projector(
    name: str, projection_name: str, event_name: str
) -> SliceProjector:
    return SliceProjector(
        name=_derived_projector_name(name), for_=projection_name, consumes=event_name
    )


def _declare(field_name: str, ir_field: IRField, identity: _Identity) -> str:
    """Return the declaration of one field, as ``protean upgrade`` writes it.

    A field with no default is required, so a required field states no option for it.
    """
    options: list[str] = []
    max_length = ir_field.max_length
    if ir_field.identifier:
        options.append("identifier=True")
        max_length = identity.key_length(max_length)
    if max_length is not None:
        options.append(f"max_length={max_length}")

    annotation = (
        identity.type_name
        if field_name == identity.field_name
        else _BASE_ANNOTATION[ir_field.type]
    )
    return f"{annotation} = field({', '.join(options)})" if options else annotation


def _ordered_names(fields: Mapping[str, IRField], id_name: str) -> list[str]:
    names = sorted(fields)
    if id_name in fields:
        names.remove(id_name)
        return [id_name, *names]
    return names


def _field_block(fields: Mapping[str, IRField], identity: _Identity) -> str:
    return "\n".join(
        f"    {field_name}: {_declare(field_name, fields[field_name], identity)}"
        for field_name in _ordered_names(fields, identity.field_name)
    )


def _datetime_names(fields: Mapping[str, IRField]) -> list[str]:
    names: set[str] = set()
    for f in fields.values():
        if f.type == "Date":
            names.add("date")
        elif f.type == "DateTime":
            names.add("datetime")
    return sorted(names)


def _reads_field(fields: Mapping[str, IRField]) -> bool:
    """Return whether :func:`_declare` writes a ``field()`` call for any of *fields*."""
    return any(f.identifier or f.max_length is not None for f in fields.values())


def _join_groups(groups: list[list[str]]) -> str:
    return "\n\n".join("\n".join(group) for group in groups if group)


def _render_init(name: str) -> str:
    # The package initializer stays free of side effects (ADR-0030, rule 4). A
    # re-export would run during traversal and risk the partially initialized module
    # cycle that discovery hit before.
    return (
        f'"""The {name} slice.\n\n'
        "Modules are discovered independently by ``domain.init()``. Keep this\n"
        "package initializer side-effect free so relative imports during\n"
        "traversal cannot create partially initialized-module cycles.\n"
        '"""\n'
    )


def _render_identity(name: str, identity: _Identity) -> str:
    annotation = _IDENTITY_ANNOTATION[identity.identity_type]
    imports = "import uuid\n\n" if annotation == "uuid.UUID" else ""
    return f'''"""The identity type of the {name} aggregate."""

{imports}type {identity.type_name} = {annotation}
'''


def _render_aggregate_base(
    name: str,
    slug: str,
    aggregate: SliceElement,
    event: SliceElement,
    identity: _Identity,
) -> str:
    # The generated base class is an ``Aggregate`` subclass with ``abstract=True``,
    # so ``init()`` registers nothing for it when discovery imports it. Only the
    # subclass in ``aggregate.py`` registers.
    agg_fields = aggregate.fields
    ordered_agg = _ordered_names(agg_fields, identity.field_name)

    field_lines = "\n".join(
        line
        for line in (f"    {identity.declaration}", _field_block(agg_fields, identity))
        if line
    )
    params = ", ".join(
        f"{field_name}: {_BASE_ANNOTATION[agg_fields[field_name].type]}"
        for field_name in ordered_agg
    )
    ctor_args = ", ".join(f"{field_name}={field_name}" for field_name in ordered_agg)
    event_args = "\n".join(
        f"                {field_name}={slug}.{field_name},"
        for field_name in _ordered_names(event.fields, identity.field_name)
    )

    stdlib: list[str] = []
    dt = _datetime_names(agg_fields)
    if dt:
        stdlib.append(f"from datetime import {', '.join(dt)}")
    stdlib.append("from typing import Self")

    factories = "auto, field" if _reads_field(agg_fields) else "auto"
    imports = _join_groups(
        [
            stdlib,
            [
                "from protean import Aggregate",
                f"from protean.fields import {factories}",
            ],
            [
                f"from .events import {event.name}",
                f"from .identity import {identity.type_name}",
            ],
        ]
    )

    return f'''"""Generated base for the {name} aggregate.

``protean add`` generates this file and marks it as generated, so do not edit it.
Put your invariants and behavior in ``aggregate.py``, the hand-owned subclass
(the generation-gap seam, ADR-0035).
"""

{imports}


{_class_statement(f"{name}Base", "Aggregate", "abstract=True")}
    """Generated structure and wiring for {name}. Edit the subclass, not this."""

{field_lines}

    @classmethod
    def create(cls, {params}) -> Self:
        """Create a new {name} and raise {event.name}."""
        {slug} = cls({ctor_args})

        {slug}.raise_(
            {event.name}(
{event_args}
            )
        )

        return {slug}
'''


def _render_aggregate(name: str) -> str:
    # The hand-owned subclass is the registered aggregate. The developer writes
    # invariants and behaviour there. A re-run of ``add`` leaves this file
    # as it is, so those edits are safe. The class body is a docstring only, for the
    # developer to fill in.
    return f'''"""The {name} aggregate.

Your own logic lives here. ``protean add`` never overwrites this file, so add
invariants (``@invariant.post``) and behavior as methods on the class below. The
generated structure and wiring sit in ``aggregate_base.py`` (the generation-gap
seam, ADR-0035).
"""

from .aggregate_base import {name}Base


{_class_statement(name, f"{name}Base")}
    """The {name} aggregate root."""
'''


def _render_commands(name: str, command: SliceElement, identity: _Identity) -> str:
    field_lines = _field_block(command.fields, identity)
    imports = _element_imports(command.fields, "Command")
    # The grammar allows any command name. The renderer calls only the default
    # ``Create<Name>`` command a creation command.
    command_doc = (
        f"Command to create a new {name}."
        if command.name == f"Create{name}"
        else f"Command for the {name} aggregate."
    )
    return f'''"""Commands for the {name} aggregate."""

{imports}


{_class_statement(command.name, "Command", f'part_of="{name}"')}
    """{command_doc}"""

{field_lines}
'''


def _render_events(name: str, event: SliceElement, identity: _Identity) -> str:
    field_lines = _field_block(event.fields, identity)
    imports = _element_imports(event.fields, "Event", identity)
    # The grammar allows any event name. The renderer calls only the default
    # ``<Name>Created`` event a creation event.
    event_doc = (
        f"Event emitted when a {name} is created."
        if event.name == f"{name}Created"
        else f"Event emitted by the {name} aggregate."
    )
    return f'''"""Events emitted by the {name} aggregate."""

{imports}


{_class_statement(event.name, "Event", f'part_of="{name}"')}
    """{event_doc}"""

{field_lines}
'''


def _element_imports(
    fields: Mapping[str, IRField], base: str, identity: _Identity | None = None
) -> str:
    """Return the import block of a module that declares one element.

    *identity* is given when the element carries the aggregate's identity.
    """
    stdlib: list[str] = []
    dt = _datetime_names(fields)
    if dt:
        stdlib.append(f"from datetime import {', '.join(dt)}")

    protean_group = [f"from protean import {base}"]
    if _reads_field(fields):
        protean_group.append("from protean.fields import field")

    local = [] if identity is None else [f"from .identity import {identity.type_name}"]
    return _join_groups([stdlib, protean_group, local])


def _render_command_handlers(
    name: str,
    slug: str,
    aggregate: SliceElement,
    command: SliceElement,
    identity: _Identity,
) -> str:
    create_args = ", ".join(
        f"{field_name}=command.{field_name}"
        for field_name in _ordered_names(aggregate.fields, identity.field_name)
    )

    # The handler method follows the ``handle_<command_slug>`` naming convention in
    # ``protean.core.command_handler``. For the default ``Create<Name>`` command, the
    # method keeps the name ``protean add`` has always written, built from the
    # aggregate's slug. The two slugs can differ: an aggregate named ``aB`` has the
    # slug ``a_b`` and the command ``CreateAB``, whose own slug is ``create_ab``.
    creates_by_default = command.name == f"Create{name}"
    handler = (
        f"handle_create_{slug}"
        if creates_by_default
        else f"handle_{_slug_for(command.name)}"
    )
    handler_doc = (
        f"Create a {name} from the command and persist it."
        if creates_by_default
        else f"Create a {name} from {command.name} and persist it."
    )
    signature = _wrapped(
        f"    def {handler}(",
        ("self", f"command: {command.name}"),
        f") -> {identity.type_name}:",
    )
    return f'''"""Command handlers for the {name} aggregate."""

from protean import CommandHandler, current_domain, handle

from .aggregate import {name}
from .commands import {command.name}
from .identity import {identity.type_name}


{_class_statement(f"{name}CommandHandler", "CommandHandler", f'part_of="{name}"')}
    """Handle commands for the {name} aggregate."""

    @handle({command.name})
{signature}
        """{handler_doc}

        Returns the new aggregate's id so a synchronous caller can look it up
        right after ``domain.process``.
        """
        {slug} = {name}.create({create_args})

        repo = current_domain.repository_for({name})
        repo.add({slug})

        return {slug}.{identity.field_name}
'''


def _render_projection(name: str, projection: SliceElement, identity: _Identity) -> str:
    field_lines = _field_block(projection.fields, identity)
    imports = _element_imports(projection.fields, "Projection", identity)
    return f'''"""Read-model projection for the {name} aggregate."""

{imports}


{_class_statement(projection.name, "Projection")}
    """A read-optimized view of {name} aggregates."""

{field_lines}
'''


def _class_statement(name: str, *bases: str) -> str:
    """Return a class statement, wrapped when it is longer than 88 characters."""
    return _wrapped(f"class {name}(", bases, "):")


def _wrapped(opening: str, items: tuple[str, ...], closing: str) -> str:
    """Return a statement that wraps its *items* when it is longer than 88 characters.

    The statement stays on one line when it fits. Otherwise the items move to an
    indented line of their own, or to one line each when that line is too long as
    well. ``ruff format`` wraps a header the same way. It also splits a list argument
    too long for its line, and it measures display width where this function counts
    characters.
    """
    joined = ", ".join(items)
    one_line = f"{opening}{joined}{closing}"
    if len(one_line) <= 88:
        return one_line
    outer = " " * (len(opening) - len(opening.lstrip()))
    inner = f"{outer}    "
    if len(inner) + len(joined) <= 88:
        return f"{opening}\n{inner}{joined}\n{outer}{closing}"
    exploded = "".join(f"{inner}{item},\n" for item in items)
    return f"{opening}\n{exploded}{outer}{closing}"


def _render_projectors(
    name: str,
    slug: str,
    projection: SliceElement,
    projector: SliceProjector,
    event: SliceElement,
) -> str:
    summary_args = "\n".join(
        f"            {field_name}=event.{field_name},"
        for field_name in _ordered_names(projection.fields, f"{slug}_id")
    )

    # The handler method is named after the event it consumes, as in the framework's
    # projector examples. For the default ``<Name>Created`` event, the method keeps
    # the name ``protean add`` has always written, built from the aggregate's slug.
    # The two slugs can differ: an aggregate named ``aB`` has the slug ``a_b`` and the
    # event ``ABCreated``, whose own slug is ``ab``.
    created_by_default = event.name == f"{name}Created"
    handler = (
        f"on_{slug}_created" if created_by_default else f"on_{_slug_for(event.name)}"
    )
    summary_doc = (
        f"Create a {projection.name} when a {name} is created."
        if created_by_default
        else f"Create a {projection.name} on {event.name}."
    )
    return f'''"""Projector that keeps {projection.name} up to date."""

from protean import Projector, current_domain, on

from .aggregate import {name}
from .events import {event.name}
from .projection import {projection.name}


{_class_statement(projector.name, "Projector", f"projector_for={projection.name}", f"aggregates=[{name}]")}
    """Update the {projection.name} projection from {name} events."""

    @on({event.name})
    def {handler}(self, event: {event.name}) -> None:
        """{summary_doc}"""
        summary = {projection.name}(
{summary_args}
        )

        repo = current_domain.repository_for({projection.name})
        repo.add(summary)
'''
