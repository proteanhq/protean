# --8<-- [start:full]
import datetime
import json

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain(name="Publishing")


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None


publishing.init()

with publishing.domain_context():
    post = Post(name="My First Post", created_on=datetime.date(2024, 1, 1))
    print(json.dumps(post.to_dict(), indent=4))
# --8<-- [end:full]
