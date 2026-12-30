from protean import Domain, ValueObject
from protean.fields import field

domain = Domain(name="Profiles")


# --8<-- [start:replace]
class Profile(ValueObject):
    name: str = field(max_length=50)
    nickname: str | None = field(max_length=50, default=None)


profile = Profile(name="Alice", nickname="Ali")
updated = profile.replace(nickname=None)

assert updated.nickname is None  # explicitly set to None
# --8<-- [end:replace]

domain.init()
