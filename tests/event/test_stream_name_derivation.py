from protean import Aggregate, Event
from protean.fields import field


class User(Aggregate):
    email: str | None = None
    name: str | None = None


class UserWithStreamCategory(Aggregate, stream_category="authentication"):
    email: str | None = None
    name: str | None = None


class UserLoggedIn(Event, part_of=User):
    user_id: str = field(identifier=True)


class UserWithStreamCategoryLoggedIn(Event, part_of=UserWithStreamCategory):
    user_id: str = field(identifier=True)


def test_stream_category_from_part_of(test_domain):
    test_domain.register(User)
    test_domain.register(UserLoggedIn)

    assert UserLoggedIn.meta_.part_of.meta_.stream_category == "test::user"


def test_stream_category_from_explicit_stream_category_in_aggregate(test_domain):
    test_domain.register(UserWithStreamCategory)
    test_domain.register(UserWithStreamCategoryLoggedIn)

    assert (
        UserWithStreamCategoryLoggedIn.meta_.part_of.meta_.stream_category
        == "test::authentication"
    )
