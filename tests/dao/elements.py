from datetime import datetime

from protean import Aggregate, Repository
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    created_at: datetime = field(default_factory=datetime.now)


class PersonRepository(Repository, part_of=Person):
    pass


class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    password: str | None = field(max_length=3026, default=None)
