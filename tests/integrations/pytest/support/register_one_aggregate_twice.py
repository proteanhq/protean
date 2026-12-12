"""Two tests register one module-level aggregate in the plugin's ``test_domain``.

``TestEachTestDomainReleasesItsClasses`` copies this file into a temporary
directory as a test file and runs it under the conformance plugin.
"""

from protean import Aggregate, Domain
from protean.fields import String


class Ticket(Aggregate):
    title = String()


def _save_and_load(test_domain: Domain) -> None:
    test_domain.register(Ticket)
    test_domain.init(traverse=False)
    ticket = Ticket(title="Printer")
    test_domain.repository_for(Ticket).add(ticket)

    assert test_domain.repository_for(Ticket).get(ticket.id).title == "Printer"


def test_first_registration(test_domain: Domain) -> None:
    _save_and_load(test_domain)


def test_second_registration(test_domain: Domain) -> None:
    _save_and_load(test_domain)
