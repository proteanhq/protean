from datetime import datetime

from protean import Aggregate, Entity
from protean.fields import field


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


class Wagon(Aggregate):
    fitted: list["Wheel"] = field(default_factory=list, via="fitted_to")
    spare: list["Wheel"] = field(default_factory=list, via="spare_of")


class Wheel(Entity, part_of=Wagon):
    name: str = field(max_length=20)
    fitted_to: str | None = None
    spare_of: str | None = None
