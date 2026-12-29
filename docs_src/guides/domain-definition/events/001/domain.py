# --8<-- [start:full]
from enum import Enum

from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain(name="Authentication")


class UserStatus(Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class UserActivated(Event, part_of="User"):
    user_id: str


class UserRenamed(Event, part_of="User"):
    user_id: str
    name: str = field(max_length=50)


class User(Aggregate):
    name: str = field(max_length=50)
    email: str
    status: UserStatus | None = None

    def activate(self) -> None:
        self.status = UserStatus.ACTIVE.value
        self.raise_(UserActivated(user_id=self.id))

    def change_name(self, name: str) -> None:
        self.name = name
        self.raise_(UserRenamed(user_id=self.id, name=name))


# --8<-- [end:full]

domain.init()
