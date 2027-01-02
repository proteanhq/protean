"""The ``QuerySet`` that builds and runs queries, and the ``ResultSet`` and ``Record`` it returns."""

import copy
import logging
import math
from collections.abc import Callable, Iterable, Iterator, KeysView, Mapping
from typing import TYPE_CHECKING, Any, Self, override

from protean._deprecation import warn_from_registry
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields.embedded import _ShadowField
from protean.fields.naive_time import (
    refuse_aware_time,
    stored_filter_value,
    stored_update_value,
)
from protean.fields.resolved import (
    holds_json_items,
    holds_one_str,
    holds_one_uuid,
    is_converted_instance,
    is_free_form_list,
    is_list_or_set_field,
    is_whole_collection,
    serializer_output,
    stored_identity,
    whole_collection_value,
)
from protean.fields.utc_datetime import utc_collection_value
from protean.utils.globals import _find_uow
from protean.utils.query import F, Q, refuse_f_in_collection
from protean.utils.reflection import id_field

if TYPE_CHECKING:
    from protean.core.entity import Entity
    from protean.core.projection import Projection
    from protean.core.unit_of_work import UnitOfWork
    from protean.domain import Domain
    from protean.infra.dao import DAO
    from protean.infra.name_translation import QueryNames

logger = logging.getLogger(__name__)


# A free-form list holds items of any type. Each adapter would compare its items
# in its own way, so the query layer refuses these lookups on every adapter.
_ELEMENT_LOOKUPS = frozenset({"any", "overlap", "contains"})


# A SQL adapter stores a ``uuid.UUID`` field in a UUID column, which has no text
# to match a pattern against, so the query layer refuses these lookups on every
# adapter.
_TEXT_LOOKUPS = frozenset({"iexact", "contains", "icontains", "startswith", "endswith"})

_ITEM_COLLECTIONS = (list, tuple, set, frozenset)


# On a list or set field, these lookups compare the whole collection.
_WHOLE_COLLECTION_LOOKUPS = frozenset({"exact", "in"})


# These lookups compare the stored value itself, so an identity takes its stored
# form. The other lookups match text or take a flag.
_IDENTITY_LOOKUPS = frozenset(
    {"exact", "in", "any", "overlap", "gt", "gte", "lt", "lte"}
)


# These lookups take a list of values, and each value is compared on its own.
_MEMBER_LOOKUPS = frozenset({"in", "any", "overlap"})


def _refuse_element_lookup(
    field_obj: Any, name: str, lookup_name: str, value: Any
) -> None:
    """Refuse a lookup the field's stored form cannot run the same way on every adapter.

    Raises:
        NotImplementedError: The lookup filters a free-form list, or a list
            or a set whose serializer returns a dict or a list, by element.
            Or it filters a ``uuid.UUID`` field that is not an identifier by
            text.
        IncorrectUsageError: A ``contains`` value does not fit the field, as
            ``_check_contains_value`` states.
    """
    if isinstance(field_obj, _ShadowField):
        # A value object's field reaches the query as the column that holds it.
        field_obj = field_obj.field_obj
    if lookup_name in _ELEMENT_LOOKUPS and holds_json_items(field_obj):
        raise NotImplementedError(
            f"Lookup `{lookup_name}` on `{name}` is not supported: the serializer "
            f"of `{name}` returns a dict or a list for each item. Return a "
            f"scalar, such as `str`, to filter by element."
        )
    if lookup_name in _ELEMENT_LOOKUPS and is_free_form_list(field_obj):
        raise NotImplementedError(
            f"Lookup `{lookup_name}` on `{name}` is not supported: `{name}` is a "
            f"free-form list. Declare its item type, such as `list[str]`, to "
            f"filter by element."
        )
    if lookup_name in _TEXT_LOOKUPS and holds_one_uuid(field_obj):
        raise NotImplementedError(
            f"Lookup `{lookup_name}` on `{name}` is not supported: `{name}` holds "
            f"a `uuid.UUID`, which is stored in a UUID column. Filter it with "
            f"`exact` or `in`."
        )
    if lookup_name == "contains":
        _check_contains_value(field_obj, name, value)


def _check_whole_collection(
    field_obj: Any, name: str, lookup_name: str, value: Any
) -> None:
    """Raise ``IncorrectUsageError`` for an ``exact`` or ``in`` value a list or set field cannot equal.

    ``value`` is the caller's value, before any serializer runs. ``exact`` takes
    a whole field value, as ``is_whole_collection`` states. ``in`` takes a
    collection whose members are each a whole field value or ``None``. For both
    lookups, ``None`` and an ``F`` column reference pass this check.
    """
    if isinstance(field_obj, _ShadowField):
        field_obj = field_obj.field_obj
    if lookup_name not in _WHOLE_COLLECTION_LOOKUPS or not is_list_or_set_field(
        field_obj
    ):
        return
    if value is None or isinstance(value, F):
        return
    hint = f"To match one item, use `{name}__contains` with a one-item list."
    if holds_json_items(field_obj):
        hint = "No lookup matches one item, because its serializer returns a dict or a list."
    elif is_free_form_list(field_obj):
        hint = (
            f"To match one item, declare the item type, such as `list[str]`, and "
            f"use `{name}__contains` with a one-item list."
        )
    if lookup_name == "exact":
        if not is_whole_collection(field_obj, value):
            raise IncorrectUsageError(
                f"`exact` on `{name}` compares the whole collection, and "
                f"{value!r} is not a list, a tuple or a set. {hint}"
            )
        return
    if (
        not isinstance(value, _ITEM_COLLECTIONS)
        or is_converted_instance(field_obj, value)
        or not all(
            member is None or is_whole_collection(field_obj, member) for member in value
        )
    ):
        raise IncorrectUsageError(
            f"`in` on `{name}` compares the whole collection and takes a list of "
            f"collections, such as `[[...], [...]]`, not {value!r}. {hint}"
        )


def _check_contains_value(field_obj: Any, name: str, value: Any) -> None:
    """Raise ``IncorrectUsageError`` for a ``contains`` value the field cannot take.

    A list or set field takes an ``F`` column reference, or a non-empty list or
    tuple of single values other than ``None``. A ``str`` field takes no list,
    tuple or set.
    """
    if holds_one_str(field_obj) and isinstance(value, _ITEM_COLLECTIONS):
        raise IncorrectUsageError(
            f"`contains` on the text field `{name}` takes a string and matches "
            f"a substring, and {value!r} is a collection."
        )
    if not is_list_or_set_field(field_obj) or isinstance(value, F):
        return
    if not isinstance(value, (list, tuple)):
        raise IncorrectUsageError(
            f"`contains` on `{name}` takes a list and matches records whose "
            f"`{name}` holds every item. Pass {_list_hint(value)}."
        )
    if not value:
        # Elasticsearch cannot tell an empty list from a missing one, so an
        # empty filter list would match a different set of rows there.
        raise IncorrectUsageError(f"`contains` on `{name}` takes at least one item.")
    if any(isinstance(item, (*_ITEM_COLLECTIONS, dict)) for item in value):
        raise IncorrectUsageError(
            f"`contains` on `{name}` takes a list of single values, and an "
            f"item of {value!r} is itself a collection."
        )
    if any(item is None for item in value):
        # PostgreSQL array containment never matches a null element, and
        # Elasticsearch does not index one, so only memory would match it.
        raise IncorrectUsageError(
            f"`contains` on `{name}` takes no `None` item. Filter missing "
            f"values with `{name}__isnull`."
        )


def _list_hint(value: Any) -> str:
    """Return the list a caller meant to pass for a ``contains`` value."""
    if value is not None and (
        isinstance(value, (str, bytes)) or not isinstance(value, Iterable)
    ):
        return f"`[{value!r}]`"
    return "a list"


def _filter_value(field_obj: Any, name: str, lookup_name: str, value: Any) -> Any:
    """Return a filter value in the form the adapter compares.

    Raises:
        ValidationError: The field ``name`` refuses an aware ``time``, and the
            value is or holds one. Or the field is a collection that converts
            its datetimes to UTC, and one in the value is out of range in UTC.
    """
    # A set is sorted and loses its duplicates below, so its datetimes take one
    # form first.
    value = utc_collection_value(field_obj, name, value)
    # Every adapter reads an ``in`` target as a list or a tuple.
    if lookup_name == "in" and isinstance(value, (set, frozenset)):
        value = list(value)
    source = field_obj.field_obj if isinstance(field_obj, _ShadowField) else field_obj
    if lookup_name in _WHOLE_COLLECTION_LOOKUPS and is_list_or_set_field(source):
        if lookup_name == "in" and isinstance(value, (list, tuple)):
            stored: Any = [whole_collection_value(source, member) for member in value]
        else:
            stored = whole_collection_value(source, value)
        refuse_aware_time(source, name, stored)
        return stored
    stored = stored_filter_value(field_obj, name, value)
    if lookup_name not in _IDENTITY_LOOKUPS:
        return stored
    if lookup_name in _MEMBER_LOOKUPS and isinstance(stored, (list, tuple)):
        members = [stored_identity(field_obj, member) for member in stored]
        return tuple(members) if isinstance(stored, tuple) else members
    return stored_identity(field_obj, stored)


def _copy_bind_values(data: Mapping[Any, Any]) -> dict[Any, Any]:
    """Return a deep copy of each bind value in ``data``.

    A value that ``copy.deepcopy`` raises on, such as a ``memoryview``, is
    kept as the caller's object.
    """
    copied: dict[Any, Any] = {}
    for key, value in data.items():
        try:
            copied[key] = copy.deepcopy(value)
        except Exception:  # noqa: BLE001 - a copy hook can raise any error
            # A driver can still bind a value it cannot copy, such as
            # ``psycopg2.Binary``, so the value stays shared instead of failing
            # a read that works without the copy.
            copied[key] = value
    return copied


class QuerySet:
    """A chainable, lazy query over one aggregate's or entity's data store.

    A filter, sort, limit, offset or field-selection method returns a new QuerySet
    and runs no query. The query runs when you call ``all()``, which returns a
    ``ResultSet``. It also runs when you call ``len()``, ``bool()`` or
    ``list()`` on the QuerySet, iterate over it, slice it, test it with ``in``,
    or read a property such as ``total`` or ``first``. A test with ``in`` needs
    an identifier named ``id``.

    The QuerySet keeps a non-empty result of its last run, and iterating or
    slicing again reuses it. An empty result is not kept, so the query runs
    again. When the Unit of Work transaction has changed since that run, the
    query runs again. ``all()`` always runs the query again, so
    call it to see changes made since the last run.

    Args:
        owner_dao: The DAO that runs the query.
        domain: The domain that registers ``entity_cls``.
        entity_cls: The aggregate or entity class to query.
        criteria: The filter conditions. Defaults to no condition.
        offset: The number of records to skip.
        limit: The most records to fetch. Defaults to the ``limit`` option of
            ``entity_cls``.
        order_by: The domain names to sort by. A leading ``-`` sorts in
            descending order. When empty, a projection's query sorts by the
            ``order_by`` option of the projection.
        only_fields: The domain names to fetch. ``None`` fetches full
            entities.
    """

    def __init__(
        self,
        owner_dao: "DAO",
        domain: "Domain",
        entity_cls: type["Entity | Projection"],
        criteria: Q | None = None,
        offset: int = 0,
        limit: int | None = None,
        order_by: list[str] | str | None = None,
        only_fields: list[str] | None = None,
    ) -> None:
        self._owner_dao = owner_dao
        self._domain = domain
        self._entity_cls = entity_cls
        self._criteria = criteria or Q()
        self._result_cache: ResultSet | None = None
        # The transaction the cache was filled in, and how to fill it again.
        self._result_cache_transaction: object | None = None
        self._refill_cache: Callable[[], ResultSet] | None = None
        self._offset = offset or 0

        # ``only()`` sets the field selection. ``None`` fetches full rows and
        # builds entities. A list fetches only those attributes and returns
        # read-only ``Record`` objects.
        self._only_fields: list[str] | None = only_fields

        self._limit = limit or entity_cls.meta_.limit

        self._order_by: list[str]
        if order_by:
            # A copy, so a clone that extends its list leaves this one alone.
            self._order_by = [order_by] if isinstance(order_by, str) else list(order_by)
        else:
            self._order_by = []

    def _clone(self) -> Self:
        clone = self.__class__(
            self._owner_dao,
            self._domain,
            self._entity_cls,
            criteria=self._criteria,
            offset=self._offset,
            limit=self._limit,
            order_by=self._order_by,
            only_fields=self._only_fields,
        )
        # The constructor turns a falsy limit (``None`` or 0) into the
        # element's default limit, so the clone takes the limit as it is.
        clone._limit = self._limit
        return clone

    def _add_q(self, q_object: Q) -> None:
        self._criteria = self._criteria._combine(q_object, q_object.connector)

    def filter(self, *args: Any, **kwargs: Any) -> Self:
        """Return a new QuerySet with the given conditions joined to the existing ones by AND.

        A key names a field, a link such as ``order_id``, or a value object's
        attribute by its path, such as ``ship__city``. A lookup can follow it,
        as in ``ship__city__contains``.

        Raises:
            KeyError: A key or an ``F`` target is no domain name of a stored
                attribute, such as a stored name or a whole value object.
        """
        return self._filter_or_exclude(False, *args, **kwargs)

    def exclude(self, *args: Any, **kwargs: Any) -> Self:
        """Return a new QuerySet that drops every record matching any of the given conditions.

        Each keyword and each positional ``Q`` is negated on its own. The negated
        conditions join the existing ones by AND. ``exclude(a=1, b=2)`` keeps
        ``NOT a=1 AND NOT b=2``. A positional ``Q`` with several conditions is
        negated as a whole. ``exclude(Q(a=1, b=2))`` drops only the records that
        match both. An empty ``Q`` drops nothing. ``exclude(a=1)`` keeps a record
        whose ``a`` is unset. A key follows the rule of :meth:`filter`.
        """
        return self._filter_or_exclude(True, *args, **kwargs)

    def _filter_or_exclude(self, negate: bool, *args: Any, **kwargs: Any) -> Self:
        clone = self._clone()

        new_kwargs = {}
        for key, value in kwargs.items():
            _, lookup_name = self._names.parse(key)
            # Resolve the lookup now so an unknown one fails at filter time.
            self._owner_dao.provider._get_lookup(lookup_name)
            _, new_kwargs[key] = self._stored_form_leaf(key, value)

        # ``exclude(a=1, b=2)`` drops a record that matches either condition.
        # It therefore negates each condition on its own. ``~Q(a=1, b=2)``
        # negates them as a whole. A negated empty ``Q`` would match no record,
        # so the code leaves an empty ``Q`` out.
        conditions = [arg for arg in args if not (isinstance(arg, Q) and not arg)]
        conditions = [self._stored_form_q(condition) for condition in conditions]
        clone._add_q(Q(*conditions, _negated=negate, **new_kwargs))
        return clone

    def limit(self, limit: int | None) -> Self:
        """Return a new QuerySet that fetches at most ``limit`` records, or all with ``None``."""
        clone = self._clone()

        if isinstance(limit, int) or limit is None:
            clone._limit = limit

        return clone

    def offset(self, offset: int) -> Self:
        """Return a new QuerySet that skips the first ``offset`` records."""
        clone = self._clone()

        if isinstance(offset, int):
            clone._offset = offset

        return clone

    def order_by(self, order_by: list[str] | str) -> Self:
        """Return a new QuerySet sorted by the given fields after any existing sort fields.

        A leading ``-`` sorts a field in descending order. A value object's
        attribute is named by its path, such as ``-ship__city``. On a
        projection, the ``order_by`` option is not an existing sort field: a
        call with at least one field replaces the option, and a call with no
        fields keeps it.

        Raises:
            KeyError: A name is no domain name of a stored attribute.
        """
        clone = self._clone()

        if isinstance(order_by, str):
            order_by = [order_by]

        for key in order_by:
            self._names.parse_sort_key(key)
            if key not in clone._order_by:
                clone._order_by.append(key)

        return clone

    def only(self, *field_names: str) -> Self:
        """Return a QuerySet that fetches only the named fields.

        The new QuerySet fetches only these columns, plus the identifier, which
        is always included. It yields read-only
        [`Record`][protean.core.queryset.Record] objects instead of domain
        entities. A ``Record`` has no behavior, runs no invariants and cannot be
        persisted, so ``update()`` and ``delete()`` raise ``NotSupportedError``
        on a QuerySet with a selection.

        Calling ``only()`` again replaces the selection. Calling it with no
        arguments clears the selection and restores full entities.

        Args:
            *field_names: Domain names of the stored attributes to fetch. A
                value object's attribute is named by its path, such as
                ``ship__city``, and ``record["ship__city"]`` reads it.

        Raises:
            KeyError: A name is no domain name of a stored attribute, such as a
                stored name, a whole value object or an association.
        """
        clone = self._clone()

        if not field_names:
            clone._only_fields = None
            return clone

        selected: list[str] = []
        # The identifier is always included so every Record is addressable.
        id_field_obj = id_field(self._entity_cls)
        if id_field_obj is not None:
            # A registered identity field gets its ``field_name`` from
            # ``__set_name__``. Only an unbound field has ``None``.
            assert id_field_obj.field_name is not None
            selected.append(id_field_obj.field_name)

        for name in field_names:
            self._names.resolve(name)
            if name not in selected:
                selected.append(name)

        clone._only_fields = selected
        return clone

    @property
    def _names(self) -> "QueryNames":
        return self._owner_dao.query_names

    def _stored_form_q(self, node: Any) -> Any:
        """Return a copy of a ``Q`` with each leaf value in its stored form.

        The keys stay domain names. The caller's ``Q`` is unchanged.

        Raises:
            KeyError: A leaf's key or ``F`` target is no domain name of a
                stored attribute.
            NotImplementedError: ``_refuse_element_lookup`` refuses a leaf's
                lookup.
            IncorrectUsageError: A leaf's value does not fit its field, as
                ``_check_whole_collection`` and ``_refuse_element_lookup``
                state, or is a collection that holds an ``F``.
            ValidationError: A leaf's field refuses an aware ``time``, and its
                value is or holds one. Or the field is a collection that
                converts its datetimes to UTC, and one in the value is out of
                range in UTC.
        """
        # Every adapter reads a leaf that is not a ``Q`` as a ``(key, value)`` pair.
        if not isinstance(node, Q):
            return self._stored_form_leaf(*node)
        return Q._new_instance(
            [self._stored_form_q(child) for child in node.children],
            node.connector,
            node.negated,
        )

    def _stored_form_leaf(self, key: str, value: Any) -> tuple[str, Any]:
        """Return ``key`` with ``value`` in the form a save hands the adapter.

        Without the conversion, the criterion would compare an object that the
        store never saw, or pass that object to the database driver.
        """
        name, lookup_name = self._names.parse(key)
        if isinstance(value, F):
            self._names.resolve(value.name)
        # A serializer can return a list for one item, which would then pass for
        # the whole collection, so this check runs before the serializer.
        _check_whole_collection(name.field, name.key, lookup_name, value)
        # ``_refuse_element_lookup`` checks the value in its stored form.
        value = serializer_output(name.field, lookup_name, value)
        _refuse_element_lookup(name.field, name.key, lookup_name, value)
        refuse_f_in_collection(key, value)
        return key, _filter_value(name.field, name.key, lookup_name, value)

    def _stored_form_values(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Return ``values``, keyed by domain name, with each value in its stored form.

        Raises:
            KeyError: A key is no domain name of a stored attribute.
            ValidationError: A field refuses an aware ``time``, and its value is
                or holds an aware ``time``, text with a UTC offset or a number.
                Or a field refuses ``timedelta`` text with two readings, and its
                value is or holds such text.
                Or the field is a collection that converts its datetimes to
                UTC, and one in its value is out of range in UTC.
        """
        stored: dict[str, Any] = {}
        for key, value in values.items():
            field_obj = self._names.resolve(key).field
            stored[key] = stored_identity(
                field_obj,
                stored_update_value(
                    field_obj, key, utc_collection_value(field_obj, key, value)
                ),
            )
        return stored

    def _sort_keys(self) -> list[str]:
        """Return the sort that a query runs with.

        Return the keys from ``order_by()`` calls when there are any. Without
        them, a projection sorts by its ``order_by`` option.
        """
        if self._order_by:
            return self._order_by
        return list(self._default_order_by())

    def _default_order_by(self) -> tuple[str, ...] | list[str]:
        """Return the ``order_by`` option, or ``()`` for an aggregate or entity, which has no such option."""
        return getattr(self._entity_cls.meta_, "order_by", ()) or ()

    def _reject_if_projected(self, action: str) -> None:
        """Raise ``NotSupportedError`` when the QuerySet has an ``only()`` selection.

        A selection yields read-only ``Record`` objects, so a mutation has no
        entity to act on.
        """
        if self._only_fields is not None:
            raise NotSupportedError(
                f"`{action}()` cannot be combined with `only()`. Projections "
                f"yield read-only records, not entities; drop `only()` to "
                f"{action}."
            )

    def all(self, with_total: bool = True) -> "ResultSet":
        """Run the query and return the matching records.

        Args:
            with_total: ``False`` lets the adapter skip the total count, such as
                the separate SQL ``COUNT`` query. When only ``ResultSet.items``
                is needed, pass ``False``. The memory and SQLAlchemy adapters
                then set ``ResultSet.total`` to the number of fetched items.
                Elasticsearch sets it to the number of matches, up to 10,000.
                ``count()`` gives the full number.
        """
        logger.debug(f"Query `{self.__class__.__name__}` objects with filters {self}")

        self._result_cache = None

        results = self._owner_dao.fetch(
            self._criteria,
            offset=self._offset,
            limit=self._limit,
            order_by=self._sort_keys(),
            with_total=with_total,
            fields=self._only_fields,
        )
        self._cache(results, lambda: self.all(with_total=with_total))
        return results

    def count(self) -> int:
        """Return the number of records that match the criteria.

        The adapter runs one ``SELECT COUNT(*)`` or its equivalent and builds no
        entities. ``offset``, ``limit``, ``order_by`` and an ``only()``
        selection do not apply.
        """
        return self._owner_dao.count(self._criteria)

    def update(self, *data: Any, apply_hooks: bool = True, **kwargs: Any) -> int:
        """Update the matching aggregates and return how many were updated.

        It updates at most ``limit`` aggregates. Call ``limit(None)`` first to
        update every match, or up to 10,000 on Elasticsearch.

        .. deprecated:: 0.18.0
            The patch-and-persist path is deprecated and is removed in v0.20.0.
            Load the matched aggregates, invoke a behaviour method on each, and
            persist each one with ``repository.add()`` instead.

        Applies the values to each matched aggregate through
        ``DAO.update()``, which takes the same ``*data``, ``apply_hooks``
        and keyword arguments. Each aggregate is saved on its own, with its own
        version check. Outside a Unit of Work, an error on one aggregate, such
        as ``ExpectedVersionError``, leaves the aggregates before it saved.

        Returns:
            The number of aggregates updated.

        Raises:
            NotSupportedError: The QuerySet has an ``only()`` selection.
        """
        self._reject_if_projected("update")

        # Warn once for the whole bulk call, then drive the silent internal path
        # (``_apply_update``) per row so a batch does not re-warn once per item.
        warn_from_registry("queryset_update", "QuerySet.update()")

        updated_item_count = 0

        items = self.all()

        for item in items:
            self._owner_dao._apply_update(
                item, *data, apply_hooks=apply_hooks, **kwargs
            )
            updated_item_count += 1

        return updated_item_count

    def raw(self, query: Any, data: Any = None) -> "ResultSet":
        """Run a raw query on the database and return the matching entities.

        The query is SQL on the SQLAlchemy adapter, and a JSON string of filter
        keys and values on the memory adapter. Protean sends the query to the
        database without checking it. Any error from the adapter or the
        database is raised unchanged. The SQLAlchemy adapter binds ``data`` to
        the query's named placeholders, such as ``:name``.

        ``order_by``, ``offset``, ``limit`` and any ``only()`` selection do not
        apply. The result always holds full entities, never ``Record``
        objects.

        Raises:
            IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
            NotSupportedError: The provider does not support raw queries, or
                the adapter cannot bind ``data`` and ``data`` is not empty.
        """
        logger.debug(
            f"Query `{self.__class__.__name__}` objects with raw query {query}"
        )

        # Copy ``data`` deeply so a re-run binds this call's values, even after
        # the caller changes its dict or a value in it in place.
        data_copy = _copy_bind_values(data) if isinstance(data, Mapping) else data
        results = self._owner_dao.raw(query, data)

        # Reset the cache only once the read succeeds, so a raise leaves it as
        # it was.
        self._result_cache = None
        self._cache(results, lambda: self.raw(query, data_copy))
        return results

    def delete(self) -> int:
        """Delete the matching objects from the repository.

        It deletes at most ``limit`` objects. Call ``limit(None)`` first to
        delete every match, or up to 10,000 on Elasticsearch. No match raises
        no error.

        Returns:
            The number of objects deleted.

        Raises:
            NotSupportedError: The QuerySet has an ``only()`` selection.
        """
        self._reject_if_projected("delete")

        deleted_item_count = 0

        items = self.all()

        for item in items:
            self._owner_dao.delete(item)
            deleted_item_count += 1

        return deleted_item_count

    def _active_uow(self) -> "UnitOfWork | None":
        return None if self._owner_dao.is_standalone else _find_uow()

    def _cache(self, results: "ResultSet", refill: Callable[[], "ResultSet"]) -> None:
        uow = self._active_uow()
        self._result_cache = results
        self._result_cache_transaction = uow._transaction if uow else None
        self._refill_cache = refill

    @property
    def _data(self) -> "ResultSet":
        uow = self._active_uow()
        transaction = uow._transaction if uow else None
        if self._result_cache and self._result_cache_transaction is transaction:
            active_data = self._result_cache
        elif self._refill_cache is not None:
            # A cache filled in another transaction, or outside one, holds
            # what was stored then and instances this transaction does not
            # track, so the query runs again for this one. An empty or failed
            # fill runs again as the same query, because a `raw()` query is
            # not the query this QuerySet's criteria build.
            active_data = self._refill_cache()
        else:
            active_data = self.all()

        if uow is None:
            return copy.deepcopy(active_data)

        # A copy of an aggregate the Unit of Work tracks would be a second
        # instance of it in the transaction, so the tracked instance is handed
        # out in its place.
        memo: dict[int, Any] = {}
        for item in active_data.items:
            tracked = self._owner_dao.tracked_instance(item)
            if tracked is not None:
                memo[id(item)] = tracked
        return copy.deepcopy(active_data, memo)

    def __iter__(self) -> Any:
        return iter(self._data)

    def __len__(self) -> int:
        return self._data.total

    def __bool__(self) -> bool:
        return bool(self._data)

    @override
    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}: entity: {self._entity_cls}, criteria: {self._criteria.deconstruct()}, offset: {self._offset}, limit: {self._limit}, order_by: {self._order_by or list(self._default_order_by())}>"

    def __getitem__(self, k: Any) -> Any:
        return self._data.items[k]

    def __contains__(self, k: Any) -> bool:
        return k.id in [item.id for item in self._data.items]

    @property
    def total(self) -> int:
        """Return the number of records that match, before ``offset`` and ``limit`` apply."""
        return self._data.total

    @property
    def items(self) -> list[Any]:
        """Return the fetched records."""
        return self._data.items

    @property
    def first(self) -> Any | None:
        """Return the first fetched record, or ``None`` when there is none."""
        return self._data.first

    @property
    def last(self) -> Any | None:
        """Return the last fetched record, or ``None`` when there is none."""
        return self._data.last

    @property
    def has_next(self) -> bool:
        """Return True if more pages exist beyond the current one."""
        return self._data.has_next

    @property
    def has_prev(self) -> bool:
        """Return True if this page has items and starts after the first item (offset > 0)."""
        return self._data.has_prev

    @property
    def page(self) -> int:
        """Return the current page number, counted from 1."""
        return self._data.page

    @property
    def page_size(self) -> int | None:
        """Return the most records per page, or ``None`` when there is no limit."""
        return self._data.page_size

    @property
    def total_pages(self) -> int:
        """Return the number of pages: 0 when nothing matches, and 1 when there is no limit."""
        return self._data.total_pages


class ReadOnlyQuerySet(QuerySet):
    """A QuerySet that refuses every mutation.

    ``domain.view_for().query`` returns one, so a projection stays read-only on
    the query side. Read operations work as on ``QuerySet``. A mutation
    raises ``NotSupportedError``.
    """

    @override
    def update(self, *data: Any, **kwargs: Any) -> int:
        raise NotSupportedError(
            "Updates are not allowed on a read-only query. "
            "Use domain.repository_for() if you need to mutate projections."
        )

    @override
    def delete(self) -> int:
        raise NotSupportedError(
            "Deletes are not allowed on a read-only query. "
            "Use domain.repository_for() if you need to mutate projections."
        )


class ResultSet:
    """The results of a DAO query, with pagination details.

    DAO query operations return a ``ResultSet``, so the adapter's own data
    structures stay out of the domain layer.

    Args:
        offset: The number of records skipped, counted from zero.
        limit: The most records fetched. ``None`` means no limit.
        total: The number of records that match the query.
        items: The fetched records.
    """

    def __init__(
        self, offset: int, limit: int | None, total: int, items: list[Any]
    ) -> None:
        self.offset = offset
        self.limit = limit
        self.total = total
        self.items = items

    @property
    def has_prev(self) -> bool:
        """``True`` when this page has items and starts after the first item (``offset > 0``)."""
        return bool(self.items) and self.offset > 0

    @property
    def has_next(self) -> bool:
        """``True`` when more pages exist after the current one."""
        if self.limit is None:
            return False
        return (self.offset + self.limit) < self.total

    @property
    def page(self) -> int:
        """The current page number, counted from 1. It is 1 when ``limit`` is ``None``."""
        if not self.limit:
            return 1
        return self.offset // self.limit + 1

    @property
    def page_size(self) -> int | None:
        """The number of items per page, the same as ``limit``. ``None`` means no limit."""
        return self.limit

    @property
    def total_pages(self) -> int:
        """The number of pages: 0 when nothing matches, and 1 when ``limit`` is ``None``."""
        if self.total == 0:
            return 0
        if not self.limit:
            return 1
        return math.ceil(self.total / self.limit)

    @property
    def first(self) -> Any | None:
        """The first item, or ``None`` when there are no items."""
        if self.items:
            return self.items[0]
        return None

    @property
    def last(self) -> Any | None:
        """The last item, or ``None`` when there are no items."""
        if self.items:
            return self.items[-1]
        return None

    def __bool__(self) -> bool:
        return bool(self.items)

    def __iter__(self) -> Iterator[Any]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    @override
    def __repr__(self) -> str:
        return f"<ResultSet: {len(self.items)} items>"

    def to_dict(self) -> dict[str, Any]:
        """Return the items and their pagination details as a dict."""
        return {
            "offset": self.offset,
            "limit": self.limit,
            "total": self.total,
            "page": self.page,
            "page_size": self.page_size,
            "total_pages": self.total_pages,
            "has_next": self.has_next,
            "has_prev": self.has_prev,
            "items": self.items,
        }


class Record:
    """A read-only selection of fields from one result.

    [`QuerySet.only`][protean.core.queryset.QuerySet.only] returns records
    instead of domain entities. A ``Record`` is not a domain entity. It has no
    behavior, runs no invariants and cannot be persisted. It carries a subset
    of column values on read-optimized paths, such as counts, cleanups and
    statistics. It avoids the cost of a full entity and gives none of an
    entity's validity guarantees. ``only()`` returns no aggregate, so it cannot
    produce a partly valid one.

    Read a selected value by attribute (``record.status``) or by key
    (``record["status"]``, ``record["ship__city"]``). Reading a field that was not selected raises
    ``AttributeError`` or ``KeyError``. A field that was not selected therefore
    never reads as ``None``.

    Args:
        entity_name: The name of the entity class the record comes from.
        data: The selected values by the domain name the caller selected.
    """

    # Records compare by value and are unhashable. A record carries data and
    # has no identity, so it does not belong in a dict key or a set. Use the
    # entity there. ``__hash__ = None`` is the Python idiom for an unhashable
    # class. The type checkers model ``object.__hash__`` as non-optional and
    # flag the assignment.
    __hash__ = None  # type: ignore[assignment]

    __slots__ = ("_data", "_entity_name")

    _entity_name: str
    _data: dict[str, Any]

    def __init__(self, entity_name: str, data: dict[str, Any]) -> None:
        object.__setattr__(self, "_entity_name", entity_name)
        object.__setattr__(self, "_data", dict(data))

    def __getattr__(self, name: str) -> Any:
        # ``__getattr__`` only fires when normal lookup fails, so the slots
        # (``_entity_name``, ``_data``) resolve directly and never reach here.
        try:
            return self._data[name]
        except KeyError:
            raise AttributeError(
                f"'{self._entity_name}' record has no field '{name}'. "
                f"Selected fields: {sorted(self._data)}. "
                f"Add it to .only(...) to fetch it."
            ) from None

    @override
    def __setattr__(self, name: str, value: Any) -> None:
        raise NotSupportedError("`Record` objects are read-only.")

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def keys(self) -> KeysView[str]:
        """Return the selected field names."""
        return self._data.keys()

    def to_dict(self) -> dict[str, Any]:
        """Return the selected values as a plain dict."""
        return dict(self._data)

    # A QuerySet returns copies of its cached results through
    # ``copy.deepcopy``. The read-only ``__setattr__`` would make that copy
    # fail, so these pickle hooks set the slots directly.
    @override
    def __getstate__(self) -> dict[str, Any]:
        return {"_entity_name": self._entity_name, "_data": self._data}

    def __setstate__(self, state: dict[str, Any]) -> None:
        object.__setattr__(self, "_entity_name", state["_entity_name"])
        object.__setattr__(self, "_data", state["_data"])

    @override
    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Record)
            and self._entity_name == other._entity_name
            and self._data == other._data
        )

    @override
    def __repr__(self) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self._data.items())
        return f"<Record {self._entity_name}({inner})>"
