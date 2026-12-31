"""Plan the database models of one element, from the names and indexes that move to them."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

from protean.core.database_model import BaseDatabaseModel
from protean.upgrade_rewrite.class_form import _binds
from protean.upgrade_rewrite.classes import ClassRef, literal_name
from protean.upgrade_rewrite.field_names import assigned_names
from protean.upgrade_rewrite.imports import import_offset
from protean.upgrade_rewrite.indexes import is_raw
from protean.upgrade_rewrite.model_elements import (
    ModelElements,
    Option,
    RawIndex,
    Spot,
)
from protean.upgrade_rewrite.model_text import (
    COLUMN_TYPES,
    DIALECT_TYPES,
    TYPE_WORDS,
    literal_call,
    quoted,
    rename_value,
    with_entries,
)
from protean.upgrade_rewrite.scope import (
    Scope,
    _imported_paths,
    _walk_scope,
)

Move = TypeVar("Move")

# The field names that Elasticsearch reserves in every index.
ELASTICSEARCH_FIELDS = frozenset(
    {
        "_data_stream_timestamp",
        "_doc_count",
        "_feature",
        "_field_names",
        "_id",
        "_ignored",
        "_index",
        "_nested_path",
        "_routing",
        "_seq_no",
        "_source",
        "_tier",
        "_version",
    }
)


@dataclass(eq=False)
class Rename:
    """A stored name that a field statement gives one attribute of an element."""

    statement: ast.stmt
    attribute: str
    stored: str


@dataclass(eq=False)
class ElementMoves:
    """What moves from one element to its database models."""

    element: ClassRef
    renames: list[Rename] = field(default_factory=list)
    schema_names: list[Option] = field(default_factory=list)
    raw: list[RawIndex] = field(default_factory=list)


@dataclass(eq=False)
class Draft:
    """What one database model gains, for a new model or an existing one."""

    name: str
    database_type: str | None
    # ``None`` for a new model.
    model: ClassRef | None
    schema_name: str | None = None
    lines: list[str] = field(default_factory=list)
    indexes: list[str] = field(default_factory=list)
    # The names the text takes from ``protean``.
    names: set[str] = field(default_factory=set)
    # The text needs ``import sqlalchemy as sa``.
    alias: bool = False


class _Left(Exception):
    """A move that stays on the element, with the reason."""


class ElementPlan:
    """Decide which models take the moves of an element, and what each one gains.

    ``reasons`` holds each move that must stay, by its field statement, option or
    entry. It starts with the moves of this element that ``left`` names. The drafts
    are complete only when ``build`` adds no reason.
    """

    def __init__(
        self,
        elements: ModelElements,
        moves: ElementMoves,
        left: Mapping[ast.AST, str],
    ) -> None:
        self.elements = elements
        self.moves = moves
        self.element = moves.element
        self.module = moves.element.module
        self._nodes: list[ast.AST] = [
            *(rename.statement for rename in moves.renames),
            *(option.keyword for option in moves.schema_names),
            *(raw.entry for raw in moves.raw),
        ]
        self.reasons = {node: left[node] for node in self._nodes if node in left}
        self.drafts: dict[str | None, Draft] = {}
        # The text each move writes, with the models that take it.
        self.written: dict[ast.AST, list[tuple[str, str]]] = {}
        self.spot: Spot | None = None
        # The renames whose stored name another field has, or an adapter refuses.
        self.refused: set[ast.AST] = set()
        self._existing = elements.models(self.element).by_type
        self._schema_name: str | None = None

    def build(self) -> None:
        """Fill the drafts, or the reasons that stop them."""
        blocked = self.elements.blocked(self.element)
        if blocked is not None:
            self.leave(blocked)
            return
        for option in self.moves.schema_names:
            self._try(option.keyword, self._read_schema_name, option)
        for rename in self.moves.renames:
            self._try(rename.statement, self._rename, rename)
        for option in self.moves.schema_names:
            self._try(option.keyword, self._move_schema_name, option.keyword)
        for raw in self.moves.raw:
            self._try(raw.entry, self._move_index, raw)

    def leave(self, reason: str) -> None:
        """Leave every move of the element that has no other reason."""
        for node in self._nodes:
            self.reasons.setdefault(node, reason)

    def new_models(self) -> list[Draft]:
        """Return each new model, the one with no database type first."""
        drafts = [draft for draft in self.drafts.values() if draft.model is None]
        return sorted(drafts, key=lambda draft: draft.database_type or "")

    def _try(self, node: ast.AST, step: Callable[[Move], None], move: Move) -> None:
        if node in self.reasons:
            return
        try:
            step(move)
        except _Left as left:
            self.reasons.setdefault(node, str(left))

    # --- the models ---------------------------------------------------------

    def _draft(self, database_type: str | None) -> Draft:
        """Return the draft of the model for ``database_type``, a new one when none exists."""
        if database_type in self.drafts:
            return self.drafts[database_type]
        model = self._existing.get(database_type)
        if model is not None:
            self._check_editable(model)
            draft = Draft(model.name, database_type, model)
        else:
            draft = self._new_draft(database_type)
        self.drafts[database_type] = draft
        return draft

    def _check_editable(self, model: ClassRef) -> None:
        locked = self.elements.locked(model)
        if locked is not None:
            raise _Left(locked)
        forms = self.elements.classes.elements(model.module).declarations(model.cls)
        if any(keyword.arg is None for keyword in model.cls.keywords):
            raise _Left(f"`{model.name}` unpacks its options with `**`")
        if any(form.source is not None for form in forms):
            raise _Left(f"another module sets the options of `{model.name}`")

    def _new_draft(self, database_type: str | None) -> Draft:
        word = TYPE_WORDS[database_type] if database_type is not None else ""
        name = f"{self.element.name}{word}Model"
        if any(_binds(node, name) for node in ast.walk(self.module.source.tree)):
            raise _Left(f"the module already binds the name `{name}`")
        if self.spot is None:
            spot = self.elements.spot(self.element)
            if isinstance(spot, str):
                raise _Left(spot)
            self.spot = spot
        end = self.module.source.end(self.spot.anchor)
        self._check_name(self.element, "DatabaseModel", end)
        draft = Draft(name, database_type, None, names={"DatabaseModel"})
        if database_type is not None:
            self._copy_untyped(draft, self.spot)
        return draft

    def _copy_untyped(self, draft: Draft, spot: Spot) -> None:
        """Give a new typed model what the model with no type gives its database.

        Protean reads only the typed model once it exists.
        """
        draft.schema_name = self._schema_name
        untyped = self._existing.get(None)
        if untyped is None:
            return
        if self.elements.attributes(untyped):
            raise _Left(
                f"`{untyped.name}` declares columns that a new model with a database "
                "type would hide"
            )
        if any(keyword.arg is None for keyword in untyped.cls.keywords):
            raise _Left(f"`{untyped.name}` unpacks its options with `**`")
        for option in self.elements.options(untyped, "schema_name"):
            stated = literal_name(option.keyword.value)
            if stated is None:
                raise _Left(
                    f"the `schema_name` of `{untyped.name}` is not a string literal"
                )
            draft.schema_name = stated or draft.schema_name
        self._copy_indexes(draft, untyped, spot)

    def _copy_indexes(self, draft: Draft, untyped: ClassRef, spot: Spot) -> None:
        """Give ``draft`` each raw index of ``untyped`` that is for its database."""
        unreadable = f"the source does not settle the `indexes` of `{untyped.name}`"
        for option in self.elements.options(untyped, "indexes"):
            value = option.keyword.value
            if isinstance(value, ast.Constant) and value.value is None:
                continue
            module = self.elements.classes.module(option.source)
            if not isinstance(value, (ast.List, ast.Tuple)) or not all(
                is_raw(module, entry) for entry in value.elts
            ):
                raise _Left(unreadable)
        for raw in self.elements.raw_indexes(untyped):
            if raw.dialect not in DIALECT_TYPES:
                raise _Left(unreadable)
            if DIALECT_TYPES[raw.dialect] == draft.database_type:
                self._add_index(draft, raw, spot)

    # --- renames ------------------------------------------------------------

    def _rename(self, rename: Rename) -> None:
        self._check_attribute(rename.attribute)
        adapter = self.elements.adapter(self.element)
        if adapter.name is None:
            raise _Left(adapter.reason)
        types = {name for name in self._existing if name is not None} | {adapter.name}
        for name in sorted(types):
            if name not in TYPE_WORDS:
                raise _Left(
                    f"the command knows no rename form for the adapter `{name}`"
                )
            self._check_stored_name(rename, name)
        schemas = [option.keyword for option in self.moves.schema_names]
        if adapter.name not in self._existing and any(
            keyword in self.reasons for keyword in schemas
        ):
            raise _Left(
                f"the `schema_name` of `{self.element.name}` stays, and the new model "
                "needs it"
            )
        for name in sorted(types):
            self._write_rename(rename, name)

    def _check_attribute(self, attribute: str) -> None:
        """Refuse an attribute that a database model cannot give one field."""
        name = self.element.name
        if hasattr(BaseDatabaseModel, attribute):
            raise _Left(f"`{attribute}` is an attribute of every database model")
        fields = [
            *self._assigned_names(),
            *self.elements.places.embedded_names(self.element),
        ]
        renames = [each.attribute for each in self.moves.renames]
        if max(fields.count(attribute), renames.count(attribute)) > 1:
            raise _Left(
                f"two fields of `{name}` have the model attribute `{attribute}`"
            )

    def _write_rename(self, rename: Rename, database_type: str) -> None:
        draft = self._draft(database_type)
        if draft.model is not None and rename.attribute in self.elements.attributes(
            draft.model
        ):
            raise _Left(f"`{draft.name}` already declares `{rename.attribute}`")
        alias = "sa"
        if database_type in COLUMN_TYPES:
            alias, added = self._sqlalchemy(draft)
            draft.alias = draft.alias or added
            if any(alias == each.attribute for each in self.moves.renames):
                raise _Left(f"a field called `{alias}` hides SQLAlchemy in the model")
        encoding = self._position(draft)[0].module.source.encoding
        value = rename_value(database_type, rename.stored, alias, encoding)
        line = f"{rename.attribute} = {value}"
        draft.lines.append(line)
        self._record(rename.statement, draft, line)

    def _sqlalchemy(self, draft: Draft) -> tuple[str, bool]:
        """Return the name that SQLAlchemy has in the model of ``draft``, and whether to import it."""
        holder, before = self._position(draft)
        scope, source = holder.module.scope, holder.module.source
        imported = [n for n, m in scope.modules.items() if m == "sqlalchemy"]
        bound = [name for name in imported if name not in scope.conditional_imports]
        if imported and not bound:
            raise _Left(f"the module imports `{imported[0]}` inside a block")
        name = bound[0] if bound else "sa"
        taken = scope.is_local(name, holder.cls) or (
            draft.model is not None and name in self.elements.attributes(draft.model)
        )
        nodes = (
            _bindings(scope, name, holder.cls)
            if bound
            else [node for node in ast.walk(source.tree) if _binds(node, name)]
        )
        if taken or not all(_imports_sqlalchemy(node, name) for node in nodes):
            raise _Left(f"the module binds `{name}` to something other than SQLAlchemy")
        self._check_import(holder, "sqlalchemy", name, before)
        return name, not bound

    def _position(self, draft: Draft) -> tuple[ClassRef, int]:
        """Return the class whose module holds the model of ``draft``, and where Python runs its header."""
        if draft.model is not None:
            source = draft.model.module.source
            return draft.model, source.start(draft.model.cls)
        assert self.spot is not None
        return self.element, self.module.source.end(self.spot.anchor)

    def _check_import(
        self, holder: ClassRef, module: str, name: str, before: int
    ) -> None:
        """Refuse a model that Python runs before the module imports ``name``."""
        source = holder.module.source
        if not holder.module.scope.in_function(holder.cls) and (
            import_offset(source, module, name) >= before
        ):
            raise _Left(f"the module imports `{name}` below the place of the model")

    def _check_stored_name(self, rename: Rename, database_type: str) -> None:
        """Refuse a stored name that Protean or the database refuses."""
        stored = rename.stored
        elasticsearch = database_type == "elasticsearch"
        version = "entity_version" if elasticsearch else "_version"
        if (
            stored.startswith("-")
            or stored == version
            or (elasticsearch and stored in ELASTICSEARCH_FIELDS)
        ):
            self.refused.add(rename.statement)
            raise _Left(
                f"a model for `{database_type}` refuses the stored name `{stored}`"
            )
        others = [each for each in self.moves.renames if each is not rename]
        if stored in {each.stored for each in others} | self._plain_names():
            self.refused.add(rename.statement)
            raise _Left(
                f"another field of `{self.element.name}` is stored as `{stored}`"
            )

    def _plain_names(self) -> set[str]:
        """Return each assigned name of the element and its bases, its identifier and its embedded names, except a renamed one."""
        names = self._assigned_names()
        identifier = self.elements.classes.identifier(self.element)
        if identifier is not None:
            names.add(identifier.name)
        names.update(self.elements.places.embedded_names(self.element))
        return names - {rename.attribute for rename in self.moves.renames}

    def _assigned_names(self) -> set[str]:
        """Return each name that the body of the element or of a base assigns."""
        above = self.elements.classes.ancestors(self.element)
        return {
            name for each in [self.element, *above] for name in assigned_names(each.cls)
        }

    # --- the table name -----------------------------------------------------

    def _read_schema_name(self, option: Option) -> None:
        if option.elsewhere:
            raise _Left(f"another module sets the options of `{self.element.name}`")
        stated = literal_name(option.keyword.value)
        if stated is None:
            raise _Left("the value of `schema_name` is not a string literal")
        self._schema_name = stated or None

    def _move_schema_name(self, keyword: ast.keyword) -> None:
        """Give the table name to each model that states none, and to a new model with no type if none exists."""
        if self._schema_name is None:
            return
        text = f"schema_name={quoted(self._schema_name)}"
        for database_type in {None: None, **dict.fromkeys(self._existing)}:
            model = self._existing.get(database_type)
            if model is not None:
                stated = self.elements.options(model, "schema_name")
                if any(literal_name(o.keyword.value) != "" for o in stated):
                    continue
            draft = self._draft(database_type)
            draft.schema_name = self._schema_name
            self._record(keyword, draft, text)
        for draft in self.new_models():
            if draft.database_type and draft.schema_name == self._schema_name:
                self._record(keyword, draft, text)

    # --- raw indexes --------------------------------------------------------

    def _move_index(self, raw: RawIndex) -> None:
        if raw.option.elsewhere:
            raise _Left(f"another module sets the options of `{self.element.name}`")
        if raw.entries is None:
            raise _Left(
                "the value of `indexes` is not a list or tuple literal, or unpacks "
                "another list"
            )
        if not raw.is_call:
            raise _Left("the entry is not an `Index.from_sql(...)` call")
        dialect = raw.dialect
        if dialect not in DIALECT_TYPES:
            raise _Left(
                "the source does not state one of the dialects that Protean supports"
            )
        typed = DIALECT_TYPES[dialect]
        exists = typed in self.drafts or typed in self._existing
        draft = self._draft(typed if exists else None)
        self._add_index(draft, raw, self.spot)
        self._record(raw.entry, draft, draft.indexes[-1])

    def _add_index(self, draft: Draft, raw: RawIndex, spot: Spot | None) -> None:
        """Add the entry to ``draft``, as its source text when the model can read each name."""
        source = raw.option.source
        entry = source.start(raw.entry)
        if draft.model is None:
            assert spot is not None
            holder = self.element
            readable = entry < source.end(spot.anchor)
        else:
            holder = draft.model
            stated = self.elements.options(draft.model, "indexes")
            for option in stated:
                if with_entries(option.source, option.keyword, ["x"]) is None:
                    raise _Left(
                        f"the `indexes` of `{draft.name}` is not a list or tuple "
                        "literal"
                    )
            parents = source.parents
            readable = (
                source is holder.module.source
                and parents.get(holder.cls) is parents.get(self.element.cls)
                and entry < source.start(holder.cls)
            )
        holder, before = self._position(draft)
        if (
            source is holder.module.source
            and readable
            and not _changed_before(holder.module.scope, raw, before)
        ):
            draft.indexes.append(source.segment(raw.entry))
            return
        text = literal_call(source, raw.entry)
        if text is None:
            raise _Left(f"`{draft.name}` cannot read the names that this entry uses")
        self._check_name(holder, "Index", before)
        draft.names.add("Index")
        draft.indexes.append(text)

    # --- shared checks ------------------------------------------------------

    def _check_name(self, holder: ClassRef, name: str, before: int) -> None:
        """Refuse a module where ``name`` at ``before`` may stand for a class other than Protean's."""
        scope = holder.module.scope
        if name in scope.conditional_imports:
            raise _Left(f"the module imports `{name}` inside a block")
        foreign = self.elements.classes.elements(holder.module).bases.foreign(name)
        reassigned = not all(
            isinstance(node, (ast.Import, ast.ImportFrom))
            for node in _bindings(scope, name, holder.cls)
        )
        if foreign or reassigned or scope.is_local(name, holder.cls):
            raise _Left(f"the module binds `{name}` to something other than Protean's")
        self._check_import(holder, "protean", name, before)

    def _record(self, node: ast.AST, draft: Draft, text: str) -> None:
        self.written.setdefault(node, []).append((draft.name, text))


def _imports_sqlalchemy(node: ast.AST, name: str) -> bool:
    """Return whether ``node`` imports the ``sqlalchemy`` package as ``name``."""
    return _imported_paths(node).get(name) == "sqlalchemy"


def _bindings(scope: Scope, name: str, at: ast.AST) -> list[ast.AST]:
    """Return each node that can change what ``name`` stands for at ``at``.

    A ``global`` statement for the name counts, because its function can run at any time.
    """
    home = scope.home(name, at)
    found = [node for node in _walk_scope(home) if _binds(node, name)]
    if home is scope.source.tree:
        found.extend(
            node
            for node in ast.walk(home)
            if isinstance(node, ast.Global) and name in node.names
        )
    return found


def _changed_before(scope: Scope, raw: RawIndex, before: int) -> bool:
    """Return whether the entry can give another value at the offset ``before``.

    Its value changes when the module binds one of its names again on the way, or
    mentions there a name whose attributes, items or call result the entry reads.
    """
    assert isinstance(raw.entry, ast.Call)
    source = scope.source
    after = source.end(raw.option.keyword)
    arguments = [*raw.entry.args, *(keyword.value for keyword in raw.entry.keywords)]
    parts = [node for each in arguments for node in ast.walk(each)]
    read = {
        name
        for part in parts
        if isinstance(part, (ast.Attribute, ast.Subscript, ast.Call))
        for name in _names(part)
    }
    if any(
        isinstance(node, ast.Global) or after <= source.start(node) < before
        for name in _names(raw.entry)
        for node in _bindings(scope, name, raw.entry)
    ):
        return True
    return any(
        isinstance(node, ast.Name)
        and node.id in read
        and after <= source.start(node) < before
        for node in ast.walk(source.tree)
    )


def _names(expression: ast.AST) -> set[str]:
    return {node.id for node in ast.walk(expression) if isinstance(node, ast.Name)}
