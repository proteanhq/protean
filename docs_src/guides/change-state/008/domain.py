# --8<-- [start:full]
from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Event,
    current_domain,
    use_case,
)
from protean.fields import auto, field

auth = Domain(name="Auth")


type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    status: str = field(choices=["INACTIVE", "ACTIVE", "ARCHIVED"], default="INACTIVE")

    @classmethod
    def register(cls, email: str, name: str):
        user = cls(email=email, name=name)
        user.raise_(Registered(user_id=user.user_id, email=user.email, name=user.name))

        return user

    def activate(self):
        self.status = "ACTIVE"


class Registered(Event, part_of=User):
    user_id: UserId
    email: str | None = None
    name: str | None = None


class UserApplicationServices(ApplicationService, part_of=User):
    @use_case
    def register_user(self, email: str, name: str) -> UserId:
        user = User.register(email, name)
        current_domain.repository_for(User).add(user)

        return user.user_id

    @use_case
    def activate_user(self, user_id: UserId) -> None:
        user = current_domain.repository_for(User).get(user_id)
        user.activate()
        current_domain.repository_for(User).add(user)


auth.init()
# --8<-- [end:full]


# --8<-- [start:call]
def register_and_activate():
    user_service = UserApplicationServices()
    user_id = user_service.register_user(email="john@example.com", name="John Doe")
    user_service.activate_user(user_id=user_id)
    return user_id


# --8<-- [end:call]
