"""``bytes`` fields round-trip and filter on the memory and SQL adapters.

A ``bytes`` identifier or unique field is tested only on the adapters that
accept one. On MySQL and SQL Server, a custom database model gives the ``bytes``
field of a unique value object a length.
"""

from dataclasses import dataclass

import pytest
from sqlalchemy import VARBINARY, Column

from protean import Aggregate, DatabaseModel, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Custom, FieldSpec, field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import F, Q

# No text encoding holds this value: ``\x00`` is refused by PostgreSQL text and
# ``\xff`` is no UTF-8.
RAW = b"\x00\xff"

# SQL Server's ``=`` counts each value here equal to the next one.
ZERO_TAILS = [b"", b"\x00", b"\x00\x00"]

# These 70,000 bytes are more than a MySQL ``BLOB`` holds.
LARGE = b"\xffab\x00" * 17_500

# SQL Server compares a bound value of up to 8,000 bytes. A longer value has to
# be cast first.
LONGER_THAN_8000 = b"\xff" * 8_001


class Seal(ValueObject):
    stamp: bytes


class Digest(ValueObject):
    value: bytes
    algorithm: str = field(default="sha256", max_length=20)


@dataclass(frozen=True)
class Mark:
    raw: bytes


def mark_bytes(mark: Mark) -> bytes:
    return mark.raw


class Attachment(Aggregate):
    content: bytes
    preview: bytes | None = None
    other: bytes | None = None
    kind: bytes = field(default=RAW, choices=[RAW, b"\x01"])
    seal: Seal | None = None
    chunks: list[bytes] = field(default_factory=list)
    keys: set[bytes] = field(default_factory=set)
    mark: Mark | None = field(converter=Mark, serializer=mark_bytes, default=None)


class FieldKeyed(Aggregate):
    digest: Digest | None = field(default=None, unique=True)


class DescriptorKeyed(Aggregate):
    digest: Digest | None = field(unique=True, default=None)


class Blob(Aggregate):
    # ``field(identifier=True)`` refuses a ``bytes`` annotation.
    digest: FieldSpec(bytes, identifier=True)


class UniqueBlob(Aggregate):
    digest: bytes = field(unique=True)


class TextBlob(Aggregate):
    digest: Custom(bytes, identifier=True)
    # The base64 text of ``RAW`` is longer than two characters.
    content: Custom(bytes, max_length=2)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    provider = test_domain.config["databases"]["default"]["provider"]
    if provider == "elasticsearch":
        pytest.skip("Elasticsearch stores a ``bytes`` field in a text mapping")
    test_domain.register(Seal)
    test_domain.register(Digest)
    test_domain.register(Attachment)
    test_domain.register(TextBlob)
    test_domain.init(traverse=False)


@pytest.fixture
def repo(test_domain, db):
    return test_domain.repository_for(Attachment)


def contents(repo, *args, **kwargs):
    return sorted(
        item.content for item in repo._dao.query.filter(*args, **kwargs).all().items
    )


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestRoundTrip:
    @pytest.mark.parametrize("value", [RAW, *ZERO_TAILS, LARGE])
    def test_a_required_field_loads_equal(self, repo, value):
        attachment = Attachment(content=value)
        repo.add(attachment)

        loaded = repo.get(attachment.id).content

        assert loaded == value
        assert type(loaded) is bytes

    @pytest.mark.parametrize("value", [RAW, b"", None])
    def test_an_optional_field_loads_equal(self, repo, value):
        attachment = Attachment(content=b"x", preview=value)
        repo.add(attachment)

        assert repo.get(attachment.id).preview == value

    def test_a_field_with_choices_loads_equal(self, repo):
        attachment = Attachment(content=b"x", kind=RAW)
        repo.add(attachment)

        assert repo.get(attachment.id).kind == RAW

    @pytest.mark.parametrize("value", [RAW, b""])
    def test_an_embedded_value_object_loads_equal(self, repo, value):
        attachment = Attachment(content=b"x", seal=Seal(stamp=value))
        repo.add(attachment)

        assert repo.get(attachment.id).seal == Seal(stamp=value)

    def test_a_field_with_a_bytes_serializer_loads_and_filters(self, repo):
        attachment = Attachment(content=b"x", mark=Mark(RAW))
        repo.add(attachment)

        assert repo.get(attachment.id).mark == Mark(RAW)
        assert contents(repo, mark=Mark(RAW)) == [b"x"]
        assert contents(repo, mark=Mark(b"\x00")) == []

    def test_a_list_and_a_set_load_equal(self, repo):
        attachment = Attachment(content=b"x", chunks=[RAW, b"", RAW], keys={RAW, b""})
        repo.add(attachment)

        loaded = repo.get(attachment.id)

        assert loaded.chunks == [RAW, b"", RAW]
        assert loaded.keys == {RAW, b""}

    def test_an_update_replaces_the_value(self, repo):
        attachment = Attachment(content=RAW, preview=RAW)
        repo.add(attachment)

        loaded = repo.get(attachment.id)
        loaded.content = b"\xfe\x00"
        loaded.preview = None
        repo.add(loaded)

        updated = repo.get(attachment.id)
        assert updated.content == b"\xfe\x00"
        assert updated.preview is None


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestFilters:
    @pytest.fixture(autouse=True)
    def rows(self, repo):
        for value in [RAW, b"hi", *ZERO_TAILS]:
            repo.add(Attachment(content=value, preview=value))
        repo.add(Attachment(content=b"no preview"))

    @pytest.mark.parametrize("value", [RAW, b"hi", *ZERO_TAILS])
    def test_exact_returns_only_the_equal_value(self, repo, value):
        assert contents(repo, content=value) == [value]

    @pytest.mark.parametrize("value", [RAW, b"hi", *ZERO_TAILS])
    def test_in_returns_only_the_equal_value(self, repo, value):
        assert contents(repo, content__in=[value, b"absent"]) == [value]

    def test_in_returns_each_listed_value(self, repo):
        assert contents(repo, content__in=[RAW, b"hi", b"\x00"]) == [
            b"\x00",
            RAW,
            b"hi",
        ]

    @pytest.mark.parametrize("value", [LONGER_THAN_8000, LARGE])
    def test_a_long_value_filters(self, repo, value):
        repo.add(Attachment(content=value))
        repo.add(Attachment(content=value + b"\x00"))

        assert contents(repo, content=value) == [value]
        assert contents(repo, content__in=[value, b"hi"]) == [b"hi", value]

    @pytest.mark.parametrize("buffer", [bytearray, memoryview])
    def test_a_bytes_like_value_filters_as_bytes(self, repo, buffer):
        repo.add(Attachment(content=LONGER_THAN_8000))

        # The first filter of a query is deep-copied, and a ``memoryview`` refuses
        # the copy, so the value goes in a second filter.
        query = repo._dao.query.filter(kind=RAW)

        for value in (b"\x00", LONGER_THAN_8000):
            exact = query.filter(content=buffer(value)).all().items
            listed = query.filter(content__in=[buffer(value)]).all().items

            assert [item.content for item in exact] == [value]
            assert [item.content for item in listed] == [value]

    def test_in_a_list_of_many_lengths_returns_each_listed_value(self, repo):
        # SQL Server takes at most 2,100 parameters.
        values = [b"z" * length for length in range(1_201)]

        assert contents(repo, content__in=[*values, b"hi"]) == [b"", b"hi"]

    def test_in_an_empty_list_returns_nothing(self, repo):
        assert contents(repo, content__in=[]) == []

    def test_a_value_object_attribute_filters(self, repo):
        repo.add(Attachment(content=b"sealed", seal=Seal(stamp=b"\x00")))
        repo.add(Attachment(content=b"blank", seal=Seal(stamp=b"")))

        assert contents(repo, seal__stamp=b"\x00") == [b"sealed"]

    @pytest.mark.parametrize(
        "condition",
        [~Q(preview=b"\x00"), ~Q(preview__in=[b"\x00", b"absent"])],
        ids=["exact", "in"],
    )
    def test_a_negated_filter_leaves_out_only_the_equal_value(self, repo, condition):
        found = contents(repo, condition, preview__isnull=False)

        assert found == sorted([RAW, b"hi", b"", b"\x00\x00"])

    def test_a_column_compares_with_another_column(self, repo):
        repo.add(Attachment(content=b"same", preview=b"\x00", other=b"\x00"))
        repo.add(Attachment(content=b"longer", preview=b"\x00", other=b"\x00\x00"))

        assert contents(repo, preview=F("other"), other__isnull=False) == [b"same"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.BULK_OPERATIONS)
class TestUpdateAll:
    @pytest.mark.parametrize("value", [RAW, b"", None])
    def test_update_all_sets_the_field(self, repo, value):
        changed = Attachment(content=b"a", preview=b"old")
        kept = Attachment(content=b"b", preview=b"old")
        repo.add(changed)
        repo.add(kept)

        repo._dao.update_all(Q(content=b"a"), {"preview": value})

        assert repo.get(changed.id).preview == value
        assert repo.get(kept.id).preview == b"old"


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize("aggregate_cls", [FieldKeyed, DescriptorKeyed])
class TestUniqueValueObject:
    @pytest.fixture
    def provider(self, test_domain):
        return test_domain.config["databases"]["default"]["provider"]

    @pytest.fixture(autouse=True)
    def keyed_elements(self, test_domain, aggregate_cls, provider):
        test_domain.register(aggregate_cls)
        if provider in ("mysql", "mssql"):

            class Sized(DatabaseModel, part_of=aggregate_cls):
                digest_value = Column(VARBINARY(64))

            test_domain.register(Sized)
        test_domain.init(traverse=False)

    def test_values_that_differ_save_and_load_equal(
        self, test_domain, db, aggregate_cls, provider
    ):
        # A unique constraint on SQL Server counts the values in ``ZERO_TAILS``
        # as equal.
        others = [b"", b"hi"] if provider == "mssql" else ZERO_TAILS
        repo = test_domain.repository_for(aggregate_cls)
        digests = [Digest(value=value) for value in [RAW, *others]]
        saved = [aggregate_cls(digest=digest) for digest in digests]
        for aggregate in saved:
            repo.add(aggregate)

        assert [repo.get(aggregate.id).digest for aggregate in saved] == digests

    @pytest.mark.parametrize("value", [RAW, b"", LONGER_THAN_8000])
    def test_a_duplicate_is_refused_under_the_field_name(
        self, test_domain, db, aggregate_cls, provider, value
    ):
        if value == LONGER_THAN_8000 and provider in ("mysql", "mssql"):
            pytest.skip("The value is longer than any key on this database")
        repo = test_domain.repository_for(aggregate_cls)
        repo.add(aggregate_cls(digest=Digest(value=value)))

        with pytest.raises(ValidationError) as exc:
            repo.add(aggregate_cls(digest=Digest(value=value)))

        assert list(exc.value.messages) == ["digest"]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestCustomFields:
    def test_a_custom_field_and_identifier_load_equal(self, test_domain, db):
        repo = test_domain.repository_for(TextBlob)
        repo.add(TextBlob(digest=RAW, content=RAW))
        repo.add(TextBlob(digest=b"hi", content=b""))

        found = repo._dao.query.filter(content=RAW).all().items

        assert [(item.digest, item.content) for item in found] == [(RAW, RAW)]
        assert repo.get(b"hi").content == b""


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestKeys:
    @pytest.fixture(autouse=True)
    def keyed_elements(self, test_domain):
        provider = test_domain.config["databases"]["default"]["provider"]
        if provider in ("mysql", "mssql"):
            pytest.skip("The adapter refuses a ``bytes`` key on this database")
        test_domain.register(Blob)
        test_domain.register(UniqueBlob)
        test_domain.init(traverse=False)

    @pytest.mark.parametrize("value", [RAW, b"\x00", b"hi"])
    def test_an_identifier_loads_equal(self, test_domain, db, value):
        repo = test_domain.repository_for(Blob)
        repo.add(Blob(digest=value))

        assert repo.get(value).digest == value

    def test_a_unique_field_loads_equal(self, test_domain, db):
        repo = test_domain.repository_for(UniqueBlob)
        saved = [UniqueBlob(digest=value) for value in [RAW, *ZERO_TAILS]]
        for blob in saved:
            repo.add(blob)

        assert [repo.get(blob.id).digest for blob in saved] == [RAW, *ZERO_TAILS]

    def test_a_duplicate_of_a_unique_field_is_refused(self, test_domain, db):
        repo = test_domain.repository_for(UniqueBlob)
        repo.add(UniqueBlob(digest=RAW))

        with pytest.raises(ValidationError) as exc:
            repo.add(UniqueBlob(digest=RAW))

        assert list(exc.value.messages) == ["digest"]
