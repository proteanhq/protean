import pytest

from tests.conformance.test_every_flag_is_tested import SyntheticCapabilities as Caps


@pytest.mark.requires(Caps.GAMMA | Caps.DELTA)
def test_union():
    pass
