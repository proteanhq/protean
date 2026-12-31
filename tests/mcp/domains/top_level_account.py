from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Edited", root_path="no-such-folder")


class Account(Aggregate, domain=domain):
    name: str | None = field(max_length=50, default=None)
