"""Module containing repository implementation for Elasticsearch"""

import decimal
import functools
import json
import logging
import operator
import types
import typing
from collections.abc import Mapping as TypingMapping
from collections.abc import Sequence
from datetime import date as _date
from datetime import datetime as _datetime
from typing import Any as _Any
from uuid import UUID

from elasticsearch import Elasticsearch
from elasticsearch import dsl as elasticsearch_dsl
from elasticsearch.dsl import (
    Boolean as ESBoolean,
)
from elasticsearch.dsl import (
    Date as ESDate,
)
from elasticsearch.dsl import (
    Document,
    Index,
    Keyword,
    Mapping,
    Search,
    query,
)
from elasticsearch.dsl import (
    Float as ESFloat,
)
from elasticsearch.dsl import (
    Integer as ESInteger,
)
from elasticsearch.dsl import (
    Nested as ESNested,
)
from elasticsearch.exceptions import ConflictError, NotFoundError
from typing_extensions import override

from protean.core.database_model import BaseDatabaseModel
from protean.core.queryset import Record, ResultSet
from protean.exceptions import (
    ConfigurationError,
    DatabaseError,
    ExpectedVersionError,
    ObjectNotFoundError,
)
from protean.fields.association import _ReferenceField
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import _ShadowField
from protean.fields.resolved import ResolvedField
from protean.infra.registry import databases
from protean.port.dao import BoundedDeletePort, DAOPort, LookupPort
from protean.port.database import (
    BaseDatabase,
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    SessionProtocol,
)
from protean.utils import _fully_qualified_name
from protean.utils.container import Options
from protean.utils.globals import current_domain, current_uow
from protean.utils.query import F, Q, split_lookup_key
from protean.utils.reflection import attributes, id_field

if typing.TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# Python type → elasticsearch_dsl field type mapping for auto-generated models.
# These are sensible defaults; users override via custom @domain.model classes
# for ES-specific tuning (analyzers, multi-fields, etc.).
_PYTHON_TYPE_TO_ES: dict[type, type[elasticsearch_dsl.Field]] = {
    str: Keyword,
    int: ESInteger,
    float: ESFloat,
    # Decimals are string-encoded (lossless, exact-match) rather than mapped to
    # a lossy float; users needing range queries can override with a custom model.
    decimal.Decimal: Keyword,
    bool: ESBoolean,
}


def _resolve_python_type(field_obj: ResolvedField) -> _Any:
    """Unwrap Optional/Union and generic aliases to get the base Python type."""
    # Annotated `_Any` (matching the return): after unwrapping, `python_type`
    # is reassigned to `typing.get_origin(...)`, whose type mypy widens beyond
    # the initial `type | None`.
    python_type: _Any = field_obj._python_type
    origin = typing.get_origin(python_type)
    if origin is types.UnionType or origin is typing.Union:
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        if args:
            python_type = args[0]
            # Re-check origin for the unwrapped type (e.g. list[Any])
            origin = typing.get_origin(python_type)

    # Resolve generic aliases like list[Any] → list, dict[str, Any] → dict
    if origin is not None:
        python_type = origin

    return python_type


def _es_field_mapping_for(field_obj: _Any) -> "elasticsearch_dsl.Field | None":
    """Map a Protean field to an elasticsearch_dsl field type.

    Returns a sensible default ES field, or None for fields that should use
    Elasticsearch's dynamic mapping (List, Dict). For ES-specific tuning
    (analyzers, multi-fields, etc.), users should define a custom @domain.model.
    """
    # ShadowField (flattened ValueObject attribute): delegate to inner field
    if isinstance(field_obj, _ShadowField):
        return _es_field_mapping_for(field_obj.field_obj)

    # ResolvedField (Pydantic shim)
    if isinstance(field_obj, ResolvedField):
        if field_obj.identifier:
            return Keyword()
        if field_obj.increment:
            return ESInteger()

        python_type = _resolve_python_type(field_obj)

        # Date/datetime
        if python_type in (_datetime, _date):
            return ESDate()

        # Dict / List → skip explicit mapping, let ES use dynamic mapping.
        # ESObject(enabled=False) breaks serialization of plain values.
        if python_type in (dict, list):
            return None

        return _PYTHON_TYPE_TO_ES.get(python_type, Keyword)()

    # Reference field (FK shadow): always Keyword
    if isinstance(field_obj, _ReferenceField):
        return Keyword()

    # ValueObjectList: nested objects
    if isinstance(field_obj, ValueObjectList):
        return ESNested()

    # Fallback
    return Keyword()


def _hits_total(response: _Any) -> int:
    """Return the total hit count from an Elasticsearch DSL response.

    ``response.hits`` is typed as ``List[Hit]`` by the elasticsearch stubs, but
    Elasticsearch attaches a dynamic ``total`` (an ``AttrDict`` with a ``value``)
    to it. This helper reads that untyped attribute in one place.
    """
    return int(response.hits.total.value)


operators = {
    "exact": "__eq__",
    "iexact": "ilike",
    "contains": "contains",
    "icontains": "ilike",
    "startswith": "startswith",
    "endswith": "endswith",
    "gt": "__gt__",
    "gte": "__ge__",
    "lt": "__lt__",
    "lte": "__le__",
    "in": "in_",
    "overlap": "overlap",
    "any": "any",
}


class ElasticsearchModel(Document, BaseDatabaseModel):
    """A database model for the Elasticsearch index

    It satisfies `DatabaseModelPort` structurally. Subclassing the Port raises
    the metaclass conflict `TypeError`, because the metaclass of
    `elasticsearch.dsl`'s `Document` and the Protocol metaclass are unrelated.
    """

    # Precomputed set of field names needing a ``.keyword`` subfield for exact
    # matching. Assigned dynamically on the decorated/constructed model class
    # (see ``ESDatabase.model_for``).
    _keyword_fields: typing.ClassVar[set[str]]

    @classmethod
    @override
    def from_entity(cls, entity: _Any) -> "ElasticsearchModel":
        """Convert the entity to a Elasticsearch record"""
        item_dict = cls._entity_to_dict(entity)

        # Remap _version → entity_version to avoid conflict with ES _version metadata
        if "_version" in item_dict:
            item_dict["entity_version"] = item_dict.pop("_version")

        model_obj = cls(**item_dict)

        # Elasticsearch stores identity in a special field `meta.id`.
        # Set `meta.id` to the identifier set in entity
        id_field_obj = id_field(cls.meta_.part_of)
        assert id_field_obj is not None
        id_field_name = id_field_obj.field_name

        if id_field_name in item_dict:
            assert model_obj.meta is not None
            model_obj.meta.id = item_dict[id_field_name]

        return model_obj

    @classmethod
    @override
    def to_entity(cls, item: "ElasticsearchModel") -> _Any:
        """Convert the elasticsearch document to an entity"""
        item_dict: dict[str, _Any] = {}

        # Convert the values in ES Model as a dictionary
        values = item.to_dict()
        for field_name in attributes(cls.meta_.part_of):
            item_dict[field_name] = values.get(field_name, None)

        assert item.meta is not None
        identifier = cls._identity_from_meta(item.meta.id)

        # Elasticsearch stores identity in a special field `meta.id`.
        # Extract identity from `meta.id` and set identifier
        id_field_obj = id_field(cls.meta_.part_of)
        assert id_field_obj is not None
        id_field_name = id_field_obj.field_name
        assert id_field_name is not None
        item_dict[id_field_name] = identifier

        # Set version from document fields, only if `_version` attr is present
        # We store the entity version as a regular field rather than using ES native versioning
        # Use 'entity_version' to avoid conflict with Elasticsearch's _version metadata
        if hasattr(cls.meta_.part_of, "_version"):
            version_value = values.get("entity_version", -1)
            item_dict["_version"] = version_value

        entity_obj = cls.meta_.part_of(item_dict)

        return entity_obj

    @classmethod
    def _identity_from_meta(cls, meta_id: _Any) -> _Any:
        """Return the Elasticsearch ``meta.id`` as the entity's identity.

        A uuid identity is a string in Python (ADR-0021), and ``meta.id`` is
        already stored as a string, so it is returned as-is rather than converted
        to a native ``UUID`` (which would not be JSON-serializable). Kept as an
        override point for an adapter with a different identity representation.
        """
        return meta_id

    @classmethod
    @override
    def to_records(cls, items: list[_Any], fields: list[str]) -> list[Record]:
        """Build read-only ``Record`` objects from Elasticsearch documents.

        Like :meth:`to_entity`, identity is read from ``meta.id`` rather than a
        stored field; all other projected fields are read from ``_source``.
        Field metadata is resolved once and reused for every document.
        """
        attrs = attributes(cls.meta_.part_of)
        entity_name = cls.meta_.part_of.__name__
        id_field_obj = id_field(cls.meta_.part_of)
        id_attr = id_field_obj.attribute_name if id_field_obj else None
        # Records are keyed by the projected attribute name. The source key
        # honours ``referenced_as`` so remapped fields read the right document
        # key, matching how ``from_entity`` writes them.
        projected = [
            (
                attr_name,
                attr_name == id_attr,
                attrs[attr_name].referenced_as or attr_name,
            )
            for attr_name in fields
        ]

        records = []
        for item in items:
            values = item.to_dict()
            data: dict[str, _Any] = {}
            for key, is_identity, source in projected:
                if is_identity:
                    data[key] = cls._identity_from_meta(item.meta.id)
                else:
                    data[key] = values.get(source)
            records.append(Record(entity_name, data))
        return records


class ESSession:
    """A Session wrapper for Elasticsearch Database.

    Elasticsearch does not support Transactions or Sessions, so this class is
    essential a no-op, and acts as a passthrough for all transactions.
    """

    def __init__(self, provider: "ESDatabase", new_connection: bool = False) -> None:
        self._provider = provider
        self.is_active = True

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


def _search(
    conn: Elasticsearch,
    model_cls: _Any,
    q: _Any,
    fields: Sequence[str] | None,
    order_by: Sequence[str],
    offset: int,
    limit: int | None,
) -> Search:
    """The ``Search`` for one page of ``model_cls`` documents matching ``q``.

    A ``None`` limit asks for 10000 documents starting at ``offset``. With
    Elasticsearch's default result window of 10000, any ``offset`` above 0
    then makes the search fail.
    """
    s = Search(using=conn, index=model_cls._index._name).query(q).extra(version=True)

    if fields is not None:
        s = s.source(list(fields))

    if order_by:
        s = s.sort(*order_by)

    if limit is not None:
        s = s[offset : offset + limit]
    else:
        # When limit is None, we want to return all results
        # Elasticsearch has a default limit of 10 and max of 10000 by default
        # We set a very large limit to effectively get all results
        s = s[offset : offset + 10000]

    return s


def _result_set(
    response: _Any, model_cls: _Any, offset: int, limit: int | None
) -> ResultSet:
    """A ``ResultSet`` of ``model_cls`` objects built from a search response.

    Each object carries its hit's document id and, when the response has one,
    its version.
    """
    # Convert hits to ElasticsearchModel objects with proper metadata
    model_items = []
    for hit in response.hits:
        # Create a model object from the hit data
        model_obj = model_cls(**hit.to_dict())
        model_obj.meta.id = hit.meta.id
        if hasattr(hit.meta, "version"):
            model_obj.meta.version = hit.meta.version
        model_items.append(model_obj)

    return ResultSet(
        offset=offset,
        limit=limit,
        total=_hits_total(response),
        items=model_items,
    )


def _document_field(field_name: str) -> str:
    """The document field that stores the entity attribute ``field_name``.

    ``_version`` is stored as ``entity_version`` (see ``from_entity``). Any
    other name is returned unchanged.
    """
    return "entity_version" if field_name == "_version" else field_name


def _lookup_expression(
    dao: "ElasticsearchDAO", child: tuple[str, _Any], negated: bool
) -> _Any:
    """The query expression for one ``(lookup key, value)`` criterion.

    The expression is inverted when ``negated`` is true.
    """
    stripped_key, lookup_name = split_lookup_key(child[0])
    stripped_key = _document_field(stripped_key)
    # Every lookup registered on ``ESDatabase`` is a ``DefaultLookup``, which
    # declares ``as_expression``; ``get_lookup`` returns the wider type.
    lookup_class = typing.cast(
        "type[DefaultLookup]", dao.provider.get_lookup(lookup_name)
    )
    lookup = lookup_class(
        stripped_key,
        child[1],
        database_model_cls=dao.database_model_cls,
    )
    expression = lookup.as_expression()
    if negated:
        assert expression is not None
        return ~expression
    return expression


def _custom_index_options(
    database_model_cls: _Any, schema_name: str, config: TypingMapping[str, _Any]
) -> dict[str, _Any]:
    """The inner ``Index`` options for a model built from a custom model.

    The index name is the custom model's ``schema_name`` option, else the
    name its own ``Index`` class sets, else ``schema_name``. The settings
    come from the provider's ``SETTINGS`` when it has them.
    """
    options = {}

    # Set schema name intelligently
    #   database_model_cls.meta_.schema_name - would come from custom model's options
    #   database_model_cls._index._name - would come from custom model's `Index` inner class
    #   schema_name - is derived
    index_name = (
        database_model_cls._index._name
        if hasattr(database_model_cls, "_index")
        else None
    )
    options["name"] = database_model_cls.meta_.schema_name or index_name or schema_name

    # Gather adapter settings
    if config.get("SETTINGS"):
        options["settings"] = config["SETTINGS"]

    return options


def _custom_model_mapping(entity_cls: _Any, custom_attrs: dict[str, _Any]) -> Mapping:
    """The mapping for the entity attributes a custom model does not define.

    A field the custom model defines keeps its own mapping. ``_version`` maps
    to ``entity_version``, unless the custom model defines that.
    """
    # Auto-map entity attributes not explicitly defined in the custom model.
    # User-defined ES fields take precedence.
    m = Mapping()
    entity_attributes = attributes(entity_cls)
    for attr_name, field_obj in entity_attributes.items():
        # Skip _version — remapped to entity_version in from_entity()
        if attr_name == "_version":
            continue
        if attr_name not in custom_attrs:
            es_field = _es_field_mapping_for(field_obj)
            if es_field is not None:
                m.field(attr_name, es_field)

    if hasattr(entity_cls, "_version") and "entity_version" not in custom_attrs:
        m.field("entity_version", ESInteger())

    return m


class ElasticsearchDAO(DAOPort, BoundedDeletePort):
    """DAO implementation for Elasticsearch.

    Elasticsearch has no transactions, so each member takes the session the
    port requires, ignores it, and writes through the provider's client.
    """

    # Narrow the base ``type[DatabaseModelPort]`` to the concrete ES model class.
    # ``ElasticsearchModel`` subclasses ``elasticsearch_dsl.Document``, which
    # provides ``_index``, ``meta``, ``get`` and (dynamically) ``_keyword_fields``.
    database_model_cls: type["ElasticsearchModel"]
    # ``ESDatabase.get_connection()`` returns a live ``Elasticsearch`` client;
    # narrow from ``BaseDatabase`` so connection call sites resolve precisely.
    provider: "ESDatabase"

    def __init__(
        self,
        provider: "ESDatabase",
        entity_cls: type[_Any],
        database_model_cls: type["ElasticsearchModel"],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = entity_cls.meta_.schema_name

    @override
    def __repr__(self) -> str:
        return f"ElasticsearchDAO <{self.entity_cls.__name__}>"

    def _build_filters(self, criteria: Q) -> _Any:
        """Recursively build the filters from the criteria object"""
        # A negated node negates each condition and each nested node as a whole.
        parts = [
            self._build_nested_filter(child, criteria.negated)
            if isinstance(child, Q)
            else _lookup_expression(self, child, criteria.negated)
            for child in criteria.children
        ]
        if not parts:
            return query.Q()

        # Combine from the first child. Starting from ``query.Q()``, which is
        # ``match_all``, breaks OR: ``match_all | x`` matches every document.
        combine = operator.and_ if criteria.connector == criteria.AND else operator.or_
        return functools.reduce(combine, parts)

    def _build_nested_filter(self, child: Q, negated: bool) -> _Any:
        nested = self._build_filters(child)
        return ~nested if negated else nested

    @override
    def filter(
        self,
        session: SessionProtocol,
        criteria: Q,
        *,
        offset: int = 0,
        limit: int = 10,
        order_by: Sequence[str] = (),
        with_total: bool = True,
        fields: Sequence[str] | None = None,
    ) -> ResultSet:
        """
        Filter objects from the data store. Method must return a `ResultSet`
        object.

        ``with_total`` is accepted for interface parity; Elasticsearch returns
        the hit count for free on every response, so the total is always
        populated regardless of the flag.

        When ``fields`` is set, ``_source`` filtering restricts the fields
        returned per hit to the selected attributes (identity always comes
        from ``meta.id``).
        """
        conn = self.provider.get_connection()

        # Build the filters from the criteria
        q = elasticsearch_dsl.Q()
        if criteria.children:
            q = self._build_filters(criteria)

        s = _search(conn, self.database_model_cls, q, fields, order_by, offset, limit)

        # Return the results
        try:
            result = _result_set(s.execute(), self.database_model_cls, offset, limit)
        except Exception as exc:
            # Check if it's a sort field mapping error
            if "No mapping found for" in str(exc) and "in order to sort on" in str(exc):
                logger.warning(
                    f"Sort field not found in mapping, retrying without sort: {exc}"
                )
                # Retry without sorting
                try:
                    s_no_sort = _search(
                        conn, self.database_model_cls, q, fields, (), offset, limit
                    )
                    result = _result_set(
                        s_no_sort.execute(), self.database_model_cls, offset, limit
                    )
                # Any client error on the retry becomes DatabaseError; logged.
                except Exception as retry_exc:
                    logger.exception("repository.elasticsearch.filter_retry_failed")
                    raise DatabaseError(
                        f"Database error during filtering: {retry_exc!s}",
                        original_exception=retry_exc,
                    ) from retry_exc
            else:
                logger.exception("repository.elasticsearch.filter_failed")
                raise DatabaseError(
                    f"Database error during filtering: {exc!s}",
                    original_exception=exc,
                ) from exc

        return result

    @override
    def insert(self, session: SessionProtocol, model: _Any) -> _Any:
        """Create a new database model object from the entity"""
        conn = self.provider.get_connection()

        try:
            model.save(
                refresh=True,
                index=self.database_model_cls._index._name,
                using=conn,
            )
        # Any client error on save becomes DatabaseError; logged.
        except Exception as exc:
            logger.exception("repository.elasticsearch.create_failed")
            raise DatabaseError(
                f"Database error during creation: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def update(
        self,
        session: SessionProtocol,
        model: _Any,
        *,
        expected_version: int | None = None,
    ) -> _Any:
        """Update a database model object in the data store and return it.

        When ``expected_version`` is set, uses ES native ``if_seq_no`` /
        ``if_primary_term`` for atomic optimistic concurrency control.
        """
        conn = self.provider.get_connection()

        identifier = model.meta.id

        # Fetch the record to verify existence and capture seq_no/primary_term
        try:
            existing = self.database_model_cls.get(
                id=identifier, using=conn, index=self.database_model_cls._index._name
            )
        except NotFoundError as exc:
            logger.exception("repository.elasticsearch.record_not_found")
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            ) from exc

        # ``Document.get`` returns ``None`` (rather than raising) when
        # Elasticsearch responds without ``found``. Treat it the same as a
        # missing record so the OCC guard below never dereferences ``None``.
        if existing is None:
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        if expected_version is not None:
            # Fast-fail with a clear error message including version numbers.
            # The ES native if_seq_no/if_primary_term guard below is the true
            # atomic check, but its 409 response lacks version details.
            # Note: _version is remapped to entity_version in ES to avoid
            # conflict with ES's internal _version metadata field.
            stored_version = getattr(existing, "entity_version", None)
            if stored_version != expected_version:
                raise ExpectedVersionError(
                    f"Wrong expected version: {expected_version} "
                    f"(Aggregate: {self.entity_cls.__name__}({identifier}), "
                    f"Version: {stored_version})"
                )

        try:
            save_kwargs: dict[str, _Any] = {
                "refresh": True,
                "index": self.database_model_cls._index._name,
                "using": conn,
            }
            # Use ES native OCC: if another write sneaked in between our
            # GET and this SAVE, ES will reject it with a 409 Conflict.
            if expected_version is not None:
                save_kwargs["if_seq_no"] = existing.meta.seq_no
                save_kwargs["if_primary_term"] = existing.meta.primary_term

            model.save(**save_kwargs)
        except ConflictError as exc:
            # ES rejected the write because seq_no/primary_term changed
            raise ExpectedVersionError(
                f"Wrong expected version: {expected_version} "
                f"(Aggregate: {self.entity_cls.__name__}({identifier}))"
            ) from exc
        except Exception as exc:  # any other client error becomes DatabaseError; logged
            logger.exception("repository.elasticsearch.update_failed")
            raise DatabaseError(
                f"Database error during update: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def update_all(
        self, session: SessionProtocol, criteria: Q, values: TypingMapping[str, _Any]
    ) -> int:
        """Updates object directly in the data store and returns update count"""
        conn = self.provider.get_connection()

        # Build the filters from the criteria
        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        if not values:
            return 0

        # Build the update script
        script_lines = []
        params = {}
        for attribute_name, field_value in values.items():
            field_name = _document_field(attribute_name)
            param_name = f"new_{field_name}"
            script_lines.append(f"ctx._source.{field_name} = params.{param_name}")
            params[param_name] = field_value

        script = "; ".join(script_lines)

        try:
            # Use update_by_query API
            response = conn.update_by_query(
                index=self.database_model_cls._index._name,
                body={
                    "query": q.to_dict() if q else {"match_all": {}},
                    "script": {"source": script, "params": params},
                },
                refresh=True,
            )

            updated: int = response.get("updated", 0)
            return updated
        except Exception as exc:  # any client error becomes DatabaseError; logged
            logger.exception("repository.elasticsearch.update_all_failed")
            raise DatabaseError(
                f"Database error during update_all: {exc!s}", original_exception=exc
            ) from exc

    @override
    def delete(self, session: SessionProtocol, model: _Any) -> _Any:
        """Delete a Record from the Repository"""
        conn = self.provider.get_connection()

        try:
            model.delete(
                index=self.database_model_cls._index._name,
                using=conn,
                refresh=True,
            )
        except NotFoundError as exc:
            logger.exception("repository.elasticsearch.record_not_found")
            id_field_obj = id_field(self.entity_cls)
            assert id_field_obj is not None
            assert id_field_obj.attribute_name is not None
            identifier = getattr(model, id_field_obj.attribute_name)
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            ) from exc
        except Exception as exc:  # any other client error becomes DatabaseError; logged
            logger.exception("repository.elasticsearch.delete_failed")
            raise DatabaseError(
                f"Database error during deletion: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def count(self, session: SessionProtocol, criteria: Q) -> int:
        """Count documents matching ``criteria`` via the ``_count`` API.

        Errors propagate as-is, consistent with the SQLAlchemy and Memory
        ``count`` implementations (which do not wrap them).
        """
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)
        count: int = s.count()
        return count

    @override
    def delete_top(
        self,
        session: SessionProtocol,
        criteria: Q,
        limit: int,
        order_by: str | None = None,
    ) -> int:
        """Bounded delete via ``delete_by_query`` with ``max_docs``."""
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)
        if order_by:
            s = s.sort(order_by)
        # ``max_docs`` caps how many documents the delete-by-query removes.
        s = s.params(max_docs=limit)

        try:
            response = s.delete()

            # ``Search.delete`` does not refresh the index; do it explicitly so
            # the deletion is visible to the next batch.
            index = Index(name=self.entity_cls.meta_.schema_name, using=conn)
            index.refresh()
        except Exception as exc:  # any client error becomes DatabaseError; logged
            logger.exception("repository.elasticsearch.delete_top_failed")
            raise DatabaseError(
                f"Database error during delete_top: {exc!s}", original_exception=exc
            ) from exc

        deleted: int = response.deleted
        return deleted

    @override
    def delete_all(self, session: SessionProtocol, criteria: Q | None = None) -> int:
        """Delete all records matching criteria from the Repository"""
        conn = self.provider.get_connection()

        # Build the filters from the criteria
        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)

        # Return the results
        try:
            response = s.delete()

            # `Search.delete` does not refresh index, so we have to manually refresh
            index = Index(name=self.entity_cls.meta_.schema_name, using=conn)
            index.refresh()
        except Exception as exc:  # any client error becomes DatabaseError; logged
            logger.exception("repository.elasticsearch.delete_all_failed")
            raise DatabaseError(
                f"Database error during delete_all: {exc!s}", original_exception=exc
            ) from exc

        deleted: int = response.deleted
        return deleted

    @override
    def has_table(self) -> bool:
        """Check if the index exists in Elasticsearch.

        Returns True if the index exists, False otherwise.
        """
        conn = self.provider.get_connection()
        # The v8 client returns a ``HeadApiResponse`` (truthy/falsy) rather than
        # a plain ``bool``, so coerce to ``bool`` to honor the return contract.
        return bool(conn.indices.exists(index=self.database_model_cls._index._name))


_DEFAULT_ES_PORT = 9200


def _index_model(model_cls: type[DatabaseModelPort]) -> type[ElasticsearchModel]:
    """`model_cls` typed as the `ElasticsearchModel` subclass it is.

    `ESDatabase.model_for` builds every model it returns from
    `ElasticsearchModel`, so the narrowing holds for each element the provider
    owns.
    """
    return typing.cast("type[ElasticsearchModel]", model_cls)


def _normalize_host(host: str, scheme: str) -> str:
    """Return ``host`` as a URL the client accepts.

    A host without ``://`` gets ``scheme`` and, when it has no port, port 9200.
    An ``http://`` URL without a port also gets 9200, whatever the case of its
    scheme. A URL with any other scheme is returned unchanged: the client gives
    an ``https://`` URL without a port port 443. A port that is present is kept
    as written, even one that is not a number, so the client rejects it.
    """
    if "://" in host and not host.lower().startswith("http://"):
        return host
    if "://" not in host:
        host = f"{scheme}://{host}"
    prefix, _, rest = host.partition("://")
    netloc, slash, path = rest.partition("/")
    # A colon in credentials (``user:pass@``) or in an IPv6 literal
    # (``[::1]``) is not a port separator.
    host_part = netloc.rpartition("@")[2]
    if host_part.startswith("["):
        has_port = "]:" in host_part
    else:
        has_port = ":" in host_part
    if not has_port:
        netloc = f"{netloc}:{_DEFAULT_ES_PORT}"
    return f"{prefix}://{netloc}{slash}{path}"


class ESDatabase(BaseDatabase, DatabasePort):
    database_type = "elasticsearch"

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """Elasticsearch supports document storage, schema management and bounded deletes, but no transactions."""
        return DatabaseCapabilities.DOCUMENT_STORE | DatabaseCapabilities.BOUNDED_DELETE

    def __init__(
        self, name: str, domain: "Domain", config: TypingMapping[str, _Any]
    ) -> None:
        """Initialize Provider with Connection/Adapter details"""

        super().__init__(name, domain, config)

        # Use database_uri as is if it's a json, otherwise convert it to json
        database_uri = config["database_uri"]
        if isinstance(database_uri, str):
            database_uri = json.loads(database_uri)

        # A temporary cache of already constructed model classes
        self._database_model_classes: dict[str, type[_Any]] = {}

        # Create a persistent Elasticsearch client. The v8 client requires each
        # host to be a full ``scheme://host:port`` URL and no longer accepts a
        # ``use_ssl`` flag. To keep pre-v8 configuration working, string hosts
        # are normalized here, using ``USE_SSL`` to pick the scheme and 9200 as
        # the port (so ``localhost``, ``localhost:9200`` and ``http://es`` all
        # connect, and ``USE_SSL`` keeps its meaning).
        use_ssl = self.config.get("USE_SSL", False)
        scheme = "https" if use_ssl else "http"
        hosts = [
            _normalize_host(host, scheme) if isinstance(host, str) else host
            for host in database_uri["hosts"]
        ]
        # The v8 client validates host URLs eagerly (scheme + host + port), so a
        # malformed host raises here rather than at first use. Surface it as a
        # ConfigurationError so misconfiguration is reported like any other bad
        # provider config. The client's own message is left out, because for a
        # URL it cannot parse it repeats the URL, credentials included. The
        # exception chain is dropped for the same reason, since a logged
        # traceback would print the client's message.
        try:
            self._client = Elasticsearch(
                hosts,
                verify_certs=self.config.get("VERIFY_CERTS", False),
            )
        except ValueError:
            raise ConfigurationError(
                "Invalid Elasticsearch connection configuration: each host must "
                "be a URL with a scheme, a host name and a numeric port"
            ) from None

    def namespaced_schema_name(self, schema_name: str) -> str:
        # Prepend Namespace prefix if one has been provided
        if self.config.get("NAMESPACE_PREFIX"):
            # Use custom separator if provided
            separator = "_"
            if self.config.get("NAMESPACE_SEPARATOR"):
                separator = self.config["NAMESPACE_SEPARATOR"]

            schema_name = f"{self.config['NAMESPACE_PREFIX']}{separator}{schema_name}"

        return schema_name

    def _compute_keyword_fields(
        self,
        entity_cls: _Any,
        database_model_cls: _Any = None,
        custom_attrs: dict[str, _Any] | None = None,
    ) -> set[str]:
        """Precompute which fields need a .keyword subfield for exact matching.

        With explicit mappings, only fields mapped as ``Text`` (from custom
        @domain.model classes) need the ``.keyword`` suffix.  Auto-generated
        models map strings to ``Keyword``, which supports exact matching
        natively without a subfield.

        Returns a set of field names that should use the .keyword subfield.
        """
        keyword_fields: set[str] = set()

        # When a custom model provides explicit ES field definitions,
        # detect which are Text-type (those need .keyword for exact match)
        if custom_attrs:
            for attr_name, attr_value in custom_attrs.items():
                if isinstance(attr_value, elasticsearch_dsl.Text):
                    keyword_fields.add(attr_name)

        return keyword_fields

    @override
    def get_session(self) -> "ESSession":
        """Establish a new session with the database.

        Typically the session factory should be created once per application. Which is then
        held on to and passed to different transactions.

        In Protean's case, the session scope and the transaction scope match. Which means that a
        new session is created when a transaction needs to be initiated (at the beginning of
        request handling, for example) and terminated (after committing or rolling back) at the end
        of the process. The session will be used as a component in Unit of Work Pattern, to handle
        transactions reliably.

        Sessions are made available to requests as part of a Context Manager.
        """
        return ESSession(self)

    @override
    def new_session(self) -> "ESSession":
        """A new pass-through session. Elasticsearch has no transactions."""
        return ESSession(self)

    @override
    def commit(self, session: SessionProtocol) -> None:
        """Do nothing: every Elasticsearch write is final when it returns."""

    @override
    def rollback(self, session: SessionProtocol) -> None:
        """Do nothing: Elasticsearch cannot undo a write."""

    @override
    def get_connection(self) -> Elasticsearch:
        """Get the connection object for the repository"""
        return self._client

    @override
    def ping(self) -> bool:
        """Whether the Elasticsearch cluster answers a ping."""
        return bool(self._client.ping())

    @override
    def health(self) -> DatabaseHealth:
        """A health record without a pool: the client reports no pool counters."""
        return DatabaseHealth(pool=None)

    @override
    def dao_for(self, entity_cls: _Any, model_cls: _Any) -> "ElasticsearchDAO":
        """Return a DAO object configured with a live connection"""
        return ElasticsearchDAO(self, entity_cls, model_cls)

    @override
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[BaseDatabaseModel] | None = None,
    ) -> type[DatabaseModelPort]:
        """The Elasticsearch model for `entity_cls`, decorating `model_cls` when given."""
        if model_cls is None:
            return self._build_model(entity_cls)
        return self._decorate_model(entity_cls, model_cls)

    def _decorate_model(
        self, entity_cls: _Any, database_model_cls: type[_Any]
    ) -> type[_Any]:
        schema_name = self.namespaced_schema_name(
            database_model_cls.derive_schema_name()
        )
        cache_key = _fully_qualified_name(entity_cls)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        # If `database_model_cls` is already subclassed from ElasticsearchModel,
        #   this method call is a no-op
        if issubclass(database_model_cls, ElasticsearchModel):
            return database_model_cls
        else:
            custom_attrs = {
                key: value
                for (key, value) in vars(database_model_cls).items()
                if key not in ["Meta", "__module__", "__doc__", "__weakref__"]
            }

            # Construct Inner Index class with options
            options = _custom_index_options(
                database_model_cls, schema_name, self.config
            )

            # Set options into `Index` inner class for ElasticsearchModel
            index_cls = type("Index", (object,), options)

            # Add the Index class to the custom attributes
            custom_attrs.update({"Index": index_cls})

            # Snapshot custom attrs before type() — the ES DSL Document
            # metaclass mutates the dict, removing field entries.
            custom_attrs_snapshot = dict(custom_attrs)

            # ``type()`` produces an ``ElasticsearchModel`` subclass, but the
            # type checker only sees a bare ``type``; narrow it so the ES
            # ``_index`` / ``_keyword_fields`` attributes resolve below.
            decorated_database_database_model_cls = typing.cast(
                "type[ElasticsearchModel]",
                type(
                    database_model_cls.__name__,
                    (ElasticsearchModel, database_model_cls),
                    custom_attrs,
                ),
            )

            decorated_database_database_model_cls._index.mapping(
                _custom_model_mapping(entity_cls, custom_attrs_snapshot)
            )

            # Precompute and cache field type information for efficient lookup operations
            keyword_fields = self._compute_keyword_fields(
                entity_cls, custom_attrs=custom_attrs_snapshot
            )
            decorated_database_database_model_cls._keyword_fields = keyword_fields

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: _Any) -> type[_Any]:
        """Return a fully-baked Model class for a given Entity class"""
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)
        schema_name = self.namespaced_schema_name(entity_cls.meta_.schema_name)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            meta_ = Options()
            meta_.part_of = entity_cls

            # Construct Inner Index class with options
            options = {}
            options["name"] = schema_name
            if self.config.get("SETTINGS"):
                options["settings"] = self.config["SETTINGS"]

            index_cls = type("Index", (object,), options)

            attrs = {"meta_": meta_, "Index": index_cls}

            # ``type()`` produces an ``ElasticsearchModel`` subclass, but the
            # type checker only sees a bare ``type``; narrow it so the ES
            # ``_index`` / ``_keyword_fields`` attributes resolve below.
            database_model_cls = typing.cast(
                "type[ElasticsearchModel]",
                type(entity_cls.__name__ + "Model", (ElasticsearchModel,), attrs),
            )

            # Build explicit mapping from entity attributes
            m = Mapping()
            entity_attributes = attributes(entity_cls)
            for attr_name, field_obj in entity_attributes.items():
                # Skip _version — it's remapped to entity_version in from_entity()
                # to avoid conflict with ES's internal _version metadata
                if attr_name == "_version":
                    continue
                es_field = _es_field_mapping_for(field_obj)
                if es_field is not None:
                    m.field(attr_name, es_field)

            # Map entity_version if the entity supports versioning
            # (_version is stored as entity_version in ES)
            if hasattr(entity_cls, "_version"):
                m.field("entity_version", ESInteger())

            database_model_cls._index.mapping(m)

            # Precompute and cache field type information for efficient lookup operations
            keyword_fields = self._compute_keyword_fields(entity_cls)
            database_model_cls._keyword_fields = keyword_fields

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = database_model_cls

        # Set Entity Class as a class level attribute for the Model, to be able to reference later.
        return database_model_cls

    @override
    def clear(self) -> None:
        """Delete every document from the provider's indices, keeping the indices."""
        conn = self.get_connection()

        # Get all elements that have been registered with the domain
        elements = {
            **self.domain.registry.aggregates,
            **self.domain.registry.entities,
            **self.domain.registry.projections,
        }

        for element_record in elements.values():
            cls = element_record.cls
            # Skip elements this provider does not materialize as an index
            # (event-sourced aggregates/entities, cache-backed projections, and
            # elements owned by another provider). See BaseDatabase.owns().
            if not self.owns(cls):
                continue

            repo = self.domain.repository_for(cls)
            database_model_cls = _index_model(repo._database_model)
            if conn.indices.exists(index=database_model_cls._index._name):
                # Delete all documents from the index using delete_by_query with match_all
                # This clears the data but keeps the index structure
                conn.delete_by_query(
                    refresh=True,
                    index=database_model_cls._index._name,
                    body={"query": {"match_all": {}}},
                )

        # Discard any active Unit of Work
        if current_uow and current_uow.in_progress:
            current_uow.rollback()

    @override
    def close(self) -> None:
        """Close the provider and clean up resources.

        Closes the Elasticsearch client and its underlying connection pool
        to free up network resources and prevent connection leaks.
        """
        if hasattr(self, "_client") and self._client:
            self._client.close()

    @override
    def create_schema(self) -> None:
        """Create each missing index, with its mapping."""
        conn = self.get_connection()

        # Loop through self.domain.registry._elements and extract the classes under
        #   the keys 'AGGREGATE', 'ENTITY', and 'PROJECTION'
        #   We don't use properties because we want to access even the internal elements
        elements = {}

        for element_type in ["AGGREGATE", "ENTITY", "PROJECTION"]:
            if element_type in self.domain.registry._elements:
                elements.update(self.domain.registry._elements[element_type])

        for element_record in elements.values():
            cls = element_record.cls
            # Skip elements this provider does not materialize as an index
            # (event-sourced aggregates/entities, cache-backed projections, and
            # elements owned by another provider). See BaseDatabase.owns().
            if not self.owns(cls):
                continue

            database_model_cls = _index_model(
                current_domain.repository_for(cls)._database_model
            )
            if not database_model_cls._index.exists(using=conn):
                # We use database_model_cls here to ensure the index is created along with mappings
                database_model_cls.init(using=conn)

    @override
    def drop_schema(self) -> None:
        """Delete the index of every element this provider owns."""
        conn = self.get_connection()

        elements = {
            **self.domain.registry.aggregates,
            **self.domain.registry.entities,
            **self.domain.registry.projections,
        }
        for element_record in elements.values():
            cls = element_record.cls
            # Skip elements this provider does not materialize as an index
            # (event-sourced aggregates/entities, cache-backed projections, and
            # elements owned by another provider). See BaseDatabase.owns().
            if not self.owns(cls):
                continue

            database_model_cls = _index_model(
                self.domain.repository_for(cls)._database_model
            )
            if database_model_cls._index.exists(using=conn):
                conn.indices.delete(index=database_model_cls._index._name)


class DefaultLookup(LookupPort):
    """Base class with default implementation of expression construction"""

    def __init__(
        self,
        source: _Any,
        target: _Any,
        *,
        database_model_cls: type[DatabaseModelPort] | None = None,
    ) -> None:
        self.source, self.target = source, target
        self.database_model_cls = database_model_cls

    def as_expression(self) -> _Any:
        """The Elasticsearch query for this comparison. Each lookup implements
        it."""
        raise NotImplementedError

    def process_source(self) -> _Any:
        """Return the field name the query compares."""
        return self.source

    def process_target(self) -> _Any:
        """Return target with transformations, if any.

        Column-to-column comparisons via :class:`~protean.utils.query.F` would
        require a Painless ``script`` query on Elasticsearch. That path is not
        implemented, so an ``F`` target fails loudly rather than diverging
        silently from the other adapters.
        """
        if isinstance(self.target, F):
            raise NotImplementedError(
                f"Column-to-column comparison via F({self.target.name!r}) is not "
                "supported on the Elasticsearch adapter. This lookup needs a "
                "Painless script query, which is not implemented. Use a backend "
                "that supports column-to-column comparison (the in-memory or "
                "SQLAlchemy adapter), or express the predicate without F()."
            )
        if isinstance(self.target, UUID):
            self.target = str(self.target)

        return self.target

    def should_use_keyword_field(self, field_name: str) -> bool:
        """Determine if a field should use the .keyword subfield for exact matching.

        Uses precomputed field type information from the database model class for efficiency.
        """
        # The ES model class carries the precomputed ``_keyword_fields`` set.
        keyword_fields = getattr(self.database_model_cls, "_keyword_fields", None)
        if keyword_fields is not None:
            return field_name in keyword_fields

        # Fallback: with explicit Keyword mappings, .keyword subfield is not needed
        # (only Text fields from custom models need .keyword)
        return False


@ESDatabase.register_lookup
class Exact(DefaultLookup):
    """Exact Match Query"""

    lookup_name = "exact"

    @override
    def as_expression(self) -> _Any:
        # For exact matching on text fields, we need to use the .keyword subfield
        # which is automatically created by Elasticsearch for text fields
        field_name = self.process_source()

        # Use cached field type information to determine if .keyword suffix is needed
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            field_name = f"{field_name}.keyword"

        return query.Q("term", **{field_name: self.process_target()})


@ESDatabase.register_lookup
class IExact(DefaultLookup):
    """Case-insensitive Exact Match Query"""

    lookup_name = "iexact"

    @override
    def as_expression(self) -> _Any:
        field_name = self.process_source()
        target_value = self.process_target()

        # Use case_insensitive flag on term query (works on Keyword fields)
        return query.Q(
            "term",
            **{field_name: {"value": target_value, "case_insensitive": True}},
        )


@ESDatabase.register_lookup
class In(DefaultLookup):
    lookup_name = "in"

    @override
    def process_target(self) -> _Any:
        """Ensure target is a list or tuple"""
        assert isinstance(self.target, (list, tuple))
        return super().process_target()

    @override
    def as_expression(self) -> _Any:
        # For exact matching in lists, we need to use the .keyword subfield
        field_name = self.process_source()

        # Use cached field type information to determine if .keyword suffix is needed
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            field_name = f"{field_name}.keyword"

        return query.Q("terms", **{field_name: self.process_target()})


@ESDatabase.register_lookup
class Any(In):
    """Array membership lookup.

    Matches documents where the (multivalued) field contains any of the given
    values. Elasticsearch fields are natively multivalued, so this is the same
    ``terms`` query as :class:`In`; the only difference is that ``any`` also
    accepts a scalar target, normalised here to a single-element list.
    """

    lookup_name = "any"

    @override
    def process_target(self) -> _Any:
        if not isinstance(self.target, (list, tuple)):
            # Apply the base lookup's per-value handling to the scalar (reject
            # ``F``, stringify ``UUID``) before wrapping it for the terms query,
            # bypassing ``In``'s list/tuple assertion. ``self`` is provably a
            # ``DefaultLookup`` (MRO: Any -> In -> DefaultLookup); pyright cannot
            # verify ``Self`` here because this class shadows ``typing.Any``.
            self.target = [
                DefaultLookup.process_target(self)  # pyright: ignore[reportArgumentType]
            ]
            return self.target
        return super().process_target()


@ESDatabase.register_lookup
class Overlap(Any):
    """Array overlap lookup.

    Matches documents whose field shares at least one element with the given
    list. On Elasticsearch this is identical to :class:`Any` (a ``terms``
    query) because fields are natively multivalued.
    """

    lookup_name = "overlap"


@ESDatabase.register_lookup
class GreaterThan(DefaultLookup):
    lookup_name = "gt"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "range", **{self.process_source(): {"gt": self.process_target()}}
        )


@ESDatabase.register_lookup
class GreaterThanOrEqual(DefaultLookup):
    lookup_name = "gte"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "range", **{self.process_source(): {"gte": self.process_target()}}
        )


@ESDatabase.register_lookup
class LessThan(DefaultLookup):
    lookup_name = "lt"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "range", **{self.process_source(): {"lt": self.process_target()}}
        )


@ESDatabase.register_lookup
class LessThanOrEqual(DefaultLookup):
    lookup_name = "lte"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "range", **{self.process_source(): {"lte": self.process_target()}}
        )


@ESDatabase.register_lookup
class Contains(DefaultLookup):
    """Case-sensitive Contains Query"""

    lookup_name = "contains"

    @override
    def as_expression(self) -> _Any:
        # Wildcard queries work on keyword fields for exact case-sensitive matching
        field_name = self.process_source()

        # Use cached field type information to determine if .keyword suffix is needed
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            field_name = f"{field_name}.keyword"

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"*{self.process_target()}*"}},
        )


@ESDatabase.register_lookup
class IContains(DefaultLookup):
    """Case insensitive Contains Query"""

    lookup_name = "icontains"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "wildcard",
            **{
                self.process_source(): {
                    "value": f"*{self.process_target()}*",
                    "case_insensitive": True,
                }
            },
        )


@ESDatabase.register_lookup
class Startswith(DefaultLookup):
    lookup_name = "startswith"

    @override
    def as_expression(self) -> _Any:
        # Wildcard queries work on keyword fields
        field_name = self.process_source()

        # Use cached field type information to determine if .keyword suffix is needed
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            field_name = f"{field_name}.keyword"

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"{self.process_target()}*"}},
        )


@ESDatabase.register_lookup
class Endswith(DefaultLookup):
    lookup_name = "endswith"

    @override
    def as_expression(self) -> _Any:
        # Wildcard queries work on keyword fields
        field_name = self.process_source()

        # Use cached field type information to determine if .keyword suffix is needed
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            field_name = f"{field_name}.keyword"

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"*{self.process_target()}"}},
        )


@ESDatabase.register_lookup
class IsNull(DefaultLookup):
    """IS NULL / IS NOT NULL Query.

    Translates to Elasticsearch's ``exists`` query: ``Q(field__isnull=False)``
    matches documents where ``field`` is present, and ``Q(field__isnull=True)``
    matches the negation.
    """

    lookup_name = "isnull"

    @override
    def as_expression(self) -> _Any:
        exists = query.Q("exists", field=self.process_source())
        return ~exists if self.target else exists


def register() -> None:
    """Register Elasticsearch provider with Protean if elasticsearch is available."""
    try:
        import elasticsearch  # noqa: F401, PLC0415

        databases.register(
            "elasticsearch",
            "protean.adapters.database.elasticsearch.ESDatabase",
        )
        logger.debug("Elasticsearch provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"Elasticsearch provider not registered: "
            f"elasticsearch package not available ({e})"
        )


_PORT_CHECK: type[DatabasePort] = ESDatabase
_MODEL_PORT_CHECK: type[DatabaseModelPort] = ElasticsearchModel
_DAO_PORT_CHECK: type[DAOPort] = ElasticsearchDAO
