from protean import Aggregate, Entity
from protean.fields import field

from ..publishing21 import publishing


class Account(Aggregate, domain=publishing):
    email: str = field(identifier=True, max_length=255, unique=True)
    password: str = field(max_length=255)
    username: str | None = field(max_length=255, unique=True, default=None)
    author: "Author | None" = field(via="account_email", default=None)


class Author(Entity, domain=publishing, part_of=Account):
    first_name: str = field(max_length=25)
    last_name: str | None = field(max_length=25, default=None)
