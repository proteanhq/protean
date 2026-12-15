from protean import Aggregate, Domain

domain = Domain(name="PlainCLI")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


class Thing(Aggregate):
    name: str
