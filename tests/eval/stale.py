"""The mark for tests that replay the 0.18.0 recording."""

import pytest

from protean.dx.pack import PACK_VERSION
from tests.eval.compare import StaleTranscriptError
from tests.eval.transcript import transcript_version

# The recorded project declares its elements with decorators, which the framework
# no longer has, so its one ``run_verify`` call now fails. The match accepts that
# divergence alone. The mark ends with the next minor, whose guard asks for a new
# recording. A new recording for this minor makes the marked tests fail as passed.
_ONLY_THE_VERIFY_CALL_DIVERGES = (
    r"(?s)\Astale transcript[^\n]*\n"
    r"\s*turn 1 call 3 \(run_verify\): recorded [^\n]*'verdict': 'pass'\}, "
    r"recomputed [^\n]*'verdict': 'fail'[^\n]*'exit_code': 3\}(\nassert .*)?\Z"
)
replays_removed_decorators = pytest.mark.xfail(
    transcript_version(PACK_VERSION) == "0.18.0",
    reason="the 0.18.0 recording uses the removed element decorators",
    raises=pytest.RaisesExc(
        (AssertionError, StaleTranscriptError), match=_ONLY_THE_VERIFY_CALL_DIVERGES
    ),
    strict=True,
)
