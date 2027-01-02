"""Filters and keys over binary columns that a custom model declares.

SQL Server ignores trailing zero bytes when it compares two binary values, in a
filter and in a unique index.
"""

from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import mssql

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field
from protean.utils.query import Q
from tests.shared import MSSQL_URI, provider_adapter

pytestmark = [pytest.mark.no_test_domain, pytest.mark.mssql]


class Prefixed(sa.TypeDecorator):
    """Stores a value with a prefix that a filter value needs too."""

    impl = sa.LargeBinary
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else b"prefix:" + value

    def process_result_value(self, value, dialect):
        return None if value is None else value.removeprefix(b"prefix:")


class HexText(sa.TypeDecorator):
    """Stores a value as hexadecimal text."""

    impl = sa.Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else value.hex()

    def process_result_value(self, value, dialect):
        return None if value is None else bytes.fromhex(value)


class SizedBlob(Aggregate):
    digest: FieldSpec(bytes, identifier=True)
    label: bytes = field(unique=True)
    note: bytes
    padded: bytes | None = None
    sized: bytes | None = None
    prefixed: bytes | None = None
    prefixed_variant: bytes | None = None
    as_text: bytes | None = None


class SizedBlobModel(DatabaseModel, part_of=SizedBlob, database_type="mssql"):
    digest = sa.Column(sa.VARBINARY(64), primary_key=True)
    label = sa.Column(sa.VARBINARY(64), unique=True)
    note = sa.Column(sa.VARBINARY(64))
    padded = sa.Column(sa.LargeBinary().with_variant(mssql.BINARY(64), "mssql"))
    sized = sa.Column(sa.BINARY(64).with_variant(mssql.VARBINARY(64), "mssql"))
    prefixed = sa.Column(Prefixed)
    prefixed_variant = sa.Column(sa.LargeBinary().with_variant(Prefixed(), "mssql"))
    as_text = sa.Column(HexText)


class IndexedBlob(Aggregate, indexes=[Index("digest", unique=True)]):
    digest: bytes
    label: bytes = field(unique=True)


class IndexedBlobModel(DatabaseModel, part_of=IndexedBlob, database_type="mssql"):
    digest = sa.Column(sa.VARBINARY(64))
    label = sa.Column(sa.VARBINARY(64), unique=True)


class TenantBlob(Aggregate, indexes=[Index("tenant", "digest", unique=True)]):
    tenant: str | None = field(max_length=20, default=None)
    digest: bytes


class TenantBlobModel(DatabaseModel, part_of=TenantBlob, database_type="mssql"):
    tenant = sa.Column(sa.String(20))
    digest = sa.Column(sa.VARBINARY(64))


@contextmanager
def repository(aggregate_cls, model_cls):
    domain = Domain(
        name="Sized bytes columns",
        config={
            "databases": {"default": {"provider": "mssql", "database_uri": MSSQL_URI}}
        },
    )
    domain.register(aggregate_cls)
    domain.register(model_cls)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            repo = domain.repository_for(aggregate_cls)
            table = repo._dao.database_model_cls.__table__
            engine = provider_adapter(domain, "default")._engine
            table.drop(engine, checkfirst=True)
            table.create(engine)
            yield repo
            table.drop(engine)
    finally:
        domain.close()


@pytest.fixture
def repo():
    with repository(SizedBlob, SizedBlobModel) as repo:
        yield repo


@pytest.fixture
def indexed_repo():
    with repository(IndexedBlob, IndexedBlobModel) as repo:
        yield repo


@pytest.fixture
def tenant_repo():
    with repository(TenantBlob, TenantBlobModel) as repo:
        yield repo


def digests(repo, *args, **filters):
    found = repo._dao.query.filter(*args, **filters).all().items
    return sorted(item.digest for item in found)


def test_a_filter_on_a_plain_column_returns_only_the_equal_value(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"hi"))
    repo.add(SizedBlob(digest=b"2", label=b"2", note=b"hi\x00"))

    assert digests(repo, note=b"hi") == [b"1"]
    assert digests(repo, note__in=[b"hi\x00", b"absent"]) == [b"2"]


def test_none_in_the_list_does_not_change_a_negated_in(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"hi"))

    assert digests(repo, ~Q(note__in=[b"absent"])) == [b"1"]
    assert digests(repo, ~Q(note__in=[b"absent", None])) == [b"1"]
    assert digests(repo, ~Q(note__in=[b"hi", None])) == []


def test_a_filter_on_a_key_column_ignores_trailing_zero_bytes(repo):
    repo.add(SizedBlob(digest=b"1", label=b"hi", note=b"a"))

    assert digests(repo, label=b"hi\x00") == [b"1"]
    assert digests(repo, label__in=[b"hi\x00", bytearray(b"absent")]) == [b"1"]


@pytest.mark.parametrize(
    ("attribute", "second"),
    [
        ("digest", {"digest": b"hi\x00", "label": b"2"}),
        ("label", {"digest": b"2", "label": b"hi\x00"}),
    ],
)
def test_a_key_that_differs_in_trailing_zero_bytes_is_refused(repo, attribute, second):
    repo.add(SizedBlob(digest=b"hi", label=b"hi", note=b"a"))

    with pytest.raises(ValidationError) as exc:
        repo.add(SizedBlob(**second, note=b"a"))

    assert list(exc.value.messages) == [attribute]


def test_a_value_longer_than_8000_bytes_matches_no_row(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"a"))
    long_value = b"\xff" * 8_001

    assert digests(repo, note=long_value) == []
    assert digests(repo, note__in=[long_value, b"a"]) == [b"1"]
    assert digests(repo, label=long_value) == []
    assert digests(repo, label__in=[long_value, b"1"]) == [b"1"]


def test_a_filter_on_a_fixed_length_variant_finds_the_padded_value(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"a", padded=b"hi"))

    assert digests(repo, padded=b"hi") == [b"1"]
    assert digests(repo, padded__in=[b"hi", b"absent"]) == [b"1"]
    assert digests(repo, padded__in=[b"absent"]) == []


def test_a_filter_on_a_variable_length_variant_returns_only_the_equal_value(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"a", sized=b"hi"))
    repo.add(SizedBlob(digest=b"2", label=b"2", note=b"a", sized=b"hi\x00"))

    assert digests(repo, sized=b"hi") == [b"1"]
    assert digests(repo, sized__in=[b"hi\x00", b"absent"]) == [b"2"]


# The prefix takes the 7,999-byte value over the 8,000 bytes that pyodbc binds
# as ``VARBINARY``.
@pytest.mark.parametrize("length", [2, 7_999, 8_001])
@pytest.mark.parametrize("attribute", ["prefixed", "prefixed_variant"])
def test_a_filter_on_a_decorated_column_binds_as_a_save_does(repo, attribute, length):
    value = b"\xff" * length
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"a", **{attribute: value}))
    repo.add(SizedBlob(digest=b"2", label=b"2", note=b"a", **{attribute: b"other"}))

    assert digests(repo, **{attribute: value}) == [b"1"]
    assert digests(repo, **{f"{attribute}__in": [value, b"absent"]}) == [b"1"]
    assert digests(repo, **{f"{attribute}__in": [value, None]}) == [b"1"]


def test_a_long_value_filters_a_column_that_stores_text(repo):
    value = b"\xff" * 8_001
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"a", as_text=value))

    assert digests(repo, as_text=value) == [b"1"]
    assert digests(repo, as_text__in=[value, b"absent"]) == [b"1"]


class TestSaveIfAbsentWithAUniqueIndex:
    """A value that differs from a stored one only in trailing zero bytes is taken."""

    def test_a_taken_key_returns_none(self, indexed_repo):
        dao = indexed_repo._dao
        dao.save(IndexedBlob(digest=b"hi", label=b"1"))

        assert dao.save_if_absent(IndexedBlob(digest=b"hi\x00", label=b"2")) is None

    def test_an_update_to_a_taken_key_returns_none(self, indexed_repo):
        dao = indexed_repo._dao
        dao.save(IndexedBlob(digest=b"hi", label=b"1"))
        other = dao.save(IndexedBlob(digest=b"other", label=b"2"))

        other.digest = b"hi\x00"

        assert dao.save_if_absent(other) is None

    def test_a_taken_key_returns_none_when_a_unique_field_is_taken_too(
        self, indexed_repo
    ):
        dao = indexed_repo._dao
        dao.save(IndexedBlob(digest=b"hi", label=b"1"))

        assert dao.save_if_absent(IndexedBlob(digest=b"hi\x00", label=b"1")) is None

    def test_a_taken_key_of_two_fields_returns_none(self, tenant_repo):
        dao = tenant_repo._dao
        dao.save(TenantBlob(tenant="a", digest=b"hi"))

        assert dao.save_if_absent(TenantBlob(tenant="a", digest=b"hi\x00")) is None

    def test_a_filter_on_one_field_of_the_key_returns_only_the_equal_value(
        self, tenant_repo
    ):
        dao = tenant_repo._dao
        dao.save(TenantBlob(tenant="a", digest=b"hi"))
        dao.save(TenantBlob(tenant="b", digest=b"hi\x00"))

        found = dao.query.filter(digest=b"hi").all().items
        assert [item.tenant for item in found] == ["a"]
