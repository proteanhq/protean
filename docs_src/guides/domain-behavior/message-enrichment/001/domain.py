from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field

domain = Domain()

# --8<-- [start:user]
type UserId = str


class UserRegistered(Event, part_of="User"):
    user_id: UserId
    email: str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    email: str

    def register(self):
        self.raise_(UserRegistered(user_id=self.user_id, email=self.email))


# --8<-- [end:user]


class RegisterUser(Command, part_of=User):
    user_id: UserId = field(identifier=True)
    email: str


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(RegisterUser)
    def register_user(self, command):
        pass


# --8<-- [start:functional]
from protean.utils.globals import g


def get_current_user():
    return g.get("current_user")


def get_current_tenant_id():
    return g.get("tenant_id")


# Functional registration
def add_user_context(event, aggregate):
    """Enrich every event with the current user."""
    user = get_current_user()
    return {
        "user_id": user.id if user else "system",
        "tenant_id": get_current_tenant_id(),
    }


domain.register_event_enricher(add_user_context)
# --8<-- [end:functional]


# --8<-- [start:decorator]
def get_client_ip():
    return g.get("client_ip")


# Decorator registration
@domain.event_enricher
def add_audit_context(event, aggregate):
    return {"ip_address": get_client_ip()}


# --8<-- [end:decorator]


# --8<-- [start:command]
def get_request_id():
    return g.get("request_id")


@domain.command_enricher
def add_request_context(command):
    return {
        "request_id": get_request_id(),
        "ip_address": get_client_ip(),
    }


# --8<-- [end:command]


# --8<-- [start:extensions]
def show_extensions(user):
    user.register()
    event = user._events[0]
    print(event._metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}


# --8<-- [end:extensions]


# --8<-- [start:round_trip]
from protean.utils.eventing import Message


def round_trip(event):
    message = Message.from_domain_object(event)
    msg_dict = message.to_dict()
    print(msg_dict["metadata"]["extensions"])
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}

    # Deserialize back
    restored = Message.deserialize(msg_dict)
    assert restored.metadata is not None
    print(restored.metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}


# --8<-- [end:round_trip]


# --8<-- [start:test]
def test_events_carry_the_tenant():
    with domain.domain_context(tenant_id="acme-corp"):
        user = User(email="jane@example.com")
        user.register()

    extensions = user._events[0]._metadata.extensions
    assert extensions["tenant_id"] == "acme-corp"


# --8<-- [end:test]

domain.init()
