import pytest

from protean import Aggregate, Domain
from protean.exceptions import ConfigurationError
from protean.fields import field
from protean.ir.builder import IRBuilder, validate_lint_table

BAD_COMMAND_VERBS = [
    "adjust",
    [1],
    [""],
    ["void-it"],
    [True],
    [["adjust"]],
    ["İptal"],
    ["取消"],
]


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class TestLintTableConfigValidation:
    """Some entry points build the IR without the validation in ``protean check``.

    These are ``protean generate``, the materialize hooks and the staleness check.
    The builder therefore rejects a non-table ``[lint]`` before any rule reads it.
    """

    @pytest.mark.parametrize("lint", [5, "not-a-table"], ids=["integer", "string"])
    def test_non_table_lint_raises_configuration_error(self, lint):
        """``aggregate_size_limit`` reads ``[lint]`` before the suppression stage.

        A guard placed only before the suppression stage would run after that read.
        """
        domain = Domain(name="BadLintTable", root_path=".")
        try:
            domain.config["lint"] = lint

            domain.register(Order)

            domain.init(traverse=False)
            with pytest.raises(ConfigurationError, match=r"\[lint\] must be a table"):
                IRBuilder(domain).build()
        finally:
            domain.close()


class TestLintOptionTypeValidation:
    @pytest.mark.parametrize(
        "lint, message",
        [
            ({"rules": 5}, r"\[lint\]\.rules must be a list"),
            ({"rules": "my.module"}, r"\[lint\]\.rules must be a list"),
            ({"rules": ["ok.rule", 3]}, r"\[lint\]\.rules must be a list"),
            (
                {"aggregate_size_limit": "5"},
                r"\[lint\]\.aggregate_size_limit must be a non-negative integer",
            ),
            (
                {"aggregate_size_limit": True},
                r"\[lint\]\.aggregate_size_limit must be a non-negative integer",
            ),
            (
                {"aggregate_size_limit": -1},
                r"\[lint\]\.aggregate_size_limit must be a non-negative integer",
            ),
            (
                {"aggregate_size_limit": 5.0},
                r"\[lint\]\.aggregate_size_limit must be a non-negative integer",
            ),
            (
                {"handler_breadth_limit": "5"},
                r"\[lint\]\.handler_breadth_limit must be a non-negative integer",
            ),
            (
                {"handler_breadth_limit": -1},
                r"\[lint\]\.handler_breadth_limit must be a non-negative integer",
            ),
            (
                {"check_infra_imports": "yes"},
                r"\[lint\]\.check_infra_imports must be true or false",
            ),
            (
                {"check_adapter_calls": 1},
                r"\[lint\]\.check_adapter_calls must be true or false",
            ),
            *(
                (
                    {"command_verbs": bad},
                    r"\[lint\]\.command_verbs must be a list of non-empty words of ASCII",
                )
                for bad in BAD_COMMAND_VERBS
            ),
        ],
    )
    def test_bad_option_type_raises(self, lint, message):
        domain = Domain(name="BadLintOption", root_path=".")
        try:
            domain.config["lint"] = lint

            domain.register(Order)

            domain.init(traverse=False)
            with pytest.raises(ConfigurationError, match=message):
                IRBuilder(domain).build()
        finally:
            domain.close()

    def test_valid_options_build(self):
        domain = Domain(name="GoodLintOptions", root_path=".")
        try:
            domain.config["lint"] = {
                "rules": [],
                "aggregate_size_limit": 0,
                "handler_breadth_limit": 10,
                "check_infra_imports": True,
                "check_adapter_calls": False,
            }

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # Order has no entities, so a limit of 0 is not exceeded.
            codes = [d["code"] for d in ir["diagnostics"]]
            assert "AGGREGATE_TOO_LARGE" not in codes
            assert len(ir["clusters"]) == 1
        finally:
            domain.close()

    def test_bad_level_builds(self):
        # The IR builder never reads ``level``. Only ``protean check`` and
        # ``protean verify`` reject a bad ``level``.
        domain = Domain(name="BadLintLevel", root_path=".")
        try:
            domain.config["lint"] = {"level": 5}

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert len(ir["clusters"]) == 1
        finally:
            domain.close()


class TestCommandVerbsValidation:
    @pytest.mark.parametrize("bad", BAD_COMMAND_VERBS)
    def test_bad_command_verbs_are_rejected(self, bad):
        assert validate_lint_table({"command_verbs": bad}) == (
            "[lint].command_verbs must be a list of non-empty words of ASCII "
            "letters, "
            f"got {bad!r}."
        )

    @pytest.mark.parametrize("good", [[], ["adjust", "Void"]])
    def test_good_command_verbs_are_accepted(self, good):
        assert validate_lint_table({"command_verbs": good}) is None


class OrderWithDoc(Aggregate):
    __doc__ = 5
    name: str | None = field(max_length=50, default=None)


class TestDomainCheckRaisesOnBadLintOption:
    @pytest.mark.parametrize("bad", BAD_COMMAND_VERBS)
    def test_bad_command_verbs_raise_from_check(self, bad):
        domain = Domain(name="CheckBadCommandVerbs", root_path=".")
        try:
            domain.config["lint"] = {"command_verbs": bad}

            domain.register(Order)

            with pytest.raises(
                ConfigurationError,
                match=r"\[lint\]\.command_verbs must be a list of non-empty words of ASCII",
            ):
                domain.check(traverse=False)
        finally:
            domain.close()

    def test_bad_option_raises_from_check(self):
        domain = Domain(name="CheckBadLintOption", root_path=".")
        try:
            domain.config["lint"] = {"aggregate_size_limit": "0"}

            domain.register(Order)

            with pytest.raises(
                ConfigurationError,
                match=r"\[lint\]\.aggregate_size_limit must be a non-negative integer",
            ):
                domain.check(traverse=False)
        finally:
            domain.close()

    def test_bad_option_raises_when_validation_errors_skip_the_ir_build(self):
        domain = Domain(name="CheckBadLintWithErrors", root_path=".")
        try:
            domain.config["identity_strategy"] = "function"
            domain.config["lint"] = {"suppressions": {"UNHANDLED_EVENT": "x"}}

            domain.register(Order)

            with pytest.raises(
                ConfigurationError,
                match=r"\[lint\]\.suppressions\.UNHANDLED_EVENT must be a non-negative",
            ):
                domain.check(traverse=False)
        finally:
            domain.close()

    def test_other_ir_build_failure_is_reported_as_an_error(self):
        """An aggregate whose ``__doc__`` is not a string makes the IR build raise."""
        domain = Domain(name="CheckIRBuildFails", root_path=".")
        try:
            domain.register(OrderWithDoc)
            result = domain.check(traverse=False)
        finally:
            domain.close()

        assert result["status"] == "fail"
        assert result["diagnostics"] == []
        assert result["errors"] == [
            {
                "code": "AttributeError",
                "element": "to_ir",
                "level": "error",
                "message": (
                    "Could not build the IR: AttributeError: 'int' object has "
                    "no attribute 'strip'"
                ),
            }
        ]
