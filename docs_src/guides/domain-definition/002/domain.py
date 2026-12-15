# --8<-- [start:full]
import json

from protean import Aggregate
from protean.domain import Domain
from protean.fields import Date, String

publishing = Domain(name="Publishing")


class Post(Aggregate):
    name: String(max_length=50)
    created_on: Date()


publishing.init()

with publishing.domain_context():
    post = Post(name="My First Post", created_on="2024-01-01")
    print(json.dumps(post.to_dict(), indent=4))
# --8<-- [end:full]
