"""Index declarations, tested with no adapter.

The DDL rendering tests are in ``tests/adapters``.
"""

import pytest

from protean import Aggregate, DatabaseModel, Entity, Index, Projection, Q
from protean.core.index import RENDERED_INDEX_DIALECTS, RawIndex
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field


class TestIndexAPI:
    def test_index_requires_at_least_one_field(self):
        with pytest.raises(ValueError):
            Index()

    def test_index_stores_fields_and_options(self):
        idx = Index("status", "priority", desc=("priority",), unique=True)
        assert idx.fields == ("status", "priority")
        assert idx.desc == ("priority",)
        assert idx.unique is True
        assert idx.where is None
        assert idx.include == ()

    def test_index_is_frozen(self):
        idx = Index("status")
        with pytest.raises(Exception):
            idx.unique = True  # frozen dataclass

    def test_index_accepts_where_predicate(self):
        q = Q(status__in=["pending", "failed"])
        idx = Index("status", where=q)
        assert idx.where is q

    def test_resolved_name_uses_explicit_name(self):
        assert Index("status", name="ix_custom").resolved_name("job") == "ix_custom"

    def test_resolved_name_derives_for_plain_index(self):
        assert (
            Index("status", "priority").resolved_name("job") == "ix_job_status_priority"
        )

    def test_resolved_name_derives_for_unique_index(self):
        assert Index("sku", unique=True).resolved_name("job") == "uq_job_sku"

    def test_from_sql_returns_raw_index(self):
        raw = Index.from_sql("postgresql", "CREATE INDEX x ON t USING gin (data)")
        assert isinstance(raw, RawIndex)
        assert raw.dialect == "postgresql"
        assert "gin" in raw.ddl


RAW = Index.from_sql("postgresql", "CREATE INDEX ix ON order (name)")
RAW_TAGS = Index.from_sql(
    "postgresql", "CREATE INDEX ix_tags ON orders USING gin (tags)"
)


class JobWithIndexes(
    Aggregate,
    indexes=[Index("status", "priority"), Index("message_id", unique=True)],
):
    status: str | None = field(max_length=32, default=None)
    priority: int | None = None
    message_id: str | None = field(max_length=64, default=None)


class Plain(Aggregate):
    name: str | None = field(max_length=32, default=None)


class OrderWithName(Aggregate):
    name: str | None = field(max_length=32, default=None)


class ItemWithUniqueSku(
    Entity, part_of=OrderWithName, indexes=[Index("sku", unique=True)]
):
    sku: str | None = field(max_length=64, default=None)


class OrderViewWithIndexes(
    Projection,
    indexes=[Index("status"), Index("ref", unique=True)],
):
    id: str = auto(identifier=True)
    status: str | None = field(max_length=32, default=None)
    ref: str | None = field(max_length=64, default=None)


class BadView(Projection, indexes=[Index("ghost")]):
    id: str = auto(identifier=True)
    status: str | None = field(max_length=32, default=None)


class JobWithUnknownField(Aggregate, indexes=[Index("nonexistent")]):
    status: str | None = field(max_length=32, default=None)


class JobWithUnknownDescField(Aggregate, indexes=[Index("status", desc=("priority",))]):
    status: str | None = field(max_length=32, default=None)
    priority: int | None = None


class JobWithUnknownIncludeField(
    Aggregate, indexes=[Index("status", include=("ghost",))]
):
    status: str | None = field(max_length=32, default=None)


class JobWithStringIndex(Aggregate, indexes=["status"]):
    status: str | None = field(max_length=32, default=None)


class JobWithIndexOutsideList(Aggregate, indexes=Index("status")):
    status: str | None = field(max_length=32, default=None)


class JobWithFalseIndexes(Aggregate, indexes=False):
    status: str | None = field(max_length=32, default=None)


class JobWithZeroIndexes(Aggregate, indexes=0):
    status: str | None = field(max_length=32, default=None)


class JobWithEmptyStringIndexes(Aggregate, indexes=""):
    status: str | None = field(max_length=32, default=None)


class JobWithEmptySetIndexes(Aggregate, indexes=set()):
    status: str | None = field(max_length=32, default=None)


class RawIndexInList:
    class Order(Aggregate, indexes=[RAW]):
        name: str | None = field(max_length=32, default=None)


class RawIndexAlone:
    class Order(Aggregate, indexes=RAW):
        name: str | None = field(max_length=32, default=None)


class RawIndexInSet:
    class Order(Aggregate, indexes={RAW}):
        name: str | None = field(max_length=32, default=None)


class Item(Entity, part_of=OrderWithName, indexes=[Index("sku"), RAW]):
    sku: str | None = field(max_length=64, default=None)


class OrderView(Projection, indexes=[RAW]):
    id: str = auto(identifier=True)
    name: str | None = field(max_length=32, default=None)


class OrderWithStatusIndex(Aggregate, indexes=[Index("status")]):
    status: str | None = field(max_length=32, default=None)


class ItemWithSkuIndex(Entity, part_of=OrderWithStatusIndex, indexes=[Index("sku")]):
    sku: str | None = field(max_length=64, default=None)


class OrderViewWithStatusIndex(Projection, indexes=[Index("status")]):
    id: str = auto(identifier=True)
    status: str | None = field(max_length=32, default=None)


class OrderWithTags(Aggregate):
    tags: str | None = field(max_length=32, default=None)


class OrderWithTagsModel(DatabaseModel, part_of=OrderWithTags, indexes=[RAW_TAGS]):
    pass


class Order(Aggregate):
    status: str | None = field(max_length=32, default=None)


class OrderModelWithoutIndexes(DatabaseModel, part_of=Order):
    pass


class OrderModel(DatabaseModel, part_of=Order, indexes=[Index("status")]):
    pass


class OrderModelWithRawIndexOutsideList(
    DatabaseModel,
    part_of=Order,
    indexes=Index.from_sql("sqlite", "CREATE INDEX x ON order (status)"),
):
    pass


class OrderModelWithFalseIndexes(DatabaseModel, part_of=Order, indexes=False):
    pass


class OrderModelWithZeroIndexes(DatabaseModel, part_of=Order, indexes=0):
    pass


class OrderModelWithEmptyStringIndexes(DatabaseModel, part_of=Order, indexes=""):
    pass


class OrderModelWithEmptySetIndexes(DatabaseModel, part_of=Order, indexes=set()):
    pass


class OrderModelWithIndexesNone(DatabaseModel, part_of=Order, indexes=None):
    pass


class Job(Aggregate):
    status: str | None = field(max_length=32, default=None)


class TestIndexDecoratorOption:
    def test_indexes_stored_on_meta(self, test_domain):
        test_domain.register(JobWithIndexes)

        test_domain.init(traverse=False)

        assert len(JobWithIndexes.meta_.indexes) == 2
        assert JobWithIndexes.meta_.indexes[0].fields == ("status", "priority")
        assert JobWithIndexes.meta_.indexes[1].unique is True

    def test_default_is_empty(self, test_domain):
        test_domain.register(Plain)

        test_domain.init(traverse=False)
        assert Plain.meta_.indexes == ()

    def test_indexes_supported_on_entities(self, test_domain):
        test_domain.register(OrderWithName)
        test_domain.register(ItemWithUniqueSku)

        test_domain.init(traverse=False)
        assert len(ItemWithUniqueSku.meta_.indexes) == 1

    def test_indexes_supported_on_projections(self, test_domain):
        test_domain.register(OrderViewWithIndexes)

        test_domain.init(traverse=False)
        assert len(OrderViewWithIndexes.meta_.indexes) == 2

    def test_projection_index_validates_fields(self, test_domain):
        test_domain.register(BadView)

        with pytest.raises(IncorrectUsageError, match="`ghost` is not a field"):
            test_domain.init(traverse=False)


class TestIndexValidation:
    """``Domain.init()`` validates index declarations through ``DomainValidator``.

    The validation runs after reference resolution.
    """

    def test_unknown_field_rejected(self, test_domain):
        test_domain.register(JobWithUnknownField)

        with pytest.raises(IncorrectUsageError, match="`nonexistent` is not a field"):
            test_domain.init(traverse=False)

    def test_desc_must_be_subset_of_fields(self, test_domain):
        test_domain.register(JobWithUnknownDescField)

        with pytest.raises(IncorrectUsageError, match="desc"):
            test_domain.init(traverse=False)

    def test_unknown_include_field_rejected(self, test_domain):
        test_domain.register(JobWithUnknownIncludeField)

        with pytest.raises(
            IncorrectUsageError, match="is not a field on `JobWithUnknownIncludeField`"
        ):
            test_domain.init(traverse=False)

    def test_non_index_entry_rejected(self, test_domain):
        test_domain.register(JobWithStringIndex)

        with pytest.raises(IncorrectUsageError, match="Index"):
            test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        "job_cls",
        [
            JobWithIndexOutsideList,
            JobWithFalseIndexes,
            JobWithZeroIndexes,
            JobWithEmptyStringIndexes,
            JobWithEmptySetIndexes,
        ],
    )
    def test_indexes_must_be_a_list(self, test_domain, job_cls):
        test_domain.register(job_cls)

        with pytest.raises(IncorrectUsageError, match="must be a list"):
            test_domain.init(traverse=False)


class TestRawIndexOnDomainElementRefused:
    """A raw SQL index on an aggregate, entity or projection raises at registration."""

    def _assert_names_the_database_model(self, exc, element_name):
        message = str(exc.value)
        assert f"`indexes` on '{element_name}'" in message
        assert (
            f"`indexes` on `class <Model>(DatabaseModel, part_of={element_name})`"
            in (message)
        )

    def test_aggregate(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(RawIndexInList.Order)

        self._assert_names_the_database_model(exc, "Order")

    def test_entity(self, test_domain):
        test_domain.register(OrderWithName)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Item)

        self._assert_names_the_database_model(exc, "Item")

    def test_projection(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderView)

        self._assert_names_the_database_model(exc, "OrderView")

    def test_register(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(RawIndexInList.Order)

        self._assert_names_the_database_model(exc, "Order")

    @pytest.mark.parametrize("order_cls", [RawIndexAlone.Order, RawIndexInSet.Order])
    def test_a_raw_index_outside_a_list(self, test_domain, order_cls):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(order_cls)

        self._assert_names_the_database_model(exc, "Order")

    def test_portable_indexes_pass_init_on_every_element(self, test_domain):
        test_domain.register(OrderWithStatusIndex)
        test_domain.register(ItemWithSkuIndex)
        test_domain.register(OrderViewWithStatusIndex)

        test_domain.init(traverse=False)

        assert [index.fields for index in OrderWithStatusIndex.meta_.indexes] == [
            ("status",)
        ]
        assert [index.fields for index in ItemWithSkuIndex.meta_.indexes] == [("sku",)]
        assert [index.fields for index in OrderViewWithStatusIndex.meta_.indexes] == [
            ("status",)
        ]


class TestDatabaseModelIndexes:
    """A database model's ``indexes`` holds only raw SQL indexes."""

    def test_raw_index_stored_on_model_meta(self, test_domain):
        test_domain.register(OrderWithTags)
        test_domain.register(OrderWithTagsModel)

        assert list(OrderWithTagsModel.meta_.indexes) == [RAW_TAGS]

    def test_default_is_empty(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModelWithoutIndexes)

        assert OrderModelWithoutIndexes.meta_.indexes == ()

    def test_portable_index_refused(self, test_domain):
        test_domain.register(Order)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(OrderModel)

        message = str(exc.value)
        assert "OrderModel" in message
        assert "Declare a portable `Index` in `indexes` on 'Order'." in message

    @pytest.mark.parametrize(
        "model_cls",
        [
            OrderModelWithRawIndexOutsideList,
            OrderModelWithFalseIndexes,
            OrderModelWithZeroIndexes,
            OrderModelWithEmptyStringIndexes,
            OrderModelWithEmptySetIndexes,
        ],
    )
    def test_indexes_must_be_a_list(self, test_domain, model_cls):
        test_domain.register(Order)

        with pytest.raises(IncorrectUsageError, match="must be a list"):
            test_domain.register(model_cls)

    def test_indexes_of_none_means_no_index(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderModelWithIndexesNone)

        test_domain.init(traverse=False)

        assert OrderModelWithIndexesNone.meta_.indexes is None


class TestRawIndexDialectValidation:
    """Registering a database model rejects a ``RawIndex`` dialect the framework cannot render.

    Such a name (a typo, or a dialect with no provider) would be dropped silently
    at every call site.
    """

    def _register(self, test_domain, raw):
        test_domain.register(Job)

        class JobModel(DatabaseModel, part_of=Job, indexes=[raw]):
            pass

        test_domain.register(JobModel)

        return JobModel

    def test_misspelt_dialect_rejected(self, test_domain):
        raw = Index.from_sql(
            "postgres",  # typo for "postgresql"
            "CREATE INDEX ix_job_gin ON job USING gin (data)",
            name="ix_job_gin",
        )

        with pytest.raises(IncorrectUsageError) as exc:
            self._register(test_domain, raw)

        message = str(exc.value)
        assert "JobModel" in message
        assert "ix_job_gin" in message
        # The whole clause, not a bare "postgres": that substring is already in
        # the allowed "postgresql" the message lists, so a looser assertion
        # would still pass if the message stopped naming the offending value.
        assert "targets unknown dialect 'postgres'." in message

    def test_unknown_dialect_without_a_provider_rejected(self, test_domain):
        raw = Index.from_sql("oracle", "CREATE INDEX ix_job_status ON job (status)")

        with pytest.raises(IncorrectUsageError) as exc:
            self._register(test_domain, raw)

        message = str(exc.value)
        assert "JobModel" in message
        assert "targets unknown dialect 'oracle'." in message
        # With no explicit name, the DDL identifies the index.
        assert "CREATE INDEX ix_job_status ON job (status)" in message

    @pytest.mark.parametrize(
        "dialect",
        sorted(RENDERED_INDEX_DIALECTS),
        # Explicit, non-colliding ids: a bare dialect name as a parametrize id
        # becomes a test keyword, which the suite's db-gate would read as a
        # marker and skip the case (see tests/conftest.py).
        ids=[f"known_{d}" for d in sorted(RENDERED_INDEX_DIALECTS)],
    )
    def test_known_dialect_survives_on_meta(self, test_domain, dialect):
        model_cls = self._register(
            test_domain, Index.from_sql(dialect, "CREATE INDEX x ON job (status)")
        )
        test_domain.init(traverse=False)

        raw = model_cls.meta_.indexes[0]
        assert isinstance(raw, RawIndex)
        assert raw.dialect == dialect

    @pytest.mark.parametrize("dialect", ["PostgreSQL", " postgresql", "postgresql "])
    def test_dialect_matched_by_exact_string(self, test_domain, dialect):
        # Every consumer matches the dialect by exact string, so a name that
        # differs only in case or whitespace renders nothing. Validation rejects
        # it for the same reason it rejects a typo.
        with pytest.raises(IncorrectUsageError) as exc:
            self._register(
                test_domain, Index.from_sql(dialect, "CREATE INDEX x ON job (status)")
            )

        assert f"targets unknown dialect '{dialect}'." in str(exc.value)


class TestRawIndexDialectAgainstDatabaseType:
    """A raw index names a dialect that the model's ``database_type`` applies."""

    def _register(self, test_domain, database_type, dialect):
        test_domain.register(Job)

        class JobModel(
            DatabaseModel,
            part_of=Job,
            database_type=database_type,
            indexes=[Index.from_sql(dialect, "CREATE INDEX x ON job (status)")],
        ):
            pass

        test_domain.register(JobModel)

        return JobModel

    @pytest.mark.parametrize(
        "database_type, dialect",
        [
            ("postgresql", "sqlite"),
            ("sqlite", "postgresql"),
            ("mysql", "mssql"),
            ("mssql", "mysql"),
            ("memory", "postgresql"),
            ("elasticsearch", "postgresql"),
        ],
    )
    def test_a_dialect_the_database_type_never_applies_is_refused(
        self, test_domain, database_type, dialect
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            self._register(test_domain, database_type, dialect)

        assert (
            f"targets dialect '{dialect}', which a '{database_type}' database "
            f"never applies." in str(exc.value)
        )

    @pytest.mark.parametrize(
        "database_type, dialect",
        [
            ("postgresql", "postgresql"),
            ("sqlite", "sqlite"),
            ("mysql", "mysql"),
            ("mysql", "mariadb"),
            ("mssql", "mssql"),
            (None, "sqlite"),
            ("plugin_database", "postgresql"),
        ],
    )
    def test_a_dialect_the_database_type_applies_is_kept(
        self, test_domain, database_type, dialect
    ):
        model_cls = self._register(test_domain, database_type, dialect)

        (raw,) = model_cls.meta_.indexes
        assert raw.dialect == dialect
