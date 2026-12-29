import pytest

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.fields import Identifier, Integer, String, field
from protean.port.database import DatabaseCapabilities


class Member(Aggregate):
    name: String(max_length=50, required=True, unique=True, referenced_as="fullname")
    age: Integer(referenced_as="years")


class Badge(Aggregate):
    code: Identifier(identifier=True, referenced_as="badge_code")
    label: str | None = field(max_length=50, default=None)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestUniqueFieldWithReferencedAs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Member)
        test_domain.register(Badge)

    def test_duplicate_raises_validation_error(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member(name="Ann"))

        with pytest.raises(ValidationError) as err:
            repo.add(Member(name="Ann"))

        assert err.value.messages == {
            "name": ["Member with name 'Ann' is already present."]
        }
        assert len(repo.query.all().items) == 1

    def test_load_returns_the_saved_values(self, test_domain):
        repo = test_domain.repository_for(Member)
        member = Member(name="Ann", age=30)
        repo.add(member)

        loaded = repo.get(member.id)

        assert loaded.name == "Ann"
        assert loaded.age == 30

    def test_load_returns_the_saved_identifier_with_referenced_as(self, test_domain):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(code="b1", label="Gold"))

        loaded = repo.get("b1")

        assert loaded.code == "b1"
        assert loaded.label == "Gold"
        assert [badge.code for badge in repo.query.all().items] == ["b1"]
