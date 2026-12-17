import pytest

from protean import Projector
from protean.core.projector import on
from protean.utils import fqn

from .elements import LoggedIn, LoggedOut, Token, User


class TokenProjectorForProjectionName(
    Projector, projector_for="Token", aggregates=[User]
):
    @on(LoggedIn)
    def on_logged_in(self, event: LoggedIn):
        pass


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(LoggedIn)
    test_domain.register(LoggedOut)
    test_domain.register(Token)
    test_domain.register(TokenProjectorForProjectionName)

    test_domain.init(traverse=False)


def test_projection_class_resolution(test_domain):
    assert (
        test_domain.registry.projectors[
            fqn(TokenProjectorForProjectionName)
        ].cls.meta_.projector_for
        == Token
    )
