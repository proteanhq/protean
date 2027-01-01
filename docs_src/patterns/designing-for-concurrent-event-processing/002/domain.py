from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    ProcessManager,
    Repository,
    handle,
)
from protean.fields import field
from protean.utils.globals import current_domain

domain = Domain(name="Hubspot")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class Client(Aggregate):
    hubspot_id: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=200, default=None)
    contacts: list[str] = field(default_factory=list)

    def update_contacts(self, contacts: list[str]) -> None:
        self.contacts = contacts


class ClientRepository(Repository, part_of=Client):
    def get_by_hubspot_id(self, hubspot_id: str) -> Client:
        return self.find_by(hubspot_id=hubspot_id)


class HubspotClientCreated(Event, part_of=Client):
    hubspot_id: str
    name: str


class HubspotAssociationChanged(Event, part_of=Client):
    hubspot_id: str
    contacts: list[str] = field(default_factory=list)


# --8<-- [start:commands]
from typing import cast


class CreateClient(Command, part_of=Client):
    hubspot_id: str
    name: str


class UpdateClientContacts(Command, part_of=Client):
    hubspot_id: str
    contacts: list[str] = field(default_factory=list)


class ClientCommandHandler(CommandHandler, part_of=Client):
    @handle(CreateClient)
    def create(self, command: CreateClient):
        current_domain.repository_for(Client).add(
            Client(hubspot_id=command.hubspot_id, name=command.name)
        )

    @handle(UpdateClientContacts)
    def update_contacts(self, command: UpdateClientContacts):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(command.hubspot_id)
        client.update_contacts(command.contacts)
        repo.add(client)


# --8<-- [end:commands]


# --8<-- [start:process_manager]
class HubspotClientOnboarding(ProcessManager, stream_categories=["hubspot::client"]):
    hubspot_id: str = field(identifier=True)
    client_created: bool = False
    pending_contacts: list[str] = field(default_factory=list)

    @handle(HubspotClientCreated, start=True, correlate="hubspot_id")
    def on_created(self, event: HubspotClientCreated):
        if self.client_created:
            # A repeated delivery of the creation event
            return

        self.client_created = True
        self.hubspot_id = event.hubspot_id
        current_domain.process(
            CreateClient(hubspot_id=event.hubspot_id, name=event.name)
        )

        # Process any contacts that arrived before the client was created
        if self.pending_contacts:
            current_domain.process(
                UpdateClientContacts(
                    hubspot_id=self.hubspot_id,
                    contacts=self.pending_contacts,
                )
            )
            self.pending_contacts = []

    # start=True as well: the association event can be the first one to
    # arrive, and a process manager skips a non-start event it has no
    # instance for.
    @handle(HubspotAssociationChanged, start=True, correlate="hubspot_id")
    def on_association_changed(self, event: HubspotAssociationChanged):
        if not self.client_created:
            # Buffer: the client has not been created yet
            self.hubspot_id = event.hubspot_id
            self.pending_contacts = event.contacts
            return

        current_domain.process(
            UpdateClientContacts(
                hubspot_id=event.hubspot_id,
                contacts=event.contacts,
            )
        )


# --8<-- [end:process_manager]

domain.init()
