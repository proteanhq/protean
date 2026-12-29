# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Task(Aggregate):
    title: str = field(max_length=200)


def main():
    domain.init()

    with domain.domain_context():
        repo = domain.repository_for(Task)
        repo.add(Task(title="Write documentation"))


if __name__ == "__main__":
    main()
# --8<-- [end:full]

domain.init()
