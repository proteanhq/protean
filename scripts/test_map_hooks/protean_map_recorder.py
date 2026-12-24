"""Record which test opened which file during a test map run.

`scripts/test_map.py` sets the variables this module reads. Python runs it at
the start of each process, so it imports only the standard library.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Literal

REPO_VAR = "PROTEAN_TEST_MAP_REPO"
LOG_VAR = "PROTEAN_TEST_MAP_LOG"
# The test that runs now. A child process takes it from the environment, and the
# run's coverage config names it as the child's coverage context.
CONTEXT_VAR = "PROTEAN_TEST_MAP_CONTEXT"

# A shared fixture runs once for many tests. Its lines and reads go to a context
# with this prefix, and the map builder copies them to every test that used it.
FIXTURE_PREFIX = "fixture "

# Top folders that hold no tracked file.
SKIPPED_FOLDERS = frozenset({".git", ".test-audit", ".test-map", ".venv"})

# The code that opens a Python file to run it.
_LOADERS = frozenset(
    {
        "<frozen importlib._bootstrap_external>",
        "<frozen runpy>",
        "<frozen zipimport>",
    }
)


class Recorder:
    """Append each file that is read, and each shared fixture that is used, to a log.

    Args:
        repo: The repo root. Reads outside it are left out.
        log: The file that every process of the run appends to.
        context: The test, or the shared fixture, that runs now.
    """

    def __init__(self, repo: str, log: str, context: str = "") -> None:
        self._context = context
        self._repo = repo.rstrip(os.sep) + os.sep
        self._log = log
        self._written: set[tuple[str, str, str]] = set()

    def switch(self, context: str) -> None:
        """Make `context` the current one, here and in later child processes."""
        self._context = context
        os.environ[CONTEXT_VAR] = context

    def uses(self, context: str, fixture: str) -> None:
        """Record that `context` uses the shared fixture `fixture`."""
        self._write("uses", context, fixture)

    def audit(self, event: str, args: tuple[Any, ...]) -> None:
        """Record a file read. Installed with `sys.addaudithook`."""
        # A read outside every test, as when pytest imports the test files, maps
        # to no test.
        if event != "open" or not self._context:
            return
        path, _, flags = args
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if not isinstance(path, str) or flags & os.O_ACCMODE == os.O_WRONLY:
            return
        relative = self._relative(path)
        if relative is None:
            return
        if relative.endswith(".py") and _python_is_loading_code():
            return
        self._write("read", self._context, relative)

    def _relative(self, path: str) -> str | None:
        """Return the repo path of a file the file-read map holds, or None."""
        full = os.path.abspath(path)
        if not full.startswith(self._repo) or full.endswith(".pyc"):
            return None
        relative = full[len(self._repo) :].replace(os.sep, "/")
        top = relative.partition("/")[0]
        if top in SKIPPED_FOLDERS or (relative.endswith(".py") and top != "tests"):
            return None
        return relative

    def _write(self, kind: Literal["read", "uses"], context: str, value: str) -> None:
        entry = (kind, context, value)
        if entry in self._written:
            return
        self._written.add(entry)
        # One append per entry keeps the lines of every process whole, and an
        # entry survives a process that is killed.
        fd = os.open(self._log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (json.dumps(entry) + "\n").encode())
        finally:
            os.close(fd)


def _python_is_loading_code() -> bool:
    """Whether an import, or the start of a script, opened the file.

    Neither is a read of the text. The coverage map holds the lines that ran.
    """
    try:
        # The frame that called `Recorder.audit`.
        opener = sys._getframe(2)
    except ValueError:
        # Python opens the script it starts with before any frame exists.
        return True
    return opener.f_code.co_filename in _LOADERS


# The recorder of this process. None outside a test map run.
current: Recorder | None = None


def start_from_environment() -> None:
    """Install a recorder when this process belongs to a test map run."""
    global current
    repo, log = os.environ.get(REPO_VAR), os.environ.get(LOG_VAR)
    if current is not None or not repo or not log:
        return
    current = Recorder(repo, log, os.environ.get(CONTEXT_VAR, ""))
    sys.addaudithook(current.audit)
