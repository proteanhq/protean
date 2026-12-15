import pytest

from protean import Projection, Projector
from protean.fields import Identifier
from protean.utils.container import Options


class TestOptionsEdgeCases:
    def test_options_init_with_none(self):
        opts = Options(None)
        assert opts["abstract"] is False

    def test_options_delattr_missing_key(self):
        opts = Options({})
        with pytest.raises(
            AttributeError, match="'Options' object has no attribute 'nonexistent'"
        ):
            del opts.nonexistent

    def test_options_add(self):
        opts1 = Options({"key1": "val1"})
        opts2 = Options({"key2": "val2"})
        merged = opts1 + opts2
        assert merged["key1"] == "val1"
        assert merged["key2"] == "val2"
        assert isinstance(merged, Options)


class Ledger(Projection):
    ledger_id: Identifier(identifier=True)


class FirstProjector(Projector, projector_for=Ledger, stream_categories=["ledger"]):
    pass


class SecondProjector(Projector, projector_for=Ledger, stream_categories=["ledger"]):
    pass


class TestMutableDefaultOptions:
    def test_mutating_one_class_default_leaves_another_class_unchanged(
        self, test_domain
    ):
        test_domain.register(Ledger)
        first = test_domain.register(FirstProjector)
        second = test_domain.register(SecondProjector)

        first.meta_.aggregates.append("x")
        first.meta_.subscription_config["k"] = "v"
        try:
            assert second.meta_.aggregates == []
            assert second.meta_.subscription_config == {}
        finally:
            first.meta_.aggregates.remove("x")
            del first.meta_.subscription_config["k"]
