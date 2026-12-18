"""Print the error text for an empty item in a ``set[str]`` field.

The empty-value rule tests run this file under several ``PYTHONHASHSEED`` values.
"""

from protean import Aggregate, Domain
from protean.exceptions import ValidationError


def main() -> None:
    domain = Domain(name="Seeds")

    class Post(Aggregate):
        tags: set[str]

    domain.register(Post)
    domain.init(traverse=False)
    with domain.domain_context():
        try:
            Post(tags={"a", "b", ""})
        except ValidationError as exc:
            print(exc.messages["tags"][0])


if __name__ == "__main__":
    main()
