"""Plan the database models of one element, from the names and indexes that move to them."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

from protean.upgrade_rewrite.class_form import ModuleContext, _binds
from protean.upgrade_rewrite.classes import ClassRef, literal_name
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
from protean.upgrade_rewrite.scope import assigned_names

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
        self._check_name(self.module, "DatabaseModel", self.element.cls)
        if self.spot is None:
            spot = self.elements.spot(self.element)
            if isinstance(spot, str):
                raise _Left(spot)
            self.spot = spot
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
            if not isinstance(value, (ast.List, ast.Tuple)) or not all(
                map(is_raw, value.elts)
            ):
                raise _Left(unreadable)
        for raw in self.elements.raw_indexes(untyped):
            if raw.dialect not in DIALECT_TYPES:
                raise _Left(unreadable)
            if DIALECT_TYPES[raw.dialect] == draft.database_type:
                self._add_index(draft, raw, spot)

    # --- renames ------------------------------------------------------------

    def _rename(self, rename: Rename) -> None:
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

    def _write_rename(self, rename: Rename, database_type: str) -> None:
        draft = self._draft(database_type)
        if draft.model is not None and rename.attribute in self.elements.attributes(
            draft.model
        ):
            raise _Left(f"`{draft.name}` already declares `{rename.attribute}`")
        alias = "sa"
        if database_type in COLUMN_TYPES:
            holder = draft.model or self.element
            alias, added = self._sqlalchemy(holder, draft.model)
            draft.alias = draft.alias or added
            if any(alias == each.attribute for each in self.moves.renames):
                raise _Left(f"a field called `{alias}` hides SQLAlchemy in the model")
        value = rename_value(database_type, rename.stored, alias)
        line = f"{rename.attribute} = {value}"
        draft.lines.append(line)
        self._record(rename.statement, draft, line)

    def _sqlalchemy(self, holder: ClassRef, model: ClassRef | None) -> tuple[str, bool]:
        """Return the name that SQLAlchemy has at ``holder``, and whether to import it."""
        scope = holder.module.scope
        bound = [
            name
            for name, module in scope.modules.items()
            if module == "sqlalchemy" and name not in scope.conditional_imports
        ]
        name = bound[0] if bound else "sa"
        tree = holder.module.source.tree
        taken = scope.is_local(name, holder.cls) or (
            model is not None and name in self.elements.attributes(model)
        )
        if taken or (not bound and any(_binds(node, name) for node in ast.walk(tree))):
            raise _Left(f"the module binds `{name}` to something other than SQLAlchemy")
        return name, not bound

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
        classes = self.elements.classes
        names = {
            name
            for each in [self.element, *classes.ancestors(self.element)]
            for name in assigned_names(each.cls)
        }
        identifier = classes.identifier(self.element)
        if identifier is not None:
            names.add(identifier.name)
        names |= self.elements.places.embedded_names(self.element)
        return names - {rename.attribute for rename in self.moves.renames}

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
                "the value of `indexes` is not a list literal, or unpacks another list"
            )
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
                        f"the `indexes` of `{draft.name}` is not a list literal"
                    )
            parents = source.parents
            readable = (
                source is holder.module.source
                and parents.get(holder.cls) is parents.get(self.element.cls)
                and entry < source.start(holder.cls)
            )
        if source is holder.module.source and readable:
            draft.indexes.append(source.segment(raw.entry))
            return
        text = literal_call(source, raw.entry)
        if text is None:
            raise _Left(f"`{draft.name}` cannot read the names that this entry uses")
        self._check_name(holder.module, "Index", holder.cls)
        draft.names.add("Index")
        draft.indexes.append(text)

    # --- shared checks ------------------------------------------------------

    def _check_name(self, module: ModuleContext, name: str, at: ast.ClassDef) -> None:
        """Refuse a module where ``name`` may stand for a class other than Protean's."""
        foreign = self.elements.classes.elements(module).bases.foreign(name)
        if (
            foreign
            or name in module.scope.conditional_imports
            or module.scope.is_local(name, at)
        ):
            raise _Left(f"the module binds `{name}` to something other than Protean's")

    def _record(self, node: ast.AST, draft: Draft, text: str) -> None:
        self.written.setdefault(node, []).append((draft.name, text))
