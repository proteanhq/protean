from protean import Aggregate


class Marked(Aggregate):
    __protean_framework_built__ = True

    name: str | None = None
