"""Parse and emit the textual event-model grammar (ADR-0041) for one slice.

Parsing and emitting are inverses over the covered subset.
``tests/scaffold/test_model_parser.py`` checks this with a round trip (IR to
text to IR) at build time. Nothing keeps the two in step at run time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from keyword import iskeyword
from typing import Any

from protean import Aggregate, Command, Event, Projection
from protean.fields.resolved import GENERATED_UUID_TEXT_LENGTH
from protean.scaffold.slice_generator import split_words
from protean.utils.inflection import underscore

__all__ = ["ModelEmitError", "ModelParseError", "emit_model", "parse_model"]


class ModelParseError(Exception):
    """Model text that violates the grammar or a reference between blocks.

    Args:
        message: What is wrong, without the line number.
        line: 1-based number of the line the violation is reported at.
    """

    def __init__(self, message: str, line: int) -> None:
        self.line = line
        super().__init__(f"line {line}: {message}")


class ModelEmitError(Exception):
    """IR cluster, an aggregate with its elements, that the grammar cannot express.

    The emitter raises it for a covered participant or field it cannot write as
    text.
    """


# Maps each grammar type token to its IR field ``kind`` and ``type``.
_TYPE_TABLE: dict[str, tuple[str, str]] = {
    "string": ("standard", "String"),
    "integer": ("standard", "Integer"),
    "float": ("standard", "Float"),
    "boolean": ("standard", "Boolean"),
    "date": ("standard", "Date"),
    "datetime": ("standard", "DateTime"),
}

# Type tokens that left the grammar (ADR-0050), with the message that names the
# replacement. The generic unknown-type error lists only the current tokens.
_REMOVED_TYPES: dict[str, str] = {
    "text": "field type 'text' left the grammar; write 'string' instead",
    "identifier": (
        "field type 'identifier' left the grammar; write 'string', or "
        "'string(key)' for a projection key"
    ),
}

# Values from an IR field entry arrive as ``Any``. The emitter looks this table
# up with them, so the key type is loose.
_REVERSE_TYPE_TABLE: dict[tuple[Any, Any], str] = {
    value: key for key, value in _TYPE_TABLE.items()
}

_BLOCK_KEYWORDS = frozenset(
    {"aggregate", "command", "event", "projection", "projector"}
)


def _inherited_members(cls: type) -> frozenset[str]:
    """Return the public members that *cls* declares or inherits.

    The function reads the set from the class, so a member added to a base
    class joins it.
    Underscore members are left out, because the parser refuses a field name with
    a leading underscore.
    """
    return frozenset(name for name in dir(cls) if not name.startswith("_"))


# Names that each block's base class already declares, plus grammar names.
# Promotion writes model fields as class attributes. A field with an inherited
# member's name breaks without an error, in one of three ways:
# - The field value hides the method on the instance. A ``raise_`` field makes
#   ``self.raise_(event)`` a string, so the generated ``create`` cannot publish
#   its event.
# - The inherited descriptor wins and the field value is lost (``state_``).
# - The model drops the field (``meta_``).
#
# The grammar also reserves ``create``, the generated aggregate factory (ADR-0035,
# ADR-0041), and ``Meta``. Protean refuses any class attribute named ``Meta`` as
# an inner options class, so a ``Meta`` field fails at class creation once it is
# written as an assignment or given a default. The grammar reserves ``id`` on an aggregate. Identity injection stands down
# only for a field marked ``identifier``. An authored plain ``id`` leaves
# injection on, and the injected ``Auto`` field overwrites it. The authored ``id``
# then never reaches the IR.
_RESERVED_FIELD_NAMES: dict[str, frozenset[str]] = {
    "aggregate": _inherited_members(Aggregate) | {"Meta", "create", "id"},
    "command": _inherited_members(Command) | {"Meta"},
    "event": _inherited_members(Event) | {"Meta"},
    "projection": _inherited_members(Projection) | {"Meta"},
}

# Field-entry keys the grammar expresses or can drop. ``max_length`` and
# ``identifier`` map to grammar constraints. ``required`` is the grammar
# default. ``description`` is documentation, so the grammar drops it.
# ``min_length`` needs the value check in ``_emit_field``. Any other key means the
# field carries something the grammar cannot express.
_EXPRESSIBLE_FIELD_KEYS = frozenset(
    {
        "kind",
        "type",
        "required",
        "identifier",
        "max_length",
        "min_length",
        "description",
    }
)

# Element options the grammar covers, with the value promotion fills in. ADR-0041
# lists them among the derived keys. The grammar has no option syntax. A cluster
# with other option values is outside the covered subset. Dropping
# ``is_event_sourced: true`` or a projection's ``cache`` would emit a model that
# promotes back to a slice with different runtime behaviour.
#
# ``_option_defaults`` computes ``schema_name`` and ``stream_category`` from the
# element and domain names. The emitter compares them too. A hand-set
# ``stream_category`` changes event routing, and an IR ``schema_name`` that
# differs from the derived name changes persistence. The emitter refuses a
# cluster with an option key missing from this table, so a new framework option
# is refused and never guessed.
_DEFAULT_OPTIONS: dict[str, dict[str, Any]] = {
    "aggregate": {
        "auto_add_id_field": True,
        "fact_events": False,
        "is_event_sourced": False,
        "limit": 100,
        "provider": "default",
    },
    "projection": {
        "cache": None,
        "externally_populated": False,
        "limit": 100,
        "order_by": [],
        "provider": "default",
    },
}

# The IR records some options under a key that differs from the class keyword:
# the database under ``provider`` and event sourcing under ``is_event_sourced``.
# Error messages use the class keyword.
_CLASS_KEYWORD_NAMES: dict[str, str] = {
    "provider": "database",
    "is_event_sourced": "event_sourced",
}

# Keys the grammar accounts for on each participant. ``description`` is
# documentation, dropped as a field's is. Promotion fills the identity and
# location keys (``fqn``, ``module``, ``element_type``, ``part_of``,
# ``__type__``, ``__version__``, ``identity_field``), per ADR-0041. Dropping
# ``__type__`` and ``__version__`` is safe only for a version-1 message, which
# promotion recreates. ``_check_message_version`` refuses any other version.
#
# ``method_edges`` is derived too, so dropping it loses nothing authored. The
# builder reads it from the element's source: an aggregate method that raises an
# event, or a handler that invokes one. When the source cannot be read, the
# derivation gives no edges and raises nothing. The event-model renderer ignores
# ``method_edges`` for that reason. The key appears on the participants that own
# methods, the aggregate and the projector. An aggregate with the generated
# ``create`` factory always carries it.
_EXPRESSIBLE_PARTICIPANT_KEYS: dict[str, frozenset[str]] = {
    "aggregate": frozenset(
        {
            "description",
            "element_type",
            "fields",
            "fqn",
            "identity_field",
            "invariants",
            "method_edges",
            "module",
            "name",
            "options",
        }
    ),
    "command": frozenset(
        {
            "__type__",
            "__version__",
            "description",
            "element_type",
            "fields",
            "fqn",
            "invariants",
            "module",
            "name",
            "part_of",
        }
    ),
    "event": frozenset(
        {
            "__type__",
            "__version__",
            "description",
            "element_type",
            "fields",
            "fqn",
            "invariants",
            "is_fact_event",
            "module",
            "name",
            "part_of",
        }
    ),
    "projection": frozenset(
        {
            "description",
            "element_type",
            "fields",
            "fqn",
            "identity_field",
            "module",
            "name",
            "options",
        }
    ),
    "projector": frozenset(
        {
            "aggregates",
            "description",
            "element_type",
            "fqn",
            "handlers",
            "method_edges",
            "module",
            "name",
            "projector_for",
            "stream_categories",
            "subscription",
        }
    ),
}

# Domain identity that version 1 of the grammar (ADR-0041) targets: a UUID
# stored as a string.
_DEFAULT_IDENTITY: dict[str, str] = {
    "identity_strategy": "uuid",
    "identity_type": "string",
}

# Projector subscription settings as promotion fills them. A projector carries
# no ``options`` (ADR-0041), so the emitter compares its subscription instead.
_DEFAULT_SUBSCRIPTION: dict[str, Any] = {"config": {}, "profile": None, "type": None}


# Implicit non-empty bound of a required field (ADR-0026). The grammar's
# ``required`` re-derives this value, so the emitter drops a ``min_length`` equal
# to it. The emitter raises on any other value, including an explicit ``0``. A
# required field that accepts the empty string has no grammar form.
_IMPLICIT_MIN_LENGTH = 1


# The name groups match a run of non-space characters, and of non-colon
# characters before the colon. ``\w`` misses characters a Python identifier may
# carry, such as a combining mark. Anchoring on ``\w`` would reject a valid name
# as a malformed line before ``isidentifier`` and the keyword check run. The
# keyword and type groups stay ``\w+``, because both match a fixed ASCII set.
_HEADER_RE = re.compile(r"^(\w+)\s+([^\s:]+)\s*:\s*$")
_FIELD_RE = re.compile(r"^field\s+([^\s:]+)\s*:\s*(\w+)\s*(?:\((.*)\))?\s*$")
_FOR_RE = re.compile(r"^for\s+(\S+)\s*$")
_CONSUMES_RE = re.compile(r"^consumes\s+(\S+)\s*$")
_MAX_LENGTH_RE = re.compile(r"^max_length\s*=\s*(\w+)$")


@dataclass
class _Block:
    """One parsed block, before cross-block validation."""

    keyword: str
    name: str  # Normalized to PascalCase.
    raw_name: str
    header_line: int
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    field_lines: dict[str, int] = field(default_factory=dict)
    for_target: str | None = None
    for_line: int | None = None
    consumes_target: str | None = None
    consumes_line: int | None = None


def parse_model(text: str) -> dict[str, Any]:
    """Parse a one-slice event model into a slice-shaped IR fragment.

    The parse is deterministic and infers nothing. Each field is an IR field
    entry, in the shape ``IRBuilder`` emits. ``SliceFragment.from_mapping`` reads
    the returned mapping into the generator's types.

    Returns:
        A dict with ``aggregate``, ``command`` and ``event``, plus ``projection``
        and ``projector`` when the model has a read side. Each of the first four
        is ``{"name": <PascalCase>, "fields": {<name>: <IR field entry>}}``. The
        projector is ``{"name", "for", "consumes"}``, where ``for`` and
        ``consumes`` hold the normalized names of the projection and the event.
        Field names stay as authored. Block names and the two references are
        normalized to PascalCase with the word splitting of ``protean add``.

    Raises:
        ModelParseError: A grammar or reference violation, with its 1-based line
            number.
    """
    if not isinstance(text, str):
        raise ModelParseError("model text must be a string", 1)
    lines = text.splitlines()
    blocks: list[_Block] = []
    current: _Block | None = None

    for lineno, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw_line[:1].isspace():
            current = _parse_header(raw_line, lineno)
            blocks.append(current)
        else:
            if current is None:
                raise ModelParseError(
                    "an indented line appears before any block header", lineno
                )
            _parse_body_line(current, stripped, lineno)

    return _finalize(blocks, len(lines))


def _parse_header(raw_line: str, lineno: int) -> _Block:
    match = _HEADER_RE.match(raw_line.rstrip())
    if match is None:
        raise ModelParseError(
            "malformed block header; expected '<keyword> <Name>:'", lineno
        )
    kw, raw_name = match.group(1), match.group(2)
    if kw not in _BLOCK_KEYWORDS:
        allowed = ", ".join(sorted(_BLOCK_KEYWORDS))
        raise ModelParseError(
            f"unknown block keyword {kw!r}; expected one of {allowed}", lineno
        )
    _validate_name(raw_name, lineno)
    normalized = _normalize_name(raw_name)
    if not normalized.isidentifier() or iskeyword(normalized):
        raise ModelParseError(
            f"block name {raw_name!r} does not normalize to a valid class name "
            f"(got {normalized!r})",
            lineno,
        )
    # The parser checks only the aggregate's slug, because the surfaced
    # ``<slug>_id`` derives from it. ``class_`` gives the valid class ``Class`` but
    # the keyword slug ``class``, the same pair ``plan_add_slice`` rejects. The
    # generator derives and checks the slugs of the other blocks.
    if kw == "aggregate":
        slug = _slug(normalized)
        if not slug.isidentifier() or iskeyword(slug):
            raise ModelParseError(
                f"aggregate name {raw_name!r} derives the module variable "
                f"{slug!r}, which is not a usable Python name",
                lineno,
            )
        # ``protean add`` splits the authored name once. It takes the class and
        # the slug from that split. The model carries only the class name, and
        # the generator derives the slug from it again. For a few names the two
        # slugs differ. ``aB`` gives the one-word class ``AB`` and the slug
        # ``ab``, while ``add aB`` gives ``a_b``. The parser refuses such a name
        # and names the form that gives one slug on both surfaces. A slice then
        # never goes to two directories.
        authored_slug = _slug(raw_name)
        if authored_slug != slug:
            raise ModelParseError(
                f"aggregate name {raw_name!r} derives the class {normalized!r}, "
                f"whose slug is {slug!r}, while the name itself gives "
                f"{authored_slug!r}; 'protean add {raw_name}' would write the slice "
                f"into {authored_slug!r} and this model writes it into {slug!r}. "
                f"Name the aggregate {normalized!r}",
                lineno,
            )
    return _Block(
        keyword=kw,
        name=normalized,
        raw_name=raw_name,
        header_line=lineno,
    )


def _parse_body_line(block: _Block, stripped: str, lineno: int) -> None:
    if block.keyword == "projector":
        _parse_projector_line(block, stripped, lineno)
    else:
        _parse_field_line(block, stripped, lineno)


def _parse_field_line(block: _Block, stripped: str, lineno: int) -> None:
    match = _FIELD_RE.match(stripped)
    if match is None:
        raise ModelParseError("expected a field line 'field <name>: <type>'", lineno)
    fname, ftype, constraints = match.group(1), match.group(2), match.group(3)

    if not fname.isidentifier():
        raise ModelParseError(f"field name {fname!r} is not a valid name", lineno)
    if iskeyword(fname):
        raise ModelParseError(f"field name {fname!r} is a Python keyword", lineno)
    if fname.startswith("_"):
        # Promotion writes the field as a class attribute. The namespace scan
        # skips a leading underscore, so the field would never reach the model.
        raise ModelParseError(
            f"field name {fname!r} may not start with an underscore", lineno
        )
    if fname in _RESERVED_FIELD_NAMES.get(block.keyword, frozenset()):
        raise ModelParseError(
            f"field name {fname!r} is reserved: the {block.keyword} block already "
            f"declares it, so the field would collide with it",
            lineno,
        )
    if ftype in _REMOVED_TYPES:
        raise ModelParseError(_REMOVED_TYPES[ftype], lineno)
    if ftype not in _TYPE_TABLE:
        allowed = ", ".join(_TYPE_TABLE)
        raise ModelParseError(
            f"unknown field type {ftype!r}; expected one of {allowed}", lineno
        )
    if fname in block.fields:
        raise ModelParseError(f"duplicate field {fname!r} in this block", lineno)

    kind, type_name = _TYPE_TABLE[ftype]
    max_length, is_key = _parse_constraints(constraints, ftype, block.keyword, lineno)

    entry: dict[str, Any] = {"kind": kind, "type": type_name}
    if max_length is not None:
        entry["max_length"] = max_length
    if is_key:
        # The projection's identity key takes the framework identity default, so
        # it carries ``identifier: true`` and no ``required`` (ADR-0041).
        entry["identifier"] = True
    else:
        entry["required"] = True

    block.fields[fname] = entry
    block.field_lines[fname] = lineno


def _parse_constraints(
    constraints: str | None, ftype: str, keyword: str, lineno: int
) -> tuple[int | None, bool]:
    """Parse the parenthesized constraint list into ``(max_length, is_key)``."""
    max_length: int | None = None
    is_key = False
    if constraints is None:
        return max_length, is_key
    if not constraints.strip():
        raise ModelParseError(
            "empty constraint list; drop the parentheses or name a constraint", lineno
        )

    seen: set[str] = set()
    for part in constraints.split(","):
        token = part.strip()
        if token == "key":
            _check_key_constraint(seen, ftype, keyword, lineno)
            is_key = True
        elif token.startswith("max_length"):
            max_length = _parse_max_length(token, seen, ftype, lineno)
        else:
            raise ModelParseError(f"unknown constraint {token!r}", lineno)

    return max_length, is_key


def _check_key_constraint(
    seen: set[str], ftype: str, keyword: str, lineno: int
) -> None:
    """Record a ``key`` constraint in *seen*, refusing a repeat or a wrong field."""
    if "key" in seen:
        raise ModelParseError("duplicate 'key' constraint", lineno)
    seen.add("key")
    if ftype != "string" or keyword != "projection":
        raise ModelParseError(
            "'key' is valid only on a string field of a projection",
            lineno,
        )


def _parse_max_length(token: str, seen: set[str], ftype: str, lineno: int) -> int:
    """Return the length a ``max_length=N`` token sets, recording it in *seen*."""
    length_match = _MAX_LENGTH_RE.match(token)
    if length_match is None:
        raise ModelParseError(f"malformed constraint {token!r}", lineno)
    if "max_length" in seen:
        raise ModelParseError("duplicate 'max_length' constraint", lineno)
    seen.add("max_length")
    value = length_match.group(1)
    # A Unicode digit such as the superscript two passes ``isdigit``, and
    # ``int()`` then raises ``ValueError``. ``isdecimal`` keeps every violation a
    # ``ModelParseError``.
    if not value.isdecimal():
        raise ModelParseError("max_length must be a positive integer", lineno)
    try:
        length = int(value)
    except ValueError as exc:
        # A decimal token past the CPython digit limit for ``int()`` on a string
        # is a grammar violation too.
        raise ModelParseError(
            f"max_length has {len(value)} digits, which is too long to read",
            lineno,
        ) from exc
    if length <= 0:
        raise ModelParseError("max_length must be a positive integer", lineno)
    if ftype != "string":
        raise ModelParseError("max_length is valid only on string fields", lineno)
    return length


def _parse_projector_line(block: _Block, stripped: str, lineno: int) -> None:
    for_match = _FOR_RE.match(stripped)
    consumes_match = _CONSUMES_RE.match(stripped)
    if for_match is not None:
        if block.for_target is not None:
            raise ModelParseError("duplicate 'for' line in projector", lineno)
        block.for_target = for_match.group(1)
        block.for_line = lineno
    elif consumes_match is not None:
        if block.consumes_target is not None:
            raise ModelParseError("duplicate 'consumes' line in projector", lineno)
        block.consumes_target = consumes_match.group(1)
        block.consumes_line = lineno
    else:
        raise ModelParseError(
            "expected 'for <Projection>' or 'consumes <Event>'", lineno
        )


def _finalize(blocks: list[_Block], last_line: int) -> dict[str, Any]:
    end_line = max(last_line, 1)
    by_keyword: dict[str, list[_Block]] = {kw: [] for kw in _BLOCK_KEYWORDS}
    for block in blocks:
        by_keyword[block.keyword].append(block)

    for required in ("aggregate", "command", "event"):
        found = by_keyword[required]
        if not found:
            raise ModelParseError(f"model must define exactly one {required}", end_line)
        if len(found) > 1:
            raise ModelParseError(
                f"model defines more than one {required}", found[1].header_line
            )

    aggregate = by_keyword["aggregate"][0]
    command = by_keyword["command"][0]
    event = by_keyword["event"][0]

    projections = by_keyword["projection"]
    projectors = by_keyword["projector"]
    if len(projections) > 1:
        raise ModelParseError(
            "model defines more than one projection", projections[1].header_line
        )
    if len(projectors) > 1:
        raise ModelParseError(
            "model defines more than one projector", projectors[1].header_line
        )

    has_projection = len(projections) == 1
    has_projector = len(projectors) == 1
    if has_projection != has_projector:
        present = projections[0] if has_projection else projectors[0]
        raise ModelParseError(
            "the read side needs both a projection and a projector, or neither",
            present.header_line,
        )

    surfaced_id = _validate_surfaced_id(aggregate, event)

    fragment: dict[str, Any] = {
        "aggregate": {"name": aggregate.name, "fields": aggregate.fields},
        "command": {"name": command.name, "fields": command.fields},
        "event": {"name": event.name, "fields": event.fields},
    }

    if has_projection:
        _validate_read_side(
            aggregate, event, projections[0], projectors[0], surfaced_id
        )
        fragment["projection"] = {
            "name": projections[0].name,
            "fields": projections[0].fields,
        }
        fragment["projector"] = {
            "name": projectors[0].name,
            "for": projections[0].name,
            "consumes": event.name,
        }

    return fragment


# IR field shape the aggregate's surfaced id takes on the event. The grammar
# allows only a ``string``, because an integer or a date cannot hold the
# aggregate's id.
_SURFACED_ID_SHAPE = ("standard", "String")


def _validate_surfaced_id(aggregate: _Block, event: _Block) -> str:
    """Return the event field that holds the aggregate's surfaced id.

    The author writes the ``<slug>_id`` field on the event. Promotion makes the
    generated ``create`` set it from the aggregate's id (ADR-0041). The read side
    reads the field from the event. An authored projection keys on it. An omitted
    projection is derived from the event, with that field as the key. So the event
    needs the field either way.

    The function does not check the field's length. The domain's
    ``identity_type`` and ``identity_strategy`` decide whether a bound can hold an
    id. The composition root holds those settings, and the grammar does not carry
    the composition root. Promotion checks the length instead.

    Raises:
        ModelParseError: The event lacks the field, or the field is not a string.
    """
    expected = f"{_slug(aggregate.name)}_id"
    if expected not in event.fields:
        raise ModelParseError(
            f"event {event.name!r} must carry {expected!r}, the aggregate's surfaced "
            "id, for the read side to key on",
            event.header_line,
        )
    entry = event.fields[expected]
    if (entry.get("kind"), entry.get("type")) != _SURFACED_ID_SHAPE:
        declared = _REVERSE_TYPE_TABLE.get((entry.get("kind"), entry.get("type")))
        raise ModelParseError(
            f"the surfaced id {expected!r} must be a string, not {declared}",
            event.field_lines[expected],
        )
    return expected


def _validate_read_side(
    aggregate: _Block,
    event: _Block,
    projection: _Block,
    projector: _Block,
    surfaced_id: str,
) -> None:
    _validate_projector_targets(event, projection, projector)
    key_name = _projection_key(projection, surfaced_id)
    _validate_projection_fields(event, projection, key_name)


def _validate_projector_targets(
    event: _Block, projection: _Block, projector: _Block
) -> None:
    """Check the projector's ``for`` and ``consumes`` lines name the model's blocks."""
    if projector.for_target is None:
        raise ModelParseError(
            "projector needs a 'for <Projection>' line", projector.header_line
        )
    if projector.consumes_target is None:
        raise ModelParseError(
            "projector needs a 'consumes <Event>' line", projector.header_line
        )
    if _normalize_name(projector.for_target) != projection.name:
        raise ModelParseError(
            f"'for {projector.for_target}' does not name the model's projection "
            f"{projection.raw_name!r}",
            projector.for_line or projector.header_line,
        )
    if _normalize_name(projector.consumes_target) != event.name:
        raise ModelParseError(
            f"'consumes {projector.consumes_target}' does not name the model's "
            f"event {event.raw_name!r}",
            projector.consumes_line or projector.header_line,
        )


def _projection_key(projection: _Block, surfaced_id: str) -> str:
    """Return the projection's single ``key`` field, which must be *surfaced_id*."""
    key_names = [
        name for name, entry in projection.fields.items() if entry.get("identifier")
    ]
    if not key_names:
        raise ModelParseError(
            "projection needs exactly one 'key' field", projection.header_line
        )
    if len(key_names) > 1:
        raise ModelParseError(
            "projection has more than one 'key' field",
            projection.field_lines[key_names[1]],
        )

    key_name = key_names[0]
    if key_name != surfaced_id:
        raise ModelParseError(
            f"projection key must be {surfaced_id!r} (the aggregate's surfaced "
            f"id), not {key_name!r}",
            projection.field_lines[key_name],
        )
    return key_name


def _validate_projection_fields(
    event: _Block, projection: _Block, key_name: str
) -> None:
    """Check every non-key projection field is on the event with the same shape."""
    # The key's shape is not compared with the event's. ``_validate_surfaced_id``
    # has already checked the event's field. The projection's key takes the
    # framework identity default.
    for fname, entry in projection.fields.items():
        if fname == key_name:
            continue
        if fname not in event.fields:
            raise ModelParseError(
                f"projection field {fname!r} is not on the event {event.name!r}",
                projection.field_lines[fname],
            )
        if event.fields[fname] != entry:
            raise ModelParseError(
                f"projection field {fname!r} does not match the shape of the same "
                f"field on the event {event.name!r}",
                projection.field_lines[fname],
            )


def _validate_name(raw_name: str, lineno: int) -> None:
    if not raw_name.isidentifier():
        raise ModelParseError(f"block name {raw_name!r} is not a valid name", lineno)
    if iskeyword(raw_name):
        raise ModelParseError(f"block name {raw_name!r} is a Python keyword", lineno)


def _normalize_name(raw_name: str) -> str:
    """Return the PascalCase class name that ``protean add`` derives from *raw_name*."""
    words = split_words(raw_name)
    return "".join(word[:1].upper() + word[1:] for word in words)


def _slug(name: str) -> str:
    """Return the snake_case slug that ``protean add`` derives from an aggregate name.

    The parser derives the aggregate's slug from the normalized class name,
    because the fragment carries that name and the generator derives the slug
    from it again. For a few names this slug differs from the one ``add`` derives
    from the authored name. ``aB`` normalizes to the class ``AB`` with the slug
    ``ab``, while ``aB`` splits into two words and gives ``a_b``.
    ``_parse_header`` rejects those names. Every accepted name gives the slug that
    ``add`` gives.
    """
    return "_".join(word.lower() for word in split_words(name))


def _single_command(cluster: dict[str, Any], cluster_fqn: str) -> dict[str, Any]:
    """Return the cluster's one command, refusing a cluster with any other count."""
    commands = cluster.get("commands", {})
    if len(commands) != 1:
        raise ModelEmitError(
            f"cluster {cluster_fqn!r} has {len(commands)} commands; the grammar "
            "covers exactly one command"
        )
    command: dict[str, Any] = next(iter(commands.values()))
    return command


def _single_authored_event(cluster: dict[str, Any], cluster_fqn: str) -> dict[str, Any]:
    """Return the cluster's one authored (non-fact, non-generated) event."""
    events = cluster.get("events", {})
    authored_events = {
        fqn: entry
        for fqn, entry in events.items()
        if not entry.get("is_fact_event") and not entry.get("auto_generated")
    }
    if len(authored_events) != 1:
        raise ModelEmitError(
            f"cluster {cluster_fqn!r} has {len(authored_events)} authored events; "
            "the grammar covers exactly one non-fact event"
        )
    event: dict[str, Any] = next(iter(authored_events.values()))
    return event


def _emit_read_side(
    cluster_fqn: str,
    aggregate: dict[str, Any],
    event: dict[str, Any],
    projection: dict[str, Any],
    projector: dict[str, Any],
    domain_name: str,
) -> list[str]:
    """Return the projection and projector blocks after checking the grammar fits.

    Raises:
        ModelEmitError: A participant, the projector's subscription or its stream
            categories fall outside the grammar.
    """
    _check_participant(cluster_fqn, "projection", projection, domain_name)
    _check_participant(cluster_fqn, "projector", projector, domain_name)
    subscription = projector.get("subscription")
    if subscription is not None and subscription != _DEFAULT_SUBSCRIPTION:
        raise ModelEmitError(
            f"projector {projector['name']!r} sets a non-default subscription "
            f"({subscription}), which the grammar cannot express"
        )
    # ``stream_categories`` decides which streams the projector reads. When it is
    # unset, it derives from ``aggregates``. ``_resolve_read_side`` has pinned
    # ``aggregates`` to this aggregate. A projector that binds by category names
    # its streams directly. The categories must be exactly this aggregate's
    # default category, because promotion re-derives that from the
    # single-aggregate wiring. For any other value the emitter would write a
    # model that reads different streams.
    expected_categories = [
        _option_defaults("aggregate", aggregate["name"], domain_name)["stream_category"]
    ]
    categories = projector.get("stream_categories")
    if categories is None:
        categories = expected_categories if projector.get("aggregates") else []
    if categories != expected_categories:
        raise ModelEmitError(
            f"projector {projector['name']!r} subscribes to {categories} rather "
            f"than {expected_categories}, which the grammar cannot express"
        )
    return [
        _emit_block(
            "projection", projection["name"], projection.get("fields", {}), True
        ),
        _emit_projector(projector["name"], projection["name"], event["name"]),
    ]


def emit_model(ir: dict[str, Any], cluster_fqn: str) -> str:
    """Emit grammar text for the covered subset of one IR cluster.

    The text holds the participants' names, their authored fields sorted by name,
    and the ``for`` and ``consumes`` wiring. The emitter finds the read side
    through the IR's top-level ``projections`` map. It leaves out the
    framework-injected identity, ``method_edges`` and every ``description``. The
    returned text always parses with :func:`parse_model`.

    Raises:
        ModelEmitError: The cluster is not in the IR, or the grammar cannot
            express it. The grammar cannot express:

            - A field outside the grammar's types and constraints, an optional
              field, a non-primitive field kind, a hand-set ``min_length``, or a
              field default or choices.
            - A field whose type, or whose items' type, is a shared type.
            - A shape the grammar has no room for: more than one command or
              authored event, a multi-aggregate or multi-handler projector, or a
              participant name that is not already in the grammar's normal form.
              The parser would read such a name back as a differently named
              participant.
            - Behaviour the grammar has no syntax for: a non-default class
              keyword (``event_sourced``, ``fact_events``, a projection's
              ``cache``, a custom ``database`` or ``stream_category``), a
              ``schema_name`` other than the derived one, a database model on
              the aggregate or the projection, a projector's custom
              stream categories or subscription, a declared invariant, a
              participant key outside the expressible set (an event's
              ``published``), a command or event above version 1, or a domain
              identity other than the UUID-as-string one that version 1 of the
              grammar (ADR-0041) targets.
            - A model that :func:`parse_model` would reject.
    """
    clusters = ir.get("clusters", {})
    if cluster_fqn not in clusters:
        raise ModelEmitError(f"cluster {cluster_fqn!r} is not in the IR")
    cluster = clusters[cluster_fqn]

    aggregate = cluster["aggregate"]
    _check_no_database_models(aggregate["name"], cluster)

    command = _single_command(cluster, cluster_fqn)
    event = _single_authored_event(cluster, cluster_fqn)

    domain = ir.get("domain") or {}
    _check_identity(cluster_fqn, domain)
    domain_name = domain.get("normalized_name", "")
    _check_participant(cluster_fqn, "aggregate", aggregate, domain_name)
    _check_participant(cluster_fqn, "command", command, domain_name)
    _check_participant(cluster_fqn, "event", event, domain_name)

    read_side = _resolve_read_side(ir, cluster_fqn, event.get("__type__"))

    blocks = [
        _emit_block("aggregate", aggregate["name"], aggregate.get("fields", {}), False),
        _emit_block("command", command["name"], command.get("fields", {}), False),
        _emit_block("event", event["name"], event.get("fields", {}), False),
    ]
    if read_side is not None:
        projection, projector = read_side
        blocks.extend(
            _emit_read_side(
                cluster_fqn, aggregate, event, projection, projector, domain_name
            )
        )

    text = "\n\n".join(blocks) + "\n"

    # Emitted text must parse back to the same cluster over the covered subset.
    # The parser holds three rules that the checks above lack:
    # - The event carries the aggregate's surfaced id.
    # - The projection keys on that id.
    # - Every other projected field comes from the event with the same shape.
    # Parsing the text back applies those rules, so this module keeps one copy of
    # them. When the model does not parse back, the cluster is outside the covered
    # subset, and the parse error gives the reason.
    try:
        fragment = parse_model(text)
    except ModelParseError as exc:
        raise ModelEmitError(
            f"cluster {cluster_fqn!r} emits a model the grammar cannot read back "
            f"({exc}); the cluster is outside the covered subset"
        ) from exc

    # The parser normalizes a block name to PascalCase. An IR name in another
    # form, such as an aggregate class written ``order_item``, then reads back as
    # a different participant. Text that renames the cluster is not a faithful
    # emission, so the emitter refuses it.
    for keyword, emitted in (
        ("aggregate", aggregate["name"]),
        ("command", command["name"]),
        ("event", event["name"]),
    ):
        _check_name_is_canonical(cluster_fqn, keyword, emitted, fragment)
    if read_side is not None:
        _check_name_is_canonical(
            cluster_fqn, "projection", read_side[0]["name"], fragment
        )
        _check_name_is_canonical(
            cluster_fqn, "projector", read_side[1]["name"], fragment
        )

    return text


def _check_name_is_canonical(
    cluster_fqn: str, keyword: str, emitted: str, fragment: dict[str, Any]
) -> None:
    """Refuse an IR name the parser would read back as a different name."""
    read_back = fragment[keyword]["name"]
    if read_back != emitted:
        raise ModelEmitError(
            f"cluster {cluster_fqn!r} has the {keyword} {emitted!r}, which the "
            f"grammar reads back as {read_back!r}; the grammar covers names that "
            "are already in its normal form"
        )


def _resolve_read_side(
    ir: dict[str, Any], cluster_fqn: str, event_type: str | None
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return the projection and projector of this cluster's slice, or ``None``.

    A projector belongs to the slice when it consumes this cluster's event. The
    event-model renderer attaches a projector by the same rule
    (``_drawn_consumers`` in ``protean.ir.generators.event_model``). Membership
    comes from the handler map, never from the aggregate list. The function skips
    a projector that names this aggregate but handles another cluster's event. It
    raises ``ModelEmitError`` for a projector that consumes this event but spans
    other aggregates or handles other events. The emitter then never emits a
    lossy subset.
    """
    # A handler map is keyed by event type, so an event with no ``__type__``
    # matches nothing and its cluster emits no read side.
    matches = [
        (group, projector)
        for group in ir.get("projections", {}).values()
        for projector in group.get("projectors", {}).values()
        if event_type in projector.get("handlers", {})
    ]

    if not matches:
        return None
    if len(matches) > 1:
        raise ModelEmitError(
            f"cluster {cluster_fqn!r} is served by {len(matches)} projectors; the "
            "grammar covers a single read side"
        )

    group, projector = matches[0]
    # A projector binds to this aggregate's stream in one of two ways. It names
    # the aggregate in ``aggregates``, or it sets ``stream_categories``. An
    # ``aggregates`` list that names another aggregate covers a wider slice than
    # the grammar. An empty list means the projector binds by category.
    # ``_emit_read_side`` checks that category against this aggregate's default.
    aggregates = projector.get("aggregates", [])
    if aggregates not in ([], [cluster_fqn]):
        raise ModelEmitError(
            f"projector {projector['name']!r} spans aggregates "
            f"{aggregates}; the grammar covers a single-aggregate projector"
        )
    handlers = projector.get("handlers", {})
    if list(handlers) != [event_type] or any(len(v) != 1 for v in handlers.values()):
        raise ModelEmitError(
            f"projector {projector['name']!r} handles {sorted(handlers)}; the "
            "grammar covers a projector that consumes exactly one event"
        )
    _check_no_database_models(group["projection"]["name"], group)
    return group["projection"], projector


def _check_no_database_models(owner_name: str, group: dict[str, Any]) -> None:
    """Refuse an IR group that declares a database model.

    The grammar has no syntax for a database model. Promotion would drop the
    model, and with it a custom table name, raw indexes and the database type.
    """
    models = group.get("database_models") or {}
    if models:
        raise ModelEmitError(
            f"{owner_name!r} has database models {sorted(models)}, which the "
            "grammar cannot express"
        )


def _check_identity(cluster_fqn: str, domain: dict[str, Any]) -> None:
    """Refuse a domain whose identity settings differ from the default.

    Version 1 of the grammar (ADR-0041) covers the default identity, a UUID stored
    as a string. That identity makes the surfaced ``<slug>_id`` an unconstrained
    string. The text has no syntax for another identity type or
    strategy. Promotion would restore the default and change how the aggregate's
    id is generated and stored. A setting that the metadata leaves out
    counts as the default.
    """
    for key, default in _DEFAULT_IDENTITY.items():
        value = domain.get(key, default)
        if value != default:
            raise ModelEmitError(
                f"cluster {cluster_fqn!r} is in a domain with {key}={value!r} rather "
                f"than {default!r}; the grammar covers the default identity"
            )


def _option_defaults(keyword: str, name: str, domain_name: str) -> dict[str, Any]:
    """Return the options that promotion fills for an element named *name*.

    ``schema_name`` and ``stream_category`` use the derivations that the element
    classes declare.
    """
    defaults = dict(_DEFAULT_OPTIONS[keyword])
    schema_name = underscore(name)
    defaults["schema_name"] = schema_name
    if keyword == "aggregate":
        defaults["stream_category"] = f"{domain_name}::{schema_name}"
    return defaults


def _check_message_version(keyword: str, element: dict[str, Any]) -> None:
    """Refuse a command or event that is not a version-1 message.

    The grammar has no version syntax. Emit drops a message's ``__version__`` and
    the ``vN`` suffix of its ``__type__``. Promotion then recreates a version-1
    message. A version-2 message would change its identity without notice. That
    identity drives the message's routing and its upcaster chain. A message whose
    metadata states no version counts as version 1.
    """
    name = element["name"]
    version = element.get("__version__", 1)
    if version != 1:
        raise ModelEmitError(
            f"the {keyword} {name!r} is version {version!r}, which the grammar "
            "cannot express; it covers version-1 messages"
        )
    type_string = element.get("__type__", "")
    if type_string and not type_string.endswith(".v1"):
        raise ModelEmitError(
            f"the {keyword} {name!r} has the message type {type_string!r}, which is "
            "not version 1; the grammar covers version-1 messages"
        )


def _check_participant(
    cluster_fqn: str, keyword: str, element: dict[str, Any], domain_name: str
) -> None:
    """Refuse an element that carries anything outside the grammar.

    The function checks declared invariants, the message version and the element
    options. The grammar has no syntax for them. An emitted element would promote
    back to different behaviour, and the model would not show the change.

    The key allowlist is the general guard. The function raises on any key the
    grammar does not account for. An example is an event's ``published``, which
    decides whether the event is in the published language. A key that the IR
    gains later then raises too. The allowlists include ``description``, which is
    documentation, as a field's description is.
    """
    name = element["name"]

    invariants = element.get("invariants") or {}
    # An IR built before invariants carried a hash lists each by its name.
    declared = sorted(
        entry if isinstance(entry, str) else entry["name"]
        for entries in invariants.values()
        for entry in entries
    )
    if declared:
        raise ModelEmitError(
            f"the {keyword} {name!r} declares the invariants {declared}, which the "
            "grammar cannot express"
        )

    if keyword in ("command", "event"):
        _check_message_version(keyword, element)

    if keyword in _DEFAULT_OPTIONS:
        _check_default_options(cluster_fqn, keyword, element, domain_name)

    # This catch-all runs last, so the checks above report their own reasons.
    extra = set(element) - _EXPRESSIBLE_PARTICIPANT_KEYS[keyword]
    if extra:
        raise ModelEmitError(
            f"the {keyword} {name!r} carries {sorted(extra)}, which the grammar "
            "cannot express"
        )


def _check_default_options(
    cluster_fqn: str, keyword: str, element: dict[str, Any], domain_name: str
) -> None:
    """Refuse an option the grammar does not carry, or one set off its default."""
    defaults = _option_defaults(keyword, element["name"], domain_name)
    options = element.get("options") or {}
    for key, value in sorted(options.items()):
        class_keyword = _CLASS_KEYWORD_NAMES.get(key, key)
        if key not in defaults:
            raise ModelEmitError(
                f"cluster {cluster_fqn!r} sets the {keyword} class keyword "
                f"{class_keyword!r}, which the grammar does not carry"
            )
        if value != defaults[key]:
            raise ModelEmitError(
                f"cluster {cluster_fqn!r} sets the {keyword} class keyword "
                f"{class_keyword}={value!r} rather than {defaults[key]!r}, which the "
                "grammar cannot express"
            )


def _emit_block(
    keyword: str, name: str, fields: dict[str, Any], in_projection: bool
) -> str:
    header = f"{keyword} {name}:"
    lines = []
    for fname in sorted(fields):
        entry = fields[fname]
        if entry.get("auto_generated"):
            # The framework-injected identity is derived, so the emitter skips
            # it. Only the marker identifies it. An authored ``Auto`` field
            # (``token = Auto()``) also has the IR kind ``auto``
            # but no marker. It reaches ``_emit_field``, which refuses it as
            # inexpressible.
            continue
        lines.append(_emit_field(fname, entry, in_projection))
    if not lines:
        return header
    return header + "\n" + "\n".join(lines)


def _authored_max_length(entry: dict[str, Any]) -> int | None:
    """Return the ``max_length`` the grammar text states for an IR field entry."""
    max_length = entry.get("max_length")
    # The IR records the implied length of a UUID text identifier, and
    # ``string(key)`` generates an identifier with that length.
    if entry.get("identifier") and max_length == GENERATED_UUID_TEXT_LENGTH:
        return None
    return max_length


def _emit_field(name: str, entry: dict[str, Any], in_projection: bool) -> str:
    kind = entry.get("kind")
    type_name = entry.get("type")
    grammar_type = _REVERSE_TYPE_TABLE.get((kind, type_name))
    if grammar_type is None:
        raise ModelEmitError(
            f"field {name!r} has kind/type {kind}/{type_name}, which the grammar "
            "cannot express"
        )

    extra = set(entry) - _EXPRESSIBLE_FIELD_KEYS
    if extra:
        raise ModelEmitError(
            f"field {name!r} carries {sorted(extra)}, which the grammar cannot express"
        )

    # The projection key carries the framework identity default. Every other
    # grammar field is required. An optional field has no grammar form.
    # Emitting it as required would change its meaning without notice.
    if not entry.get("identifier") and not entry.get("required"):
        raise ModelEmitError(
            f"field {name!r} is optional; the grammar expresses only required fields"
        )

    # A hand-set ``min_length`` other than the implicit bound cannot round-trip.
    # The parser gives the field the implicit bound again. That holds below the
    # bound too. ``min_length=0`` on a required field accepts the empty string,
    # and the parsed field would forbid it. Every field at this line carries the
    # implicit bound of 1. A required field carries it, and so does an identity
    # key. The check above has refused every optional field that is not a key.
    # The emitter drops a bound of exactly 1, and promotion re-derives it. It
    # refuses any other value as authored.
    min_length = entry.get("min_length")
    if min_length is not None and min_length != _IMPLICIT_MIN_LENGTH:
        raise ModelEmitError(
            f"field {name!r} sets min_length={min_length}, which the grammar "
            "cannot express"
        )

    constraints: list[str] = []
    max_length = _authored_max_length(entry)
    if max_length is not None:
        if grammar_type != "string":
            raise ModelEmitError(
                f"field {name!r} has max_length on a {grammar_type} field"
            )
        constraints.append(f"max_length={max_length}")
    if entry.get("identifier"):
        if not in_projection or grammar_type != "string":
            raise ModelEmitError(
                f"field {name!r} is flagged as a key outside a projection string field"
            )
        constraints.append("key")

    suffix = f"({', '.join(constraints)})" if constraints else ""
    return f"    field {name}: {grammar_type}{suffix}"


def _emit_projector(name: str, projection_name: str, event_name: str) -> str:
    return f"projector {name}:\n    for {projection_name}\n    consumes {event_name}"
