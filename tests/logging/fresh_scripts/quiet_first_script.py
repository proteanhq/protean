import contextlib

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain(name="Quiet")


@domain.aggregate
class Person:
    name = String(required=True)


domain.init(traverse=False)

with domain.domain_context():
    with contextlib.suppress(ValidationError):
        Person()

print("done")
