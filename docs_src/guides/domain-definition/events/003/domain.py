# --8<-- [start:full]
import json

from protean import Aggregate, Domain, Entity
from protean.fields import auto, field

domain = Domain(name="Authentication")

type UserId = str


class User(Aggregate, fact_events=True):
    user_id: UserId = auto(identifier=True)
    name: str = field(max_length=50)
    email: str
    status: str | None = field(choices=["ACTIVE", "ARCHIVED"], default=None)

    account: "Account | None" = None


class Account(Entity, part_of=User):
    password_hash: str | None = field(max_length=512, default=None)


domain.init()
with domain.domain_context():
    user = User(name="John Doe", email="john.doe@example.com")

    # Persist the user
    domain.repository_for(User).add(user)

    event_message = domain.event_store.read(
        f"authentication::user-fact-{user.user_id}"
    )[0]
    event = event_message.to_domain_object()

    print(json.dumps(event.to_dict(), indent=4))

    """ Output:
    {
        "user_id": "532ab8bd-f5de-448e-8ac9-439e05b522ed",
        "name": "John Doe",
        "email": "john.doe@example.com",
        "status": null,
        "account": null,
        "_metadata": {
            "headers": {
                "id": "authentication::user-fact-532ab8bd-f5de-448e-8ac9-439e05b522ed-0.1",
                "time": "2027-01-01T19:28:27.946748+00:00",
                "type": "Authentication.UserFactEvent.v1",
                "stream": "authentication::user-fact-532ab8bd-f5de-448e-8ac9-439e05b522ed",
                "traceparent": null,
                "idempotency_key": null,
                "deadline": null
            },
            "envelope": {
                "specversion": "1.0",
                "checksum": "c58faa0995e369e31635dd8287d37913b44719c2d7afee2a955f495fe8a09f04"
            },
            "domain": {
                "fqn": "abc.UserFactEvent",
                "kind": "EVENT",
                "origin_stream": null,
                "stream_category": "authentication::user",
                "version": 1,
                "sequence_id": "0.1",
                "asynchronous": true,
                "expected_version": null,
                "priority": 0,
                "correlation_id": null,
                "causation_id": null
            },
            "event_store": {
                "global_position": 1,
                "position": 0
            },
            "extensions": {}
        }
    }
    """
# --8<-- [end:full]
