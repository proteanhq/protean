from protean import Aggregate, Domain

domain = Domain(name="Opp")


class User(Aggregate, domain=domain):
    name: str | None = None
