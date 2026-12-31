"""The mark for tests that replay the 0.18.0 recording."""

import pytest

from protean.dx.pack import PACK_VERSION
from tests.eval.compare import StaleTranscriptError
from tests.eval.transcript import transcript_version

# The recorded project declares its elements with decorators, which the framework
# no longer has. The mark ends with the next minor, whose guard asks for a new
# recording. A new recording for this minor makes the marked tests fail as passed.
replays_removed_decorators = pytest.mark.xfail(
    transcript_version(PACK_VERSION) == "0.18.0",
    reason="the 0.18.0 recording uses the removed element decorators",
    raises=(AssertionError, StaleTranscriptError),
    strict=True,
)
