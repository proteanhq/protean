from protean import Aggregate, ApplicationService, Domain, current_domain, use_case
from protean.fields import auto, field

domain = Domain(name="Auth")


type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    status: str = field(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")

    @classmethod
    def register(cls, email: str, name: str):
        return cls(email=email, name=name)

    def activate(self):
        self.status = "ACTIVE"


# --8<-- [start:service]
class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> UserId:
        user = User.register(email, name)
        current_domain.repository_for(User).add(user)
        return user.user_id  # Return the new entity's identifier

    @use_case
    def activate_user(self, user_id: UserId) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)
        # No return value needed for mutative operations

    @use_case
    def get_user(self, user_id: UserId) -> User:
        return current_domain.repository_for(User).get(user_id)


# --8<-- [end:service]

import pytest


@pytest.fixture
def test_domain():
    domain.init()
    with domain.domain_context():
        yield domain


# --8<-- [start:tests]
def test_register_user(test_domain):
    service = UserApplicationServices()
    user_id = service.register_user(email="jane@example.com", name="Jane Doe")

    assert user_id is not None
    user = test_domain.repository_for(User).get(user_id)
    assert user.email == "jane@example.com"
    assert user.status == "INACTIVE"


# --8<-- [end:tests]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        service = UserApplicationServices()
        user_id = service.register_user(email="john@example.com", name="John Doe")
        service.activate_user(user_id)
        print(service.get_user(user_id).status)  # ACTIVE
