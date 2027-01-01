"""Index declarations for domain elements and database models, and their validation.

The module also holds the length rule for key columns: a ``str`` field that is
unique, an identifier or an index key needs a ``max_length``. It also holds
the rules that refuse uniqueness over a dict, list or set field, and over a
value object with a field that a unique constraint cannot cover.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from protean.exceptions import IncorrectUsageError
from protean.fields.basic import ValueObjectList
from protean.fields.conversion import callable_name
from protean.fields.embedded import (
    _ShadowField,
    embedded_value_object_cls,
    stored_columns,
)
from protean.fields.resolved import (
    ResolvedField,
    accepts_none,
    generated_uuid_text_length,
    is_mixin_field,
    is_unbounded_annotated_str,
    stored_type_members,
)
from protean.utils.reflection import (
    declared_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.infra.name_translation import QueryNames
    from protean.utils.query import Q


# Each consumer matches a ``RawIndex`` dialect to the renderer's dialect by
# exact string. A name outside this set renders nothing on any adapter, so
# ``validate_model_indexes`` rejects it when a database model registers.
#
# ``_SA_DIALECT_FACTORIES`` in ``protean/adapters/database/sqlalchemy.py`` holds
# one SQLAlchemy compiler per name in this set.
# ``test_factory_map_covers_every_rendered_dialect`` fails when the two differ.
# A new dialect needs its name here and its factory there.
RENDERED_INDEX_DIALECTS = frozenset(
    {"postgresql", "sqlite", "mssql", "mysql", "mariadb"}
)

# The raw index dialects each built-in database type applies. MariaDB has no
# database type of its own, so the ``mysql`` type serves both servers. A
# database type outside this map, such as one a plugin adapter adds, is not
# checked.
_RAW_INDEX_DIALECTS_BY_DATABASE_TYPE: dict[str, frozenset[str]] = {
    "elasticsearch": frozenset(),
    "memory": frozenset(),
    "mssql": frozenset({"mssql"}),
    "mysql": frozenset({"mysql", "mariadb"}),
    "postgresql": frozenset({"postgresql"}),
    "sqlite": frozenset({"sqlite"}),
}


@dataclass(frozen=True, init=False)
class Index:
    """A portable index declaration on an aggregate, entity or projection.

    Every adapter honors ``fields``, ``name``, ``unique`` and ``desc``.

    Args:
        *fields: Domain names, in index order: a field, a link such as
            ``order_id``, or a value object's attribute as a path such as
            ``ship__city``. At least one is required.
        name: The index name. When omitted, the renderer derives one from the
            table and fields.
        unique: Whether the index enforces uniqueness.
        desc: Fields to index in descending order. Each one must also appear
            in ``fields``.
        where: A :class:`~protean.utils.query.Q` predicate for a partial
            index, keyed by domain names. PostgreSQL and SQLite honor it.
            Dialects without partial indexes ignore it with a warning.
        include: Domain names of covering (non-key) columns. PostgreSQL and
            SQL Server honor them. Other dialects ignore them with a warning.

    Example:
        ```python
        from protean import Aggregate, Index, Q

        class Outbox(
            Aggregate,
            indexes=[
                Index("status", "priority", desc=("priority",)),
                Index("message_id", unique=True),
                Index("status", where=Q(status__in=["pending", "failed"]),
                      name="ix_outbox_active"),
            ],
        ):
            ...
        ```
    """

    fields: tuple[str, ...]
    name: str | None = None
    unique: bool = False
    desc: tuple[str, ...] = ()
    where: Q | None = None
    include: tuple[str, ...] = ()

    def __init__(
        self,
        *fields: str,
        name: str | None = None,
        unique: bool = False,
        desc: tuple[str, ...] | list[str] = (),
        where: Q | None = None,
        include: tuple[str, ...] | list[str] = (),
    ) -> None:
        if not fields:
            raise ValueError("An Index must declare at least one field.")

        object.__setattr__(self, "fields", tuple(fields))
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "unique", unique)
        object.__setattr__(self, "desc", tuple(desc))
        object.__setattr__(self, "where", where)
        object.__setattr__(self, "include", tuple(include))

    @classmethod
    def from_sql(cls, dialect: str, ddl: str, name: str | None = None) -> RawIndex:
        """Declare verbatim index DDL for one SQL dialect.

        It covers indexes that ``Index`` cannot describe, such as GIN and
        expression indexes. A raw index belongs in the ``indexes`` option of a
        database model. The schema generator emits ``ddl`` only when the
        configured dialect matches ``dialect``.

        Args:
            dialect: The dialect the DDL targets. Registering the database
                model raises ``IncorrectUsageError`` for a name outside
                ``RENDERED_INDEX_DIALECTS``.
            ddl: The verbatim ``CREATE INDEX`` statement.
            name: A name for reporting and deduplication.

        Example:
            ```python
            class OrderModel(
                DatabaseModel,
                part_of=Order,
                indexes=[
                    Index.from_sql(
                        "postgresql",
                        'CREATE INDEX ix_tags_gin ON "order" USING gin (tags)',
                    ),
                ],
            ):
                ...
            ```
        """
        return RawIndex(dialect=dialect, ddl=ddl, name=name)

    def resolved_name(self, table_name: str, names: QueryNames | None = None) -> str:
        """Return the explicit name, or derive ``ix_<table>_<fields>``.

        A unique index takes the ``uq_`` prefix in place of ``ix_``. With
        ``names``, the names of the indexed element, a path such as
        ``ship__city`` reads ``ship_city`` in the derived name, unless another
        attribute has the default stored name ``ship_city``. Without it, each
        name in ``fields`` reads as declared.
        """
        if self.name:
            return self.name
        prefix = "uq" if self.unique else "ix"
        parts = (
            [names.index_name_part(f) for f in self.fields] if names else self.fields
        )
        return "_".join([prefix, table_name, *parts])


@dataclass(frozen=True)
class RawIndex:
    """Verbatim index DDL for one SQL dialect, built by :meth:`Index.from_sql`.

    A database model's ``indexes`` option holds it. Only the adapter whose
    dialect matches ``dialect`` applies it. Every other adapter ignores it.
    """

    dialect: str
    ddl: str
    name: str | None = None


def reject_raw_indexes(element_cls: type) -> None:
    """Raise ``IncorrectUsageError`` when the element's ``indexes`` holds a :class:`RawIndex`.

    An aggregate, entity or projection takes only portable indexes. A raw SQL
    index belongs on a database model. The check reads only the type of each
    entry, so it runs at registration, before field references resolve.
    """
    indexes = getattr(getattr(element_cls, "meta_", None), "indexes", ())
    if isinstance(indexes, RawIndex):
        indexes = (indexes,)
    # A generator is left unread here. ``validate_indexes`` refuses it at
    # ``Domain.init()``.
    if not isinstance(indexes, (list, tuple, set, frozenset)):
        return
    raw = next((index for index in indexes if isinstance(index, RawIndex)), None)
    if raw is not None:
        name = element_cls.__name__
        raise IncorrectUsageError(
            f"`indexes` on '{name}' holds the raw SQL index "
            f"'{raw.name or raw.ddl}'. Declare raw SQL indexes in `indexes` on "
            f"`class <Model>(DatabaseModel, part_of={name})`."
        )


def refuse_unbounded_key_strings(
    element_cls: type, domain: Any, *, check_identifier: bool = True
) -> None:
    """Raise when a unique or identifier ``str`` field of ``element_cls`` has no ``max_length``.

    The rule covers a field declared by its annotation, with or without
    ``field()`` or ``auto()``. ``domain`` is the registering domain. An
    ``auto`` identifier annotated ``str`` on the ``uuid`` identity strategy
    holds UUID text and needs no ``max_length``. ``check_identifier=False``
    leaves out an identifier that does not also set ``unique=True``, as for a
    projection stored in a cache.

    Raises:
        IncorrectUsageError: A unique or identifier ``str`` field has no
            ``max_length``. The message names the element, the field and
            ``max_length``.
    """
    for name, field_obj in declared_fields(element_cls).items():
        if not is_unbounded_annotated_str(field_obj, element_cls):
            continue
        if generated_uuid_text_length(field_obj, domain.config) is not None:
            continue
        if field_obj.identifier and check_identifier:
            role, option = "an identifier", "identifier=True"
        elif field_obj._declared_unique:
            role, option = "unique", "unique=True"
            if field_obj.identifier:
                option = f"identifier=True, {option}"
        else:
            continue
        advice = _converted_key_advice(field_obj) or (
            f"Add `max_length` to the declaration, as in `{name}: str = "
            f"{_declaration(field_obj)}({option}, max_length=...)`."
        )
        raise IncorrectUsageError(
            f"{_element_label(element_cls)} declares `{name}` as {role} `str` "
            f"with no `max_length`. {_KEY_LENGTH_REASON} {advice}"
        )


# ADR-0050 asks for the length on every database so a model ports to MySQL
# and SQL Server, which refuse an unlengthed key column.
_KEY_LENGTH_REASON = (
    "A unique, identifier or index key string needs a length, because MySQL "
    "and SQL Server refuse a key over a whole string column that has none."
)


def _declaration(field_obj: Any) -> str:
    return "auto" if field_obj._annotated_auto else "field"


def _element_label(element_cls: type) -> str:
    element_type = getattr(element_cls, "element_type", None)
    kind = element_type.value.title() if element_type else "Element"
    return f"{kind} `{element_cls.__name__}`"


def validate_model_indexes(model_cls: type) -> None:
    """Validate the ``indexes`` declared on a database model.

    Raises:
        IncorrectUsageError: On the first of these problems:

            - ``indexes`` is not a list or tuple.
            - An entry is not a :class:`RawIndex`. The message names the
              ``indexes`` option of the ``part_of`` element, the home of a
              portable :class:`Index`.
            - A :class:`RawIndex` names a dialect outside
              :data:`RENDERED_INDEX_DIALECTS`.
            - A :class:`RawIndex` names a dialect that the model's built-in
              ``database_type`` never applies, such as ``sqlite`` on a
              ``postgresql`` model.
    """
    meta = getattr(model_cls, "meta_", None)
    indexes = getattr(meta, "indexes", ())
    if indexes is None:
        indexes = ()

    if not isinstance(indexes, (list, tuple)):
        raise IncorrectUsageError(
            f"`indexes` on '{model_cls.__name__}' must be a list of "
            f"`Index.from_sql(...)` declarations, got {type(indexes).__name__}."
        )

    for index in indexes:
        if not isinstance(index, RawIndex):
            part_of = getattr(meta, "part_of", None)
            owner = getattr(part_of, "__name__", None) or str(part_of)
            raise IncorrectUsageError(
                f"`indexes` on database model '{model_cls.__name__}' takes only "
                f"`Index.from_sql(...)` entries, got {type(index).__name__}. "
                f"Declare a portable `Index` in `indexes` on '{owner}'."
            )
        _validate_raw_index(model_cls, index)


def validate_indexes(element_cls: type, config: Mapping[str, Any]) -> None:
    """Validate the portable ``indexes`` declared on an element.

    Call it after the element's string references are resolved, as
    ``Domain.init()`` does. Before then, some fields and attributes are
    unknown. ``config`` is the domain's configuration, which gives the
    identity strategy and type of an ``auto`` key field.

    Raises:
        IncorrectUsageError: On the first of these problems:

            - ``indexes`` is not a list or tuple of :class:`Index` entries.
            - A name in ``fields``, ``include`` or ``where`` is no domain name
              of a stored attribute, such as a stored name or a whole value
              object.
            - A ``desc`` entry is not also in ``fields``.
            - A key field in ``fields`` of a concrete element is a ``str``
              declared by its annotation with no ``max_length``, other than
              an ``auto`` identifier that holds generated UUID text. A value
              object attribute is checked against the value object's field.
    """
    meta = getattr(element_cls, "meta_", None)
    indexes = getattr(meta, "indexes", ())
    if indexes is None:
        indexes = ()

    if not isinstance(indexes, (list, tuple)):
        raise IncorrectUsageError(
            f"`indexes` on '{element_cls.__name__}' must be a list of Index "
            f"declarations, got {type(indexes).__name__}."
        )

    # Returning here keeps an element without indexes from resolving its
    # fields at registration time, before its string references (value
    # objects, associations) are resolved.
    if not indexes:
        return

    names = _element_names(element_cls)

    for index in indexes:
        if not isinstance(index, Index):
            raise IncorrectUsageError(
                f"`indexes` on '{element_cls.__name__}' must contain Index "
                f"instances, got {type(index).__name__}."
            )
        _validate_index_fields(element_cls, index, names)
        if not getattr(meta, "abstract", False):
            _refuse_unbounded_index_keys(element_cls, index, names, config)


def refuse_unique_indexes_under_event_sourcing(
    element_cls: type, aggregate_cls: type
) -> None:
    """Reject a unique :class:`Index` on ``element_cls``.

    ``aggregate_cls`` is the event-sourced aggregate whose cluster holds
    ``element_cls``. Pass the aggregate as both arguments to check the
    aggregate's own indexes. A non-unique :class:`Index` passes. Any other
    entry, and an ``indexes`` option that is not a list or tuple, passes too,
    because :func:`validate_indexes` reports a malformed option.

    Raises:
        IncorrectUsageError: When an :class:`Index` declares ``unique=True``.
    """
    indexes = getattr(getattr(element_cls, "meta_", None), "indexes", ()) or ()
    # validate_indexes reports a malformed option. Returning here keeps
    # Domain.check(), which runs both, from crashing on it.
    if not isinstance(indexes, (list, tuple)):
        return

    for index in indexes:
        if not isinstance(index, Index) or not index.unique:
            continue

        if element_cls is aggregate_cls:
            owner = f"`{aggregate_cls.__name__}` is event-sourced"
        else:
            owner = (
                f"`{element_cls.__name__}` belongs to the event-sourced "
                f"aggregate `{aggregate_cls.__name__}`"
            )
        declared = ", ".join(repr(name) for name in index.fields)
        raise IncorrectUsageError(
            f"`{element_cls.__name__}` declares `Index({declared}, unique=True)`, "
            f"but {owner}. The event store keeps one stream per aggregate and "
            f"cannot check a value across aggregates, so remove `unique=True` "
            f"from the index."
        )


def refuse_unique_collections(element_cls: type, *, event_sourced: bool) -> None:
    """Raise when ``element_cls`` declares a dict, list or set field unique.

    ``event_sourced`` says whether an event-sourced cluster holds
    ``element_cls``. The event-sourcing checks refuse every unique index there,
    and every unique field except an identifier, so only a unique identifier
    is checked. An identifier counts as unique when it also sets
    ``unique=True``.

    Call it after the element's string references are resolved, as
    ``Domain.init()`` does. A collection in the ``include`` of a unique
    :class:`Index` passes, because it is no part of the key. A malformed
    ``indexes`` option and an unknown name pass too, because
    :func:`validate_indexes` reports them.

    Raises:
        IncorrectUsageError: A field that can hold a dict, a list or a set sets
            ``unique=True``, or an :class:`Index` with ``unique=True`` names in
            ``fields`` one, or a nested value object that holds one. The message
            names the element and the field.
    """
    for name, field_obj in declared_fields(element_cls).items():
        kind = _collection_kind(field_obj)
        if kind is None or not field_obj._declared_unique:
            continue
        if event_sourced and not field_obj.identifier:
            continue
        # An event-sourced aggregate takes no unique value object and no unique
        # index, so neither replacement fits there.
        advice = (
            "An identifier is unique without it, so remove `unique=True`."
            if event_sourced
            else _unique_field_advice(element_cls, kind)
        )
        raise IncorrectUsageError(
            f"{_element_label(element_cls)} declares the {kind} field `{name}` "
            f"with `unique=True`. {advice}"
        )
    if not event_sourced:
        _refuse_unique_collection_indexes(element_cls)


def _refuse_unique_collection_indexes(element_cls: type) -> None:
    """Raise when a key column of a unique :class:`Index` on ``element_cls`` holds a dict, a list or a set."""
    unique_indexes = _unique_indexes(element_cls)
    if not unique_indexes:
        return

    names = _element_names(element_cls)
    for index in unique_indexes:
        for name in index.fields:
            try:
                field_obj, _, shown = _index_key(element_cls, name, names)
            except KeyError:
                continue
            own_kind = _collection_kind(field_obj)
            held = (
                (own_kind, f"a {own_kind} field")
                if own_kind
                else _nested_collection(field_obj)
            )
            if held is None:
                continue
            kind, text = held
            advice = _unique_index_advice(element_cls, kind, nested=own_kind is None)
            raise IncorrectUsageError(
                f"Index {_index_label(index)} on {_element_label(element_cls)} sets "
                f"`unique=True` and names {shown}, {text}. {advice}"
            )


def _unique_indexes(element_cls: type) -> list[Index]:
    """Return each unique :class:`Index` of ``element_cls``, and none for a malformed ``indexes`` option."""
    indexes = getattr(getattr(element_cls, "meta_", None), "indexes", ()) or ()
    if not isinstance(indexes, (list, tuple)):
        return []
    return [i for i in indexes if isinstance(i, Index) and i.unique]


def _collection_kind(field_obj: Any) -> str | None:
    """Return ``"dict"``, ``"list"`` or ``"set"`` for a field whose column can hold one, else ``None``.

    A field that can hold a dict or a list gives ``"dict"``.
    """
    if isinstance(field_obj, ValueObjectList):
        return "list"
    if not isinstance(field_obj, ResolvedField):
        return None
    members = stored_type_members(field_obj)
    for collection in (dict, list, set):
        if collection in members:
            return collection.__name__
    return None


def _nested_collection(
    field_obj: Any, seen: frozenset[type] = frozenset()
) -> tuple[str, str] | None:
    """Return the kind of a collection that the value object of ``field_obj`` holds, and text for it.

    A value object nested in another one is stored in one column, so a dict, list
    or set field of any value object on the way down counts. ``seen`` holds the
    value object classes already entered, because a value object can embed itself.
    """
    nested_cls = embedded_value_object_cls(field_obj)
    if nested_cls is None or nested_cls in seen:
        return None
    for name, inner_obj in declared_fields(nested_cls).items():
        kind = _collection_kind(inner_obj)
        if kind is not None:
            return kind, (
                f"a value object that holds the {kind} field "
                f"`{nested_cls.__name__}.{name}`"
            )
        held = _nested_collection(inner_obj, seen | {nested_cls})
        if held is not None:
            return held
    return None


def _unique_field_advice(element_cls: type, kind: str) -> str:
    """Return why a ``kind`` field cannot be unique on ``element_cls``, and what to declare instead."""
    # A value object takes no unique field, so the advice names the element.
    return _unique_collection_advice(
        kind,
        _column_reason(kind),
        f"in a value object with required fields, and declare the value object "
        f"field on `{element_cls.__name__}` itself with `unique=True`",
    )


def _unique_index_advice(element_cls: type, kind: str, *, nested: bool) -> str:
    """Return why a unique index cannot cover a ``kind``, and what to declare instead.

    ``nested`` says whether the key column stores a value object that holds the
    ``kind``.
    """
    reason = _column_reason(kind)
    if nested and kind != "dict":
        reason = (
            f"The column that Protean creates for a nested value object cannot "
            f"enforce uniqueness by the value of a {kind} inside it on any SQL "
            f"database."
        )
    return _unique_collection_advice(
        kind,
        reason,
        f"in a value object with required fields, and declare the value object "
        f"field on `{element_cls.__name__}` itself with `unique=True`, or name its "
        f"attributes in the index",
    )


def _column_reason(kind: str) -> str:
    if kind == "dict":
        return (
            "The column that Protean creates for a dict cannot enforce uniqueness "
            "by the dict's value on any SQL database."
        )
    return (
        f"MySQL, MariaDB and SQL Server cannot index the column that Protean "
        f"creates for a {kind}."
    )


def _unique_collection_advice(kind: str, reason: str, value_object: str) -> str:
    if kind == "dict":
        return f"{reason} Hold the keys that must be unique {value_object}."
    # The fields of a value object have an order and the members of a set have
    # none, so a value object replaces only a list.
    parts = (
        f"When the value has a fixed number of parts, hold them {value_object}. "
        if kind == "list"
        else ""
    )
    return (
        f"{reason} {parts}To refuse a repeated member, store one record per "
        f"member with a composite unique index, such as "
        f'`Index("team_id", "user_id", unique=True)`.'
    )


def refuse_unindexable_unique_value_objects(element_cls: type) -> None:
    """Raise when a unique value object field of ``element_cls`` holds a value no constraint can cover.

    Each field of the value object that is not ``@computed`` must refuse
    ``None`` and store one plain column. One declared by a ``str`` annotation
    needs a ``max_length``, and one annotated with a class whose ``serializer``
    returns ``str`` raises. ``String(max_length=None, required=True)`` passes, as
    it does for a plain unique field.

    Call it after the element's string references are resolved, as
    ``Domain.init()`` does.

    Raises:
        IncorrectUsageError: The value object of a field with ``unique=True``
            has a field outside the rule. The message names the element, the
            field and the value object's field.
    """
    for name, field_obj in value_object_fields(element_cls).items():
        if not field_obj.unique:
            continue
        for inner_name, column in stored_columns(field_obj).items():
            if column.computed:
                continue
            # A stored column exists only once the value object class resolves.
            owner = cast(type, embedded_value_object_cls(field_obj))
            problem = _unique_part_problem(column.field_obj, inner_name, owner)
            if problem is not None:
                fault, advice = problem
                raise IncorrectUsageError(
                    f"{_element_label(element_cls)} declares the value object "
                    f"field `{name}` with `unique=True`, and its field "
                    f"`{owner.__name__}.{inner_name}` {fault}. {advice}"
                )


def _unique_part_problem(
    inner_obj: Any, inner_name: str, owner: type
) -> tuple[str, str] | None:
    """Return what keeps a field of a unique value object out of a constraint, and the advice."""
    held = _held_structure(inner_obj)
    if held is not None:
        return f"holds {held}", (
            f"A unique constraint needs one plain column for each field. "
            f"{_identifying_parts_advice(owner)}"
        )
    if accepts_none(inner_obj):
        return "accepts `None`", (
            f"SQL databases differ on whether two values with an empty column "
            f"are equal. Make `{inner_name}` required, with no `| None` in its "
            f"annotation, or with `required=True` in a field function such as "
            f"`String()`. {_identifying_parts_advice(owner, 'Or move')}"
        )
    if is_unbounded_annotated_str(inner_obj, owner):
        return "is a `str` with no `max_length`", (
            f"{_KEY_LENGTH_REASON} {_length_advice(inner_obj, owner)}"
        )
    return None


def _held_structure(inner_obj: Any) -> str | None:
    if (
        not isinstance(inner_obj, ResolvedField)
        or embedded_value_object_cls(inner_obj) is not None
    ):
        return "another value object"
    kind = _collection_kind(inner_obj)
    return f"a {kind}" if kind else None


def _identifying_parts_advice(owner: type, lead: str = "Move") -> str:
    return (
        f"{lead} the fields that identify `{owner.__name__}` into a value object "
        f"of their own, and declare that one with `unique=True`."
    )


def _validate_raw_index(model_cls: type, index: RawIndex) -> None:
    identifier = index.name or index.ddl
    if index.dialect not in RENDERED_INDEX_DIALECTS:
        raise IncorrectUsageError(
            f"RawIndex '{identifier}' on '{model_cls.__name__}' "
            f"targets unknown dialect '{index.dialect}'. The framework "
            f"renders index DDL only for "
            f"{sorted(RENDERED_INDEX_DIALECTS)}."
        )

    database_type = getattr(getattr(model_cls, "meta_", None), "database_type", None)
    if database_type is None:
        return
    applied = _RAW_INDEX_DIALECTS_BY_DATABASE_TYPE.get(database_type)
    if applied is not None and index.dialect not in applied:
        raise IncorrectUsageError(
            f"RawIndex '{identifier}' on '{model_cls.__name__}' targets "
            f"dialect '{index.dialect}', which a '{database_type}' database "
            f"never applies. Declare it on a database model for that "
            f"dialect's database type, or on one with no `database_type`."
        )


def _element_names(element_cls: type) -> QueryNames:
    # ``name_translation`` imports modules that import this one.
    from protean.infra.name_translation import QueryNames  # noqa: PLC0415

    return QueryNames(element_cls)


def _validate_index_fields(element_cls: type, index: Index, names: QueryNames) -> None:
    try:
        for name in (*index.fields, *index.include):
            names.resolve(name)
        if index.where is not None:
            names.stored_criteria(index.where)
    except KeyError as exc:
        raise IncorrectUsageError(
            f"Index {_index_label(index)} on '{element_cls.__name__}': {exc.args[0]}."
        ) from None

    bad_desc = [f for f in index.desc if f not in index.fields]
    if bad_desc:
        raise IncorrectUsageError(
            f"Index on '{element_cls.__name__}' lists desc field(s) "
            f"{bad_desc} that are not in the index fields "
            f"{list(index.fields)}."
        )


def _index_key(
    element_cls: type, name: str, names: QueryNames
) -> tuple[Any, type, str]:
    """Return the field that ``name`` indexes, the class that holds it, and its text for a message.

    The class is ``element_cls``, or the value object class for a path into a
    value object. A path gives the value object's own field.

    Raises:
        KeyError: ``name`` is no domain name of a stored attribute.
    """
    field_obj: Any = names.resolve(name).field
    shown = f"`{name}`"
    if not isinstance(field_obj, _ShadowField):
        return field_obj, element_cls, shown
    # A stored column exists only once the value object class resolves.
    owner = cast(type, embedded_value_object_cls(field_obj.owner))
    shown += (
        f", which stores the value object field "
        f"`{owner.__name__}.{field_obj.field_name}`"
    )
    return field_obj.field_obj, owner, shown


def _refuse_unbounded_index_keys(
    element_cls: type, index: Index, names: QueryNames, config: Mapping[str, Any]
) -> None:
    """Raise when a key field of ``index`` is a ``str`` with no ``max_length``.

    An ``include`` column is no part of the key, and an ``auto`` identifier
    that holds generated UUID text has the length 36, so neither is checked.
    A link attribute is never a resolved field, so it is skipped too. MySQL
    gives a link column the width of the identifier it holds, and SQL Server
    refuses an index over an unlengthed link column when it builds the model.
    """
    for name in index.fields:
        field_obj, owner, shown = _index_key(element_cls, name, names)
        if not is_unbounded_annotated_str(field_obj, owner):
            continue
        if generated_uuid_text_length(field_obj, config) is not None:
            continue
        raise IncorrectUsageError(
            f"Index {_index_label(index)} on {_element_label(element_cls)} "
            f"names {shown}, a `str` with no `max_length`. {_KEY_LENGTH_REASON} "
            f"{_length_advice(field_obj, owner)}"
        )


def _converted_key_advice(field_obj: ResolvedField) -> str | None:
    """Return the advice for a field stored through a serializer, which takes no ``max_length``."""
    conversion = field_obj._conversion
    if conversion is None:
        return None
    return (
        f"`{callable_name(conversion.serializer)}` stores the field as a `str`, "
        f"and a field with a `serializer` takes no `max_length`. Hold the key in "
        f"a `str` field of its own, declared with `field(max_length=...)`."
    )


def _length_advice(field_obj: ResolvedField, owner: type) -> str:
    if field_obj.computed:
        return (
            f"Annotate the `@computed` method `{field_obj.field_name}` with a "
            f"shared type that sets the length, as in "
            f"`type Label = Annotated[str, field(max_length=...)]`."
        )
    converted = _converted_key_advice(field_obj)
    if converted is not None:
        return converted
    option = f"`{_declaration(field_obj)}(max_length=...)`"
    if is_mixin_field(field_obj, owner):
        # A ``field()`` on a mixin that a Pydantic base already holds has no
        # effect, so the advice names the element.
        return (
            f"A plain mixin declares the field. Declare it on "
            f"`{owner.__name__}` with {option}."
        )
    return f"Declare the field with {option}."


def _index_label(index: Index) -> str:
    if index.name:
        return f"`{index.name}`"
    return f"`Index({', '.join(repr(f) for f in index.fields)})`"
