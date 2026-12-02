import pytest

from tests.docs.guides.change_state.failing import RepositoryThatFailsAfterAdd


@pytest.fixture
def add_fails(monkeypatch):
    """Return a function that makes a domain's repositories raise in ``add()``.

    The ``add()`` of each repository from ``repository_for`` raises after it
    stores the aggregate.
    """

    def install(domain):
        real = domain.repository_for
        monkeypatch.setattr(
            domain,
            "repository_for",
            lambda cls: RepositoryThatFailsAfterAdd(real(cls)),
        )

    return install
