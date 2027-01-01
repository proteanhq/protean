from protean import Aggregate, Domain, Event, EventHandler, Repository, handle
from protean.fields import field
from protean.utils.globals import current_domain

domain = Domain(name="Hubspot")
domain.config["event_processing"] = "sync"


# --8<-- [start:aggregate]
class Client(Aggregate):
    hubspot_id: str = field(max_length=255, unique=True)
    name: str | None = field(max_length=200, default=None)
    contacts: list[str] = field(default_factory=list)

    def update_contacts(self, contacts: list[str]) -> None:
        self.contacts = contacts  # Set-based, naturally idempotent


class ClientRepository(Repository, part_of=Client):
    def get_by_hubspot_id(self, hubspot_id: str) -> Client:
        return self.find_by(hubspot_id=hubspot_id)

    def exists_for(self, hubspot_id: str) -> bool:
        return self.query.filter(hubspot_id=hubspot_id).count() > 0


# --8<-- [end:aggregate]


class HubspotClientCreated(Event, part_of=Client):
    hubspot_id: str
    name: str


class HubspotAssociationChanged(Event, part_of=Client):
    hubspot_id: str
    contacts: list[str] = field(default_factory=list)


# --8<-- [start:handler]
from typing import cast


class HubspotClientHandler(EventHandler, part_of=Client):
    @handle(HubspotClientCreated)
    def on_created(self, event: HubspotClientCreated):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        if repo.exists_for(event.hubspot_id):
            return  # An earlier delivery already created this Client

        # Two runs can both pass the check above. The unique constraint
        # makes the second write fail (a ValidationError at add, or a
        # TransactionError at commit), so no duplicate is written and
        # that run's transaction rolls back.
        repo.add(Client(hubspot_id=event.hubspot_id, name=event.name))

    @handle(HubspotAssociationChanged)
    def on_association_changed(self, event: HubspotAssociationChanged):
        repo = cast(ClientRepository, current_domain.repository_for(Client))
        client = repo.get_by_hubspot_id(event.hubspot_id)
        client.update_contacts(event.contacts)
        repo.add(client)


# --8<-- [end:handler]

domain.init()
