"""Run `protean test --affected HEAD` on the repo that the first argument names."""

import sys
from pathlib import Path

from protean.cli import app, test

test.REPO_ROOT = Path(sys.argv[1])
app(["test", "-n", "0", "--affected", "HEAD"])
