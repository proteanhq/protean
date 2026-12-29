from protean import Aggregate


class Named(Aggregate, abstract=True):
    name: str | None = None
