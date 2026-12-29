# isort: skip_file
# ruff: noqa: F401
import warehouse as sa
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Customer:
    name = String(referenced_as="full_name")
