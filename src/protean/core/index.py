"""Index declarations for domain elements and database models, and their validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from protean.exceptions import IncorrectUsageError
from protean.fields.embedded import stored_columns
from protean.utils.reflection import attributes, fields, value_object_fields

if TYPE_CHECKING:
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
        *fields: Field names, in index order. At least one is required.
        name: The index name. When omitted, the renderer derives one from the
            table and fields.
        unique: Whether the index enforces uniqueness.
        desc: Fields to index in descending order. Each one must also appear
            in ``fields``.
        where: A :class:`~protean.utils.query.Q` predicate for a partial
            index. PostgreSQL and SQLite honor it. Dialects without partial
            indexes ignore it with a warning.
        include: Covering (non-key) columns. PostgreSQL and SQL Server honor
            them. Other dialects ignore them with a warning.

    Example:
        ```python
        from protean import Index, Q

        @domain.aggregate(indexes=[
            Index("status", "priority", desc=("priority",)),
            Index("message_id", unique=True),
            Index("status", where=Q(status__in=["pending", "failed"]),
                  name="ix_outbox_active"),
        ])
        class Outbox:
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
            @domain.database_model(part_of=Order, indexes=[
                Index.from_sql(
                    "postgresql",
                    'CREATE INDEX ix_tags_gin ON "order" USING gin (tags)',
                ),
            ])
            class OrderModel:
                ...
            ```
        """
        return RawIndex(dialect=dialect, ddl=ddl, name=name)

    def resolved_name(self, table_name: str) -> str:
        """Return the explicit name, or derive ``ix_<table>_<fields>``.

        A unique index takes the ``uq_`` prefix in place of ``ix_``.
        """
        if self.name:
            return self.name
        prefix = "uq" if self.unique else "ix"
        return "_".join([prefix, table_name, *self.fields])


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
            f"`@domain.database_model(part_of={name})`."
        )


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


def validate_indexes(element_cls: type) -> None:
    """Validate the portable ``indexes`` declared on an element.

    Call it after the element's string references are resolved, as
    ``Domain.init()`` does. Before then, some fields and attributes are
    unknown.

    Raises:
        IncorrectUsageError: On the first of these problems:

            - ``indexes`` is not a list or tuple of :class:`Index` entries.
            - An :class:`Index` names a field in ``fields``, ``desc`` or
              ``include`` that the element does not declare.
            - An :class:`Index` names a value object field in ``fields`` or
              ``include``. The field has no column of its own.
            - A ``desc`` entry is not also in ``fields``.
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

    # Attribute names let an index refer to the stored attributes of value
    # objects and associations.
    known = set(fields(element_cls)) | set(attributes(element_cls))

    for index in indexes:
        if not isinstance(index, Index):
            raise IncorrectUsageError(
                f"`indexes` on '{element_cls.__name__}' must contain Index "
                f"instances, got {type(index).__name__}."
            )
        _validate_index_fields(element_cls, index, known)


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


def _validate_index_fields(element_cls: type, index: Index, known: set[str]) -> None:
    embedded = value_object_fields(element_cls)
    for name in (*index.fields, *index.include):
        if name in embedded:
            columns = sorted(
                column.attribute_name or ""
                for column in stored_columns(embedded[name]).values()
            )
            raise IncorrectUsageError(
                f"Index on '{element_cls.__name__}' names '{name}', a value "
                f"object field, which has no column of its own. Name its "
                f"columns instead: {columns}."
            )

    unknown = [f for f in index.fields if f not in known]
    if unknown:
        raise IncorrectUsageError(
            f"Index on '{element_cls.__name__}' references unknown "
            f"field(s) {unknown}. Declared fields: {sorted(known)}."
        )

    bad_desc = [f for f in index.desc if f not in index.fields]
    if bad_desc:
        raise IncorrectUsageError(
            f"Index on '{element_cls.__name__}' lists desc field(s) "
            f"{bad_desc} that are not in the index fields "
            f"{list(index.fields)}."
        )

    unknown_include = [f for f in index.include if f not in known]
    if unknown_include:
        raise IncorrectUsageError(
            f"Index on '{element_cls.__name__}' references unknown "
            f"include field(s) {unknown_include}."
        )
