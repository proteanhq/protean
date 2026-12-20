"""Skip the git step that copier runs after each file it renders."""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest


@contextmanager
def no_git_call_per_file() -> Iterator[None]:
    """Render projects without copier's ``git config`` call for each file.

    copier copies a file's executable bit to the git index of the folder it
    renders into. The tests render into folders outside any git repository, where
    the step changes nothing and starts one process per file. Does nothing when
    copier is missing or has no such step.
    """
    try:
        from copier._main import Worker
    except ImportError:
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            Worker,
            "_sync_git_index_executable_bit",
            lambda *args: None,
            raising=False,
        )
        yield
