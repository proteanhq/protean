"""Fixture: an element is a subtype of its Protean base class.

The class form makes the class a subclass of its base at runtime, and the
plugin tells mypy the same. An element is then accepted wherever the
framework's signatures name the base class, ``isinstance`` narrows to it, and
the base's properties bind to it.
"""

from typing import Any, ClassVar
from typing import ClassVar as CV

from pydantic import BaseModel

from protean import Aggregate, Command, Projection, ValueObject
from protean.domain import Domain
from protean.fields import Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Strict")


class Plain(ValueObject, domain=domain):
    score: int = Integer(required=True)


class Auditable(Aggregate, abstract=True, domain=domain):
    changed_by: str | None = String()


class Thing(Aggregate, domain=domain):
    name: str | None = String()
    plain: Plain | None = ValueObjectField(Plain)


# An aggregate that extends an abstract aggregate takes the
# fields of both by keyword.
class Account(Auditable, domain=domain):
    customer_id: str = String(required=True)


class Leaderboard(Projection, domain=domain):
    account_id: str = Identifier(identifier=True)
    points: int | None = Integer()


# The value object factory takes the element class.
rating = ValueObjectField(Plain)
reveal_type(rating)  # R: Plain | None

# A registered value object is a ValueObject.
vo: ValueObject = Plain(score=1)

# Cache entry points take a projection, class and instance.
cache = domain.cache_for(Leaderboard)
cache.add(Leaderboard(account_id="a1", points=3))
cache.remove(Leaderboard(account_id="a1"))
domain.projectors_for(Leaderboard)

# Repository and view entry points take element classes too.
repository = domain.repository_for(Thing)
repository.add(Thing(name="x"))
view = domain.view_for(Leaderboard)

thing = Thing(name="x")
account = Account(customer_id="c1", changed_by="admin")
reveal_type(account.changed_by)  # R: str | None
Account(customer="c1")  # E: call-arg
reveal_type(thing.state_.is_persisted)  # R: bool


def mark(aggregate: Aggregate, anything: Any) -> None:
    # A property of the base binds to a registered and an abstract aggregate.
    if isinstance(aggregate, Auditable):
        reveal_type(aggregate)  # R: Auditable
        reveal_type(aggregate.state_.is_persisted)  # R: bool
    if isinstance(anything, Auditable):
        reveal_type(anything.state_.is_persisted)  # R: bool


# An element extending an element with no fields still
# checks its own keywords.
class Marker(ValueObject, domain=domain):
    pass


class Score(Marker, domain=domain):
    value: int = Integer(required=True)


Score(value=1)
Score(valu=1)  # E: call-arg


# A plain annotation is a pydantic field at runtime, so it is a keyword too.
class Rename(Command, part_of=Thing, domain=domain):
    name: str
    reason: str | None


reveal_type(Rename(name="new").name)  # R: str
Rename(name="new", reason="typo")
Rename(nam="new")  # E: call-arg


# A hand-written ``__init__`` is kept.
class Pair(ValueObject, domain=domain):
    left: int = Integer(required=True)

    def __init__(self, left: int) -> None:
        super().__init__(left=left)


Pair(1)


# A subclass of a hand-written ``__init__`` inherits it at runtime, so its own
# fields are not keywords.
class Handmade(Aggregate, domain=domain):
    def __init__(self, *, left: int = 0) -> None:
        super().__init__()


class HandmadeChild(Handmade, domain=domain):
    right: int | None = Integer()


HandmadeChild(left=1)
HandmadeChild(right=1)  # E: call-arg


# A parent that subclasses its base with no domain gets an ``__init__``
# from the dataclass transform, and a registered child adds its own fields.
class Transformed(Aggregate):
    left: int | None = Integer()


class TransformedChild(Transformed, domain=domain):
    right: int | None = Integer()


TransformedChild(left=1, right=2)
TransformedChild(rght=2)  # E: call-arg


# A class with two such parents takes the fields of both.
class Other(Aggregate):
    other: int | None = Integer()


class Both(Transformed, Other, domain=domain):
    own: int | None = Integer()


Both(left=1, other=2, own=3)
Both(othr=2)  # E: call-arg


# An annotation with a default is a keyword like one without.
class Label(ValueObject, domain=domain):
    label: str = "unset"
    size: int = 0


Label(label="x", size=2)
Label(lable="x")  # E: call-arg


# Private names and class variables are not constructor keywords.
class Tag(Command, part_of=Thing, domain=domain):
    label: str
    _cache: str
    KIND: ClassVar[str]


Tag(label="x")
Tag(_cache="x")  # E: call-arg
Tag(KIND="x")  # E: call-arg


# A class variable imported under another name is still not a keyword.
class Badge(Command, part_of=Thing, domain=domain):
    label: str
    KIND: CV[str] = "badge"


Badge(label="x")
Badge(KIND="x")  # E: call-arg


# The decorator rebuilds the class on its Protean base alone, so the class's
# own bases are dropped at runtime and for mypy.
class Greeter:
    def hello(self) -> str:
        return "hello"


@domain.aggregate
class Greeted(Greeter):
    name: str | None = String()


@domain.value_object
class Legacy(BaseModel):
    code: str = String(required=True)


Greeted().hello()  # E: attr-defined
reveal_type(Legacy(code="x").to_dict())  # R: dict[str, Any]
