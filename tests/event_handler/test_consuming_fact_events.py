import pytest

from protean import Aggregate, EventHandler, Projection
from protean.fields import field
from protean.utils.eventing import Message
from protean.utils.mixins import handle


class User(Aggregate, fact_events=True):
    name: str = field(max_length=50)
    email: str
    status: str | None = field(choices=["ACTIVE", "ARCHIVED"], default=None)


class UserProjection(Projection):
    id: str = field(identifier=True, max_length=255)
    name: str = field(max_length=50)
    email: str
    status: str


class ManageUserProjection(EventHandler):
    @handle("Test.UserFact.v1")
    def record_user_fact_event(self, message: Message) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.init(traverse=False)
