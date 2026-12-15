from datetime import datetime

from protean import Aggregate, Repository
from protean.fields import DateTime, Integer, String


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


class PersonRepository(Repository, part_of=Person):
    pass


class User(Aggregate):
    email: String(max_length=255, required=True, unique=True)
    password: String(max_length=3026)
