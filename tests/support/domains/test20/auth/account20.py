from protean import Aggregate, Entity
from protean.fields import HasOne, String


class Account(Aggregate):
    email: String(required=True, max_length=255, unique=True, identifier=True)
    password: String(required=True, max_length=255)
    username: String(max_length=255, unique=True)
    author = HasOne("Author")


class Author(Entity, part_of=Account):
    first_name: String(required=True, max_length=25)
    last_name: String(max_length=25)
