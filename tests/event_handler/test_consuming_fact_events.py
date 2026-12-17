import pytest

from protean import Aggregate, EventHandler, Projection
from protean.fields import String
from protean.utils.eventing import Message
from protean.utils.mixins import handle


class User(Aggregate, fact_events=True):
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(choices=["ACTIVE", "ARCHIVED"])


class UserProjection(Projection):
    id: String(identifier=True)
    name: String(max_length=50, required=True)
    email: String(required=True)
    status: String(required=True)


class ManageUserProjection(EventHandler):
    @handle("Test.UserFact.v1")
    def record_user_fact_event(self, message: Message) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.init(traverse=False)
