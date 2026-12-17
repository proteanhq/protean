import pytest

from protean import Projection, Projector
from protean.exceptions import IncorrectUsageError
from protean.utils import _fully_qualified_name

from .elements import Token, TokenProjector, User


class DuplicateProjector(Projector, projector_for=Token, aggregates=[User]):
    pass


class DummyProjection(Projection):
    pass


class DummyProjector(Projector, projector_for=DummyProjection, aggregates=[User]):
    pass


def test_registering_a_projector_manually(test_domain):
    try:
        test_domain.register(TokenProjector)
    except Exception:
        pytest.fail("Failed to register a Projector manually")

    assert _fully_qualified_name(TokenProjector) in test_domain.registry.projectors


def test_registering_a_second_projector_for_the_same_projection(test_domain):
    test_domain.register(TokenProjector)
    try:
        test_domain.register(DuplicateProjector)
    except Exception:
        pytest.fail("Failed to register a second Projector for the same Projection")

    assert _fully_qualified_name(TokenProjector) in test_domain.registry.projectors
    assert _fully_qualified_name(DuplicateProjector) in test_domain.registry.projectors


def test_projection_has_to_be_registered_with_the_domain(test_domain):
    # The test never registers DummyProjection with the domain.
    test_domain.register(DummyProjector)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "`DummyProjection` is not a Projection, or is not registered in domain Test"
    )
