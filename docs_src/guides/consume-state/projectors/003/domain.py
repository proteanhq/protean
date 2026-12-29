# --8<-- [start:elements]
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Accounts")


class User(Aggregate):
    email: str
    name: str


class UserRegistered(Event, part_of=User):
    user_id: str
    email: str
    name: str


class UserProfile(Projection):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


# --8<-- [end:elements]


# --8<-- [start:projector]
from protean import current_domain
from protean.exceptions import ObjectNotFoundError


class UserProfileProjector(Projector, projector_for=UserProfile, aggregates=[User]):
    @on(UserRegistered)
    def on_user_registered(self, event: UserRegistered):
        repository = current_domain.repository_for(UserProfile)

        # Check if profile already exists
        try:
            repository.get(event.user_id)
            # Profile already exists, skip creation
            return
        except ObjectNotFoundError:
            pass  # Expected case - create new profile

        profile = UserProfile(user_id=event.user_id, email=event.email, name=event.name)
        repository.add(profile)


# --8<-- [end:projector]

domain.init()
