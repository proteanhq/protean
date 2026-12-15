"""Column mapping, DDL and dialect handling for the MySQL provider.

Nothing here opens a connection. ``create_engine`` resolves a dialect from the
URI without a server. A provider constructed outside ``domain.init()`` skips the
liveness check. The core suite can then check each column mapping of the
adapter. The ``mysql/`` folder holds the tests that need a live MySQL or
MariaDB server.

Many wrong mappings fail on MySQL without an error, such as a truncated
timestamp, a case-insensitive match, or index DDL compiled for the wrong
database.
"""

import logging

import pytest
import sqlalchemy
from sqlalchemy import Column
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.schema import CreateTable

from protean import Domain, Index, Q
from protean.adapters.database.sqlalchemy import (
    _MARIADB_DEFAULT_COLLATION,
    _MYSQL_DEFAULT_COLLATION,
    _MYSQL_DIALECTS,
    GUID,
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
    UTCDateTime,
    _check_mysql_index_key_widths,
    _database_type_for_dialect,
    _mysql_table_kwargs,
    render_index_ddl,
)
from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.entity import BaseEntity
from protean.core.index import RENDERED_INDEX_DIALECTS
from protean.core.value_object import BaseValueObject
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Dict,
    Float,
    HasMany,
    Integer,
    List,
    String,
    Text,
    ValueObject,
    ValueObjectList,
)
from protean.fields import Decimal as ProteanDecimal
from protean.fields.embedded import ValueObject as VOField
from protean.port.database import DatabaseCapabilities
from protean.utils.globals import _domain_context_stack
from tests.shared import MARIADB_URI, MYSQL_URI, POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


def host_domain(aggregates, indexes=None, identity_type="uuid"):
    """Return a memory-backed domain that owns ``aggregates``.

    Column mapping reads ``identity_type`` off the active domain, so the domain
    sets it explicitly.
    """
    domain = Domain(
        name="MySQL mapping",
        config={
            "identity_type": identity_type,
            "databases": {"default": {"provider": "memory"}},
        },
    )
    for aggregate in aggregates:
        domain.register(aggregate, **({"indexes": indexes} if indexes else {}))
    domain.init(traverse=False)
    return domain


def mysql_provider(domain, uri=MYSQL_URI, **config):
    return MysqlDatabase(
        name="mysql",
        domain=domain,
        config={"provider": "mysql", "database_uri": uri, **config},
    )


def table_for(
    aggregate_cls, uri=MYSQL_URI, indexes=None, identity_type="uuid", **config
):
    domain = host_domain([aggregate_cls], indexes=indexes, identity_type=identity_type)
    try:
        provider = mysql_provider(domain, uri, **config)
        with domain.domain_context():
            return provider.model_for(aggregate_cls).__table__
    finally:
        domain.close()


class Article(BaseAggregate):
    title: String(max_length=50)
    body: Text()
    unbounded: String(max_length=None)
    published_at: DateTime()
    tags: List()
    extra: Dict()
    views: Integer()


class TestDialectNames:
    """SQLAlchemy names the same provider two ways, so both have to be handled."""

    def test_the_dialect_set_covers_both_names(self):
        assert sorted(_MYSQL_DIALECTS) == ["mariadb", "mysql"]

    @pytest.mark.parametrize(
        ("uri", "expected"),
        [(MYSQL_URI, "mysql"), (MARIADB_URI, "mariadb")],
        ids=["mysql-uri", "mariadb-uri"],
    )
    def test_dialect_name_for_each_uri_scheme(self, uri, expected):
        provider = mysql_provider(host_domain([]), uri)

        assert provider._engine.dialect.name == expected


class TestProviderConfiguration:
    def test_capabilities_include_json_and_exclude_array(self):
        capabilities = mysql_provider(host_domain([])).capabilities

        assert DatabaseCapabilities.RELATIONAL in capabilities
        assert DatabaseCapabilities.NATIVE_JSON in capabilities
        assert DatabaseCapabilities.NATIVE_ARRAY not in capabilities

    def test_engine_runs_at_read_committed(self):
        """InnoDB's REPEATABLE READ default breaks the ADR-0027 UoW contract."""
        args = mysql_provider(host_domain([]))._get_database_specific_engine_args()

        assert args["isolation_level"] == "READ COMMITTED"

    def test_connection_charset_is_pinned(self):
        args = mysql_provider(host_domain([]))._get_database_specific_engine_args()

        assert args["connect_args"]["charset"] == "utf8mb4"

    def test_caller_connect_args_cannot_drop_the_charset(self):
        """``_additional_engine_args`` overlays every unrecognised config key on the defaults.

        A caller's own ``connect_args`` would replace the provider's whole dict
        and drop ``charset``. That would bring back the 4-byte-character failure
        that the pin prevents, with no error.
        """
        provider = mysql_provider(
            host_domain([]), connect_args={"read_timeout": 5, "charset": "latin1"}
        )
        connect_args = provider._additional_engine_args()["connect_args"]

        assert connect_args["charset"] == "utf8mb4"
        assert connect_args["read_timeout"] == 5

    def test_collation_is_not_forwarded_to_create_engine(self):
        """``collation`` is a provider setting that the SQLAlchemy engine does not accept.

        ``_additional_engine_args`` forwards every unrecognised ``config`` key to
        ``create_engine``, which rejects an unknown keyword. A provider that adds
        a config key has to exclude it explicitly.
        """
        provider = mysql_provider(host_domain([]), collation="utf8mb4_bin")
        args = provider._additional_engine_args()

        assert "collation" not in args
        assert args["connect_args"]["charset"] == "utf8mb4"

    def test_collation_default_and_override(self):
        assert mysql_provider(host_domain([])).collation == _MYSQL_DEFAULT_COLLATION
        assert (
            mysql_provider(host_domain([]), collation="utf8mb4_bin").collation
            == "utf8mb4_bin"
        )

    def test_the_charset_is_pinned(self):
        """A narrower charset cannot hold the 4-byte characters Protean stores, so no key sets it."""
        assert mysql_provider(host_domain([])).charset == "utf8mb4"

    @pytest.mark.parametrize("value", ["", "   ", False, 0, 123, None])
    def test_a_falsy_or_non_string_collation_is_rejected(self, value):
        """A plain ``or`` default would accept every falsy value with no error.

        The same mistake spelled with a truthy value would raise.
        """
        with pytest.raises(ConfigurationError) as exc:
            mysql_provider(host_domain([]), collation=value)

        assert "collation" in str(exc.value)

    def test_an_absent_collation_takes_the_default(self):
        """Absence is the only thing that falls back."""
        assert mysql_provider(host_domain([])).collation == _MYSQL_DEFAULT_COLLATION

    def test_a_collation_from_another_charset_is_rejected(self):
        """MySQL rejects the pair at CREATE TABLE with "COLLATION ... is not valid for CHARACTER SET ...".

        The provider error names the config key.
        """
        with pytest.raises(ConfigurationError) as exc:
            mysql_provider(host_domain([]), collation="latin1_general_cs")

        assert "latin1_general_cs" in str(exc.value)
        assert "utf8mb4" in str(exc.value)


class TestColumnTypes:
    def test_string_with_max_length_is_a_varchar(self):
        column = table_for(Article).c["title"]

        assert isinstance(column.type, sa_types.String)
        assert column.type.length == 50

    @pytest.mark.parametrize("attribute", ["body", "unbounded"])
    def test_a_string_with_no_length_becomes_text(self, attribute):
        """MySQL cannot create a VARCHAR with no length.

        Every other provider accepts the field, so the adapter widens the column
        and the domain keeps the field.
        """
        column = table_for(Article).c[attribute]

        assert isinstance(column.type, sa_types.Text)
        assert column.type.length is None

    def test_datetime_keeps_microseconds(self):
        """A plain DATETIME has zero fractional-second digits and drops them."""
        column = table_for(Article).c["published_at"]

        assert isinstance(column.type, UTCDateTime)
        assert isinstance(column.type.impl, mysql_dialect.DATETIME)
        assert column.type.impl.fsp == 6

    def test_datetime_repr_rebuilds_the_same_type(self):
        """A schema tool such as Alembic renders a column type from its repr."""
        column_type = table_for(Article).c["published_at"].type

        rendered = repr(column_type)
        assert rendered == "UTCDateTime(sa.dialects.mysql.DATETIME(fsp=6))"
        # An Alembic migration imports SQLAlchemy as ``sa``.
        rebuilt = eval(rendered, {"sa": sqlalchemy, "UTCDateTime": UTCDateTime})
        assert isinstance(rebuilt.impl, mysql_dialect.DATETIME)
        assert rebuilt.impl.fsp == 6

    def test_plain_datetime_repr_rebuilds_the_same_type(self):
        rendered = repr(UTCDateTime())
        assert rendered == "UTCDateTime(sa.DateTime())"
        rebuilt = eval(rendered, {"sa": sqlalchemy, "UTCDateTime": UTCDateTime})
        assert type(rebuilt.impl) is sa_types.DateTime

    def test_datetime_without_a_wrapped_type_wraps_a_plain_datetime(self):
        assert isinstance(UTCDateTime().impl, sa_types.DateTime)

    @pytest.mark.parametrize("attribute", ["tags", "extra"])
    def test_dict_and_list_map_to_json(self, attribute):
        """MySQL has a JSON type and no array type, so a list goes to JSON too."""
        column = table_for(Article).c[attribute]

        assert isinstance(column.type, mysql_dialect.JSON)

    def test_uuid_identifier_compiles_to_char_32(self):
        column = table_for(Article).c["id"]
        dialect = mysql_provider(host_domain([]))._engine.dialect

        assert column.type.compile(dialect=dialect) == "CHAR(32)"

    def test_integer_is_left_alone(self):
        column = table_for(Article).c["views"]

        assert isinstance(column.type, sa_types.Integer)
        assert not isinstance(column.type, mysql_dialect.DATETIME)


class TestKeyColumnGuards:
    """InnoDB caps an index key at 3072 bytes, which is 768 utf8mb4 characters."""

    def test_unique_string_with_no_length_is_rejected(self):
        class Unbounded(BaseAggregate):
            slug: String(max_length=None, unique=True)

        domain = host_domain([Unbounded])
        provider = mysql_provider(domain)
        with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            provider.model_for(Unbounded)

        assert "slug" in str(exc.value)
        assert "max_length" in str(exc.value)

    def test_unique_string_longer_than_the_key_limit_is_rejected(self):
        class TooWide(BaseAggregate):
            slug: String(max_length=769, unique=True)

        domain = host_domain([TooWide])
        provider = mysql_provider(domain)
        with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            provider.model_for(TooWide)

        assert "slug" in str(exc.value)
        assert "768" in str(exc.value)

    def test_a_string_at_the_key_limit_is_accepted(self):
        class AtLimit(BaseAggregate):
            slug: String(max_length=768, unique=True)

        assert table_for(AtLimit).c["slug"].type.length == 768

    def test_a_unique_pickled_value_object_list_is_rejected(self):
        """A pickled ``ValueObjectList`` maps to ``PickleType``, which is a BLOB.

        ``ValueObjectList`` keeps a live ``pickled`` flag. Without this guard, a
        unique constraint on the BLOB reaches ``create_all()`` and fails with
        error 1170. The width guard has no declared ``Index`` to catch.
        """

        class Item(BaseValueObject):
            sku: String(max_length=20)

        class Cart(BaseAggregate):
            items = ValueObjectList(VOField(Item), pickled=True, unique=True)

        domain = host_domain([])
        domain.register(Item)
        domain.register(Cart)
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            provider.model_for(Cart)

        assert "items" in str(exc.value)
        assert "BLOB" in str(exc.value)

    def test_a_pickled_value_object_list_that_is_not_a_key_is_accepted(self):
        class Item(BaseValueObject):
            sku: String(max_length=20)

        class Basket(BaseAggregate):
            items = ValueObjectList(VOField(Item), pickled=True)

        domain = host_domain([])
        domain.register(Item)
        domain.register(Basket)
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with domain.domain_context():
            table = provider.model_for(Basket).__table__

        assert isinstance(table.c["items"].type, sa_types.PickleType)

    def test_a_long_string_that_is_not_a_key_is_accepted(self):
        """The cap is an index limit, so an unindexed column is unaffected."""

        class LongProse(BaseAggregate):
            essay: String(max_length=4000)

        assert table_for(LongProse).c["essay"].type.length == 4000


class TestDeclaredIndexKeyWidths:
    """InnoDB caps the whole index key at 3072 bytes.

    The column-level guard reads only a field's own identifier and unique flags.
    Without this check, ``create_all()`` fails with MySQL's own message on an
    index declared through the public ``Index(...)`` API.
    """

    def test_a_single_wide_field_is_rejected(self):
        class WideIndexed(BaseAggregate):
            slug: String(max_length=769)

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(WideIndexed, indexes=[Index("slug", name="ix_wide")])

        assert "ix_wide" in str(exc.value)
        assert "slug" in str(exc.value)
        assert "3072" in str(exc.value)

    def test_a_composite_index_sums_its_fields(self):
        class Composite(BaseAggregate):
            first: String(max_length=500)
            second: String(max_length=500)

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Composite, indexes=[Index("first", "second", name="ix_both")])

        assert "first, second" in str(exc.value)
        assert "4000 bytes" in str(exc.value)

    def test_a_text_field_cannot_be_indexed(self):
        """An unbounded string maps to TEXT, and InnoDB indexes TEXT only with a prefix length."""

        class Prose(BaseAggregate):
            essay: Text()

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Prose, indexes=[Index("essay", name="ix_essay")])

        assert "essay" in str(exc.value)

    def test_an_index_within_the_cap_is_accepted(self):
        class Fits(BaseAggregate):
            slug: String(max_length=768)

        table = table_for(Fits, indexes=[Index("slug", name="ix_fits")])

        assert "ix_fits" in {index.name for index in table.indexes}

    def test_a_mixed_index_well_inside_the_cap_is_accepted(self):
        # A 700-character string takes 2800 bytes, an Integer 4 bytes and a UUID
        # identity 128 bytes, so the key takes 2932 bytes.
        class Mixed(BaseAggregate):
            slug: String(max_length=700)
            rank: Integer()

        table = table_for(Mixed, indexes=[Index("slug", "rank", "id", name="ix_mix")])

        assert "ix_mix" in {index.name for index in table.indexes}

    @pytest.mark.parametrize(
        "field,width",
        [
            (Integer(), 4),
            (Float(), 4),
            (Boolean(), 1),
            (Date(), 3),
            (DateTime(), 8),
        ],
        ids=["integer", "float", "boolean", "date", "datetime"],
    )
    def test_a_fixed_width_column_pushes_a_full_key_over(self, field, width):
        """InnoDB caps the whole key, so a non-string column counts."""

        # VARCHAR(768) fills the 3072-byte key, so any other column exceeds it.
        # Each width is the byte cost measured on MySQL and on MariaDB. A
        # DateTime is DATETIME(6), which takes 8 bytes.
        class Edge(BaseAggregate):
            slug: String(max_length=768)
            other = field

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Edge, indexes=[Index("slug", "other", name="ix_edge")])

        assert f"{3072 + width} bytes" in str(exc.value)

    def test_the_key_that_exactly_fills_the_budget_is_accepted(self):
        """767 characters and an Integer take exactly 3072 bytes, and both servers create the index."""

        class Fits(BaseAggregate):
            slug: String(max_length=767)
            rank: Integer()

        table = table_for(Fits, indexes=[Index("slug", "rank", name="ix_fits")])

        assert "ix_fits" in {index.name for index in table.indexes}

    @staticmethod
    def edge_at_767(column_type):
        """Return a table whose index fits only when ``column_type`` is a 4-byte FLOAT.

        The 767-character string takes 3068 bytes, 4 short of the cap.
        """

        class Edge(BaseAggregate):
            slug: String(max_length=767)
            ratio: Float()

        class EdgeCustomModel(BaseDatabaseModel):
            ratio = Column(column_type)

        return TestMappedColumnKeyWidths.table_with_custom_model(
            Edge, EdgeCustomModel, [Index("slug", "ratio", name="ix_edge")]
        )

    @pytest.mark.parametrize(
        "column_type",
        [
            sa_types.Double(),
            mysql_dialect.DOUBLE(),
            sa_types.REAL(),
            sa_types.Float(25),
            sa_types.Float(53),
        ],
        ids=["double", "mysql-double", "real", "float-25", "float-53"],
    )
    def test_an_eight_byte_float_is_not_measured_as_four(self, column_type):
        """`Double`, `DOUBLE` and `REAL` all subclass `Float`."""
        # A width read from the MRO alone would be the 4-byte FLOAT width. From
        # p=25, MySQL and MariaDB store `FLOAT(p)` as an 8-byte DOUBLE. The
        # manual gives 24 as the switch point.
        with pytest.raises(IncorrectUsageError) as exc:
            self.edge_at_767(column_type)

        assert "3076 bytes" in str(exc.value)

    @pytest.mark.parametrize(
        "column_type",
        [sa_types.Float(), sa_types.Float(24), mysql_dialect.FLOAT()],
        ids=["float", "float-24", "mysql-float"],
    )
    def test_a_four_byte_float_still_fits(self, column_type):
        table = self.edge_at_767(column_type)

        assert "ix_edge" in {index.name for index in table.indexes}

    def test_a_decimal_is_measured_from_its_precision_and_scale(self):
        """MySQL packs nine digits per four bytes: DECIMAL(10,2) is 5."""

        class Priced(BaseAggregate):
            slug: String(max_length=768)
            amount = ProteanDecimal(precision=10, scale=2)

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Priced, indexes=[Index("slug", "amount", name="ix_priced")])

        assert "3077 bytes" in str(exc.value)

    def test_a_string_identity_counts_toward_the_key(self):
        # The domain's identity_type sets the width of the identifier, whatever
        # its max_length. A string identity is VARCHAR(255), which takes 1020
        # bytes.
        class KeyedByString(BaseAggregate):
            slug: String(max_length=600)

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(
                KeyedByString,
                indexes=[Index("id", "slug", name="ix_str_id")],
                identity_type="string",
            )

        assert "3420 bytes" in str(exc.value)

    @pytest.mark.parametrize(
        "max_length,fits",
        [(767, True), (768, False)],
        ids=["exactly-fills-the-budget", "four-bytes-over"],
    )
    def test_an_integer_identity_counts_its_four_bytes(self, max_length, fits):
        """An INT identity takes 4 bytes.

        A VARCHAR(768) fills the 3072-byte budget. An index over it and the
        identity takes 3076 bytes, and InnoDB refuses it. The render path
        computes the widths and needs no MySQL server.
        """

        class Keyed(BaseAggregate):
            slug: String(max_length=max_length)

        domain = host_domain([], identity_type="integer")
        domain.register(Keyed, indexes=[Index("slug", "id", name="ix_keyed")])
        domain.init(traverse=False)

        with domain.domain_context():
            if fits:
                assert render_index_ddl(Keyed, "mysql") == [
                    "CREATE INDEX ix_keyed ON keyed (slug, id)"
                ]
                return
            with pytest.raises(IncorrectUsageError) as exc:
                render_index_ddl(Keyed, "mysql")

        assert "3076 bytes" in str(exc.value)

    def test_a_uuid_identity_is_char_32_not_varchar_255(self):
        # CHAR(32) takes 128 bytes, where a string identity's VARCHAR(255) takes
        # 1020 bytes.
        class KeyedByUuid(BaseAggregate):
            slug: String(max_length=600)

        table = table_for(KeyedByUuid, indexes=[Index("id", "slug", name="ix_uuid_id")])

        assert "ix_uuid_id" in {index.name for index in table.indexes}

    def test_a_value_object_field_is_not_measured(self):
        """A value object flattens into shadow columns and adds no width of its own.

        A value object field is no ``ResolvedField``, the wrapper Protean builds
        around each annotated field. The test calls the helper directly. The
        index builder fails on an index that names a value object by its logical
        name, such as `price`. The builder looks for `price` among the shadow
        columns `price_amount` and `price_currency`. Every SQL provider has that
        limitation. This test does not cover it.
        """

        class Money(BaseValueObject):
            amount: Integer()
            currency: String(max_length=3)

        class Priced(BaseAggregate):
            price: ValueObject(Money)
            slug: String(max_length=700)

        domain = host_domain([])
        domain.register(Money)
        domain.register(Priced)
        domain.init(traverse=False)

        # 700 characters take 2800 bytes and the value object adds nothing, so
        # the key stays under the cap.
        _check_mysql_index_key_widths(
            [Index("price", "slug", name="ix_priced")], Priced
        )

    def test_a_non_field_index_entry_is_skipped(self):
        class Raw(BaseAggregate):
            slug: String(max_length=769)

        domain = host_domain([Raw])

        class RawModel(BaseDatabaseModel):
            pass

        domain.register(
            RawModel,
            part_of=Raw,
            indexes=[
                Index.from_sql(
                    "mysql", "CREATE INDEX ix_raw ON raw (slug(50))", name="ix_raw"
                )
            ],
        )
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with domain.domain_context():
            table = provider.model_for(Raw, RawModel).__table__

        assert table is not None

    def test_a_value_object_shadow_column_is_measured(self):
        """``validate_indexes`` accepts an index over a value object's shadow column.

        A ``_ShadowField`` carries no
        ``max_length`` of its own, so the width comes from the value object's
        field underneath it.
        """

        class Profile(BaseValueObject):
            bio: String(max_length=900)

        class Author(BaseAggregate):
            profile: ValueObject(Profile)

        domain = host_domain([])
        domain.register(Profile)
        domain.register(Author, indexes=[Index("profile_bio", name="ix_bio")])
        domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            _check_mysql_index_key_widths([Index("profile_bio", name="ix_bio")], Author)

        assert "profile_bio" in str(exc.value)
        assert "3600 bytes" in str(exc.value)

    def test_an_unbounded_value_object_shadow_column_is_rejected(self):
        """The guard raises before MySQL can fail ``create_all()`` with error 1071."""

        class Handle(BaseValueObject):
            nickname: String(max_length=None)

        class Member(BaseAggregate):
            handle: ValueObject(Handle)

        domain = host_domain([])
        domain.register(Handle)
        domain.register(Member, indexes=[Index("handle_nickname", name="ix_nick")])
        domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            _check_mysql_index_key_widths(
                [Index("handle_nickname", name="ix_nick")], Member
            )

        assert "handle_nickname" in str(exc.value)
        assert "TEXT" in str(exc.value)

    def test_a_shadow_column_within_the_cap_is_accepted(self):
        class Address(BaseValueObject):
            city: String(max_length=100)

        class Store(BaseAggregate):
            address: ValueObject(Address)

        domain = host_domain([])
        domain.register(Address)
        domain.register(Store, indexes=[Index("address_city", name="ix_city")])
        domain.init(traverse=False)

        _check_mysql_index_key_widths([Index("address_city", name="ix_city")], Store)

    def test_the_guard_is_mysql_only(self):
        class WideElsewhere(BaseAggregate):
            slug: String(max_length=769)

        domain = host_domain([WideElsewhere], indexes=[Index("slug", name="ix_pg")])
        provider = PostgresqlDatabase(
            name="postgresql",
            domain=domain,
            config={"provider": "postgresql", "database_uri": POSTGRES_URI},
        )
        with domain.domain_context():
            table = provider.model_for(WideElsewhere).__table__
        domain.close()

        assert "ix_pg" in {index.name for index in table.indexes}


class JsonHolder(BaseAggregate):
    payload: Dict()
    labels: List()
    name: String(max_length=50)


class TestJsonKeyColumns:
    """MySQL indexes a JSON column only through a generated column on a JSON path.

    Protean emits no such generated column. Without these guards,
    ``create_all()`` fails with MySQL's error 3152 for a unique JSON field and
    for an index over a JSON field.
    """

    def test_a_unique_json_field_is_rejected(self):
        class Tagged(BaseAggregate):
            payload: Dict(unique=True)

        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Tagged)

        assert "payload" in str(exc.value)
        assert "generated column" in str(exc.value)

    @pytest.mark.parametrize("field_name", ["payload", "labels"])
    def test_an_index_over_a_json_field_is_rejected(self, field_name):
        """A ``Dict`` and a ``List`` both map to JSON on MySQL."""
        with pytest.raises(IncorrectUsageError) as exc:
            table_for(JsonHolder, indexes=[Index(field_name, name="ix_json")])

        assert field_name in str(exc.value)
        assert "generated column" in str(exc.value)

    def test_a_composite_index_naming_a_json_field_is_rejected(self):
        with pytest.raises(IncorrectUsageError) as exc:
            table_for(JsonHolder, indexes=[Index("name", "payload", name="ix_mixed")])

        assert "payload" in str(exc.value)

    @pytest.mark.parametrize(
        "pickled,expected",
        [(False, "JSON"), (True, "TEXT or BLOB")],
        ids=["json", "pickled-blob"],
    )
    def test_a_value_object_list_is_rejected_on_both_paths(self, pickled, expected):
        class Item(BaseValueObject):
            sku: String(max_length=20)

        class Cart(BaseAggregate):
            items = ValueObjectList(VOField(Item), pickled=pickled)

        domain = host_domain([])
        domain.register(Item)
        domain.register(Cart, indexes=[Index("items", name="ix_items")])
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with domain.domain_context():
            with pytest.raises(IncorrectUsageError) as render_exc:
                render_index_ddl(Cart, "mysql")
            with pytest.raises(IncorrectUsageError) as live_exc:
                provider.model_for(Cart)

        assert expected in str(render_exc.value)
        assert expected in str(live_exc.value)

    def test_the_render_path_rejects_it_too(self):
        """The renderer has no real column types, so it reads the field."""
        domain = host_domain([JsonHolder], indexes=[Index("payload", name="ix_json")])
        try:
            with pytest.raises(IncorrectUsageError) as exc:
                render_index_ddl(JsonHolder, "mysql")

            assert "payload" in str(exc.value)
            assert "generated column" in str(exc.value)
        finally:
            domain.close()

    def test_an_index_over_plain_fields_is_untouched(self):
        table = table_for(JsonHolder, indexes=[Index("name", name="ix_name")])

        assert "ix_name" in {index.name for index in table.indexes}


class TestMappedColumnKeyWidths:
    @staticmethod
    def table_with_custom_model(aggregate_cls, model_cls, indexes):
        # The repository calls ``model_for`` with the model class when an
        # aggregate has a database model registered against it.
        domain = host_domain([])
        domain.register(aggregate_cls, indexes=indexes)
        domain.register(model_cls, part_of=aggregate_cls)
        domain.init(traverse=False)
        provider = mysql_provider(domain)
        with domain.domain_context():
            decorated = provider.model_for(aggregate_cls, model_cls)
            return decorated.__table__

    def test_a_narrowed_column_is_accepted(self):
        """The field is past the cap, and the column the model declares fits.

        If the guard measured the field, it would reject a schema MySQL accepts.
        """

        class Doc(BaseAggregate):
            slug: String(max_length=900)

        class DocCustomModel(BaseDatabaseModel):
            slug = Column(sa_types.String(100))

        table = self.table_with_custom_model(
            Doc, DocCustomModel, [Index("slug", name="ix_narrow")]
        )

        assert table.c["slug"].type.length == 100
        assert "ix_narrow" in {index.name for index in table.indexes}

    def test_a_widened_column_is_rejected(self):
        """The field fits, and the column the model declares is past the cap.

        If the guard measured the field, MySQL would raise error 1071 at
        ``create_all()``.
        """

        class Note(BaseAggregate):
            slug: String(max_length=50)

        class NoteCustomModel(BaseDatabaseModel):
            slug = Column(sa_types.String(900))

        with pytest.raises(IncorrectUsageError) as exc:
            self.table_with_custom_model(
                Note, NoteCustomModel, [Index("slug", name="ix_wide")]
            )

        assert "ix_wide" in str(exc.value)
        assert "3600 bytes" in str(exc.value)

    @pytest.mark.parametrize(
        "column_type",
        [
            sa_types.Text(),
            sa_types.Text(100),
            sa_types.LargeBinary(),
            sa_types.BLOB(),
            sa_types.PickleType(),
        ],
        ids=["text", "text-with-a-length-hint", "large-binary", "blob", "pickle"],
    )
    def test_a_column_mapped_to_text_or_blob_cannot_be_indexed(self, column_type):
        """MySQL raises error 1170 for an index on each of these columns.

        The message is "BLOB/TEXT column used in key specification without a
        key length". ``Text`` subclasses ``String`` and takes a length hint that
        MySQL ignores. ``Text(100)`` is still a TEXT column. A binary column is
        a BLOB and needs a prefix too. ``PickleType`` wraps a BLOB as a
        ``TypeDecorator``, so it is no instance of ``LargeBinary``. The test
        lists it by name.
        """

        class Essay(BaseAggregate):
            body: String(max_length=100)

        class EssayCustomModel(BaseDatabaseModel):
            body = Column(column_type)

        with pytest.raises(IncorrectUsageError) as exc:
            self.table_with_custom_model(
                Essay, EssayCustomModel, [Index("body", name="ix_body")]
            )

        assert "body" in str(exc.value)
        assert "TEXT or BLOB" in str(exc.value)

    def test_a_value_object_shadow_column_is_measured_on_the_live_path(self):
        """The live path measures the real shadow column and resolves no name.

        The offline renderer has no columns and resolves the name.
        """

        class Bio(BaseValueObject):
            text: String(max_length=900)

        class Writer(BaseAggregate):
            bio: ValueObject(Bio)

        domain = host_domain([])
        domain.register(Bio)
        domain.register(Writer, indexes=[Index("bio_text", name="ix_bio")])
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with pytest.raises(IncorrectUsageError) as exc:
            with domain.domain_context():
                provider.model_for(Writer)

        assert "bio_text" in str(exc.value)
        assert "3600 bytes" in str(exc.value)


class TestAssociationColumns:
    """A reference column holds the identity of the referenced aggregate, so it takes that width.

    A string identity column with no length maps to TEXT on MySQL. InnoDB
    cannot index TEXT. A TEXT column also differs in type from the VARCHAR(255)
    identity it refers to.
    """

    @staticmethod
    def build(identity_type, indexes=None):
        class Comment(BaseEntity):
            body: String(max_length=100)

        class Post(BaseAggregate):
            title: String(max_length=50)
            comments = HasMany(Comment)

        domain = host_domain([], identity_type=identity_type)
        domain.register(Post)
        domain.register(
            Comment, part_of=Post, **({"indexes": indexes} if indexes else {})
        )
        domain.init(traverse=False)
        provider = mysql_provider(domain)
        with domain.domain_context():
            table = provider.model_for(Comment).__table__
            return table, Comment

    def test_a_string_identity_reference_is_varchar_255(self):
        table, _ = self.build("string")

        assert str(table.c["post_id"].type) == "VARCHAR(255)"
        assert str(table.c["id"].type) == "VARCHAR(255)"

    def test_a_uuid_identity_reference_stays_char_32(self):
        table, _ = self.build("uuid")

        assert isinstance(table.c["post_id"].type, GUID)

    def test_an_index_over_a_string_identity_reference_is_accepted(self):
        table, _ = self.build("string", indexes=[Index("post_id", name="ix_post")])

        assert "ix_post" in {index.name for index in table.indexes}

    @pytest.mark.parametrize(
        "identity_type,expected",
        [("string", "4020 bytes"), ("uuid", "3128 bytes")],
        ids=["string-identity", "uuid-identity"],
    )
    def test_the_render_path_counts_the_reference_column(self, identity_type, expected):
        """A reference field is no ``ResolvedField``, so the renderer adds its identity width.

        ``ResolvedField`` is the wrapper Protean builds around each annotated
        field. Without the added width, the render path and the live path would
        disagree by the width of the identity column.
        """

        class Note(BaseEntity):
            text: String(max_length=750)

        class Journal(BaseAggregate):
            title: String(max_length=50)
            notes = HasMany(Note)

        domain = host_domain([], identity_type=identity_type)
        domain.register(Journal)
        domain.register(
            Note, part_of=Journal, indexes=[Index("text", "journal_id", name="ix_tj")]
        )
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(IncorrectUsageError) as exc:
                render_index_ddl(Note, "mysql")

        assert expected in str(exc.value)


class TestConnectArgsValidation:
    """``_additional_engine_args`` reads ``connect_args`` as ``dict(value or {})``.

    Without a type check, ``dict()`` accepts each falsy wrong shape with no
    error. It raises on each truthy wrong shape. A user is more likely to write a
    setting that turns something off than one that turns it on.
    """

    @pytest.mark.parametrize(
        "value", [False, 0, "", None, "charset=utf8", ["charset"], 3]
    )
    def test_a_non_mapping_is_rejected_by_name(self, value):
        with pytest.raises(ConfigurationError) as exc:
            mysql_provider(host_domain([]), connect_args=value)

        assert "connect_args" in str(exc.value)

    def test_an_empty_mapping_is_accepted(self):
        """An absent mapping and an empty one both mean "nothing of my own"."""
        provider = mysql_provider(host_domain([]), connect_args={})

        assert provider._additional_engine_args()["connect_args"] == {
            "charset": "utf8mb4"
        }

    def test_the_charset_is_reasserted_over_the_callers_own(self):
        provider = mysql_provider(
            host_domain([]), connect_args={"charset": "latin1", "ssl_ca": "/ca.pem"}
        )

        assert provider._additional_engine_args()["connect_args"] == {
            "charset": "utf8mb4",
            "ssl_ca": "/ca.pem",
        }


class TestCustomTableArgs:
    def test_a_model_cannot_take_over_the_charset(self):
        """MySQL rejects a charset and collation that disagree with error 1253.

        A model that set both would drop the case-sensitive collation. Protean's
        string lookups match case-sensitively through that collation.
        """

        class Doc(BaseAggregate):
            slug: String(max_length=50)

        class DocCustomModel(BaseDatabaseModel):
            slug = Column(sa_types.String(50))
            __table_args__ = {"mysql_charset": "latin1", "schema": "reporting"}

        domain = host_domain([])
        domain.register(Doc)
        domain.register(DocCustomModel, part_of=Doc)
        domain.init(traverse=False)
        provider = mysql_provider(domain)

        with domain.domain_context():
            table = provider.model_for(Doc, DocCustomModel).__table__

        assert table.kwargs["mysql_charset"] == "utf8mb4"
        assert table.kwargs["mysql_collate"] == _MYSQL_DEFAULT_COLLATION
        # Everything else the model declared survives.
        assert table.schema == "reporting"


class TestRenderWithACustomModel:
    """The renderer reads only declared fields, so it skips the columns of a custom model.

    ``protean db setup`` still guards against the real columns.
    """

    @staticmethod
    def render(field_len, col_len):
        class Doc(BaseAggregate):
            slug: String(max_length=field_len)

        class DocCustomModel(BaseDatabaseModel):
            slug = Column(sa_types.String(col_len))

        domain = host_domain([])
        domain.register(Doc, indexes=[Index("slug", name="ix_slug")])
        domain.register(DocCustomModel, part_of=Doc)
        domain.init(traverse=False)
        with domain.domain_context():
            return render_index_ddl(Doc, "mysql")

    def test_a_narrowed_column_is_not_rejected(self):
        """A guard that measures the field would reject DDL the server accepts."""
        assert self.render(900, 100) == ["CREATE INDEX ix_slug ON doc (slug)"]

    def test_a_widened_column_is_left_to_db_setup(self):
        """Nothing offline can know this column is too wide."""
        assert self.render(50, 900) == ["CREATE INDEX ix_slug ON doc (slug)"]


class TestTableArgs:
    """The table-kwarg prefix comes from the live dialect name.

    SQLAlchemy ignores a table keyword argument whose prefix differs from the
    dialect name. ``mysql_charset`` on the ``mariadb`` dialect emits no CHARSET
    clause and raises nothing.
    """

    @pytest.mark.parametrize(
        ("uri", "dialect"),
        [(MYSQL_URI, "mysql"), (MARIADB_URI, "mariadb")],
        ids=["mysql-uri", "mariadb-uri"],
    )
    def test_table_declares_charset_and_collation(self, uri, dialect):
        domain = host_domain([Article])
        provider = mysql_provider(domain, uri)
        with domain.domain_context():
            table = provider.model_for(Article).__table__
        domain.close()
        ddl = str(CreateTable(table).compile(provider._engine))

        expected = (
            _MARIADB_DEFAULT_COLLATION
            if dialect == "mariadb"
            else _MYSQL_DEFAULT_COLLATION
        )
        assert table.kwargs[f"{dialect}_charset"] == "utf8mb4"
        assert table.kwargs[f"{dialect}_collate"] == expected
        assert "CHARSET=utf8mb4" in ddl
        assert f"COLLATE {expected}" in ddl

    def test_no_kwargs_for_a_dialect_that_is_not_mysql(self):
        assert _mysql_table_kwargs("postgresql", {}) == {}
        assert _mysql_table_kwargs("sqlite", {"collation": "utf8mb4_bin"}) == {}

    def test_a_non_mysql_provider_carries_no_collation(self):
        provider = SqliteDatabase(
            name="sqlite",
            domain=host_domain([]),
            config={"provider": "sqlite", "database_uri": "sqlite:///:memory:"},
        )

        assert provider._model_type_options() == {"null_sort_indexes": True}

    def test_a_collation_override_reaches_the_table(self):
        domain = host_domain([Article])
        provider = mysql_provider(domain, collation="utf8mb4_bin")
        with domain.domain_context():
            table = provider.model_for(Article).__table__
        domain.close()

        assert table.kwargs["mysql_charset"] == "utf8mb4"
        assert table.kwargs["mysql_collate"] == "utf8mb4_bin"

    @pytest.mark.parametrize(
        ("uri", "dialect"),
        [(MYSQL_URI, "mysql"), (MARIADB_URI, "mariadb")],
        ids=["mysql-uri", "mariadb-uri"],
    )
    def test_table_names_the_engine_and_row_format(self, uri, dialect):
        """The engine and the row format are server settings.

        A MyISAM table cannot give the Unit of Work a real transaction
        (ADR-0027). The 3072-byte key that the width guard checks is the
        DYNAMIC limit. Under COMPACT the limit is 767. The guard would then pass
        a key that the server refuses with error 1071.
        """
        domain = host_domain([Article])
        provider = mysql_provider(domain, uri)
        with domain.domain_context():
            table = provider.model_for(Article).__table__
        domain.close()
        ddl = str(CreateTable(table).compile(provider._engine))

        assert table.kwargs[f"{dialect}_engine"] == "InnoDB"
        assert table.kwargs[f"{dialect}_row_format"] == "DYNAMIC"
        assert "ENGINE=InnoDB" in ddl
        assert "ROW_FORMAT=DYNAMIC" in ddl


class IndexedJob(BaseAggregate):
    owner: String(max_length=50)
    status: String(max_length=20)


class TestIndexDdl:
    @pytest.mark.parametrize(
        "dialect", ["mysql", "mariadb"], ids=["mysql-dialect", "mariadb-dialect"]
    )
    def test_index_ddl_renders_for_both_dialect_names(self, dialect):
        domain = host_domain(
            [IndexedJob], indexes=[Index("owner", "status", name="ix_owner")]
        )

        assert render_index_ddl(IndexedJob, dialect) == [
            "CREATE INDEX ix_owner ON indexed_job (owner, status)"
        ]
        domain.close()

    def test_an_unknown_dialect_is_rejected(self):
        """An unknown dialect never falls through to SQLite DDL."""
        domain = host_domain([IndexedJob], indexes=[Index("owner", name="ix_owner")])

        with pytest.raises(IncorrectUsageError) as exc:
            render_index_ddl(IndexedJob, "orcale")
        domain.close()

        assert "orcale" in str(exc.value)
        assert "mysql" in str(exc.value)


class WideSlug(BaseAggregate):
    slug: String(max_length=769)


class TestRenderPathKeyWidths:
    """The offline renderer runs the key-width guard of the live model builder.

    Users apply the rendered ``.sql`` file to a server. The guard makes DDL that
    InnoDB would reject fail at render time.
    """

    @pytest.mark.parametrize(
        "dialect", ["mysql", "mariadb"], ids=["mysql-dialect", "mariadb-dialect"]
    )
    def test_an_oversized_key_is_rejected_on_the_render_path(self, dialect):
        domain = host_domain([WideSlug], indexes=[Index("slug", name="ix_wide")])

        with pytest.raises(IncorrectUsageError) as exc:
            render_index_ddl(WideSlug, dialect)
        domain.close()

        assert "ix_wide" in str(exc.value)
        assert "3076 bytes" in str(exc.value)

    def test_other_dialects_still_render_the_same_declaration(self):
        domain = host_domain([WideSlug], indexes=[Index("slug", name="ix_wide")])

        assert render_index_ddl(WideSlug, "postgresql") == [
            "CREATE INDEX ix_wide ON wide_slug (slug)"
        ]
        domain.close()


class PartialJob(BaseAggregate):
    owner: String(max_length=50)
    status: String(max_length=20)


class TestUnsupportedIndexFeatures:
    """MySQL has no partial or covering indexes.

    The adapter falls back to a full index with a warning for any dialect not on
    its list. MySQL gets no special handling.
    """

    def test_partial_index_warns_and_emits_a_full_index(self, caplog):
        domain = host_domain(
            [PartialJob],
            indexes=[Index("status", name="ix_partial", where=Q(status="open"))],
        )

        with caplog.at_level(logging.WARNING):
            ddl = render_index_ddl(PartialJob, "mysql")
        domain.close()

        assert ddl == ["CREATE INDEX ix_partial ON partial_job (status)"]
        assert "does not support" in caplog.text

    def test_covering_index_warns_and_drops_the_included_columns(self, caplog):
        domain = host_domain(
            [PartialJob],
            indexes=[Index("status", name="ix_covering", include=["owner"])],
        )

        with caplog.at_level(logging.WARNING):
            ddl = render_index_ddl(PartialJob, "mysql")
        domain.close()

        assert ddl == ["CREATE INDEX ix_covering ON partial_job (status)"]
        assert "does not support" in caplog.text


class TestPortableStatementPaths:
    @pytest.mark.parametrize(
        "uri", [MYSQL_URI, MARIADB_URI], ids=["mysql-dialect", "mariadb-dialect"]
    )
    def test_claim_falls_back_to_the_portable_path(self, uri):
        """MySQL has SKIP LOCKED but no UPDATE ... RETURNING."""
        capabilities = mysql_provider(host_domain([]), uri).capabilities
        assert DatabaseCapabilities.NATIVE_CLAIM not in capabilities

    @pytest.mark.parametrize(
        "uri", [MYSQL_URI, MARIADB_URI], ids=["mysql-dialect", "mariadb-dialect"]
    )
    def test_bounded_delete_falls_back_to_the_portable_path(self, uri):
        """MySQL rejects a subquery that reads the table being deleted from."""
        capabilities = mysql_provider(host_domain([]), uri).capabilities
        assert DatabaseCapabilities.BOUNDED_DELETE not in capabilities


class TestRepositoryBinding:
    def test_mysql_declares_its_database_type(self):
        assert MysqlDatabase.database_type == "mysql"


class Subscriber(BaseAggregate):
    email: String(max_length=100)


class TestRenderedTableName:
    @pytest.mark.parametrize(
        "dialect_name",
        ["mysql", "mariadb"],
        ids=["mysql-dialect", "mariadb-dialect"],
    )
    def test_both_dialects_read_the_model_registered_for_mysql(self, dialect_name):
        domain = host_domain([])
        domain.register(Subscriber, indexes=[Index("email")])

        class SubscriberModel(BaseDatabaseModel):
            pass

        domain.register(
            SubscriberModel,
            part_of=Subscriber,
            schema_name="crm_subscribers",
            database_type="mysql",
        )
        domain.init(traverse=False)

        with domain.domain_context():
            assert render_index_ddl(Subscriber, dialect_name) == [
                "CREATE INDEX ix_crm_subscribers_email ON crm_subscribers (email)"
            ]
        domain.close()


def test_render_with_no_domain_context_uses_the_entity_name():
    domain = host_domain([])
    domain.register(Subscriber, indexes=[Index("email")])

    class SubscriberModel(BaseDatabaseModel):
        pass

    domain.register(
        SubscriberModel,
        part_of=Subscriber,
        schema_name="crm_subscribers",
        database_type="mysql",
    )
    domain.init(traverse=False)

    assert _domain_context_stack.top is None
    assert render_index_ddl(Subscriber, "mysql") == [
        "CREATE INDEX ix_subscriber_email ON subscriber (email)"
    ]
    domain.close()


@pytest.mark.parametrize(
    "dialect_name", sorted(RENDERED_INDEX_DIALECTS), ids=lambda d: f"{d}-dialect"
)
def test_every_rendered_dialect_maps_to_a_database_type(dialect_name):
    assert _database_type_for_dialect(dialect_name) in {
        MssqlDatabase.database_type,
        MysqlDatabase.database_type,
        PostgresqlDatabase.database_type,
        SqliteDatabase.database_type,
    }
