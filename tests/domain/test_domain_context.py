import pytest

from protean.domain import Domain
from protean.domain.context import (
    DomainContext,
    _DomainContextGlobals,
    has_domain_context,
)


class TestDomainContextGlobalsRepr:
    @pytest.mark.no_test_domain
    def test_repr_outside_context(self):
        g = _DomainContextGlobals()
        result = repr(g)
        assert "protean.g" not in result
        assert "_DomainContextGlobals" in result

    def test_repr_inside_context(self, test_domain):
        g = test_domain.domain_context_globals_class()
        # The autouse conftest fixture pushes the test_domain context.
        result = repr(g)
        assert "protean.g" in result


class TestHasDomainContext:
    def test_has_domain_context_true(self, test_domain):
        assert has_domain_context() is True

    @pytest.mark.no_test_domain
    def test_has_domain_context_false(self):
        assert has_domain_context() is False


class TestDomainContextPop:
    def test_pop_with_sentinel_triggers_exc_info(self):
        domain = Domain(name="TestPop")
        domain._initialize()
        ctx = domain.domain_context()
        ctx.push()
        # With no argument, pop() takes the exception from sys.exc_info().
        ctx.pop()

    def test_domain_context_repr(self):
        domain = Domain(name="ReprTest")
        domain._initialize()
        ctx = DomainContext(domain)
        result = repr(ctx)
        assert "Domain Context" in result
        assert "ReprTest" in result

    def test_domain_context_kwargs(self):
        domain = Domain(name="KwargsTest")
        domain._initialize()
        ctx = DomainContext(domain, foo="bar", baz=42)
        assert ctx.g.get("foo") == "bar"
        assert ctx.g.get("baz") == 42


class TestDomainContextGlobalsMethods:
    def test_contains(self):
        g = _DomainContextGlobals()
        g.key1 = "value1"
        assert "key1" in g
        assert "key2" not in g

    def test_iter(self):
        g = _DomainContextGlobals()
        g.a = 1
        g.b = 2
        keys = list(g)
        assert "a" in keys
        assert "b" in keys

    def test_pop_with_default(self):
        g = _DomainContextGlobals()
        result = g.pop("missing", "default_val")
        assert result == "default_val"

    def test_pop_without_default_raises(self):
        g = _DomainContextGlobals()
        import pytest

        with pytest.raises(KeyError):
            g.pop("missing")

    def test_setdefault(self):
        g = _DomainContextGlobals()
        result = g.setdefault("new_key", "new_val")
        assert result == "new_val"
        assert g.get("new_key") == "new_val"
