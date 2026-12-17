import pytest

from protean import Projection, Projector
from protean.exceptions import IncorrectUsageError
from protean.utils import _fully_qualified_name

from .elements import Token, TokenProjector, User


def test_registering_a_projector_manually(test_domain):
    try:
        test_domain.register(TokenProjector, projector_for=Token, aggregates=[User])
    except Exception:
        pytest.fail("Failed to register a Projector manually")

    assert _fully_qualified_name(TokenProjector) in test_domain.registry.projectors


def test_registering_a_projector_via_annotation(test_domain):
    try:

        class DuplicateProjector(Projector, projector_for=Token, aggregates=[User]):
            pass

        test_domain.register(DuplicateProjector)

    except Exception:
        pytest.fail("Failed to register a Projector via annotation")

    assert _fully_qualified_name(DuplicateProjector) in test_domain.registry.projectors


def test_projection_has_to_be_registered_with_the_domain(test_domain):
    class DummyProjection(Projection):
        pass

    class DummyProjector(Projector, projector_for=DummyProjection, aggregates=[User]):
        pass

    # The test never registers DummyProjection with the domain.
    test_domain.register(DummyProjector)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert exc.value.args[0] == (
        "`DummyProjection` is not a Projection, or is not registered in domain Test"
    )
