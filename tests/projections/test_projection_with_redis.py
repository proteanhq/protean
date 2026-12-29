from protean import Projection
from protean.fields import auto, field


class Person(Projection):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21
