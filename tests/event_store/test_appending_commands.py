from uuid import uuid4

import pytest

from protean import Aggregate, Command
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field


class User(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class RegisterForUser(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


def test_command_submission_without_aggregate(test_domain):
    test_domain.register(User)
    test_domain.init(traverse=False)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(Register)

    assert (
        exc.value.args[0]
        == "Command `Register` needs to be associated with an aggregate or a stream"
    )


@pytest.mark.eventstore
def test_command_submission(test_domain):
    test_domain.register(User)
    test_domain.register(RegisterForUser)
    test_domain.init(traverse=False)

    identifier = str(uuid4())
    test_domain.process(
        RegisterForUser(
            user_id=identifier,
            email="john.doe@gmail.com",
            name="John Doe",
        )
    )

    messages = test_domain.event_store.read("test::user:command")

    assert len(messages) == 1
    assert messages[0].metadata.headers.stream == f"test::user:command-{identifier}"
