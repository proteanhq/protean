import pytest

from protean.core.aggregate import BaseAggregate
from protean.exceptions import ValidationError
from protean.fields import Integer, String


class Member(BaseAggregate):
    name: String(max_length=50, required=True, unique=True, referenced_as="fullname")
    age: Integer()


@pytest.mark.basic_storage
class TestUniqueFieldWithReferencedAs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Member)

    def test_duplicate_raises_validation_error(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member(name="Ann"))

        with pytest.raises(ValidationError) as err:
            repo.add(Member(name="Ann"))

        assert err.value.messages == {
            "name": ["Member with name 'Ann' is already present."]
        }
        assert len(repo.query.all().items) == 1
