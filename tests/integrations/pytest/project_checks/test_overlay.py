import os

from overlay_domain import domain


def test_the_domain_applies_the_expected_overlay():
    assert domain.config["custom"]["greeting"] == os.environ["EXPECTED_GREETING"]
