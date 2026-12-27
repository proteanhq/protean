"""Alembic hooks that limit autogenerate to the provider's tables and its raw indexes."""

from __future__ import annotations

import contextlib
import re
import warnings
from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Any

from alembic.autogenerate import compare_metadata, renderers
from alembic.autogenerate.render import _repr_type
from alembic.operations import ops
from sqlalchemy import (
    Column,
    Computed,
    Constraint,
    DefaultClause,
    Index,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    UniqueConstraint,
    event,
    func,
    inspect,
    text,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.exc import SAWarning
from sqlalchemy.sql import ClauseElement
from sqlalchemy.sql.schema import ColumnCollectionConstraint
from sqlalchemy.sql.visitors import iterate
from sqlalchemy.types import TypeEngine

from protean.adapters.database.sqlalchemy import (
    DECIMAL_COLLATION,
    NULL_SORT_INDEX_INFO_KEY,
    _DecimalText,
    _fit_identifier,
    _max_identifier_length,
    _raw_indexes_of,
    decimal_column_text,
)
from protean.core.index import RawIndex
from protean.exceptions import ConfigurationError

if TYPE_CHECKING:
    from alembic.autogenerate.api import AutogenContext
    from alembic.ddl.impl import DefaultImpl
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy.engine import Connection, Inspector
    from sqlalchemy.engine.interfaces import ReflectedColumn


def configure_options(
    metadata: MetaData, dialect_name: str, connection: Connection | None
) -> dict[str, Any]:
    """Return the keyword arguments for ``context.configure``, online or offline.

    The options limit the comparison to the tables the provider owns, each
    matched by its schema and its name. The ``process_revision_directives``
    hook adds the raw indexes, which autogenerate does not detect.
    ``connection`` is None in offline mode, where nothing is compared.
    """
    comparison = _Comparison(metadata, connection)
    return {
        "target_metadata": metadata,
        "compare_type": _differs_in_decimal_collation,
        # SQLite alters most columns only by copying the table.
        "render_as_batch": dialect_name == "sqlite",
        "version_table_schema": metadata.schema,
        "include_schemas": True,
        "include_name": comparison.include_name,
        "include_object": comparison.include_object,
        "process_revision_directives": comparison.process_revision_directives,
        "render_item": render_item,
    }


def _differs_in_decimal_collation(
    context: MigrationContext,
    inspected_column: Column[Any],
    metadata_column: Column[Any],
    inspected_type: TypeEngine[Any],
    metadata_type: TypeEngine[Any],
) -> bool | None:
    """Return True when only one of the two types sorts decimal text by number.

    Returns None otherwise, and Alembic then compares the types itself.
    """
    # Alembic compares no collations, so it finds a ``str`` column that became
    # a SQLite ``Decimal`` column unchanged.
    if _sorts_decimals(inspected_type, context.dialect) != _sorts_decimals(
        metadata_type, context.dialect
    ):
        return True
    return None


def _sorts_decimals(type_: TypeEngine[Any], dialect: Dialect) -> bool:
    # The implementation of a type is its variant for the database, if it has one.
    implementation = type_.dialect_impl(dialect)
    # SQLite finds a collation by its name in any case.
    return isinstance(implementation, _DecimalText) or (
        isinstance(implementation, String)
        and (implementation.collation or "").lower() == DECIMAL_COLLATION
    )


def render_item(type_: str, obj: Any, autogen_context: AutogenContext) -> str | bool:
    """Render a type that Alembic's own rendering would leave a migration unable to load.

    A PostgreSQL JSON type gets the SQLAlchemy prefix on its text type. The type
    of a SQLite ``Decimal`` column becomes a string type with its collation.
    Returns False for every other item, which Alembic then renders itself.
    """
    if type_ != "type":
        return False
    if isinstance(obj, _DecimalText):
        prefix = autogen_context.opts["sqlalchemy_module_prefix"] or ""
        return f"{prefix}{obj.impl_instance!r}"
    if isinstance(obj, postgresql.JSON):
        return _render_postgresql_json(obj, autogen_context)
    return False


def _render_postgresql_json(
    obj: postgresql.JSON, autogen_context: AutogenContext
) -> str:
    # Alembic adds the ``sa.`` prefix to ``astext_type`` only when it migrates
    # PostgreSQL. A JSONB variant of a column on another database would
    # otherwise render a bare ``Text()``, which the migration does not import.
    if autogen_context.imports is not None:
        autogen_context.imports.add("from sqlalchemy.dialects import postgresql")
    prefix = autogen_context.opts["sqlalchemy_module_prefix"] or ""
    text_type = repr(obj.astext_type)
    rendered = "postgresql." + repr(obj).replace(
        f"astext_type={text_type}", f"astext_type={prefix}{text_type}"
    )
    # Alembic hands this hook the whole type before it expands the variants,
    # and ``repr`` leaves them out, so the hook renders them itself.
    for dialect in sorted(obj._variant_mapping):
        variant = _repr_type(
            obj._variant_mapping[dialect], autogen_context, _skip_variants=True
        )
        rendered += f".with_variant({variant}, {dialect!r})"
    return rendered


class _OwnedTables:
    """The tables of one provider's ``MetaData``, each found by schema and name.

    A schema is compared in the form reflection reports it: None for the
    default schema of the connection, else its name. Offline, with no
    connection, a schema is compared as it is written.
    """

    def __init__(self, metadata: MetaData, connection: Connection | None) -> None:
        self.default_schema = (
            connection.dialect.default_schema_name if connection else None
        )
        self.schema = self.normalized(metadata.schema)
        self.tables = {
            (self.normalized(table.schema), table.name): table
            for table in metadata.tables.values()
        }
        self.schemas = {schema for schema, _ in self.tables}

    def normalized(self, schema: str | None) -> str | None:
        """Return ``schema`` in the form reflection reports it."""
        return None if schema == self.default_schema else schema

    def table(self, schema: str | None, name: str) -> Table | None:
        """Return the owned table ``name`` in ``schema``, or None."""
        return self.tables.get((self.normalized(schema), name))

    def label(self, schema: str | None, name: str) -> str:
        """Return ``name``, qualified by its schema when that is not the provider's.

        Offline, a table in the default schema has no schema name to show, so
        it is named alone.
        """
        schema = self.normalized(schema)
        if schema == self.schema:
            return name
        qualifier = schema or self.default_schema
        return f"{qualifier}.{name}" if qualifier else name


class _Comparison:
    """The autogenerate hooks for one provider's ``MetaData``."""

    def __init__(self, metadata: MetaData, connection: Connection | None) -> None:
        self.owned = _OwnedTables(metadata, connection)
        self.connection = connection
        self.sqlite = connection is not None and connection.dialect.name == "sqlite"

    def include_name(self, name: str | None, type_: str, parent_names: Any) -> bool:
        if type_ == "schema":
            return name in self.owned.schemas
        if type_ == "table":
            # A table the provider does not own is never compared, and so never
            # dropped. ``alembic_version`` is one of them, and so is a table of
            # an owned name in another schema.
            schema = parent_names["schema_name"]
            return name is not None and self.owned.table(schema, name) is not None
        return True

    def _is_expression_sort_index(self, index: Index, name: str | None) -> bool:
        """Return True when ``name`` names a sort index that holds an expression.

        The model gives ``index``'s table that sort index.
        """
        if index.table is None:
            return False
        table = self.owned.table(index.table.schema, index.table.name)
        return table is not None and any(
            model_index.name == name
            and model_index.info.get(NULL_SORT_INDEX_INFO_KEY)
            and any(not isinstance(part, Column) for part in model_index.expressions)
            for model_index in table.indexes
        )

    def _include_unique_constraint(self, constraint: Any, reflected: bool) -> bool:
        """Return False for a constraint the primary key already enforces.

        One in the database is left out only on SQLite. Alembic asks about a
        constraint in the database only when the model has no match for it.
        """
        # The identifier field is marked unique as well as primary. On SQLite, a
        # table copy that drops a unique constraint also names an unnamed one on
        # the primary key. A model that declares no unique constraint on those
        # columns would then have Alembic remove it.
        if reflected and not self.sqlite:
            return True
        return not _is_primary_key(constraint)

    def include_object(
        self, obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
    ) -> bool:
        if type_ == "index" and self._is_expression_sort_index(obj, name):
            # Reflection returns a sort index's key expression in a form that
            # never matches the model's, so autogenerate would drop and create
            # the index on every run. The index is compared by name only.
            if reflected or self.connection is None:
                return False
            table_name, schema = obj.table.name, obj.table.schema
            if not inspect(self.connection).has_table(table_name, schema=schema):
                return True
            return name not in _index_names(self.connection, table_name, schema)
        if type_ == "index" and reflected and compare_to is None:
            # A raw index is in the database and not in ``Table.indexes``, so
            # without this autogenerate would drop it. Only its DDL names an
            # unnamed raw index, so a table that declares one drops no index.
            raw = _raw_indexes(self.owned.table(obj.table.schema, obj.table.name))
            if any(not index.name for index in raw):
                return False
            return name not in {index.name for index in raw}
        if type_ == "foreign_key_constraint" and not reflected and self.sqlite:
            # SQLite keeps a foreign key only to a table in the same database,
            # so SQLAlchemy leaves one to another schema out of the table it
            # creates, and the database never has it.
            return self.owned.normalized(obj.table.schema) == self.owned.normalized(
                obj.referred_table.schema
            )
        if type_ == "unique_constraint":
            return self._include_unique_constraint(obj, reflected)
        return True

    def process_revision_directives(
        self, context: MigrationContext, revision: Any, directives: list[Any]
    ) -> None:
        script = directives[0]
        if script.upgrade_ops is None:
            return
        _drop_primary_key_nullability(self.owned, script.upgrade_ops)
        _drop_primary_key_nullability(self.owned, script.downgrade_ops)
        if context.dialect.name == "sqlite":
            # The index rebuild looks for the table copies, which this adds to.
            _drop_removed_unnamed_uniques(context, self.owned, script)
            _rebuild_indexes_after_copy(context, self.owned, script)
        created = _add_raw_indexes_to_new_tables(
            self.owned, script.upgrade_ops.ops, self.sqlite
        )
        _add_missing_indexes(context, self.owned, script, created)
        _drop_stale_sort_indexes(context, self.owned, script)
        max_length = _max_identifier_length(context.dialect)
        _name_unique_constraints(script.upgrade_ops, max_length)
        _name_unique_constraints(script.downgrade_ops, max_length)
        if self.sqlite:
            _name_uniques_before_drops(context, script)
        # An empty migration adds a step to the history that does nothing.
        if script.upgrade_ops.is_empty():
            directives[:] = []


def differences(context: Any, metadata: MetaData) -> list[str]:
    """Return one line per difference between the database and ``metadata``.

    ``protean db check`` reports these lines. ``context`` is Alembic's
    environment context, configured online with ``configure_options``. Each
    line is the operation, then the table, then ``.<column>`` or
    ``.<index or constraint name>`` where there is one, such as
    ``add_column order.discount``. A table in a schema other than the provider's is named
    ``<schema>.<table>``. The lines are sorted. The comparison leaves out the
    differences that a generated migration leaves out. It reports a named raw index, or a
    SQLite sort index, that an existing table lacks as ``add_index``, and a SQLite sort
    index the model no longer declares as ``remove_index``. It reports an unnamed SQLite
    unique constraint the model no longer declares as ``remove_constraint``. Nothing is
    written to the database.

    Raises:
        ConfigurationError: The database is not at the latest revision of the
            migrations folder.
    """
    migration_context = context.get_context()
    database_heads = set(migration_context.get_current_heads())
    folder_heads = set(context.script.get_heads())
    if database_heads != folder_heads:
        raise ConfigurationError(
            "The database is not at the latest migration, so it cannot be "
            "compared with the table definitions. "
            + _behind_head_hint(context.script, database_heads, folder_heads)
        )

    return _compare(migration_context, metadata)


def _behind_head_hint(
    script: ScriptDirectory, database_heads: set[str], folder_heads: set[str]
) -> str:
    known = {revision.revision for revision in script.walk_revisions()}
    unknown = sorted(database_heads - known)
    if unknown:
        return (
            f"The database is at revision {', '.join(unknown)}, which the "
            "migrations folder does not have."
        )
    if len(folder_heads) > 1:
        return (
            "The migrations folder has more than one head. Run "
            "`protean db upgrade heads` first."
        )
    return "Run `protean db upgrade` first."


def _compare(migration_context: MigrationContext, metadata: MetaData) -> list[str]:
    """Return the sorted lines of ``differences``, without the check on the heads."""
    connection = migration_context.connection
    assert connection is not None
    owned = _OwnedTables(metadata, connection)
    diffs = _flatten(compare_metadata(migration_context, metadata))
    lines = [
        _diff_line(diff, owned)
        for diff in diffs
        if not _changes_primary_key_nullability(owned, diff)
    ]
    lines += [
        f"add_index {owned.label(table.schema, table.name)}.{name}"
        for table, name, _ in _missing_indexes(connection, owned, set())
    ]
    lines += [
        f"remove_index {owned.label(table.schema, table.name)}.{name}"
        for table, name, _ in _stale_sort_indexes(connection, owned)
    ]
    lines += [
        f"remove_constraint {owned.label(table.schema, table.name)}.{','.join(columns)}"
        for table, columns in _removed_unnamed_uniques(connection, owned)
    ]
    return sorted(lines)


def _flatten(diffs: list[Any]) -> list[tuple[Any, ...]]:
    """``diffs`` with each list of column changes replaced by its changes."""
    flat: list[tuple[Any, ...]] = []
    for diff in diffs:
        flat += diff if isinstance(diff, list) else [diff]
    return flat


def _changes_primary_key_nullability(
    owned: _OwnedTables, diff: tuple[Any, ...]
) -> bool:
    # ``("modify_nullable", schema, table, column, kw, existing, new)``
    return diff[0] == "modify_nullable" and _is_primary_key_column(
        owned, diff[1], diff[2], diff[3]
    )


def _diff_line(diff: tuple[Any, ...], owned: _OwnedTables) -> str:
    """Return ``diff``, one entry of ``compare_metadata``, as one line.

    The line reads ``<operation> <table>[.<name>]``. The table is qualified by
    its schema when that is not the provider's.
    """
    operation, subject = diff[0], diff[1]
    if isinstance(subject, Table):
        return f"{operation} {owned.label(subject.schema, subject.name)}"
    if isinstance(subject, (Index, Constraint)):
        table = subject.table
        assert table is not None
        name = owned.label(table.schema, table.name)
        if isinstance(subject.name, str):
            return f"{operation} {name}.{subject.name}"
        # An unnamed constraint has the name None when it is reflected and a
        # placeholder that is not a string when it is declared, so the line
        # names its columns.
        columns: list[Column[Any]] = (
            list(subject.columns)
            if isinstance(subject, ColumnCollectionConstraint)
            else []
        )
        if not columns:
            return f"{operation} {name}"
        return f"{operation} {name}.{','.join(column.name for column in columns)}"
    # A column change: ``(operation, schema, table, column, ...)``, where the
    # column is a ``Column`` or, in a ``modify_*`` change, its name.
    schema, table, column = diff[1], diff[2], diff[3]
    column_name = column if isinstance(column, str) else column.name
    return f"{operation} {owned.label(schema, table)}.{column_name}"


def _raw_indexes(table: Table | None) -> list[RawIndex]:
    return [] if table is None else _raw_indexes_of(table)


def _is_primary_key(constraint: Any) -> bool:
    primary = {column.name for column in constraint.table.primary_key.columns}
    return bool(primary) and {column.name for column in constraint.columns} == primary


def _drop_primary_key_nullability(owned: _OwnedTables, container: Any) -> None:
    """Remove the nullability changes autogenerate finds on primary key columns.

    Protean declares an identifier column NOT NULL. A SQLite table that an
    earlier Protean release created holds a nullable identifier, so the model
    and the database differ there. Changing it copies the whole table, and
    Protean never writes a NULL identifier. An op left with no change, and a
    table left with no op, are removed.
    """
    if container is None:
        return
    kept: list[Any] = []
    for op in container.ops:
        if isinstance(op, ops.ModifyTableOps):
            _drop_primary_key_nullability(owned, op)
            if op.ops:
                kept.append(op)
        elif isinstance(op, ops.AlterColumnOp) and _alters_primary_key(owned, op):
            op.modify_nullable = None
            op.kw.pop("autoincrement", None)
            if op.has_changes():
                kept.append(op)
        else:
            kept.append(op)
    container.ops = kept


def _alters_primary_key(owned: _OwnedTables, op: ops.AlterColumnOp) -> bool:
    return _is_primary_key_column(owned, op.schema, op.table_name, op.column_name)


def _is_primary_key_column(
    owned: _OwnedTables, schema: str | None, table_name: str, column: str
) -> bool:
    table = owned.table(schema, table_name)
    return table is not None and column in table.primary_key.columns


def _name_unique_constraints(container: Any, max_length: int) -> None:
    """Name each unnamed unique constraint ``container`` adds or drops.

    The name is ``<table>_<columns>_key``, shortened with a hash suffix when it
    is longer than ``max_length``. A drop whose reverse is not a
    ``CreateUniqueConstraintOp`` stays unnamed.
    """
    # SQLite alters a constraint only by copying the table, and the copy needs
    # a name for the new constraint. Other databases drop a constraint only by
    # its name.
    if container is None:
        return
    for op in container.ops:
        if isinstance(op, ops.ModifyTableOps):
            _name_unique_constraints(op, max_length)
        elif isinstance(op, ops.CreateUniqueConstraintOp):
            if not isinstance(op.constraint_name, str):
                op.constraint_name = _unique_constraint_name(
                    op.table_name, op.columns, max_length
                )
        elif (
            isinstance(op, ops.DropConstraintOp)
            and op.constraint_type == "unique"
            and not isinstance(op.constraint_name, str)
            and isinstance(op._reverse, ops.CreateUniqueConstraintOp)
        ):
            op.constraint_name = _unique_constraint_name(
                op.table_name, op._reverse.columns, max_length
            )


def _unique_constraint_name(
    table_name: str, columns: Sequence[str], max_length: int
) -> str:
    # PostgreSQL counts its limit in bytes, and a name that fits in bytes also
    # fits a limit counted in characters.
    return _fit_identifier(
        f"{table_name}_{'_'.join(columns)}_key", max_length, in_bytes=True
    )


# The name ``_unique_constraint_name`` gives, as a SQLAlchemy naming convention.
# A migration drops a constraint by this name on a database that holds it
# unnamed, so the two must agree.
_UNIQUE_NAMING_CONVENTION = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}


class _NameUniquesAndModifyTableOps(ops.ModifyTableOps):
    """Table changes whose SQLite copy first names the unnamed unique constraints."""


@renderers.dispatch_for(_NameUniquesAndModifyTableOps)
def _render_name_uniques_and_modify_table(
    autogen_context: AutogenContext, op: _NameUniquesAndModifyTableOps
) -> list[str]:
    lines: list[str] = renderers.dispatch(ops.ModifyTableOps)(autogen_context, op)
    # Alembic's renderer has no way to pass ``naming_convention``.
    header = (
        f"with op.batch_alter_table({op.table_name!r}, schema={op.schema!r}, "
        f"naming_convention={_UNIQUE_NAMING_CONVENTION!r}) as batch_op:"
    )
    return [header, *lines[1:]]


def _name_uniques_before_drops(context: MigrationContext, script: Any) -> None:
    """Make each table copy in ``script`` that drops a unique constraint name them first.

    Raises:
        ConfigurationError: Two unique constraints of such a table would get
            the same name.
    """
    # Two databases at one revision can hold the same constraint with and
    # without a name: a table copy and a downgrade name it, and ``db setup``
    # does not. The drop has to find it on both.
    connection = context.connection
    assert connection is not None
    max_length = _max_identifier_length(context.dialect)
    for container in (script.upgrade_ops, script.downgrade_ops):
        for position, op in enumerate(container.ops):
            if not isinstance(op, ops.ModifyTableOps):
                continue
            drops = [
                child
                for child in op.ops
                if isinstance(child, ops.DropConstraintOp)
                and child.constraint_type == "unique"
            ]
            if drops:
                _refuse_shared_unique_name(connection, op, drops, max_length)
                container.ops[position] = _NameUniquesAndModifyTableOps(
                    op.table_name, op.ops, schema=op.schema
                )


def _refuse_shared_unique_name(
    connection: Connection,
    op: ops.ModifyTableOps,
    drops: list[ops.DropConstraintOp],
    max_length: int,
) -> None:
    """Raise when a copy of the table gives one name to two unique constraints.

    The constraints are those the table holds before ``op`` runs: the ones in
    the database, without those ``op`` creates and with those ``drops`` removes.
    """
    # Alembic keeps one constraint per name in a copy, so the other would be
    # lost without an error.
    #
    # The database is at the state before the upgrade. A downgrade starts from
    # the state after it, which lacks what the downgrade creates.
    created = [
        (child.constraint_name, list(child.columns))
        for child in op.ops
        if isinstance(child, ops.CreateUniqueConstraintOp)
    ]
    existing = [
        (
            constraint["name"]
            or _unique_constraint_name(
                op.table_name, constraint["column_names"], max_length
            ),
            constraint["column_names"],
        )
        for constraint in inspect(connection).get_unique_constraints(
            op.table_name, schema=op.schema
        )
    ]
    constraints: list[tuple[Any, list[str]]] = [
        constraint for constraint in existing if constraint not in created
    ]
    constraints += [
        (drop.constraint_name, list(drop._reverse.columns))
        for drop in drops
        if isinstance(drop._reverse, ops.CreateUniqueConstraintOp)
    ]
    named: dict[str, list[str]] = {}
    for name, columns in constraints:
        other = named.setdefault(name, columns)
        if other != columns:
            raise ConfigurationError(
                f"Table '{op.table_name}' has a unique constraint on "
                f"({', '.join(other)}) and one on ({', '.join(columns)}), and the "
                f"migration would name both '{name}'. Write this migration by hand."
            )


def _drop_removed_unnamed_uniques(
    context: MigrationContext, owned: _OwnedTables, script: Any
) -> None:
    """Drop each constraint :func:`_removed_unnamed_uniques` returns in ``script``.

    The upgrade drops the constraint before the table's other changes. The
    downgrade creates it again, under a name, after the table's other changes.
    """
    connection = context.connection
    assert connection is not None
    max_length = _max_identifier_length(context.dialect)
    for table, columns in _removed_unnamed_uniques(connection, owned):
        name = _unique_constraint_name(table.name, columns, max_length)
        upgrade, downgrade = script.upgrade_ops.ops, script.downgrade_ops.ops

        position = _table_ops_position(owned, upgrade, table)
        if position is None:
            position = len(upgrade)
            upgrade.append(ops.ModifyTableOps(table.name, [], schema=table.schema))
        create = ops.CreateUniqueConstraintOp(
            name, table.name, columns, schema=table.schema
        )
        upgrade[position].ops.insert(
            0,
            ops.DropConstraintOp(
                name, table.name, "unique", schema=table.schema, _reverse=create
            ),
        )

        position = _table_ops_position(owned, downgrade, table)
        if position is None:
            position = 0
            downgrade.insert(0, ops.ModifyTableOps(table.name, [], schema=table.schema))
        downgrade[position].ops.append(create)


def _table_ops_position(
    owned: _OwnedTables, container_ops: list[Any], table: Table
) -> int | None:
    """Return the position of the op that holds the changes to ``table``, or None."""
    return next(
        (
            position
            for position, op in enumerate(container_ops)
            if isinstance(op, ops.ModifyTableOps)
            and owned.table(op.schema, op.table_name) is table
        ),
        None,
    )


def _removed_unnamed_uniques(
    connection: Connection, owned: _OwnedTables
) -> list[tuple[Table, list[str]]]:
    """Return the table and columns of each unnamed constraint the model lacks.

    A constraint is matched to the model by its columns, in any order. One on
    the primary key columns of the model or of the database is never returned.
    Databases other than SQLite name every unique constraint, so they return
    none.
    """
    # ``unique=True`` puts a constraint inside CREATE TABLE without a name,
    # SQLite reports it that way, and Alembic looks for removed constraints
    # only among the named ones.
    if connection.dialect.name != "sqlite":
        return []
    existing = _existing_tables(connection, owned)
    inspector = inspect(connection)
    removed: list[tuple[Table, list[str]]] = []
    for (schema, table_name), table in owned.tables.items():
        if (schema, table_name) not in existing:
            continue
        declared = {
            frozenset(column.name for column in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, (PrimaryKeyConstraint, UniqueConstraint))
        }
        primary_key = inspector.get_pk_constraint(table_name, schema=schema)
        declared.add(frozenset(primary_key["constrained_columns"]))
        removed += [
            (table, constraint["column_names"])
            for constraint in inspector.get_unique_constraints(
                table_name, schema=schema
            )
            if constraint["name"] is None
            and frozenset(constraint["column_names"]) not in declared
        ]
    return sorted(removed, key=lambda entry: (entry[0].fullname, entry[1]))


def _add_raw_indexes_to_new_tables(
    owned: _OwnedTables, upgrade: list[Any], sqlite: bool
) -> set[tuple[str | None, str]]:
    """Put each raw index, and on SQLite each sort index, right after its table's create op.

    Returns the schema, as reflection names it, and the name of each table the
    migration creates.
    """
    created: set[tuple[str | None, str]] = set()
    for position in range(len(upgrade) - 1, -1, -1):
        op = upgrade[position]
        if isinstance(op, ops.CreateTableOp):
            created.add((owned.normalized(op.schema), op.table_name))
            table = owned.table(op.schema, op.table_name)
            new_ops: list[Any] = [_execute_sql(raw.ddl) for raw in _raw_indexes(table)]
            if sqlite and table is not None:
                new_ops += [
                    ops.CreateIndexOp.from_index(index)
                    for index in _sort_indexes(table)
                ]
            upgrade[position + 1 : position + 1] = new_ops
    return created


def _sort_indexes(table: Table) -> list[Index]:
    """Return the table's sort indexes, sorted by name."""
    return sorted(
        (index for index in table.indexes if index.info.get(NULL_SORT_INDEX_INFO_KEY)),
        key=lambda index: str(index.name),
    )


def _rebuild_indexes_after_copy(
    context: MigrationContext, owned: _OwnedTables, script: Any
) -> None:
    """Rebuild the indexes a SQLite table copy drops or changes, in ``script``.

    Alembic's batch mode copies a SQLite table from reflection, and reflection
    leaves out expression indexes and the sort order of an index column. After
    each op that copies a table in the upgrade, each index the database holds
    before the migration is dropped and created again from the model when it
    is a named raw index or a declared index with an expression, such as a DESC
    column. A partial index whose condition reads a column that the op turns into
    decimal text is rebuilt in the same way, also when the text type is the
    column's ``with_variant`` type for SQLite. A new index with an expression is
    created after the copy too. After
    each op that copies a table in the downgrade, each index the database holds
    before the migration is dropped and created again from the statement SQLite
    stored for it, so the downgrade restores the old definition of an index the
    migration changes. Each index is dropped in the
    schema of its table. A raw index is created by its DDL verbatim, so it lands
    in the schema the DDL names. A stored statement is created in the schema of
    its table.
    """
    connection = context.connection
    assert connection is not None
    for container, rebuild in (
        (script.upgrade_ops, _index_rebuild),
        (script.downgrade_ops, _stored_index_rebuild),
    ):
        for position in range(len(container.ops) - 1, -1, -1):
            op = container.ops[position]
            if isinstance(op, ops.ModifyTableOps) and _copies_table(op):
                rebuilt = rebuild(connection, owned, op)
                recreated = {
                    child.index_name
                    for child in rebuilt
                    if isinstance(child, ops.CreateIndexOp)
                }
                container.ops[position + 1 : position + 1] = [
                    create
                    for create in _take_expression_index_creates(op)
                    if create.index_name not in recreated
                ] + rebuilt


def _take_expression_index_creates(
    op: ops.ModifyTableOps,
) -> list[ops.CreateIndexOp]:
    """Remove each create of an index with an expression from ``op``, and return them."""
    # Alembic's table copy looks up each part of a new index as a column name,
    # so it fails on an expression.
    creates = [
        child
        for child in op.ops
        if isinstance(child, ops.CreateIndexOp)
        and not all(isinstance(part, (str, Column)) for part in child.columns)
    ]
    op.ops = [child for child in op.ops if child not in creates]
    return creates


def _index_rebuild(
    connection: Connection, owned: _OwnedTables, op: ops.ModifyTableOps
) -> list[Any]:
    """Return the drop and create ops of each index that the table copy of ``op`` loses.

    Only the indexes the database holds are rebuilt. The others are created by
    the migration's own ops.
    """
    table = owned.table(op.schema, op.table_name)
    assert table is not None
    present = _index_names(connection, op.table_name, op.schema)
    rebuilt: list[Any] = []
    for name, create in _lossy_indexes(
        table, _columns_made_decimal_text(op, connection.dialect)
    ):
        if name in present:
            # The copy keeps an index it can reflect, in its reflected form.
            rebuilt += [_drop_if_exists(connection, owned, name, op.schema), create]
    return rebuilt


def _columns_made_decimal_text(op: ops.ModifyTableOps, dialect: Dialect) -> set[str]:
    """Return the columns whose type ``op`` changes to the type of a SQLite ``Decimal``."""
    return {
        child.column_name
        for child in op.ops
        if isinstance(child, ops.AlterColumnOp)
        and child.modify_type is not None
        and _sorts_decimals(child.modify_type, dialect)
    }


def _stored_index_rebuild(
    connection: Connection, owned: _OwnedTables, op: ops.ModifyTableOps
) -> list[Any]:
    """Return the drop and create ops of each current index of the table.

    Each index is created in the table's schema from its statement in
    ``sqlite_master``. An index SQLite creates for a constraint has no
    statement, and the copy keeps it.
    """
    rebuilt: list[Any] = []
    for name, sql in _stored_index_sql(connection, op.table_name, op.schema):
        rebuilt += [
            _drop_if_exists(connection, owned, name, op.schema),
            _execute_sql(_in_schema(connection, sql, op.schema)),
        ]
    return rebuilt


_STORED_INDEX_PREFIX = re.compile(r"^CREATE\s+(?:UNIQUE\s+)?INDEX\s+", re.IGNORECASE)


def _in_schema(connection: Connection, sql: str, schema: str | None) -> str:
    """Qualify the index of ``sql``, a stored ``CREATE INDEX``, with ``schema``."""
    # SQLite stores the statement without the schema, and an unqualified
    # CREATE INDEX finds its table in the first schema that has one of that
    # name, which can be the default schema's table.
    if schema is None:
        return sql
    quoted = connection.dialect.identifier_preparer.quote_schema(schema)
    return _STORED_INDEX_PREFIX.sub(lambda match: f"{match.group(0)}{quoted}.", sql, 1)


def _execute_sql(sql: str) -> ops.ExecuteSQLOp:
    """Return an op that runs ``sql`` verbatim."""
    # Alembic runs a string through ``text()``, which reads a colon before a
    # word as a bind parameter, even inside a quoted literal. ``text()`` turns
    # each escaped colon back into a plain one.
    return ops.ExecuteSQLOp(sql.replace(":", r"\:"))


def _drop_if_exists(
    connection: Connection, owned: _OwnedTables, name: str, schema: str | None
) -> ops.ExecuteSQLOp:
    # The copy has already dropped the table's own index, so an unqualified
    # name would find an index of that name in an attached database.
    schema = schema or owned.default_schema
    return ops.ExecuteSQLOp(
        f"DROP INDEX IF EXISTS {_qualified(connection, name, schema)}"
    )


def _qualified(connection: Connection, name: str, schema: str | None) -> str:
    preparer = connection.dialect.identifier_preparer
    quoted = preparer.quote(name)
    return quoted if schema is None else f"{preparer.quote_schema(schema)}.{quoted}"


def _copies_table(op: ops.ModifyTableOps) -> bool:
    """Return whether Alembic copies the SQLite table to apply ``op``.

    The same rule as Alembic's ``SQLiteImpl.requires_recreate_in_batch``: only
    a plain added column and an index change run without a copy.
    """
    for child in op.ops:
        if isinstance(child, ops.AddColumnOp):
            default = child.column.server_default
            if isinstance(default, DefaultClause) and isinstance(
                default.arg, ClauseElement
            ):
                return True
            if isinstance(default, Computed) and default.persisted:
                return True
        elif not isinstance(child, (ops.CreateIndexOp, ops.DropIndexOp)):
            return True
    return False


def _lossy_indexes(table: Table, decimal_columns: set[str]) -> list[tuple[str, Any]]:
    """Return each named index of ``table`` a SQLite copy loses, with its create op.

    The copy keeps the condition of a partial index as the database holds it. A
    condition on one of ``decimal_columns`` then compares a number, and SQLite
    does not use the index for a filter that compares text.
    """
    lossy: list[tuple[str, Any]] = [
        (index.name, ops.CreateIndexOp.from_index(index))
        for index in sorted(table.indexes, key=lambda index: str(index.name))
        if index.name
        and (
            not all(isinstance(column, Column) for column in index.expressions)
            or _condition_columns(index) & decimal_columns
        )
    ]
    lossy += [
        (raw.name, _execute_sql(raw.ddl)) for raw in _raw_indexes(table) if raw.name
    ]
    return lossy


def _condition_columns(index: Index) -> set[str]:
    """Return the names of the columns in the condition of a SQLite partial index."""
    condition = index.dialect_options["sqlite"]["where"]
    if condition is None:
        return set()
    return {part.name for part in iterate(condition) if isinstance(part, Column)}


def _add_missing_indexes(
    context: MigrationContext,
    owned: _OwnedTables,
    script: Any,
    created: set[tuple[str | None, str]],
) -> None:
    """Add to ``script`` each index an existing table lacks and autogenerate does not detect.

    A table exists when the database has it and the migration does not create
    it. Each index :func:`_missing_indexes` returns is created in the upgrade
    and dropped in the downgrade.
    """
    connection = context.connection
    assert connection is not None
    for table, name, create in _missing_indexes(connection, owned, created):
        script.upgrade_ops.ops.append(create)
        script.downgrade_ops.ops.insert(
            0, ops.DropIndexOp(name, table.name, schema=table.schema)
        )


def _missing_indexes(
    connection: Connection,
    owned: _OwnedTables,
    created: set[tuple[str | None, str]],
) -> list[tuple[Table, str, Any]]:
    """Return the table, name and create op of each missing index.

    A missing index is one an existing table lacks and autogenerate does not
    detect. Autogenerate detects neither a named raw index nor, on SQLite, a sort
    index, which holds an expression. A table exists when
    :func:`_existing_tables` returns it and its schema and name are not in
    ``created``. An index is lacking when the table has no index of its name.
    """
    existing = _existing_tables(connection, owned) - created
    sqlite = connection.dialect.name == "sqlite"
    missing: list[tuple[Table, str, Any]] = []
    for (schema, table_name), table in owned.tables.items():
        if (schema, table_name) not in existing:
            continue
        present = _index_names(connection, table_name, schema)
        missing += [
            (table, raw.name, _execute_sql(raw.ddl))
            for raw in _raw_indexes(table)
            if raw.name and raw.name not in present
        ]
        if sqlite:
            missing += [
                (table, str(index.name), ops.CreateIndexOp.from_index(index))
                for index in _sort_indexes(table)
                if index.name not in present
            ]
    return missing


def _existing_tables(
    connection: Connection, owned: _OwnedTables
) -> set[tuple[str | None, str]]:
    """Return the schema and name of each database table in a schema the model uses.

    A schema the database lacks has no tables.
    """
    inspector = inspect(connection)
    # Reflecting tables in a schema the database lacks raises on SQLite and
    # MySQL, and a declared schema may not exist yet.
    schemas = {owned.normalized(schema) for schema in inspector.get_schema_names()}
    return {
        (schema, name)
        for schema in owned.schemas
        if schema is None or schema in schemas
        for name in inspector.get_table_names(schema=schema)
    }


# The NULL-placement key a sort index holds, as SQLite stores it.
_NULL_SORT_KEY_SQL = re.compile(r"\bTHEN\s+1\s+ELSE\s+0\s+END\b", re.IGNORECASE)


def _drop_stale_sort_indexes(
    context: MigrationContext, owned: _OwnedTables, script: Any
) -> None:
    """Drop each index :func:`_stale_sort_indexes` returns in ``script``.

    The upgrade drops the index. The downgrade creates it again from the
    statement SQLite stored for it, after its other ops, unless the downgrade
    copies the table and so already rebuilds every stored index.
    """
    connection = context.connection
    assert connection is not None
    for table, name, sql in _stale_sort_indexes(connection, owned):
        script.upgrade_ops.ops.append(
            _drop_if_exists(connection, owned, name, table.schema)
        )
        # The downgrade may first restore a column the index holds.
        if not _copies_in(owned, script.downgrade_ops, table):
            script.downgrade_ops.ops.append(
                _execute_sql(_in_schema(connection, sql, table.schema))
            )


def _copies_in(owned: _OwnedTables, container: Any, table: Table) -> bool:
    """Return whether an op of ``container`` copies ``table``."""
    return any(
        isinstance(op, ops.ModifyTableOps)
        and op.table_name == table.name
        and owned.normalized(op.schema) == owned.normalized(table.schema)
        and _copies_table(op)
        for op in container.ops
    )


def _stale_sort_indexes(
    connection: Connection, owned: _OwnedTables
) -> list[tuple[Table, str, str]]:
    """Return the table, name and stored statement of each stale SQLite sort index.

    A sort index is stale when an existing table holds it and the model no
    longer declares it.
    A sort index is named ``<index>_nl`` and holds a NULL-placement key.
    SQLAlchemy does not reflect a SQLite expression index, so autogenerate
    never proposes to drop one. Other databases need no such step.
    """
    if connection.dialect.name != "sqlite":
        return []
    existing = _existing_tables(connection, owned)
    stale: list[tuple[Table, str, str]] = []
    for (schema, table_name), table in owned.tables.items():
        raw = _raw_indexes(table)
        # Only its DDL names an unnamed raw index, so such a table drops none.
        if (schema, table_name) not in existing or any(not index.name for index in raw):
            continue
        declared = {index.name for index in table.indexes} | {
            index.name for index in raw
        }
        stale += [
            (table, name, sql)
            for name, sql in _stored_index_sql(connection, table_name, schema)
            if name.endswith("_nl")
            and name not in declared
            and _NULL_SORT_KEY_SQL.search(sql)
        ]
    return stale


def _index_names(
    connection: Connection, table_name: str, schema: str | None
) -> set[str]:
    """Return the names of every index on a table, expression indexes included."""
    if connection.dialect.name == "sqlite":
        # SQLAlchemy's SQLite reflection leaves expression indexes out.
        return {name for name, _ in _sqlite_indexes(connection, table_name, schema)}
    return {
        index["name"]
        for index in inspect(connection).get_indexes(table_name, schema=schema)
        if index["name"]
    }


def _stored_index_sql(
    connection: Connection, table_name: str, schema: str | None
) -> list[tuple[str, str]]:
    """Return the name and ``CREATE INDEX`` statement of each SQLite index with one."""
    return sorted(
        (name, sql)
        for name, sql in _sqlite_indexes(connection, table_name, schema)
        if sql is not None
    )


def _sqlite_indexes(
    connection: Connection, table_name: str, schema: str | None
) -> list[tuple[str, str | None]]:
    rows = connection.execute(
        text(
            f"SELECT name, sql FROM {_sqlite_master(connection, schema)} WHERE type = 'index' AND tbl_name = :t"
        ),
        {"t": table_name},
    )
    return [(row[0], row[1]) for row in rows]


def _sqlite_master(connection: Connection, schema: str | None) -> str:
    """Return the name of the table in which SQLite keeps the statements of ``schema``."""
    if schema is None:
        return "sqlite_master"
    quoted = connection.dialect.identifier_preparer.quote_schema(schema)
    return f"{quoted}.sqlite_master"


# A comment, a quoted name or string, a word, or a character that shapes a
# ``CREATE TABLE`` statement. A comment and a quoted token can hold any of the others.
_SQL_TOKEN = re.compile(
    r"""
    (?P<comment>--[^\n]*|/\*.*?\*/)
    |(?P<quoted>'(?:[^']|'')*'|"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])
    |(?P<word>[\w$]+)
    |(?P<mark>[(),])
    """,
    re.VERBOSE | re.DOTALL,
)


def _unquoted(token: str) -> str:
    """Return the name that a quoted SQLite identifier stands for."""
    quote = token[0]
    if quote == "[":
        return token[1:-1]
    return token[1:-1].replace(quote * 2, quote)


def _column_definitions(create_table: str) -> Iterator[list[re.Match[str]]]:
    """Yield the words and quoted tokens of each column and table constraint.

    ``create_table`` is a ``CREATE TABLE`` statement. The tokens inside nested
    parentheses are left out.
    """
    depth = 0
    definition: list[re.Match[str]] = []
    for token in _SQL_TOKEN.finditer(create_table):
        mark = token["mark"]
        if mark == "(":
            depth += 1
        elif mark == ")":
            depth -= 1
            if depth == 0:
                break
        elif depth == 1 and mark == ",":
            yield definition
            definition = []
        elif depth == 1 and not token["comment"]:
            definition.append(token)
    yield definition


def _decimal_columns(create_table: str) -> set[str]:
    """Return the columns that a ``CREATE TABLE`` gives the decimal collation."""
    found: set[str] = set()
    for definition in _column_definitions(create_table):
        names = [
            _unquoted(token["quoted"]) if token["quoted"] else token["word"]
            for token in definition
        ]
        if any(
            (token["word"] or "").upper() == "COLLATE"
            and name.lower() == DECIMAL_COLLATION
            for token, name in zip(definition, names[1:], strict=False)
        ):
            found.add(names[0])
    return found


@contextlib.contextmanager
def decimal_collation_reflected(connection: Connection) -> Iterator[None]:
    """Give each SQLite ``Decimal`` column its collation when ``connection`` reflects it.

    SQLAlchemy reflects no collation. Alembic copies a table from its reflected
    columns, so without this the copy would sort a ``Decimal`` column as text.
    Has no effect on any other database or connection.
    """
    if connection.dialect.name != "sqlite":
        yield
        return

    def restore(
        inspector: Inspector, table: Table, column_info: ReflectedColumn
    ) -> None:
        reflected = column_info["type"]
        if inspector.bind is not connection or not isinstance(reflected, String):
            return
        # A migration can name the table in another case than its statement.
        create_table = connection.execute(
            text(
                f"SELECT sql FROM {_sqlite_master(connection, table.schema)} "
                "WHERE type = 'table' AND name = :t COLLATE NOCASE"
            ),
            {"t": table.name},
        ).scalar()
        if create_table and column_info["name"] in _decimal_columns(create_table):
            column_info["type"] = type(reflected)(
                length=reflected.length, collation=DECIMAL_COLLATION
            )

    event.listen(Table, "column_reflect", restore)
    try:
        yield
    finally:
        event.remove(Table, "column_reflect", restore)


_DECIMAL_TEXT_FUNCTION = "protean_decimal_text"


def write_converted_decimals_exactly(connection: Connection, impl: DefaultImpl) -> None:
    """Make a migration on ``impl`` write the text that Protean loads a stored number as.

    This covers each number column that the migration changes to decimal text,
    also through a ``with_variant`` type for SQLite. ``impl`` is the Alembic
    implementation that runs the migration on ``connection``. Has no effect on
    any database but SQLite.
    """
    if connection.dialect.name != "sqlite":
        return
    # SQLite's own ``CAST`` writes at most 15 or 17 digits of a float, depending
    # on its version. The text can then name another number, or hold more digits than
    # the field's ``scale`` allows.
    driver_connection: Any = connection.connection.dbapi_connection
    driver_connection.create_function(
        _DECIMAL_TEXT_FUNCTION, 1, decimal_column_text, deterministic=True
    )
    alembic_cast: Callable[..., None] = impl.cast_for_batch_migrate

    def cast_for_batch_migrate(
        existing: Column[Any], existing_transfer: dict[str, Any], new_type: Any
    ) -> None:
        if _sorts_decimals(new_type, connection.dialect) and not isinstance(
            existing.type, String
        ):
            existing_transfer["expr"] = getattr(func, _DECIMAL_TEXT_FUNCTION)(
                existing_transfer["expr"]
            )
        else:
            alembic_cast(existing, existing_transfer, new_type)

    # Alembic makes one implementation per run, so this ends with the run.
    impl.cast_for_batch_migrate = cast_for_batch_migrate  # type: ignore[method-assign]


@contextlib.contextmanager
def expression_index_warnings_hidden() -> Iterator[None]:
    """Hide SQLAlchemy's warning that it skipped an expression index.

    Reflection skips the expression indexes of some databases. Protean declares
    them only as raw indexes, which the runner checks by name.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Skipped unsupported reflection of expression-based index",
            category=SAWarning,
        )
        yield
