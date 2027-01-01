# --8<-- [start:full]
from enum import Enum

from protean import Aggregate, Domain, Event
from protean.fields import auto, field

domain = Domain(name="Authentication")

type UserId = str


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class UserActivated(Event, part_of="User"):
    user_id: UserId


class UserRenamed(Event, part_of="User"):
    user_id: UserId
    name: str = field(max_length=50)


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str
    status: UserStatus | None = None

    def activate(self) -> None:
        self.status = UserStatus.ACTIVE
        self.raise_(UserActivated(user_id=self.user_id))

    def change_name(self, name: str) -> None:
        self.name = name
        self.raise_(UserRenamed(user_id=self.user_id, name=name))


# --8<-- [end:full]

domain.init()
