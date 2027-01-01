"""The one layer that turns domain names into the names an adapter stores.

A query names a field by its name, a link by ``<field>_<linked attribute>``,
such as ``order_id``, and a value object's attribute by a path, such as
``ship__city``. The link of a parent's annotated field with no ``via`` goes by
``<parent>_id``, whatever the parent's identifier is called. When a
``_Reference`` holds more than one link, each goes by its own name. A ``via``
link that Protean adds goes by its own name when the child has another field, or
stores another attribute, under the default name. A ``via`` link that the child
declares as a field goes by that field's name. A DAO class receives stored names
only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast
from weakref import WeakKeyDictionary

from protean.core.database_model import _stored_name_entries
from protean.fields.association import _ReferenceField
from protean.fields.embedded import _ShadowField
from protean.utils.query import F, Q, refuse_f_in_collection
from protean.utils.reflection import (
    _field_value,
    association_fields,
    attributes,
    reference_fields,
    value_object_fields,
)

if TYPE_CHECKING:
    from protean.fields.association import _Reference
    from protean.fields.base import _Field
    from protean.port.dao import HoldBack

_VERSION = "_version"


@dataclass(frozen=True)
class QueryName:
    """One name a query can use, with the attribute it stands for."""

    key: str
    """The domain name, such as ``order_id`` or ``ship__city``."""

    stored: str
    """The name the adapter stores the attribute under."""

    attribute: str
    """The name ``attributes()`` returns."""

    field: _Field
    """The field ``attributes()`` returns: a ``_ShadowField`` for a value object's attribute."""

    @property
    def is_path(self) -> bool:
        """Whether the name is a path into a value object."""
        return isinstance(self.field, _ShadowField)

    @property
    def python_name(self) -> str:
        """The name an entity holds the value under. For a path, which no entity holds, the key."""
        if isinstance(self.field, _ReferenceField):
            return self.attribute
        return self.key

    def value_of(self, entity: Any) -> Any:
        """Return the value ``entity`` holds, or ``None`` for a path into an unset value object."""
        if isinstance(self.field, _ShadowField):
            value_object = getattr(entity, self.field.owner.field_name, None)
            if value_object is None:
                return None
            return _field_value(value_object, self.field.field_name or "")
        return getattr(entity, self.python_name)


class QueryNames:
    """The names queries on one element can use, and the stored name of each.

    Args:
        part_of: The aggregate, entity or projection. ``domain.init()`` must
            have resolved its value objects.
        stored: The stored name of each attribute, keyed by domain name.
            ``None`` stores each attribute under the name ``attributes()``
            returns, for an element with no database model.
        version_name: The name the adapter stores ``_version`` under.
    """

    def __init__(
        self,
        part_of: type,
        stored: Mapping[str, str] | None = None,
        version_name: str = _VERSION,
    ) -> None:
        self.element_name = part_of.__name__
        element_attributes = attributes(part_of)
        entries = _stored_name_entries(part_of)
        self.names: dict[str, QueryName] = {
            key: QueryName(
                key=key,
                stored=entry.attribute if stored is None else stored[key],
                attribute=entry.attribute,
                field=element_attributes[entry.attribute],
            )
            for key, entry in entries.items()
        }
        if _VERSION in element_attributes:
            self.names[_VERSION] = QueryName(
                key=_VERSION,
                stored=version_name,
                attribute=_VERSION,
                field=element_attributes[_VERSION],
            )
        self.by_stored: dict[str, QueryName] = {
            name.stored: name for name in self.names.values()
        }
        self._key_by_attribute = {
            name.attribute: name.key for name in self.names.values()
        }
        # A name that is no domain name, with the domain name it stands for. A
        # stored name wins, because it is the one a caller reads in the store.
        replaced = {
            **{entry.default: key for key, entry in entries.items()},
            **{entry.attribute: key for key, entry in entries.items()},
            **{name.stored: name.key for name in self.names.values()},
        }
        self._replaced: dict[str, str] = {
            name: key for name, key in replaced.items() if name not in self.names
        }
        self._paths: dict[str, list[str]] = {
            field_name: [
                key for key, entry in entries.items() if entry.field == field_name
            ]
            for field_name in value_object_fields(part_of)
        }
        self._links: dict[str, list[str]] = {
            field_name: [
                key
                for link, _ in cast("_Reference", reference).link_fields()
                # A link that ``via`` names can take another domain name.
                if (key := self._key_by_attribute.get(link, link)) in self.names
            ]
            for field_name, reference in reference_fields(part_of).items()
        }
        self._associations = set(association_fields(part_of))
        # A path whose default stored name another entry shares keeps its ``__``,
        # so two indexes never derive one name.
        shared = Counter(entry.default for entry in entries.values())
        self._index_name_parts = {
            key: entry.default if shared[entry.default] == 1 else key
            for key, entry in entries.items()
        }

    def resolve(self, name: str) -> QueryName:
        """Return the query name ``name``.

        Raises:
            KeyError: ``name`` is no domain name of a stored attribute.
        """
        found = self.names.get(name)
        if found is None:
            raise KeyError(self._refusal(name, takes_lookup=False))
        return found

    def parse(self, key: str) -> tuple[QueryName, str]:
        """Return the query name and the lookup name of a filter key.

        A key with no lookup gives ``"exact"``. After a value object field, the
        second part always names an attribute, even one spelled as a lookup.

        Raises:
            KeyError: The key names no stored attribute, or has a part too many.
        """
        if key in self.names:
            return self.names[key], "exact"
        head, separator, lookup_name = key.rpartition("__")
        if separator and head in self.names:
            return self.names[head], lookup_name
        raise KeyError(self._refusal(key))

    def parse_sort_key(self, key: str) -> tuple[QueryName, bool]:
        """Return the query name of a sort key, and whether a leading ``-`` sorts it descending.

        Raises:
            KeyError: The key names no stored attribute.
        """
        return self.resolve(key.removeprefix("-")), key.startswith("-")

    def stored_name(self, name: str) -> str:
        """Return the stored name of the domain name ``name``.

        Raises:
            KeyError: ``name`` is no domain name of a stored attribute.
        """
        return self.resolve(name).stored

    def index_name_part(self, name: str) -> str:
        """Return the part that the domain name ``name`` adds to a derived index name.

        A path such as ``ship__city`` gives ``ship_city``, or the path itself
        when another attribute has the default stored name ``ship_city``. Any
        other name returns unchanged.
        """
        return self._index_name_parts.get(name, name)

    def key_of(self, attribute: str) -> str:
        """Return the domain name of the attribute ``attributes()`` returns as ``attribute``.

        Any other name returns unchanged.
        """
        return self._key_by_attribute.get(attribute, attribute)

    def stored_sort_keys(self, keys: Iterable[str]) -> list[str]:
        """Return sort keys with each domain name replaced by its stored name.

        Raises:
            KeyError: A key names no stored attribute.
        """
        stored = []
        for key in keys:
            name, descending = self.parse_sort_key(key)
            stored.append(f"-{name.stored}" if descending else name.stored)
        return stored

    def stored_values(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Return ``values`` keyed by stored name.

        Raises:
            KeyError: A key is no domain name of a stored attribute.
        """
        return {self.stored_name(key): value for key, value in values.items()}

    def stored_criteria(self, criteria: Q) -> Q:
        """Return a copy of ``criteria`` with stored names in each key and ``F`` target.

        Raises:
            KeyError: A key or an ``F`` target names no stored attribute.
            IncorrectUsageError: A value is a collection that holds an ``F``.
        """
        return map_leaves(criteria, self._stored_leaf)

    def stored_hold_back(self, hold_back: HoldBack) -> HoldBack:
        """Return ``hold_back`` with stored names. ``lane_of`` stays, because it reads an entity.

        Raises:
            KeyError: A name in ``hold_back`` names no stored attribute.
        """
        return replace(
            hold_back,
            group_by=tuple(self.stored_name(name) for name in hold_back.group_by),
            applies=self.stored_criteria(hold_back.applies),
            holds=self.stored_criteria(hold_back.holds),
            order=tuple(self.stored_sort_keys(hold_back.order)),
            lanes=tuple(self.stored_criteria(lane) for lane in hold_back.lanes),
        )

    def _stored_leaf(self, key: str, value: Any) -> tuple[str, Any]:
        name, lookup_name = self.parse(key)
        refuse_f_in_collection(key, value)
        if isinstance(value, F):
            value = F(self.stored_name(value.name))
        # An adapter splits the lookup off at the last ``__``, so a stored name
        # that holds ``__`` always carries its lookup.
        if lookup_name == "exact" and key == name.key and "__" not in name.stored:
            return name.stored, value
        return f"{name.stored}__{lookup_name}", value

    def _refusal(self, key: str, takes_lookup: bool = True) -> str:
        """Return the message for a key that names no stored attribute.

        ``takes_lookup`` is ``False`` for a name outside a filter key, such as
        a sort key.
        """
        on = f"on `{self.element_name}`"
        head = key.split("__")[0]
        prefix = key.rpartition("__")[0]
        if not takes_lookup and prefix in self.names:
            return (
                f"`{key}` {on} adds a lookup to `{prefix}`, and only a filter key "
                f"takes a lookup. Use `{prefix}`"
            )
        if head in self._paths:
            return self._path_refusal(key, head, takes_lookup)
        if head in self._links:
            links = ", ".join(f"`{link}`" for link in self._links[head])
            return f"`{head}` {on} is a reference, and a query names its link: {links}"
        if head in self._associations:
            return (
                f"`{head}` {on} is an association, and `{self.element_name}` stores "
                f"no value for it. Query the associated entity by its link"
            )
        for name in (key, prefix, head):
            if name in self._replaced:
                kind = "a stored name" if name in self.by_stored else "no domain name"
                return (
                    f"`{name}` {on} is {kind}, and a query takes the "
                    f"domain name: `{self._replaced[name]}`"
                )
        if head in self.names:
            return f"`{key}` {on} has more than one lookup after `{head}`"
        known = ", ".join(f"`{name}`" for name in sorted(self.names))
        return f"`{head}` is not a field {on}. A query can name: {known}"

    def _path_refusal(self, key: str, field_name: str, takes_lookup: bool) -> str:
        """Return the message for a key that starts with a value object field."""
        on = f"on `{self.element_name}`"
        paths = ", ".join(f"`{path}`" for path in self._paths[field_name])
        if key == field_name:
            return (
                f"`{field_name}` {on} is a value object, and a query names one of "
                f"its attributes: {paths}"
            )
        lookup = ", with at most one lookup after it" if takes_lookup else ""
        return (
            f"`{key}` names no attribute of the value object `{field_name}` {on}. "
            f"A query names an attribute by one of these paths{lookup}: {paths}"
        )


def map_leaves(criteria: Q, change: Callable[[str, Any], tuple[str, Any]]) -> Q:
    """Return a copy of ``criteria`` with each ``(key, value)`` leaf replaced by ``change(key, value)``."""
    children = [
        map_leaves(child, change) if isinstance(child, Q) else change(*child)
        for child in criteria.children
    ]
    return cast(Q, Q._new_instance(children, criteria.connector, criteria.negated))


_names_by_model: WeakKeyDictionary[type, QueryNames] = WeakKeyDictionary()


def query_names(model_cls: Any) -> QueryNames:
    """Return the query names of the element ``model_cls`` stores, built once per model class.

    Raises:
        IncorrectUsageError: ``stored_names()`` refuses the model, as before
            ``domain.init()``.
    """
    names = _names_by_model.get(model_cls)
    if names is None:
        names = QueryNames(
            model_cls.meta_.part_of,
            model_cls.stored_names(),
            # ``_version_stored_name`` is not a ``DatabaseModelPort`` member, but
            # every ``DatabaseModel`` has it.
            getattr(model_cls, "_version_stored_name", lambda: _VERSION)(),
        )
        _names_by_model[model_cls] = names
    return names


def forget_query_names() -> None:
    """Drop the names kept for every model class.

    ``domain.init()`` calls it, because resolving a class adds and renames
    links.
    """
    _names_by_model.clear()
