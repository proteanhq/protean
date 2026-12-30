import httpx

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="ProfileSync")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"

# --8<-- [start:aggregates]
FLAGS_FOR_TIER = {
    "free": [],
    "pro": ["exports"],
    "team": ["exports", "sso"],
}


type SubscriberId = str


class SubscriberSyncRequested(Event, part_of="Subscriber"):
    subscriber_id: SubscriberId


type ProfileSnapshotId = str


class ProfileSnapshotStored(Event, part_of="ProfileSnapshot"):
    snapshot_id: ProfileSnapshotId
    subscriber_id: SubscriberId


class ProfileSnapshot(Aggregate):
    snapshot_id: ProfileSnapshotId = auto(identifier=True)
    subscriber_id: SubscriberId
    email: str
    name: str
    tier: str
    seats: int

    @classmethod
    def from_payload(cls, subscriber_id, payload):
        return cls(
            subscriber_id=subscriber_id,
            email=payload["email"],
            name=payload["name"],
            tier=payload["plan"]["tier"],
            seats=payload["plan"]["seats"],
        )

    def store(self):
        self.raise_(
            ProfileSnapshotStored(
                snapshot_id=self.snapshot_id, subscriber_id=self.subscriber_id
            )
        )


class Subscriber(Aggregate):
    subscriber_id: SubscriberId = auto(identifier=True)
    email: str | None = None
    name: str | None = None
    tier: str = "free"
    seats: int = 1
    flags: list[str] = field(default_factory=list)
    applied_snapshot_ids: list[ProfileSnapshotId] = field(default_factory=list)

    def request_sync(self):
        self.raise_(SubscriberSyncRequested(subscriber_id=self.subscriber_id))

    def update_contact(self, email, name):
        self.email = email
        self.name = name

    def change_plan(self, tier, seats):
        self.tier = tier
        self.seats = seats

    def set_flags_for_tier(self):
        self.flags = list(FLAGS_FOR_TIER[self.tier])

    def record_snapshot(self, snapshot_id):
        self.applied_snapshot_ids = [*self.applied_snapshot_ids, snapshot_id]


# --8<-- [end:aggregates]


# --8<-- [start:fetch]
BILLING_URL = "https://billing.example.com"


class ProfileFetch(EventHandler, part_of=Subscriber):
    @handle(SubscriberSyncRequested)
    def fetch_snapshot(self, event):
        # The fetch comes before any repository access, so no transaction is open.
        payload = httpx.get(f"{BILLING_URL}/subscribers/{event.subscriber_id}").json()

        repo = current_domain.repository_for(ProfileSnapshot)
        snapshot = ProfileSnapshot.from_payload(event.subscriber_id, payload)
        snapshot.store()  # raises ProfileSnapshotStored
        repo.add(snapshot)


# --8<-- [end:fetch]


# --8<-- [start:sync]
class ApplyProfileSnapshot(Command, part_of=Subscriber):
    subscriber_id: SubscriberId = field(identifier=True)
    snapshot_id: ProfileSnapshotId


class ProfileSnapshotHandler(EventHandler, part_of=ProfileSnapshot):
    @handle(ProfileSnapshotStored)
    def apply_to_subscriber(self, event: ProfileSnapshotStored):
        current_domain.process(
            ApplyProfileSnapshot(
                subscriber_id=event.subscriber_id, snapshot_id=event.snapshot_id
            )
        )


class SubscriberCommandHandler(CommandHandler, part_of=Subscriber):
    @handle(ApplyProfileSnapshot)
    def apply_snapshot(self, command: ApplyProfileSnapshot):
        repo = current_domain.repository_for(Subscriber)
        subscriber = repo.get(command.subscriber_id)
        if command.snapshot_id in subscriber.applied_snapshot_ids:
            return  # This snapshot was already applied

        snapshot = current_domain.repository_for(ProfileSnapshot).get(
            command.snapshot_id
        )
        subscriber.update_contact(snapshot.email, snapshot.name)
        subscriber.change_plan(snapshot.tier, snapshot.seats)  # sets the tier
        subscriber.set_flags_for_tier()  # reads the tier
        subscriber.record_snapshot(command.snapshot_id)
        repo.add(subscriber)


# --8<-- [end:sync]

domain.init()
