"""The memory provider stores the 128-bit integer that the ``uuid`` strategy makes.

The strategy makes that integer for an integer identity. ``Domain.init()`` accepts
the configuration because the provider can store it.
"""

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field


class Tiny(Aggregate):
    title: str | None = field(max_length=50, default=None)


def test_an_integer_identity_under_the_uuid_strategy_saves_on_memory():
    domain = Domain(name="IntegerIdentityOnMemory", config={"identity_type": "integer"})
    try:
        domain.register(Tiny)
        domain.init(traverse=False)
        with domain.domain_context():
            tiny = Tiny(title="first")
            domain.repository_for(Tiny).add(tiny)
            loaded = domain.repository_for(Tiny).get(tiny.id)

        assert int(loaded.id) >= 2**64
        assert loaded.title == "first"
    finally:
        domain.close()
