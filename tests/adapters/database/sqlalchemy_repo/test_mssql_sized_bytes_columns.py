"""Filters and keys over a ``VARBINARY(n)`` column that a custom model declares.

SQL Server ignores trailing zero bytes when it compares two binary values, in a
filter and in a unique index.
"""

import pytest
import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.exceptions import ValidationError
from protean.fields import FieldSpec, field
from protean.utils.query import Q
from tests.shared import MSSQL_URI, provider_adapter

pytestmark = [pytest.mark.no_test_domain, pytest.mark.mssql]


class SizedBlob(Aggregate):
    digest: FieldSpec(bytes, identifier=True)
    label: bytes = field(unique=True)
    note: bytes


class SizedBlobModel(DatabaseModel, part_of=SizedBlob, database_type="mssql"):
    digest = sa.Column(sa.VARBINARY(64), primary_key=True)
    label = sa.Column(sa.VARBINARY(64), unique=True)
    note = sa.Column(sa.VARBINARY(64))


@pytest.fixture
def repo():
    domain = Domain(
        name="Sized bytes columns",
        config={
            "databases": {"default": {"provider": "mssql", "database_uri": MSSQL_URI}}
        },
    )
    domain.register(SizedBlob)
    domain.register(SizedBlobModel)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            repo = domain.repository_for(SizedBlob)
            table = repo._dao.database_model_cls.__table__
            engine = provider_adapter(domain, "default")._engine
            table.drop(engine, checkfirst=True)
            table.create(engine)
            yield repo
            table.drop(engine)
    finally:
        domain.close()


def digests(repo, *args, **filters):
    found = repo._dao.query.filter(*args, **filters).all().items
    return sorted(item.digest for item in found)


def test_a_filter_on_a_plain_column_returns_only_the_equal_value(repo):
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"hi"))
    repo.add(SizedBlob(digest=b"2", label=b"2", note=b"hi\x00"))

    assert digests(repo, note=b"hi") == [b"1"]
    assert digests(repo, note__in=[b"hi\x00", b"absent"]) == [b"2"]


def test_a_negated_in_with_none_returns_no_row(repo):
    """SQL counts no value as different from NULL."""
    repo.add(SizedBlob(digest=b"1", label=b"1", note=b"hi"))

    assert digests(repo, ~Q(note__in=[b"absent"])) == [b"1"]
    assert digests(repo, ~Q(note__in=[b"absent", None])) == []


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
