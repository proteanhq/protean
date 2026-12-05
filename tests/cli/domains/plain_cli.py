from protean import Domain

domain = Domain(name="PlainCLI")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


@domain.aggregate
class Thing:
    name: str
