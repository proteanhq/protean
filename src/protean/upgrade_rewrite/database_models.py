"""Move the stored names, table names and SQL indexes of elements to database models.

Several elements can store one field, and several models of an element can need its
table name. Each move therefore reaches all of its models or stays where it is,
whichever module the command reads first.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.associations import Check, Links
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, is_false, literal_name
from protean.upgrade_rewrite.field_names import (
    ASSOCIATIONS,
    FieldCall,
    bound_arguments,
    element_expression,
)
from protean.upgrade_rewrite.model_elements import ModelElements
from protean.upgrade_rewrite.model_plan import (
    Draft,
    ElementMoves,
    ElementPlan,
    Rename,
)
from protean.upgrade_rewrite.model_text import (
    COLUMN_TYPES,
    ModelText,
    quoted,
    rename_value,
    with_entries,
    without_entries,
)
from protean.upgrade_rewrite.module_moves import ModuleMoves, MoveFinding
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import last_name
from protean.upgrade_rewrite.source import SourceFile
from protean.upgrade_rewrite.stored_places import Place, StoredPlaces, Unstored

_LINK_KINDS = {*ASSOCIATIONS, "Reference"}


@dataclass(eq=False)
class _Site:
    """A field call that sets ``referenced_as``."""

    module: ModuleContext
    call: FieldCall
    # ``None`` when the option is not a string literal.
    stored: str | None
    places: list[Place] = field(default_factory=list)
    # The rewrite drops the option because the name is already the stored one.
    same: bool = False
    # The field of a value object that no scanned aggregate, entity or projection
    # holds in a field of its own.
    unheld: bool = False
    # No concrete element stores the field.
    unstored: bool = False


class Moves:
    """Answer what each stored name, table name and SQL index of a project becomes."""

    def __init__(self, project: Project, links: Links, check: Check) -> None:
        self.links = links
        self._root = project.root
        self.classes = links.classes
        self.places = StoredPlaces(links)
        self.elements = ModelElements(project, self.places)
        self._check = check
        self._checked: dict[ast.stmt, str | None] = {}
        self._left: dict[ast.AST, str] = {}
        self._refused: set[ast.AST] = set()
        self._stored = self.elements.stored()
        self._sites = {site.call.statement: site for site in self._read_sites()}
        self._plans = self._settle()
        self._modules: dict[SourceFile, ModuleMoves] = {}
        for plan in self._plans:
            self._write(plan)

    # --- answers for the passes ---------------------------------------------

    def left(self, statement: ast.stmt) -> str | None:
        """Return why ``statement`` keeps its ``referenced_as``, or ``None``."""
        reason = self._left.get(statement)
        if reason is None:
            return None
        return f"Left unchanged: {reason}. {self._by_hand(self._sites[statement])}"

    def fix(self, statement: ast.stmt) -> str | None:
        """Return what replaces ``referenced_as`` in ``statement``, or ``None`` for a statement this pass does not read."""
        site = self._sites.get(statement)
        if site is None:
            return None
        written = [
            each for plan in self._plans for each in plan.written.get(statement, [])
        ]
        if written:
            return f"{_write_text(written)} Then remove `referenced_as`."
        if site.same:
            return "Remove `referenced_as`. The field has this stored name by default."
        fix = "Remove `referenced_as`. The option stored nothing on this field."
        if site.unheld and site.call.cls is not None:
            fix += (
                f" No aggregate, entity or projection in "
                f"`{codes.display_path(self._root)}` holds `{site.call.cls.name}` in a "
                "field of its own."
            )
        return fix

    def module(self, source: SourceFile) -> ModuleMoves:
        """Return what the class-form pass writes in ``source``."""
        return self._modules.get(source, ModuleMoves())

    # --- the fields -----------------------------------------------------------

    def _read_sites(self) -> Iterator[_Site]:
        for source in self.classes.sources():
            module = self.classes.module(source)
            for call in self.links.calls(module):
                arguments = bound_arguments(call.kind, call.call) or {}
                if (
                    "referenced_as" not in arguments
                    or call.kind in _LINK_KINDS
                    or self.links.deleted(call.statement) is not None
                ):
                    continue
                site = _Site(module, call, literal_name(arguments["referenced_as"]))
                reason = self._read_places(site)
                if reason is not None:
                    self._left[call.statement] = reason
                yield site

    def _read_places(self, site: _Site) -> str | None:
        """Set the places of ``site``, or return why the field keeps its option."""
        call = site.call
        if (
            call.cls is None
            or call.target is None
            or self._stays(site.module, call) is not None
        ):
            return "the command leaves this field statement"
        if call.kind == "ValueObject":
            return None
        owner = ClassRef(site.module, call.cls)
        places = self.places.of(owner, call.target)
        if isinstance(places, str):
            site.unstored = isinstance(places, Unstored)
            return places
        if not places:
            site.unheld = self.classes.kind(owner) == "ValueObject"
            return None
        if site.stored is None:
            return "the value of `referenced_as` is not a string literal"
        site.places = [
            place for place in places if site.stored not in ("", place.attribute)
        ]
        site.same = len(site.places) < len(places)
        if not site.places:
            return None
        return self._file_reason(site) or self._identifier_reason(owner, site)

    def _file_reason(self, site: _Site) -> str | None:
        if self.elements.writable(site.module.source):
            return None
        return "the field is in a file that the command does not write"

    def _stays(self, module: ModuleContext, call: FieldCall) -> str | None:
        """Return why the field pass leaves the statement of ``call``."""
        statement = call.statement
        if statement not in self._checked:
            self._checked[statement] = self.links.left(statement) or self._check(
                self.links, module, call
            )
        return self._checked[statement]

    def _identifier_reason(self, owner: ClassRef, site: _Site) -> str | None:
        """Return why an identifier keeps its stored name for a link that reads it.

        An old ``Reference`` or association takes the name of its link from the
        stored name of the identifier.
        """
        arguments = bound_arguments(site.call.kind, site.call.call) or {}
        flag = arguments.get("identifier")
        if flag is None or is_false(flag):
            return None
        family = [owner, *self.classes.descendants(owner)]
        for source in self.classes.sources():
            module = self.classes.module(source)
            for call in self.links.calls(module):
                if (
                    call.kind in _LINK_KINDS
                    and self._reads(module, call, family)
                    and self.links.deleted(call.statement) is None
                    and self._stays(module, call) is not None
                ):
                    holder = call.cls.name if call.cls is not None else "a class"
                    return (
                        f"the command leaves the `{call.kind}` field "
                        f"`{call.target or '?'}` of `{holder}`, which reads the "
                        "stored name of this identifier"
                    )
        return None

    def _reads(
        self, module: ModuleContext, call: FieldCall, family: list[ClassRef]
    ) -> bool:
        """Return whether the link of ``call`` can take its name from an identifier of ``family``."""
        if call.kind in ASSOCIATIONS:
            return call.cls is not None and ClassRef(module, call.cls) in family
        named = element_expression(call.kind, call.call)
        if named is None:
            return True
        target = self.classes.resolve(module, named, call.statement)
        if target is not None:
            return target in family
        return last_name(named) in {each.name for each in family}

    # --- the plans --------------------------------------------------------------

    def _settle(self) -> list[ElementPlan]:
        """Plan each element again until no plan gives a new reason to leave a move."""
        while True:
            plans = [
                ElementPlan(self.elements, each, self._left) for each in self._moves()
            ]
            for plan in plans:
                plan.build()
            _refuse_shared_names(plans)
            before = len(self._left)
            for plan in plans:
                self._refused |= plan.refused
                for node, reason in plan.reasons.items():
                    self._left.setdefault(node, reason)
            if len(self._left) == before:
                return plans

    def _moves(self) -> list[ElementMoves]:
        """Return the moves of each element, with only the renames that nothing leaves so far."""
        found: dict[ClassRef, ElementMoves] = {}
        for ref in self._stored:
            schema_names = self.elements.options(ref, "schema_name")
            raw = self.elements.raw_indexes(ref)
            found[ref] = ElementMoves(ref, schema_names=schema_names, raw=raw)
        for site in self._sites.values():
            statement = site.call.statement
            if statement in self._left or site.stored is None:
                continue
            for place in site.places:
                rename = Rename(statement, place.attribute, site.stored)
                found[place.element].renames.append(rename)
        return [
            each
            for each in found.values()
            if each.renames or each.schema_names or each.raw
        ]

    # --- the text ------------------------------------------------------------------

    def _module(self, source: SourceFile) -> ModuleMoves:
        return self._modules.setdefault(source, ModuleMoves())

    def _write(self, plan: ElementPlan) -> None:
        """Hand the text of ``plan`` to the modules it changes, with its findings."""
        for draft in plan.drafts.values():
            if draft.model is not None:
                self._write_existing(draft, draft.model)
        self._write_new(plan)
        self._write_schema_options(plan)
        self._write_index_options(plan)

    def _write_existing(self, draft: Draft, model: ClassRef) -> None:
        moves = self._module(model.module.source)
        moves.names |= draft.names
        moves.alias = moves.alias or draft.alias
        if draft.lines:
            moves.lines[model.cls] = draft.lines
        if draft.schema_name is not None:
            encoding = model.module.source.encoding
            text = f"schema_name={quoted(draft.schema_name, encoding)}"
            self._set_option(moves, model, "schema_name", text)
        if draft.indexes:
            text = f"indexes=[{', '.join(draft.indexes)}]"
            stated = self.elements.options(model, "indexes")
            if stated:
                option = stated[0]
                text = (
                    with_entries(option.source, option.keyword, draft.indexes) or text
                )
            self._set_option(moves, model, "indexes", text)

    def _set_option(
        self, moves: ModuleMoves, model: ClassRef, name: str, text: str
    ) -> None:
        stated = self.elements.options(model, name)
        if stated:
            moves.replaced[stated[0].keyword] = text
        else:
            moves.added.setdefault(model.cls, []).append(text)

    def _write_new(self, plan: ElementPlan) -> None:
        drafts = plan.new_models()
        if not drafts:
            return
        assert plan.spot is not None
        spot, cls, source = plan.spot, plan.element.cls, plan.module.source
        moves = self._module(source)
        indent, newline = source.indent(cls.lineno), source.newline
        # A blank line before, or two at module level, as ruff and black write them.
        blank = newline if indent else newline * 2
        texts = []
        for draft in drafts:
            moves.names |= draft.names
            moves.alias = moves.alias or draft.alias
            model = ModelText(
                draft.name,
                cls.name,
                domain=spot.domain,
                database_type=draft.database_type,
                schema_name=draft.schema_name,
                indexes=draft.indexes,
                lines=draft.lines,
            )
            texts.append(blank + model.render(indent, source))
        if spot.receiver is not None:
            texts.append(blank)
            texts.extend(
                f"{indent}{spot.receiver}.register({draft.name}){newline}"
                for draft in drafts
            )
        following = source.line((spot.anchor.end_lineno or spot.anchor.lineno) + 1)
        if following.strip() and source.indent(
            (spot.anchor.end_lineno or spot.anchor.lineno) + 1
        ).startswith(indent):
            texts.append(blank)
        moves.after.setdefault(spot.anchor, []).extend(texts)
        for call, receiver in spot.calls:
            margin = source.indent(call.lineno)
            moves.after.setdefault(call, []).extend(
                f"{margin}{receiver}.register({draft.name}){newline}"
                for draft in drafts
            )

    def _write_schema_options(self, plan: ElementPlan) -> None:
        name = plan.element.name
        for option in plan.moves.schema_names:
            keyword = option.keyword
            moves = self._module(option.source)
            reason = self._left.get(keyword)
            if reason is not None and self.elements.tableless(plan.element):
                fix = f"Left unchanged: {reason}. Remove `schema_name` from `{name}`."
            elif reason is not None:
                fix = (
                    f"Left unchanged: {reason}. Write "
                    f"`{option.source.segment(keyword)}` in the class statement of a "
                    f"database model for `{name}`, then remove it from `{name}`."
                )
            else:
                moves.replaced[keyword] = None
                fix = f"Remove `schema_name` from `{name}`."
                written = plan.written.get(keyword)
                if written:
                    fix = f"{_write_text(written)} Then remove it from `{name}`."
            moves.found.append(
                MoveFinding(
                    codes.OLD_ELEMENT_SCHEMA_NAME, keyword, fix, reason is not None
                )
            )

    def _write_index_options(self, plan: ElementPlan) -> None:
        name = plan.element.name
        moved: dict[ast.keyword, list[ast.expr]] = {}
        for raw in plan.moves.raw:
            source, entry = raw.option.source, raw.entry
            moves = self._module(source)
            reason = self._left.get(entry)
            if reason is not None and self.elements.tableless(plan.element):
                fix = f"Left unchanged: {reason}. Remove this entry from `{name}`."
            elif reason is not None:
                fix = (
                    f"Left unchanged: {reason}. Write this entry in the `indexes` of a "
                    f"database model for `{name}`, then remove it from `{name}`."
                )
            else:
                keyword = raw.option.keyword
                moved.setdefault(keyword, []).append(entry)
                moves.replaced[keyword] = without_entries(
                    source, keyword, raw.entries or [], moved[keyword]
                )
                models = [
                    (model, f"indexes=[{text}]") for model, text in plan.written[entry]
                ]
                fix = f"{_write_text(models)} Then remove it from `{name}`."
            moves.found.append(
                MoveFinding(codes.OLD_ELEMENT_RAW_INDEX, entry, fix, reason is not None)
            )

    def _by_hand(self, site: _Site) -> str:
        """Return what to write for a field that keeps its ``referenced_as``."""
        if site.unstored:
            return (
                "Remove `referenced_as`. When an element takes this field, declare the "
                "stored name on its database model."
            )
        if not site.places or not site.stored:
            return (
                "Declare the stored name on a database model of each element that "
                "stores this field, then remove `referenced_as`."
            )
        stored = [p for p in site.places if not self.elements.cached(p.element)]
        if not stored:
            return "Remove `referenced_as`."
        if site.call.statement in self._refused:
            return (
                "Rename the stored field in the database. Then write its new name in a "
                "database model of each element that stores this field, and remove "
                "`referenced_as`."
            )
        texts: dict[str, None] = {}
        for place in stored:
            adapter = self.elements.adapter(place.element).name
            line = _line(place.attribute, site.stored, adapter)
            texts[f"{line} in a database model for `{place.element.name}`"] = None
        return f"Write {' and '.join(texts)}. Then remove `referenced_as`."


def _refuse_shared_names(plans: list[ElementPlan]) -> None:
    """Leave the moves of an element whose new model takes the name of another new model."""
    taken: set[tuple[ast.AST | None, str]] = set()
    for plan in plans:
        block = plan.module.source.parents.get(plan.element.cls)
        names = {draft.name for draft in plan.new_models()}
        clash = min((name for name in names if (block, name) in taken), default=None)
        if clash is not None:
            plan.leave(f"another new model takes the name `{clash}`")
        taken |= {(block, name) for name in names}


def _line(attribute: str, stored: str, adapter: str | None) -> str:
    column = f"`{attribute} = {rename_value('sqlite', stored)}`"
    text = f"`{attribute} = {rename_value('memory', stored)}`"
    if adapter is None:
        return f"{column} (SQL databases) or {text} (memory and Elasticsearch)"
    return column if adapter in COLUMN_TYPES else text


def _write_text(written: list[tuple[str, str]]) -> str:
    """Return the instruction to write each text in the model it names."""
    models: dict[str, list[str]] = {}
    for model, text in written:
        models.setdefault(text, []).append(f"`{model}`")
    parts = [f"`{text}` in {' and '.join(names)}" for text, names in models.items()]
    return f"Write {' and '.join(parts)}."
