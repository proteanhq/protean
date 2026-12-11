from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    build_diagnostics_test_domain,
)


class TestDiagnosticsSortOrder:
    def test_mixed_diagnostics_sorted(self):
        domain = build_diagnostics_test_domain()
        ir = IRBuilder(domain).build()
        codes = [d["code"] for d in ir["diagnostics"]]
        assert codes == sorted(codes)
        # The sort check needs more than one distinct code.
        assert "UNHANDLED_EVENT" in codes
        assert "UNUSED_COMMAND" in codes
