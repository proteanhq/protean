from protean import Aggregate, Entity
from protean.fields import HasOne, String

from ..publishing21 import publishing


class Account(Aggregate, domain=publishing):
    email: String(required=True, max_length=255, unique=True, identifier=True)
    password: String(required=True, max_length=255)
    username: String(max_length=255, unique=True)
    author = HasOne("Author")


class Author(Entity, domain=publishing, part_of=Account):
    first_name: String(required=True, max_length=25)
    last_name: String(max_length=25)
