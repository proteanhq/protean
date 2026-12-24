import pytest
import stages


@pytest.fixture(scope="session")
def stall() -> str:
    return stages.open_stall()


@pytest.fixture(scope="module")
def shop(request: pytest.FixtureRequest) -> str:
    return request.getfixturevalue("stall")


def test_first_in_market(shop: str) -> None:
    assert stages.count_stalls() == 1


def test_second_in_market(shop: str) -> None:
    assert stages.count_stalls() == 1
