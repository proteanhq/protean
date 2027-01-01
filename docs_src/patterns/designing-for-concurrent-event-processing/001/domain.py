from protean import Aggregate, Domain, Event, EventHandler, Repository, handle
from protean.fields import field
from protean.utils.globals import current_domain

domain = Domain(name="Hubspot")
domain.config["event_processing"] = "sync"


# --8<-- [start:model]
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


# --8<-- [end:model]


# --8<-- [start:single_handler]
from typing import cast


class HubspotClientHandler(EventHandler, part_of=Client):
    @handle(HubspotClientCreated)
    def on_created(self, event: HubspotClientCreated):
        repo = current_domain.repository_for(Client)
        client = Client(hubspot_id=event.hubspot_id, name=event.name)
        repo.add(client)

    @handle(HubspotAssociationChanged)
    def on_association_changed(self, event: HubspotAssociationChanged):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(event.hubspot_id)
        # No "find or create": the Client was created by on_created,
        # which ran first because events are ordered within a handler
        client.update_contacts(event.contacts)
        repo.add(client)


# --8<-- [end:single_handler]

domain.init()
