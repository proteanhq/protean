import pytest

from tests.conformance.test_every_flag_is_tested import SyntheticCapabilities as Caps


@pytest.mark.requires(Caps.ALPHA)
def test_alpha():
    pass


@pytest.mark.requires(Caps.BETA, Caps.GAMMA)
def test_beta_and_gamma():
    pass


class TestDelta:
    @pytest.mark.requires_any(Caps.DELTA, Caps.ALPHA)
    def test_delta_or_alpha(self):
        pass


def test_ungated():
    pass
