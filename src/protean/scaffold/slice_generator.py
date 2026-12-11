"""Generate the files of a vertical slice from a slice-shaped IR fragment."""

from __future__ import annotations

import keyword
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.scaffold.change_plan import (
    OWNERSHIP_GENERATED,
    OWNERSHIP_HAND_OWNED,
    ChangePlan,
    CreateFileOperation,
)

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
# with no rendered constraint, such as a plain ``String`` ``<slug>_id`` on the event,
# declares itself with one directly.
_BASE_ANNOTATION: dict[str, str] = {
    "String": "str",
    "Text": "str",
    "Integer": "int",
    "Float": "float",
    "Boolean": "bool",
    "Date": "date",
    "DateTime": "datetime",
    "Identifier": "str",
}


# A field named like a public member of its element's base class shadows that
# member. Pydantic then warns "shadows an attribute in parent". The framework often
# needs the shadowed member: an aggregate field named ``raise_`` leaves the generated
# create factory unable to raise its event.
_BASE_CLASSES: dict[str, type] = {
    "aggregate": BaseAggregate,
    "command": BaseCommand,
    "event": BaseEvent,
    "projection": BaseProjection,
}

# The renderers emit a nested options class of this name, so no field may take it.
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


# Each IR field ``type`` pairs with exactly one ``kind`` (ADR-0041). The generator
# reads both. It would render a mismatched pair without an error, as something the
# fragment does not say. A ``standard``/``Identifier`` entry renders as a plain
# ``str``, and an ``identifier``/``String`` entry as an ``Identifier``.
_KIND_FOR_TYPE: dict[str, str] = {
    "String": "standard",
    "Text": "text",
    "Integer": "standard",
    "Float": "standard",
    "Boolean": "standard",
    "Date": "standard",
    "DateTime": "standard",
    "Identifier": "identifier",
}

# ``max_length`` applies to the string-based types only (ADR-0041). The renderers
# drop it on any other type.
_BOUNDED_TYPES = frozenset({"String", "Text"})

# An authored ``id`` on the aggregate may take only these ``(kind, type)`` pairs.
# Only these pairs render the ``id`` the fragment declares. The registered subclass in ``aggregate.py``
# replaces an authored ``id`` with the framework identity field, which holds a string,
# an integer or a UUID. An ``id`` of any other type renders a create factory whose
# ``id`` parameter the aggregate rejects at runtime.
#
# ``Integer`` is left out, although the identity field holds an integer. The create
# factory passes the id into the event's surfaced ``<slug>_id``. The v1 string-id
# profile makes that field a String or an Identifier (ADR-0041). Both hold a string
# (see ``_carries_aggregate_id``). A String reference rejects an ``int`` outright. An
# Identifier reference coerces the ``int``. The event and the projection then carry
# ``"1"`` where the aggregate's id is ``1``.
_IDENTITY_SHAPES = (
    ("standard", "String"),
    ("identifier", "Identifier"),
)

# The create factory assigns the event's surfaced reference a UUID4 string, the
# identity default of ADR-0041's v1. A bounded String holds it only from this bound up.
_IDENTITY_LENGTH = 36


class SliceGeneratorError(Exception):
    """Signal a fragment that the generator cannot promote to a slice.

    The message names the problem, so the CLI, the MCP tool or the model parser can
    show it to a person.
    """


@dataclass(frozen=True)
class IRField:
    """Hold one field's IR entry in ADR-0041's field vocabulary.

    Attributes:
        kind: ``"standard"``, ``"text"`` or ``"identifier"``.
        type: A primitive type name from ``_BASE_ANNOTATION``, such as ``"String"``
            or ``"Integer"``.
        required: True on every authored field. False on the projection's identity
            key, which takes the framework identity default.
            :func:`generate_slice_plan` raises on any other combination.
        max_length: Set only on ``String`` and ``Text``.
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
    The surfaced ``<slug>_id`` becomes its ``Identifier`` key. The generator also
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


def generate_slice_plan(
    fragment: SliceFragment, package: str, domain_var: str
) -> ChangePlan:
    """Promote *fragment* to a create-only :class:`ChangePlan` for one slice.

    The slice holds the aggregate, its create command, its created event, the command
    handler, a projector and its read-model projection. The aggregate follows the
    generation-gap pattern: a generated base class and a hand-owned subclass
    (ADR-0035). ``protean verify`` passes on the applied slice. ``protean add`` also
    builds a default fragment and calls this function. Both authoring tools therefore
    share one set of renderers.

    The slice directory takes the aggregate's snake_case ``<slug>`` as its name. The
    id field takes the slug as its prefix. The generator derives the slug from the
    aggregate name the way ``protean add`` does, unless ``fragment.slug`` is set. The
    generator sorts fields by name and puts the surfaced ``<slug>_id`` first where it
    appears. Field order is not part of the contract (ADR-0041).

    Args:
        fragment: The slice-shaped IR fragment, from a parsed event model or from
            ``protean add``.
        package: The project's import-root package.
        domain_var: The variable the composition root binds the ``Domain`` to.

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
              reserves.

            Or the fragment does not line up:

            - a field has an unsupported type;
            - a field's required flag differs from ADR-0041, which makes every
              authored field required and the projection's key optional;
            - the aggregate declares an ``id`` field in a shape that cannot reach
              the event's surfaced reference;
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
    _validate(fragment, slug, package, domain_var)

    projection = fragment.projection or _derive_projection(fragment.event, name, slug)
    projector = fragment.projector or _derive_projector(
        name, projection.name, fragment.event.name
    )

    files: tuple[tuple[str, str, str], ...] = (
        ("__init__.py", _render_init(name), OWNERSHIP_HAND_OWNED),
        (
            "aggregate_base.py",
            _render_aggregate_base(name, slug, fragment.aggregate, fragment.event),
            OWNERSHIP_GENERATED,
        ),
        (
            "aggregate.py",
            _render_aggregate(name, package, domain_var),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "commands.py",
            _render_commands(name, slug, package, domain_var, fragment.command),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "events.py",
            _render_events(name, slug, package, domain_var, fragment.event),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "command_handlers.py",
            _render_command_handlers(
                name, slug, package, domain_var, fragment.aggregate, fragment.command
            ),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "projection.py",
            _render_projection(name, slug, package, domain_var, projection),
            OWNERSHIP_HAND_OWNED,
        ),
        (
            "projectors.py",
            _render_projectors(
                name, slug, package, domain_var, projection, projector, fragment.event
            ),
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


def _carries_aggregate_id(ir_field: IRField) -> bool:
    """Return whether *ir_field* can hold the aggregate's id.

    The generated create factory assigns the aggregate's id, a UUID string under the
    identity default of ADR-0041's v1. An ``Identifier`` holds it, and so does a
    ``String`` with no ``max_length`` or a bound that fits the id. Any other type
    rejects a string outright.
    """
    if ir_field.kind == "identifier":
        return ir_field.type == "Identifier"
    if ir_field.type != "String":
        return False
    return ir_field.max_length is None or ir_field.max_length >= _IDENTITY_LENGTH


def _validate(
    fragment: SliceFragment, slug: str, package: str, domain_var: str
) -> None:
    """Reject a fragment that would render code that does not compile or verify."""
    id_name = f"{slug}_id"

    _validate_package(package)
    # The slug check puts the domain variable in a set, and a non-string one can be
    # unhashable, so its type is checked first. ``_validate_domain_var`` checks the
    # name itself once the modules are known.
    _check_string(domain_var, "This project's domain variable")
    _validate_slug(fragment, slug, domain_var)

    elements = _slice_elements(fragment)
    for role, element, label in _field_checks(fragment, elements):
        _validate_element_fields(role, element, label)

    if (fragment.projection is None) != (fragment.projector is None):
        raise SliceGeneratorError(
            "A slice's read side is a projection and a projector together, or "
            "neither. Provide both or omit both; when both are omitted the generator "
            "derives the default read side from the event."
        )

    modules = _generated_modules(fragment, slug)
    _validate_domain_var(domain_var, modules)
    _validate_names(fragment, elements, domain_var, modules, slug)

    _validate_aggregate_id(fragment, slug, id_name)
    _validate_event_id(fragment, id_name)
    _validate_write_side(fragment, id_name)
    _validate_read_side(fragment, id_name)


def _validate_slug(fragment: SliceFragment, slug: str, domain_var: str) -> None:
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
    if slug in {_HANDLER_LOCAL, domain_var}:
        raise SliceGeneratorError(
            f"The aggregate name {fragment.aggregate.name!r} derives the slug "
            f"{slug!r}, which the generated command handler already binds: it holds "
            f"the repository in {_HANDLER_LOCAL!r} and reaches the domain through "
            f"{domain_var!r}. The handler would then call the wrong object. Choose "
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
    ``defaults`` is free on an event and a member of ``BaseProjection``.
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
            "identity key and is also marked required. The key takes the "
            "framework identity default, so ADR-0041 leaves it without the "
            "flag and the generator renders it without one. Drop the flag."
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
    """Reject a field type, kind or ``max_length`` outside ADR-0041."""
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
            "generator reads both, so the pair would render a field the "
            "fragment does not describe."
        )
    if ir_field.max_length is not None and ir_field.type not in _BOUNDED_TYPES:
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} sets max_length on a "
            f"{ir_field.type!r}, which takes no length bound. The renderers "
            "would drop it. Remove it, or declare the field as a String or "
            "Text."
        )
    if ir_field.max_length is not None and not _is_positive_int(ir_field.max_length):
        raise SliceGeneratorError(
            f"Field {field_name!r} on {element.name!r} sets max_length to "
            f"{ir_field.max_length!r}. ADR-0041 takes a positive integer, "
            "which is what the renderers write into the generated field."
        )


def _validate_aggregate_id(fragment: SliceFragment, slug: str, id_name: str) -> None:
    """Reject aggregate fields that clash with the identity the factory passes on."""
    if id_name in fragment.aggregate.fields:
        raise SliceGeneratorError(
            f"The aggregate {fragment.aggregate.name!r} declares {id_name!r}, which "
            "is the name the event uses for the aggregate's own id. The generated "
            f"create factory raises the event with {id_name}={slug}.id, so the "
            "authored field's value would be dropped without a word. Rename the "
            "field, or drop it and let the framework identity stand."
        )

    aggregate_id = fragment.aggregate.fields.get("id")
    if aggregate_id is not None:
        if (aggregate_id.kind, aggregate_id.type) not in _IDENTITY_SHAPES:
            raise SliceGeneratorError(
                f"The aggregate {fragment.aggregate.name!r} declares 'id' as a "
                f"{aggregate_id.type}. 'id' is the aggregate's own identity, and the "
                "generated create factory passes it straight to the event's "
                f"{id_name!r}, which holds a string (ADR-0041). A Date or a Float id "
                "is rejected when the aggregate is built, an Integer one does not "
                "reach the event as the integer it asks for, and any other shape is "
                "dropped without a word. Declare 'id' as a String or an Identifier, "
                "or drop it and let the framework identity stand."
            )
        if aggregate_id.max_length is not None:
            raise SliceGeneratorError(
                f"The aggregate {fragment.aggregate.name!r} bounds its 'id' field at "
                f"{aggregate_id.max_length}. The registered subclass takes 'id' from "
                "the framework identity, which replaces the declaration, so the bound "
                "would be dropped without a word. Drop the bound."
            )


def _validate_event_id(fragment: SliceFragment, id_name: str) -> None:
    """Reject an event whose id field cannot carry the aggregate's identity."""
    aggregate_id = fragment.aggregate.fields.get("id")
    event_id_field = fragment.event.fields.get(id_name)
    if event_id_field is None:
        raise SliceGeneratorError(
            f"The event {fragment.event.name!r} must declare the {id_name!r} field "
            "that carries the aggregate's identity, so the generated create factory "
            f"can set it from the aggregate's id. Add a {id_name!r} field to the event."
        )
    if not _carries_aggregate_id(event_id_field):
        raise SliceGeneratorError(
            f"The event {fragment.event.name!r} declares {id_name!r} as a field that "
            "cannot hold the aggregate's id, which the generated create factory "
            f"assigns to it. Declare {id_name!r} as an Identifier, or as a String "
            f"with no max_length or one of at least {_IDENTITY_LENGTH}."
        )
    # The check above allows any bound that fits the identity default, a UUID string
    # (ADR-0041, v1). When the aggregate declares its own ``id``, the create factory
    # takes the id from its caller. The aggregate then accepts an id past the bound.
    # The event rejects that id when the factory raises the event.
    if aggregate_id is not None and event_id_field.max_length is not None:
        raise SliceGeneratorError(
            f"The event {fragment.event.name!r} bounds {id_name!r} at "
            f"{event_id_field.max_length}, and the aggregate "
            f"{fragment.aggregate.name!r} declares its own 'id', so the id comes "
            "from whoever calls the generated create factory rather than from the "
            "framework identity. An id longer than the bound is built onto the "
            f"aggregate and then rejected when the event is raised. Drop the bound "
            f"on {id_name!r}, or drop the aggregate's 'id' and let the framework "
            "identity stand."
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


def _validate_read_side(fragment: SliceFragment, id_name: str) -> None:
    """Reject an authored projection and projector that do not fit the slice."""
    if fragment.projector is not None and fragment.projection is not None:
        _validate_projection_key(fragment.projection, id_name)
        _validate_projection_fields(fragment.projection, fragment.event, id_name)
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
        imports_domain: Whether the module imports the project's domain variable.
    """

    filename: str
    imported: frozenset[str]
    classes: tuple[tuple[str, str], ...]
    imports_domain: bool


def _field_level_names(fields: Mapping[str, IRField]) -> frozenset[str]:
    """Return the names a module imports or reads to declare *fields*.

    Each field adds only the names its own form in :func:`_declare` writes. An
    identifier field renders ``Identifier(...)`` and a text field ``Text(...)``, and
    neither reads a plain annotation. A module whose fields all take those two forms
    never mentions ``str`` and leaves that name free.
    """
    names: set[str] = set()
    for ir_field in fields.values():
        if ir_field.kind == "identifier":
            names.add("Identifier")
        elif ir_field.type == "Text":
            names.add("Text")
        elif ir_field.type == "String" and ir_field.max_length is not None:
            names.update({"Annotated", "Field", "str"})
        else:
            names.add(_BASE_ANNOTATION[ir_field.type])
    return frozenset(names)


def _create_parameter_names(fields: Mapping[str, IRField]) -> frozenset[str]:
    """Return the annotations the generated ``create`` factory's parameters read.

    The factory takes every field as a plain value with its base annotation. An
    ``Identifier`` field, for example, declares ``Identifier(...)`` but arrives as
    ``str``.
    """
    return frozenset(_BASE_ANNOTATION[ir_field.type] for ir_field in fields.values())


def _generated_modules(
    fragment: SliceFragment, slug: str
) -> tuple[_GeneratedModule, ...]:
    """Return the slice's modules and the names each one binds.

    A module-level binding replaces another binding of the same name only in its own
    module, so the collision check runs per module. ``aggregate_base.py`` imports
    ``BaseAggregate``. It is the one generated module that never imports the
    project's domain. A project that binds its domain to ``BaseAggregate`` therefore
    renders. An event of that name does not, because ``aggregate_base.py`` imports the
    event as well.

    The names also depend on the fragment. A slice with no date field imports no
    ``date``. A project that binds its domain to ``date`` then renders and must keep
    working.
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
            frozenset({"BaseAggregate", "Self", "classmethod"})
            | _field_level_names(fragment.aggregate.fields)
            | _create_parameter_names(fragment.aggregate.fields),
            (base_entry, event_entry),
            imports_domain=False,
        ),
        _GeneratedModule(
            "aggregate.py",
            frozenset(),
            (aggregate_entry, base_entry),
            imports_domain=True,
        ),
        _GeneratedModule(
            "commands.py",
            _field_level_names(fragment.command.fields),
            (command_entry,),
            imports_domain=True,
        ),
        _GeneratedModule(
            "events.py",
            _field_level_names(fragment.event.fields),
            (event_entry,),
            imports_domain=True,
        ),
        _GeneratedModule(
            "command_handlers.py",
            # The handler method annotates its return, the new aggregate's id, as
            # ``str``, though the module declares no fields.
            frozenset({"handle", "str"}),
            (handler_entry, aggregate_entry, command_entry),
            imports_domain=True,
        ),
        _GeneratedModule(
            "projection.py",
            _field_level_names(projection.fields),
            (projection_entry,),
            imports_domain=True,
        ),
        _GeneratedModule(
            "projectors.py",
            frozenset({"on"}),
            (projector_entry, aggregate_entry, event_entry, projection_entry),
            imports_domain=True,
        ),
    )


def _check_public_name(value: object, what: str) -> None:
    """Reject a class name or domain variable that the generated code cannot read.

    ``str.isidentifier`` accepts a double-underscore name. The generated code reads
    these names inside a class body. There Python mangles a ``__name`` reference to
    ``_Class__name``, and the read misses. The compiler also binds ``__class__`` in
    any method that mentions it. An event named ``__class__`` therefore makes the
    create factory raise the enclosing aggregate class instead of the event.

    A single leading underscore stays allowed. ``_domain = Domain(...)`` is an
    ordinary private composition root. ``from pkg.domain import _domain`` with
    ``@_domain.aggregate`` renders and runs.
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

    The generator writes the slice under ``src/<package>/``. Every
    ``from <package>.<module> import ...`` line in the generated modules starts with
    the package. ``add`` takes the package from the single ``src/<package>/domain.py``
    file it finds, and that value is always one name. A direct caller can pass
    anything. A value such as ``../outside`` or ``a.b`` would plan files outside the
    package and write an import that does not parse.
    """
    _check_python_name(package, "This project's package")


def _validate_domain_var(
    domain_var: str, modules: tuple[_GeneratedModule, ...]
) -> None:
    """Reject a domain variable that a generated module would read as another name.

    Most generated modules import the domain variable. The handler and projector read
    it inside their methods. The domain variable can share a name with a local of
    those methods, or with a name imported by a module that imports the domain. The
    read then resolves to the local or to the other import. For example, when the
    composition root binds ``repo = Domain(...)``, the generator writes
    ``repo = repo.repository_for(...)``. That line raises ``UnboundLocalError``.
    """
    _check_public_name(domain_var, "This project's domain variable")
    if domain_var in _HANDLER_LOCALS | _PROJECTOR_LOCALS:
        raise SliceGeneratorError(
            f"This project binds its domain to {domain_var!r}, which the generated "
            "command handler and projector bind as a local or a parameter. The "
            "generated code reads the domain by that name, so it would get the local "
            "instead. Rename the domain variable in the composition root."
        )
    for module in modules:
        if module.imports_domain and domain_var in module.imported:
            raise SliceGeneratorError(
                f"This project binds its domain to {domain_var!r}, which the "
                f"generated {module.filename} already reads under that name, as an "
                "import or as an annotation. Importing the domain would take "
                "the name over in that module. Rename the domain variable in the "
                "composition root."
            )


def _validate_names(
    fragment: SliceFragment,
    elements: list[tuple[str, SliceElement]],
    domain_var: str,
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

    # Each of the slice's classes is defined or imported in a module that also
    # imports the domain. A class named like the domain variable therefore always
    # collides.
    for role, class_name in defined:
        if class_name == domain_var:
            raise SliceGeneratorError(
                f"The slice's {role} is named {class_name!r}, which is also this "
                "project's domain variable. The module that carries the class imports "
                "the domain under that name, so one would take the name over from the "
                "other. Rename it."
            )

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
                    "register against, be keyed on, be typed as, or be decorated "
                    "with the wrong object. Rename it."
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


def _validate_projection_key(projection: SliceElement, id_name: str) -> None:
    """Reject a projection not keyed on exactly the surfaced ``<slug>_id`` (ADR-0041).

    The framework rejects a projection with no identifier. A key of any other name
    keys the projection on the wrong field.
    """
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
            f"its {id_name!r} field, but {found}. The framework rejects a projection "
            "without an identifier, and any other key reads the projection on the "
            "wrong field."
        )

    key_field = projection.fields[id_name]
    if key_field.kind != "identifier" or not _carries_aggregate_id(key_field):
        raise SliceGeneratorError(
            f"The projection {projection.name!r} declares its {id_name!r} key as a "
            "field that cannot hold the aggregate's id, which the projector copies "
            f"from the event. Declare {id_name!r} as an Identifier."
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
                kind="identifier", type="Identifier", identifier=True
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


def _declare(ir_field: IRField) -> str:
    """Return the declaration of one field in its per-field form (ADR-0041)."""
    if ir_field.kind == "identifier":
        if ir_field.identifier:
            return "Identifier(identifier=True)"
        return "Identifier(required=True)"
    if ir_field.type == "Text":
        if ir_field.max_length is not None:
            return f"Text(required=True, max_length={ir_field.max_length})"
        return "Text(required=True)"
    # Neither annotation form carries the ``min_length=1`` floor that the
    # ``String(...)`` field factory puts on a required ``String``, so generated
    # ``String`` fields accept ``""``. ``protean add`` has always written them this
    # way. A change has to change the bounded and unbounded forms together.
    if ir_field.type == "String" and ir_field.max_length is not None:
        return f"Annotated[str, Field(max_length={ir_field.max_length})]"
    return _BASE_ANNOTATION[ir_field.type]


def _ordered_names(fields: Mapping[str, IRField], slug: str) -> list[str]:
    id_name = f"{slug}_id"
    names = sorted(fields)
    if id_name in fields:
        names.remove(id_name)
        return [id_name, *names]
    return names


def _field_block(fields: Mapping[str, IRField], slug: str) -> str:
    return "\n".join(
        f"    {field_name}: {_declare(fields[field_name])}"
        for field_name in _ordered_names(fields, slug)
    )


def _event_value(field_name: str, slug: str) -> str:
    if field_name == f"{slug}_id":
        return f"{slug}.id"
    return f"{slug}.{field_name}"


def _uses_annotated(fields: Mapping[str, IRField]) -> bool:
    return any(f.type == "String" and f.max_length is not None for f in fields.values())


def _datetime_names(fields: Mapping[str, IRField]) -> list[str]:
    names: set[str] = set()
    for f in fields.values():
        if f.type == "Date":
            names.add("date")
        elif f.type == "DateTime":
            names.add("datetime")
    return sorted(names)


def _protean_field_names(fields: Mapping[str, IRField]) -> list[str]:
    names: set[str] = set()
    for f in fields.values():
        if f.kind == "identifier":
            names.add("Identifier")
        elif f.type == "Text":
            names.add("Text")
    return sorted(names)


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


def _render_aggregate_base(
    name: str, slug: str, aggregate: SliceElement, event: SliceElement
) -> str:
    # The generated base class is an undecorated ``BaseAggregate`` subclass with
    # ``abstract=True``, so ``init()`` registers nothing for it when discovery
    # imports it. Only the decorated subclass in ``aggregate.py`` registers. A
    # re-run of ``add`` refreshes this file.
    agg_fields = aggregate.fields
    ordered_agg = _ordered_names(agg_fields, slug)

    field_lines = _field_block(agg_fields, slug)
    params = ", ".join(
        f"{field_name}: {_BASE_ANNOTATION[agg_fields[field_name].type]}"
        for field_name in ordered_agg
    )
    ctor_args = ", ".join(f"{field_name}={field_name}" for field_name in ordered_agg)
    event_args = "\n".join(
        f"                {field_name}={_event_value(field_name, slug)},"
        for field_name in _ordered_names(event.fields, slug)
    )

    stdlib: list[str] = []
    dt = _datetime_names(agg_fields)
    if dt:
        stdlib.append(f"from datetime import {', '.join(dt)}")
    typing_names = (["Annotated"] if _uses_annotated(agg_fields) else []) + ["Self"]
    stdlib.append(f"from typing import {', '.join(typing_names)}")

    third_party = ["from pydantic import Field"] if _uses_annotated(agg_fields) else []

    protean_group = ["from protean.core.aggregate import BaseAggregate"]
    protean_fields = _protean_field_names(agg_fields)
    if protean_fields:
        protean_group.append(f"from protean.fields import {', '.join(protean_fields)}")

    imports = _join_groups(
        [stdlib, third_party, protean_group, [f"from .events import {event.name}"]]
    )

    return f'''"""Generated base for the {name} aggregate.

``protean add`` generates this file and refreshes it on every re-run, so do not
edit it. Put your invariants and behavior in ``aggregate.py``, the hand-owned
subclass a re-run never overwrites (the generation-gap seam, ADR-0035).
"""

{imports}


class {name}Base(BaseAggregate, abstract=True):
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


def _render_aggregate(name: str, package: str, domain_var: str) -> str:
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

from {package}.domain import {domain_var}

from .aggregate_base import {name}Base


@{domain_var}.aggregate
class {name}({name}Base):
    """The {name} aggregate root."""
'''


def _render_commands(
    name: str, slug: str, package: str, domain_var: str, command: SliceElement
) -> str:
    field_lines = _field_block(command.fields, slug)
    imports = _message_imports(command.fields, package, domain_var)
    # The grammar allows any command name. The renderer calls only the default
    # ``Create<Name>`` command a creation command.
    command_doc = (
        f"Command to create a new {name}."
        if command.name == f"Create{name}"
        else f"Command for the {name} aggregate."
    )
    return f'''"""Commands for the {name} aggregate."""

{imports}


@{domain_var}.command(part_of="{name}")
class {command.name}:
    """{command_doc}"""

{field_lines}
'''


def _render_events(
    name: str, slug: str, package: str, domain_var: str, event: SliceElement
) -> str:
    field_lines = _field_block(event.fields, slug)
    imports = _message_imports(event.fields, package, domain_var)
    # The grammar allows any event name. The renderer calls only the default
    # ``<Name>Created`` event a creation event.
    event_doc = (
        f"Event emitted when a {name} is created."
        if event.name == f"{name}Created"
        else f"Event emitted by the {name} aggregate."
    )
    return f'''"""Events emitted by the {name} aggregate."""

{imports}


@{domain_var}.event(part_of="{name}")
class {event.name}:
    """{event_doc}"""

{field_lines}
'''


def _message_imports(
    fields: Mapping[str, IRField], package: str, domain_var: str
) -> str:
    stdlib: list[str] = []
    dt = _datetime_names(fields)
    if dt:
        stdlib.append(f"from datetime import {', '.join(dt)}")
    if _uses_annotated(fields):
        stdlib.append("from typing import Annotated")

    third_party = ["from pydantic import Field"] if _uses_annotated(fields) else []

    protean_fields = _protean_field_names(fields)
    protean_group = (
        [f"from protean.fields import {', '.join(protean_fields)}"]
        if protean_fields
        else []
    )

    return _join_groups(
        [
            stdlib,
            third_party,
            protean_group,
            [f"from {package}.domain import {domain_var}"],
        ]
    )


def _render_command_handlers(
    name: str,
    slug: str,
    package: str,
    domain_var: str,
    aggregate: SliceElement,
    command: SliceElement,
) -> str:
    create_args = ", ".join(
        f"{field_name}=command.{field_name}"
        for field_name in _ordered_names(aggregate.fields, slug)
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
    return f'''"""Command handlers for the {name} aggregate."""

from protean import handle

from {package}.domain import {domain_var}

from .aggregate import {name}
from .commands import {command.name}


@{domain_var}.command_handler(part_of="{name}")
class {name}CommandHandler:
    """Handle commands for the {name} aggregate."""

    @handle({command.name})
    def {handler}(self, command: {command.name}) -> str:
        """{handler_doc}

        Returns the new aggregate's id so a synchronous caller can look it up
        right after ``domain.process``.
        """
        {slug} = {name}.create({create_args})

        repo = {domain_var}.repository_for({name})
        repo.add({slug})

        return {slug}.id
'''


def _render_projection(
    name: str, slug: str, package: str, domain_var: str, projection: SliceElement
) -> str:
    field_lines = _field_block(projection.fields, slug)
    imports = _projection_imports(projection.fields, package, domain_var)
    return f'''"""Read-model projection for the {name} aggregate."""

{imports}


@{domain_var}.projection
class {projection.name}:
    """A read-optimized view of {name} aggregates."""

{field_lines}
'''


def _projection_imports(
    fields: Mapping[str, IRField], package: str, domain_var: str
) -> str:
    """Return the import block for a projection.

    A projection always has an ``Identifier`` key. ``protean.fields`` and
    ``pydantic`` therefore share one import group, with ``protean.fields`` first.
    ``protean add`` has always written this layout.
    """
    stdlib: list[str] = []
    dt = _datetime_names(fields)
    if dt:
        stdlib.append(f"from datetime import {', '.join(dt)}")
    if _uses_annotated(fields):
        stdlib.append("from typing import Annotated")

    middle: list[str] = []
    protean_fields = _protean_field_names(fields)
    if protean_fields:
        middle.append(f"from protean.fields import {', '.join(protean_fields)}")
    if _uses_annotated(fields):
        middle.append("from pydantic import Field")

    return _join_groups(
        [stdlib, middle, [f"from {package}.domain import {domain_var}"]]
    )


def _render_projectors(
    name: str,
    slug: str,
    package: str,
    domain_var: str,
    projection: SliceElement,
    projector: SliceProjector,
    event: SliceElement,
) -> str:
    summary_args = "\n".join(
        f"            {field_name}=event.{field_name},"
        for field_name in _ordered_names(projection.fields, slug)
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

from protean.core.projector import on

from {package}.domain import {domain_var}

from .aggregate import {name}
from .events import {event.name}
from .projection import {projection.name}


@{domain_var}.projector(projector_for={projection.name}, aggregates=[{name}])
class {projector.name}:
    """Update the {projection.name} projection from {name} events."""

    @on({event.name})
    def {handler}(self, event: {event.name}) -> None:
        """{summary_doc}"""
        summary = {projection.name}(
{summary_args}
        )

        repo = {domain_var}.repository_for({projection.name})
        repo.add(summary)
'''
