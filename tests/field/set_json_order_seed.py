"""Print a ``set[str]`` field's iteration order and its ``to_dict()`` output as JSON.

The set order tests run this file under several ``PYTHONHASHSEED`` values.
"""

import json

from protean import Aggregate, Domain
from protean.fields import field


def main() -> None:
    domain = Domain(name="Seeded")

    class Tagged(Aggregate):
        tags: set[str] = field(default_factory=set)

    domain.register(Tagged)
    domain.init(traverse=False)
    with domain.domain_context():
        tags = {f"tag-{n}" for n in range(20)}
        print(json.dumps([list(tags), Tagged(tags=tags).to_dict()["tags"]]))


if __name__ == "__main__":
    main()
