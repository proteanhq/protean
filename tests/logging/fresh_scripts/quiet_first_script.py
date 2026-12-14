import contextlib

from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain(name="Quiet")


class Person(Aggregate, domain=domain):
    name = String(required=True)


domain.init(traverse=False)

with domain.domain_context():
    with contextlib.suppress(ValidationError):
        Person()

print("done")
