"""A call to a ``@use_case`` method logs the method name."""

import logging

from protean import Aggregate, ApplicationService
from protean.core.application_service import use_case


class User(Aggregate):
    email: str


class UserServices(ApplicationService, part_of=User):
    @use_case
    def register(self, email: str) -> str:
        return email


def test_a_call_logs_the_method_name_at_info(test_domain, caplog):
    test_domain.register(User)
    test_domain.register(UserServices)
    test_domain.init(traverse=False)

    with caplog.at_level(logging.INFO, logger="protean.core.application_service"):
        UserServices().register(email="jane@example.com")

    assert [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name == "protean.core.application_service"
    ] == [("INFO", "Executing use case: register")]
