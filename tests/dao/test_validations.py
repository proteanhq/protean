import pytest

from protean import Aggregate, DatabaseModel
from protean._deprecation import RemovedInProtean020Warning
from protean.exceptions import ValidationError
from protean.fields import field

from .elements import Person, PersonRepository, User


class Member(Aggregate):
    name: str = field(max_length=50, unique=True)
    age: int | None = None


class MemberModel(DatabaseModel, part_of=Member, database_type="memory"):
    name = "fullname"


class Tag(Aggregate):
    label: str | None = field(max_length=50, unique=True, default=None)
    rank: int | None = None


class TagModel(DatabaseModel, part_of=Tag, database_type="memory"):
    id = "tag_ref"
    label = "tag_label"


class TestValidations:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Person)
        test_domain.register(PersonRepository)
        test_domain.register(User)
        for element in (Member, MemberModel, Tag, TagModel):
            test_domain.register(element)

    def test_unique(self, test_domain):
        test_domain.repository_for(User)._dao.create(
            email="john.doe@gmail.com", password="a1b2c3"
        )

        with pytest.raises(ValidationError) as err:
            test_domain.repository_for(User)._dao.create(
                email="john.doe@gmail.com", password="d4e5r6"
            )
        assert err.value.messages == {
            "email": ["User with email 'john.doe@gmail.com' is already present."]
        }

    def test_unique_field_with_a_stored_name_rejects_a_duplicate(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member(name="Ann"))

        with pytest.raises(ValidationError) as err:
            repo.add(Member(name="Ann"))

        assert err.value.messages == {
            "name": ["Member with name 'Ann' is already present."]
        }
        assert len(repo.query.all().items) == 1

    def test_unique_field_with_a_stored_name_allows_saving_the_same_aggregate(
        self, test_domain
    ):
        repo = test_domain.repository_for(Member)
        member = Member(name="Ann", age=30)
        repo.add(member)

        stored = repo.get(member.id)
        stored.age = 31
        repo.add(stored)

        assert repo.get(member.id).age == 31
        assert len(repo.query.all().items) == 1

    def test_dao_update_of_a_unique_field_with_a_stored_name_skips_its_own_row(
        self, test_domain
    ):
        dao = test_domain.repository_for(Member)._dao
        member = dao.create(name="Ann", age=30)

        with pytest.warns(RemovedInProtean020Warning):
            dao.update(member, age=31)

        assert dao.get(member.id).age == 31

    def test_dao_update_to_a_taken_value_of_a_unique_field_with_a_stored_name(
        self, test_domain
    ):
        dao = test_domain.repository_for(Member)._dao
        dao.create(name="Ann")
        bob = dao.create(name="Bob")

        with pytest.raises(ValidationError) as err:
            with pytest.warns(RemovedInProtean020Warning):
                dao.update(bob, name="Ann")

        assert err.value.messages == {
            "name": ["Member with name 'Ann' is already present."]
        }
        assert dao.get(bob.id).name == "Bob"

    def test_dao_update_skips_its_own_row_when_the_identifier_has_a_stored_name(
        self, test_domain
    ):
        dao = test_domain.repository_for(Tag)._dao
        tag = dao.create(label="red", rank=1)

        with pytest.warns(RemovedInProtean020Warning):
            dao.update(tag, rank=2)

        assert dao.get(tag.id).rank == 2

    def test_unique_field_with_a_stored_name_allows_many_empty_values(
        self, test_domain
    ):
        repo = test_domain.repository_for(Tag)
        repo.add(Tag(rank=1))
        repo.add(Tag(rank=2))

        assert sorted(tag.rank for tag in repo.query.all().items) == [1, 2]

    def test_that_field_required_validations_are_triggered_on_incorrect_attribute_setting(
        self,
    ):
        person = Person(first_name="Johnny", last_name="John")

        with pytest.raises(ValidationError) as error:
            person.first_name = ""

        assert "first_name" in error.value.messages

        with pytest.raises(ValidationError) as error:
            person.first_name = None

        assert error.value.messages == {
            "first_name": ["Input should be a valid string"]
        }

    def test_that_primitive_validations_on_type_are_thrown_correctly_on_initialization(
        self, test_domain
    ):
        with pytest.raises(ValidationError) as error:
            Person(first_name="Johnny", last_name="John", age="x")

        assert error.value.messages == {
            "age": [
                "Input should be a valid integer, unable to parse string as an integer"
            ]
        }

    def test_that_primitive_validations_on_type_are_thrown_correctly_on_update(
        self, test_domain
    ):
        person = test_domain.repository_for(Person)._dao.create(
            first_name="John", last_name="Doe", age=22
        )

        with pytest.raises(ValidationError) as error:
            test_domain.repository_for(Person)._dao.update(person, age="x")

        assert error.value.messages == {
            "age": [
                "Input should be a valid integer, unable to parse string as an integer"
            ]
        }
