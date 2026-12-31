from datetime import datetime

from protean import Aggregate, Entity
from protean.fields import FieldSpec, field
from protean.fields.association import _HasMany, _HasOne


class Post(Aggregate):
    title: str = field(max_length=1000)
    slug: str = field(max_length=1024)
    content: str
    posted_at: datetime = field(default_factory=datetime.now)

    post_meta: "PostMeta | None" = None
    comments: list["Comment"] = field(default_factory=list)


class PostMeta(Entity, part_of=Post):
    likes: int = 0


class Comment(Entity, part_of=Post):
    content: str
    commented_at: datetime = field(default_factory=datetime.now)


class Team(Aggregate):
    name: str = field(max_length=100)
    members: list["Member"] = field(default_factory=list)


class Member(Entity, part_of=Team):
    name: str = field(max_length=100)
    score: int = 0


class Room(Aggregate):
    seats: list["Seat"] = field(default_factory=list)


class Seat(Entity, part_of=Room):
    label: str = field(max_length=10, unique=True)


class Hall(Aggregate):
    chairs: list["Chair"] = field(default_factory=list)


class Chair(Entity, part_of=Hall):
    name: str = field(max_length=10)
    next_id: str | None = None


# An annotated list refuses two children with one identity before the save. ``Wagon``
# and ``Crate`` use the hand-written descriptors, so the save sees both.
class Wagon(Aggregate):
    fitted = _HasMany("tests.repository.child_entities.Wheel", via="fitted_to")
    spare = _HasMany("tests.repository.child_entities.Wheel", via="spare_of")
    steering = _HasOne("tests.repository.child_entities.Wheel", via="steers")


class Wheel(Entity, part_of=Wagon):
    name: str = field(max_length=20)
    fitted_to: str | None = None
    spare_of: str | None = None
    steers: str | None = None
    next_id: str | None = None


class Crate(Aggregate):
    bottles = _HasMany("tests.repository.child_entities.Bottle")


class Bottle(Entity, part_of=Crate):
    number = FieldSpec(
        str, field_kind="auto", identifier=True, required=False, default=None
    )
    name: str = field(max_length=20)
