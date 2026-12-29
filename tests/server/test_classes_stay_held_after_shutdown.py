"""The Engine shutdown and the supervisor's guard close adapters and keep the classes held."""

import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.cli import _refuse_event_store_subscriptions
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.server import Engine
from protean.server.supervisor import Supervisor
from protean.utils.class_form import HELD_BY
from protean.utils.eventing import Message

pytestmark = pytest.mark.no_test_domain


class Ticket(Aggregate):
    title: str | None = None


class OpenTicket(Command, part_of=Ticket):
    ticket_id: str = field(identifier=True)
    title: str | None = None


class TicketCommands(CommandHandler, part_of=Ticket):
    @handle(OpenTicket)
    def open(self, command: OpenTicket) -> None:
        current_domain.repository_for(Ticket).add(
            Ticket(id=command.ticket_id, title=command.title)
        )


@pytest.fixture
def helpdesk() -> Iterator[Domain]:
    domain = Domain(name="Helpdesk")
    domain.config["command_processing"] = "sync"
    domain.register(Ticket)
    domain.register(OpenTicket)
    domain.register(TicketCommands)
    domain.init(traverse=False)
    yield domain
    domain.close()


class TestEngineShutdown:
    def test_keeps_the_classes_held(self, helpdesk: Domain) -> None:
        with helpdesk.domain_context():
            command = helpdesk._command_processor.enrich(
                OpenTicket(ticket_id="t-1", title="Printer"), asynchronous=True
            )
            engine = Engine(helpdesk, test_mode=True)
            handled = engine.loop.run_until_complete(
                engine.handle_message(
                    TicketCommands, Message.from_domain_object(command)
                )
            )
            engine.loop.run_until_complete(engine.shutdown())

            assert handled is True

            assert not helpdesk._closed
            assert helpdesk.repository_for(Ticket).get("t-1").title == "Printer"

        other = Domain(name="Other")
        with pytest.raises(
            IncorrectUsageError, match="registered in domain `Helpdesk`"
        ):
            other.register(Ticket)
        assert Ticket.__dict__[HELD_BY] is helpdesk


GUARDED_DOMAIN = Path(__file__).parent / "guarded_checks" / "guarded_domain.py"


@pytest.fixture
def guarded_module(tmp_path: Path) -> Iterator[tuple[str, str]]:
    """Write a domain module and return its path and module name."""
    name = f"guarded_domain_{uuid4().hex}"
    path = tmp_path / f"{name}.py"
    shutil.copyfile(GUARDED_DOMAIN, path)
    yield str(path), name
    module = sys.modules.pop(name, None)
    domain = getattr(module, "domain", None)
    if domain is not None:
        domain.close()


class TestSupervisorGuard:
    def test_keeps_the_classes_held(self, guarded_module: tuple[str, str]) -> None:
        path, name = guarded_module

        Supervisor(domain_path=path, num_workers=2)._guard_event_store_single_writer()

        module = sys.modules[name]
        assert module.Lamp.meta_.stream_category == "guarded::lamp"
        assert module.domain._closed is False
        assert module.Lamp.__dict__[HELD_BY] is module.domain
        with pytest.raises(IncorrectUsageError, match="registered in domain `Guarded`"):
            Domain(name="Other").register(module.Lamp)


class TestWorkersGuard:
    def test_keeps_the_classes_held(self) -> None:
        archive = Domain(name="Archive")
        archive.register(Ticket)
        try:
            _refuse_event_store_subscriptions(archive, "archive", workers=2)

            assert archive._closed is False
            assert Ticket.__dict__[HELD_BY] is archive
            with pytest.raises(
                IncorrectUsageError, match="registered in domain `Archive`"
            ):
                Domain(name="Other").register(Ticket)
        finally:
            archive.close()
