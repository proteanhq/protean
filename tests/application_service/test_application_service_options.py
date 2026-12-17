import pytest

from protean import Aggregate, ApplicationService
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import String


class User(Aggregate):
    email: String()
    name: String()


def test_that_base_command_handler_cannot_be_instantianted():
    with pytest.raises(NotSupportedError):
        ApplicationService()


def test_part_of_specified_during_registration(test_domain):
    class UserApplicationService(ApplicationService, part_of=User):
        pass

    test_domain.register(UserApplicationService)
    assert UserApplicationService.meta_.part_of == User


def test_part_of_defined_via_annotation(
    test_domain,
):
    class UserApplicationService(ApplicationService, part_of=User):
        pass

    test_domain.register(UserApplicationService)

    assert UserApplicationService.meta_.part_of == User


def test_part_of_is_mandatory(test_domain):
    class UserApplicationService(ApplicationService):
        pass

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(UserApplicationService)

    assert (
        exc.value.args[0]
        == "Application Service `UserApplicationService` needs to be associated with an aggregate"
    )
