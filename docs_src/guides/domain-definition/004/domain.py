# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()
domain.config["databases"] = {
    "default": {
        "provider": "sqlite",
        "database_uri": "sqlite:///test.db",
    },
    "archive": {
        "provider": "sqlite",
        "database_uri": "sqlite:///archive.db",
    },
}


class User(Aggregate, database="archive"):
    name: str | None = field(max_length=30, default=None)
    email: str
    timezone: str | None = field(max_length=30, default=None)


# --8<-- [end:full]

domain.init()
