from protean import Aggregate


def make_aggregate() -> type:
    class Late(Aggregate):
        name: str | None = None

    return Late
