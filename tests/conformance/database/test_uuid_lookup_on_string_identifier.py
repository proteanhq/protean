from uuid import UUID, uuid4

import pytest

from protean import Aggregate
from protean.exceptions import ObjectNotFoundError
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Parcel(Aggregate):
    batch: str | None = None
    label: str | None = field(max_length=36, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Parcel)


class SubUUID(UUID):
    pass


def _ids(results):
    return {item.id for item in results.items}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestUUIDLookupOnStringIdentifier:
    @pytest.fixture
    def saved(self, db, test_domain):
        repo = test_domain.repository_for(Parcel)
        batch = uuid4()
        match = Parcel(batch=str(batch), label="match")
        other = Parcel(batch=str(uuid4()), label="other")
        repo.add(match)
        repo.add(other)
        return repo, batch, match, other

    def test_filter_with_a_uuid_finds_the_row(self, saved):
        repo, batch, match, _ = saved

        assert _ids(repo.query.filter(batch=batch).all()) == {match.id}

    def test_in_with_a_list_of_uuids_finds_the_row(self, saved):
        repo, batch, match, _ = saved

        assert _ids(repo.query.filter(batch__in=[batch]).all()) == {match.id}

    def test_in_with_a_tuple_of_uuids_finds_the_row(self, saved):
        repo, batch, match, _ = saved

        assert _ids(repo.query.filter(batch__in=(batch,)).all()) == {match.id}

    def test_in_with_a_uuid_and_a_string_finds_both_rows(self, saved):
        repo, batch, match, other = saved

        results = repo.query.filter(batch__in=[batch, other.batch]).all()

        assert _ids(results) == {match.id, other.id}

    def test_get_with_a_uuid_returns_the_row(self, saved):
        repo, _, match, _ = saved

        assert repo.get(UUID(match.id)).label == "match"

    def test_an_identifier_created_from_a_uuid_is_stored_as_its_string(self, saved):
        repo, *_ = saved
        identifier = uuid4()
        repo._dao.create(id=identifier, batch=str(uuid4()), label="created")

        parcel = repo.get(identifier)

        assert parcel.id == str(identifier)
        assert parcel.label == "created"

    def test_get_with_an_unknown_uuid_raises(self, saved):
        repo, *_ = saved

        with pytest.raises(ObjectNotFoundError):
            repo.get(uuid4())

    def test_exclude_with_a_uuid_matches_exclude_with_its_string(self, saved):
        repo, batch, _, other = saved

        by_uuid = _ids(repo.query.exclude(batch=batch).all())

        assert by_uuid == {other.id}
        assert by_uuid == _ids(repo.query.exclude(batch=str(batch)).all())

    def test_negated_q_with_a_uuid_matches_negated_q_with_its_string(self, saved):
        repo, batch, _, other = saved

        by_uuid = _ids(repo.query.filter(~Q(batch=batch)).all())

        assert by_uuid == {other.id}
        assert by_uuid == _ids(repo.query.filter(~Q(batch=str(batch))).all())

    def test_find_by_with_a_uuid_matches_find_by_with_its_string(self, saved):
        repo, batch, match, _ = saved

        assert repo.find_by(batch=batch).id == match.id
        assert repo.find_by(batch=str(batch)).id == match.id

    @pytest.mark.parametrize(
        "lookup", ["iexact", "contains", "icontains", "startswith", "endswith"]
    )
    def test_a_text_lookup_with_a_uuid_finds_the_row(self, saved, lookup):
        repo, batch, match, _ = saved

        by_uuid = _ids(repo.query.filter(**{f"batch__{lookup}": batch}).all())

        assert by_uuid == {match.id}
        assert by_uuid == _ids(
            repo.query.filter(**{f"batch__{lookup}": str(batch)}).all()
        )

    def test_a_uuid_on_a_string_field_finds_the_row(self, saved):
        repo, _, match, _ = saved
        repo.add(Parcel(batch=str(uuid4()), label=str(UUID(int=7))))

        results = repo.query.filter(label=UUID(int=7)).all()

        assert [item.label for item in results.items] == [str(UUID(int=7))]
        assert match.id not in _ids(results)

    def test_a_uuid_subclass_finds_the_row(self, saved):
        repo, batch, match, _ = saved

        assert _ids(repo.query.filter(batch=SubUUID(str(batch))).all()) == {match.id}


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestUUIDLookupOnUUIDIdentity:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        # The column types are built when the schema is created, after this.
        test_domain.config["identity_type"] = "uuid"
        test_domain.register(Parcel)
        test_domain.init(traverse=False)

    @pytest.fixture
    def saved(self, db, test_domain):
        repo = test_domain.repository_for(Parcel)
        match = Parcel(batch=str(uuid4()), label="match")
        other = Parcel(batch=str(uuid4()), label="other")
        repo.add(match)
        repo.add(other)
        return repo, match, other

    def test_filter_with_a_uuid_matches_filter_with_its_string(self, saved):
        repo, match, _ = saved
        identity = UUID(str(match.id))

        by_uuid = _ids(repo.query.filter(id=identity).all())

        assert by_uuid == {match.id}
        assert by_uuid == _ids(repo.query.filter(id=str(identity)).all())

    def test_in_with_a_uuid_matches_in_with_its_string(self, saved):
        repo, match, _ = saved
        identity = UUID(str(match.id))

        by_uuid = _ids(repo.query.filter(id__in=[identity]).all())

        assert by_uuid == {match.id}
        assert by_uuid == _ids(repo.query.filter(id__in=[str(identity)]).all())

    def test_get_with_a_uuid_returns_the_row(self, saved):
        repo, match, _ = saved

        assert repo.get(UUID(str(match.id))).label == "match"
