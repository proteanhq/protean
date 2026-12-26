from protean import Domain
from protean.fields import String

domain = Domain(name="Edited", root_path="no-such-folder")


@domain.aggregate
class Account:
    name = String(max_length=50)
