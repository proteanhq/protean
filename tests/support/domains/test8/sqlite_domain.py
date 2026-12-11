"""A domain configured for an in-memory SQLite database.

It serves tests that load a domain with config, such as Dockerfile generation.
"""

from protean.domain import Domain

domain = Domain(name="SQLite-Domain")


domain.config["databases"] = {
    "default": {
        "provider": "sqlite",
        "database_uri": "sqlite:///:memory:",
    }
}
