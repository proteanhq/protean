"""The memory provider stores the 128-bit integer that the ``uuid`` strategy makes.

The strategy makes that integer for an integer identity. ``Domain.init()`` accepts
the configuration because the provider can store it.
"""

from protean import Aggregate
from protean.domain import Domain
from protean.fields import Auto, String


class Tiny(Aggregate):
    title: String(max_length=50)


class Ticket(Aggregate):
    ticket_id: Auto(identifier=True, increment=True)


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


def test_an_increment_identifier_inits_on_memory():
    domain = Domain(name="IncrementOnMemory", config={"identity_type": "integer"})
    try:
        domain.register(Ticket)
        domain.init(traverse=False)
    finally:
        domain.close()
