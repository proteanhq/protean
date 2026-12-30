"""Compare the stored names of one saved element between two IRs.

An element is an aggregate, an entity or a projection. Its database models
decide the name each attribute is stored under, so the comparison runs once for
each database model.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

_VALUE_OBJECT_COLLECTION_KINDS = frozenset(
    {"value_object_list", "value_object_set", "value_object_dict"}
)
_VALUE_OBJECT_KINDS = _VALUE_OBJECT_COLLECTION_KINDS | {"value_object"}

# The parent stores no column for a child association.
_CHILD_KINDS = frozenset({"has_one", "has_many"})


@dataclass(frozen=True)
class StoredElement:
    """An element's entry in one IR, with what decides its stored names there."""

    entry: Mapping[str, Any]
    # The database model entries that serve the element, keyed by FQN.
    models: Mapping[str, Mapping[str, Any]]
    # Every value object entry in the IR, keyed by FQN.
    value_objects: Mapping[str, Mapping[str, Any]]

    @property
    def fields(self) -> Mapping[str, Mapping[str, Any]]:
        """Return the element's field entries, keyed by name."""
        fields: Mapping[str, Mapping[str, Any]] = self.entry.get("fields") or {}
        return fields

    def attributes_of(
        self, holder: Mapping[str, Any]
    ) -> Mapping[str, Mapping[str, Any]]:
        """Return the field entries of the value object that *holder* names as its target."""
        target = self.value_objects.get(holder.get("target") or "", {})
        attributes: Mapping[str, Mapping[str, Any]] = target.get("fields") or {}
        return attributes


@dataclass(frozen=True)
class StoredNameChange:
    """A stored name that differs between the two IRs."""

    # Names the field, when there is one, and the old and new stored names.
    detail: str
    # The old path of the field, or ``None`` for a table name.
    field_name: str | None = None
    # The database model that gives the change, or ``None`` when no model does.
    model: str | None = None
    # The key in ``StoredNameDiff.renames`` of the rename that gives the change.
    rename: str | None = None


@dataclass(frozen=True)
class StoredRename:
    """A field, or a value object's attribute, that has a new domain name."""

    old_name: str
    new_name: str
    old_field: Mapping[str, Any]
    new_field: Mapping[str, Any]
    # Whether ``renamed_from`` on the new field names the old one.
    declared: bool
    # Whether stored names decide the rename. ``renamed_from`` decides it otherwise.
    stored: bool
    # Whether one compared model keeps the stored name of every paired column.
    # ``False`` when no column pairs up, or when a new value object loses an attribute.
    kept: bool


@dataclass(frozen=True)
class AttributeChange:
    """What the two IRs record for data that no comparison by field name covers.

    The data belongs to an attribute of a field that holds a different value object
    on each side, or to a field that swaps names with another one.
    """

    # The attribute's old path, or its new path when it is added.
    path: str
    old: Mapping[str, Any] | None
    new: Mapping[str, Any] | None
    # The path of ``new`` when both sides record the attribute.
    new_path: str | None = None
    # The new field that names the old one, or ``None`` for a value object's attribute.
    taken_over_by: str | None = None
    # The key in ``StoredNameDiff.renames`` of the rename that gives the change.
    rename: str | None = None


@dataclass
class StoredNameDiff:
    """What the stored-name rules find on one element."""

    # The renames of the element's own fields, keyed by old name.
    renames: dict[str, StoredRename] = field(default_factory=dict)
    # The attributes with a new name and the old stored name, in the embedded value
    # objects of fields that are not renamed themselves.
    attribute_renames: list[StoredRename] = field(default_factory=list)
    # The attributes of a field that keeps its value object have no entry here,
    # because the value object's own comparison covers them.
    attribute_changes: list[AttributeChange] = field(default_factory=list)
    changes: list[StoredNameChange] = field(default_factory=list)


@dataclass(frozen=True)
class _Column:
    key: str  # The key in a database model's ``stored_names``.
    default: str  # The stored name when ``stored_names`` does not have the key.
    path: str  # The name a report gives the field.
    entry: Mapping[str, Any]
    # The stored name on a side without the model that the other side has.
    unmodelled: str | None = None
    # Whether the column is a link that the element declares as a field.
    declared_link: bool = False


@dataclass(frozen=True)
class _StoredField:
    """A field with its columns, keyed by value object attribute or by link.

    The one column of any other field is under ``None``. A child association has
    no column.
    """

    entry: Mapping[str, Any]
    columns: dict[str | None, _Column]

    @property
    def is_reference(self) -> bool:
        return self.entry.get("kind") == "reference"

    @property
    def is_embedded(self) -> bool:
        """Return whether the columns are those of a value object's attributes."""
        return None not in self.columns and not self.is_reference


@dataclass(frozen=True)
class _ModelPair:
    """One database model on both sides. A side without the model is empty."""

    model: str | None
    left: Mapping[str, Any]
    right: Mapping[str, Any]

    def old_name(self, column: _Column) -> str:
        return self._stored_name(self.left, column)

    def new_name(self, column: _Column) -> str:
        return self._stored_name(self.right, column)

    def _stored_name(self, side: Mapping[str, Any], column: _Column) -> str:
        if self.model is not None and not side and column.unmodelled:
            return column.unmodelled
        names: Mapping[str, str] = side.get("stored_names") or {}
        return names.get(column.key, column.default)

    def covers(self, old: _Column, new: _Column) -> bool:
        """Return whether the comparison covers the two columns.

        It covers the link of a generated reference only through a database model
        of the child.
        """
        generated = old.entry.get("auto_generated") or new.entry.get("auto_generated")
        return self.model is not None or not generated


type _ColumnPair = tuple[_Column, _Column]

# The old and the new path of one field.
type _PathPair = tuple[str, str]


def compare_stored_names(left: StoredElement, right: StoredElement) -> StoredNameDiff:
    """Return the renames, stored-name changes and table-name changes of one element.

    A database model on one side only compares with the default stored names and
    the element's own ``schema_name`` on the other side.
    """
    diff = StoredNameDiff()
    models = _pair_models(left, right)
    old_fields = {name: _stored_field(name, left, right) for name in left.fields}
    new_fields = {name: _stored_field(name, right, left) for name in right.fields}

    renames = _pair_renames(
        {n: f for n, f in old_fields.items() if n not in new_fields},
        {n: f for n, f in new_fields.items() if n not in old_fields},
        models,
    )
    for old_name, new_name in renames.items():
        found = StoredNameDiff()
        diff.renames[old_name] = _compare_renamed_field(
            (old_name, old_fields[old_name]),
            (new_name, new_fields[new_name]),
            models,
            found,
        )
        holders = left.fields[old_name], right.fields[new_name]
        _compare_documents(left, right, holders, (old_name, new_name), found)
        diff.changes.extend(replace(c, rename=old_name) for c in found.changes)
        diff.attribute_changes.extend(
            replace(a, rename=old_name) for a in found.attribute_changes
        )
    for old_name, new_name in _pair_present_fields(old_fields, new_fields):
        _compare_present_field(old_fields[old_name], new_fields[new_name], models, diff)
        holders = left.fields[old_name], right.fields[new_name]
        if old_name != new_name:
            diff.attribute_changes.append(
                AttributeChange(old_name, *holders, new_name, taken_over_by=new_name)
            )
        _compare_documents(left, right, holders, (old_name, new_name), diff)
    _compare_unmatched_keys(old_fields, new_fields, models, diff)
    _compare_table_names(left, right, models, diff)
    return diff


def _pair_models(left: StoredElement, right: StoredElement) -> list[_ModelPair]:
    """Pair the database models by FQN, or give one empty pair when neither side has any."""
    names = sorted(left.models.keys() | right.models.keys())
    if not names:
        return [_ModelPair(None, {}, {})]
    return [
        _ModelPair(name, left.models.get(name, {}), right.models.get(name, {}))
        for name in names
    ]


def _stored_field(
    name: str, element: StoredElement, other: StoredElement
) -> _StoredField:
    """Return the columns of a field, each with the key to look up in a model's ``stored_names``.

    A reference gets one column for each link. *other* is the same element in the
    other IR, which ``_links`` reads when *element* does not record its links.

    The default names ignore ``referenced_as``, which the IR records only in a
    database model's ``stored_names``.
    """
    entry = element.fields[name]
    kind = entry.get("kind")
    columns: dict[str | None, _Column] = {}
    if kind == "value_object":
        for attribute, attribute_entry in element.attributes_of(entry).items():
            key = f"{name}__{attribute}"
            columns[attribute] = _Column(
                key, f"{name}_{attribute}", key, attribute_entry
            )
    elif kind == "reference":
        for key, link in _links(name, entry, other.fields.get(name, {})).items():
            columns[link] = _Column(
                key,
                key,
                name,
                entry,
                unmodelled=link,
                declared_link=link in element.fields,
            )
    elif kind not in _CHILD_KINDS:
        columns[None] = _Column(name, name, name, entry)
    return _StoredField(entry, columns)


def _default_link(name: str, entry: Mapping[str, Any]) -> str:
    return f"{name}_{entry.get('linked_attribute') or 'id'}"


def _links(
    name: str, entry: Mapping[str, Any], other: Mapping[str, Any]
) -> Mapping[str, str]:
    """Return the attribute that holds each link of a reference, keyed by domain name.

    A reference with no recorded ``links`` gets one link, ``<field>_<linked
    attribute>``, even when the entity declares it with a ``referenced_as``. When
    *other*, its entry in the other IR, records several links, a generated
    reference also gets those, because nothing shows that they are new.
    """
    links: Mapping[str, str] | None = entry.get("links")
    if links:
        return links
    default = _default_link(name, entry)
    known: Mapping[str, str] = other.get("links") or {}
    if entry.get("auto_generated") and len(known) > 1:
        return {**known, default: default}
    return {default: default}


def _pair_renames(
    removed: Mapping[str, _StoredField],
    added: Mapping[str, _StoredField],
    models: list[_ModelPair],
) -> dict[str, str]:
    """Return ``{old_name: new_name}``, by shared stored name first and ``renamed_from`` second."""
    pairs: dict[str, str] = {}
    for new_name, new in added.items():
        sharing = (
            old_name
            for old_name, old in removed.items()
            if old_name not in pairs and _share_stored_name(old, new, models)
        )
        _claim_first(sharing, new_name, pairs)
    paired = set(pairs.values())
    for new_name in [name for name in added if name not in paired]:
        aliases = added[new_name].entry.get("renamed_from") or []
        declared = (a for a in aliases if a in removed and a not in pairs)
        _claim_first(declared, new_name, pairs)
    return pairs


def _pair_present_fields(
    old_fields: Mapping[str, _StoredField], new_fields: Mapping[str, _StoredField]
) -> list[tuple[str, str]]:
    """Pair each field present on both sides with the old field whose data it holds.

    That is the old field of the same name, unless fields swap names. A
    ``renamed_from`` that names a field which keeps its own data changes nothing.
    """
    present = [name for name in new_fields if name in old_fields]
    aliases = {
        name: [
            alias
            for alias in new_fields[name].entry.get("renamed_from") or []
            if alias in old_fields and alias in new_fields
        ]
        for name in present
    }
    sources: dict[str, str] = {}
    for name in present:
        known = old_fields[name].entry.get("renamed_from") or []
        added = [alias for alias in aliases[name] if alias not in known]
        sources.update(_name_cycle(name, added, aliases, sources))
    return [(sources.get(name, name), name) for name in present]


def _name_cycle(
    start: str,
    added: list[str],
    aliases: Mapping[str, list[str]],
    taken: Mapping[str, str],
) -> dict[str, str]:
    """Return ``{new_name: old_name}`` for the shortest swap through *start*, if any.

    The swap starts at one of the *added* aliases of *start*, because a swap that
    the old side already declares has happened. It leaves out the *taken* fields.
    """
    named_by: dict[str, str] = {}
    queue = [start]
    for name in queue:
        for alias in added if name == start else aliases[name]:
            if alias not in named_by and alias not in taken:
                named_by[alias] = name
                queue.append(alias)
    if start not in named_by:
        return {}
    cycle: dict[str, str] = {}
    old_name = start
    while old_name not in cycle.values():
        cycle[named_by[old_name]] = old_name
        old_name = named_by[old_name]
    return cycle


def _claim_first(
    old_names: Iterator[str], new_name: str, pairs: dict[str, str]
) -> None:
    """Pair *new_name* with the first of *old_names*, if there is one."""
    old_name = next(old_names, None)
    if old_name is not None:
        pairs[old_name] = new_name


def _share_stored_name(
    old: _StoredField, new: _StoredField, models: list[_ModelPair]
) -> bool:
    # A value object and a plain field can share a column name, as when
    # ``address`` gives way to ``address_city``. That is no rename.
    if old.is_embedded != new.is_embedded:
        return False
    return any(
        {pair.old_name(column) for column in old.columns.values()}
        & {pair.new_name(column) for column in new.columns.values()}
        for pair in models
    )


def _pair_columns(
    old: _StoredField, new: _StoredField, models: list[_ModelPair]
) -> tuple[list[_ColumnPair], list[_ColumnPair]]:
    """Pair the columns of one field, and list the renamed value object attributes apart.

    The first list holds every other pair, which includes each pair of links.
    """
    if not old.is_embedded and not new.is_embedded:
        return _pair_links(old, new, models), []
    same = [
        (column, new.columns[attribute])
        for attribute, column in old.columns.items()
        if attribute in new.columns
    ]
    renames = _pair_renames(
        _only_in(old.columns, new.columns), _only_in(new.columns, old.columns), models
    )
    return same, [(old.columns[o], new.columns[n]) for o, n in renames.items()]


def _pair_links(
    old: _StoredField, new: _StoredField, models: list[_ModelPair]
) -> list[_ColumnPair]:
    """Pair the links of a reference by attribute, then by stored name, then in order.

    The ``<parent>_<identifier>`` links come first in that order, because a renamed
    identifier renames them. The one column of a field that is no reference counts
    as a link.
    """
    kept = old.columns.keys() & new.columns.keys()
    pairs = [(column, new.columns[k]) for k, column in old.columns.items() if k in kept]
    lost, added = (
        sorted(
            (column for link, column in side.columns.items() if link not in kept),
            key=lambda column: column.key != _default_link(column.path, column.entry),
        )
        for side in (old, new)
    )
    for column in list(lost):
        match = next((c for c in added if _kept_by_any([(column, c)], models)), None)
        if match is not None:
            pairs.append((column, match))
            lost.remove(column)
            added.remove(match)
    return [*pairs, *zip(lost, added, strict=False)]


def _only_in(
    columns: Mapping[str | None, _Column], other: Mapping[str | None, _Column]
) -> dict[str, _StoredField]:
    """Return each value object attribute that *other* lacks, as a field of one column."""
    return {
        attribute: _StoredField(column.entry, {None: column})
        for attribute, column in columns.items()
        if attribute is not None and attribute not in other
    }


def _compare_renamed_field(
    old: tuple[str, _StoredField],
    new: tuple[str, _StoredField],
    models: list[_ModelPair],
    diff: StoredNameDiff,
) -> StoredRename:
    """Return a field's rename, and record each stored name it changes."""
    (old_name, old_field), (new_name, new_field) = old, new
    same, renamed = _pair_columns(old_field, new_field, models)
    pairs = same + renamed
    _record_column_changes(pairs, models, diff)
    attributes = _retargeted_attributes(old_field, new_field, pairs)
    diff.attribute_changes.extend(attributes)
    lost = any(attribute.new is None for attribute in attributes)
    return StoredRename(
        old_name=old_name,
        new_name=new_name,
        old_field=old_field.entry,
        new_field=new_field.entry,
        declared=old_name in (new_field.entry.get("renamed_from") or []),
        stored=bool(pairs or attributes),
        kept=not lost and _kept_by_any(pairs, models),
    )


def _compare_present_field(
    old: _StoredField,
    new: _StoredField,
    models: list[_ModelPair],
    diff: StoredNameDiff,
) -> None:
    """Record what changed in the stored names of a field that ``diff.renames`` leaves out."""
    same, renamed = _pair_columns(old, new, models)
    _record_column_changes(same + renamed, models, diff)
    diff.attribute_changes.extend(_retargeted_attributes(old, new, same + renamed))
    for old_column, new_column in renamed:
        if _kept_by_any([(old_column, new_column)], models):
            old_attribute = old_column.path.rpartition("__")[2]
            diff.attribute_renames.append(
                StoredRename(
                    old_name=old_column.path,
                    new_name=new_column.path,
                    old_field=old_column.entry,
                    new_field=new_column.entry,
                    declared=old_attribute
                    in (new_column.entry.get("renamed_from") or []),
                    stored=True,
                    kept=True,
                )
            )


def _retargeted_attributes(
    old: _StoredField, new: _StoredField, pairs: list[_ColumnPair]
) -> list[AttributeChange]:
    """Compare the attributes of a field that embeds another value object on each side."""
    if not (old.columns and new.columns and _is_retargeted(old.entry, new.entry)):
        return []
    return _compare_attributes(
        {column.path: column.entry for column in old.columns.values()},
        {column.path: column.entry for column in new.columns.values()},
        {old_column.path: new_column.path for old_column, new_column in pairs},
    )


def _is_retargeted(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """Return whether two entries embed or nest one value object each, and not the same one."""
    kinds = {old.get("kind"), new.get("kind")}
    return kinds == {"value_object"} and old.get("target") != new.get("target")


def _compare_attributes(
    old: Mapping[str, Mapping[str, Any]],
    new: Mapping[str, Mapping[str, Any]],
    pairs: Mapping[str, str],
) -> list[AttributeChange]:
    """Return each attribute of *old* with its pair in *new*, then those only *new* has."""
    paired = set(pairs.values())
    return [
        *(
            AttributeChange(path, entry, new[pairs[path]], pairs[path])
            if path in pairs
            else AttributeChange(path, entry, None)
            for path, entry in old.items()
        ),
        *(
            AttributeChange(path, None, entry)
            for path, entry in new.items()
            if path not in paired
        ),
    ]


def _kept_by_any(pairs: list[_ColumnPair], models: list[_ModelPair]) -> bool:
    return bool(pairs) and any(
        all(model.old_name(old) == model.new_name(new) for old, new in pairs)
        for model in models
    )


def _record_column_changes(
    pairs: list[_ColumnPair], models: list[_ModelPair], diff: StoredNameDiff
) -> None:
    for old, new in pairs:
        # The comparison of the declared fields covers the pair.
        if old.declared_link and new.declared_link:
            continue
        for model in models:
            stored, renamed = model.old_name(old), model.new_name(new)
            if stored == renamed or not model.covers(old, new):
                continue
            subject = f"Field '{old.path}'"
            if old.path != new.path:
                subject += f" renamed to '{new.path}'"
            diff.changes.append(
                StoredNameChange(
                    f"{subject} changes its stored name from '{stored}' to '{renamed}'",
                    field_name=old.path,
                    model=model.model,
                )
            )


def _compare_unmatched_keys(
    old_fields: Mapping[str, _StoredField],
    new_fields: Mapping[str, _StoredField],
    models: list[_ModelPair],
    diff: StoredNameDiff,
) -> None:
    """Compare each ``stored_names`` key that no field gives, such as a second link in an IR with no ``links``.

    Its default stored name is the key itself.
    """
    known = {
        column.key
        for fields in (old_fields, new_fields)
        for stored in fields.values()
        for column in stored.columns.values()
    }
    for model in models:
        recorded = (model.left.get("stored_names") or {}).keys() | (
            model.right.get("stored_names") or {}
        ).keys()
        pairs = [
            (column, column)
            for column in (_Column(key, key, key, {}) for key in sorted(recorded))
            if column.key not in known
        ]
        _record_column_changes(pairs, [model], diff)


def _compare_documents(
    left: StoredElement,
    right: StoredElement,
    holders: tuple[Mapping[str, Any], Mapping[str, Any]],
    paths: _PathPair,
    diff: StoredNameDiff,
) -> None:
    """Record what changed in the keys of the documents one of the element's fields stores.

    A value object in a list, set or dict is stored as a document keyed by
    attribute names. So is a value object nested in an embedded one.
    """
    old, new = holders
    if old.get("kind") in _VALUE_OBJECT_COLLECTION_KINDS:
        documents: Iterator[tuple[_PathPair, Mapping[str, Any], Mapping[str, Any]]] = (
            iter([(paths, old, new)])
        )
    elif old.get("kind") == "value_object":
        documents = _nested_holders(left, right, paths, old, new)
    else:
        return
    for document_paths, old_holder, new_holder in documents:
        _compare_document(
            left, right, document_paths, (old_holder, new_holder), frozenset(), diff
        )


def _nested_holders(
    left: StoredElement,
    right: StoredElement,
    paths: _PathPair,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
) -> Iterator[tuple[_PathPair, Mapping[str, Any], Mapping[str, Any]]]:
    """Yield both paths and both entries of each attribute that holds a value object on both sides."""
    old_path, new_path = paths
    old_attributes, new_attributes = left.attributes_of(old), right.attributes_of(new)
    renames = _declared_renames(old_attributes, new_attributes)
    for attribute, old_entry in old_attributes.items():
        new_attribute = renames.get(attribute, attribute)
        new_entry = new_attributes.get(new_attribute)
        if (
            new_entry is not None
            and old_entry.get("kind") in _VALUE_OBJECT_KINDS
            and new_entry.get("kind") in _VALUE_OBJECT_KINDS
        ):
            nested_paths = f"{old_path}__{attribute}", f"{new_path}__{new_attribute}"
            yield nested_paths, old_entry, new_entry


def _compare_document(
    left: StoredElement,
    right: StoredElement,
    paths: _PathPair,
    holders: tuple[Mapping[str, Any], Mapping[str, Any]],
    seen: frozenset[tuple[Any, Any]],
    diff: StoredNameDiff,
) -> None:
    old, new = holders
    old_path, new_path = paths
    targets = (old.get("target"), new.get("target"))
    # A value object can hold itself, which would never end.
    if targets in seen:
        return
    old_attributes, new_attributes = left.attributes_of(old), right.attributes_of(new)
    renames = _declared_renames(old_attributes, new_attributes)
    for old_name, new_name in renames.items():
        diff.changes.append(
            StoredNameChange(
                f"Field '{old_path}' stores documents whose key '{old_name}' "
                f"changes to '{new_name}'",
                field_name=f"{old_path}__{old_name}",
            )
        )
    # The report gives a collection's new item class as a changed value type, when
    # the class name differs.
    if old_attributes and new_attributes and _is_retargeted(old, new):
        same = {name: name for name in old_attributes if name in new_attributes}
        diff.attribute_changes.extend(
            _compare_attributes(
                {f"{old_path}__{n}": entry for n, entry in old_attributes.items()},
                {f"{new_path}__{n}": entry for n, entry in new_attributes.items()},
                {
                    f"{old_path}__{o}": f"{new_path}__{n}"
                    for o, n in {**same, **renames}.items()
                },
            )
        )
    for nested_paths, old_entry, new_entry in _nested_holders(
        left, right, paths, old, new
    ):
        _compare_document(
            left, right, nested_paths, (old_entry, new_entry), seen | {targets}, diff
        )


def _declared_renames(
    old: Mapping[str, Mapping[str, Any]], new: Mapping[str, Mapping[str, Any]]
) -> dict[str, str]:
    """Return ``{old_name: new_name}`` for the attributes ``renamed_from`` pairs."""
    return _pair_renames(
        {n: _StoredField(entry, {}) for n, entry in old.items() if n not in new},
        {n: _StoredField(entry, {}) for n, entry in new.items() if n not in old},
        [],
    )


def _compare_table_names(
    left: StoredElement,
    right: StoredElement,
    models: list[_ModelPair],
    diff: StoredNameDiff,
) -> None:
    derived_old = (left.entry.get("options") or {}).get("schema_name")
    derived_new = (right.entry.get("options") or {}).get("schema_name")
    for model in models:
        old = model.left.get("schema_name") or derived_old
        new = model.right.get("schema_name") or derived_new
        if old and new and old != new:
            diff.changes.append(
                StoredNameChange(
                    f"Table name changes from '{old}' to '{new}'", model=model.model
                )
            )
