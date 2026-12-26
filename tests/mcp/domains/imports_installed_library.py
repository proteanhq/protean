from mcp_installed_library_2860.limits import NAME_LENGTH

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Consumer")


class Account(Aggregate):
    name = String(max_length=NAME_LENGTH)
