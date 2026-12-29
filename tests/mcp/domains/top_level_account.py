from protean import Domain
from protean.fields import field

domain = Domain(name="Edited", root_path="no-such-folder")


@domain.aggregate
class Account:
    name: str | None = field(max_length=50, default=None)
