import os
from unittest.mock import patch

from protean.domain.helpers import get_debug_flag, get_env


class TestGetEnv:
    def test_get_env_returns_production_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            if "PROTEAN_ENV" in os.environ:
                del os.environ["PROTEAN_ENV"]
            assert get_env() == "production"

    def test_get_env_returns_development_when_set(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "development"}):
            assert get_env() == "development"

    def test_get_env_returns_testing_when_set(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "testing"}):
            assert get_env() == "testing"

    def test_get_env_returns_staging_when_set(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "staging"}):
            assert get_env() == "staging"

    def test_get_env_returns_production_when_explicitly_set(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}):
            assert get_env() == "production"

    def test_get_env_returns_custom_value(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "custom_env"}):
            assert get_env() == "custom_env"

    def test_get_env_handles_empty_string(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": ""}):
            assert get_env() == "production"

    def test_get_env_handles_whitespace(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "   "}):
            assert get_env() == "   "

    def test_get_env_case_sensitivity(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "DEVELOPMENT"}):
            assert get_env() == "DEVELOPMENT"

        with patch.dict(os.environ, {"PROTEAN_ENV": "Development"}):
            assert get_env() == "Development"


class TestGetDebugFlag:
    def test_get_debug_flag_true_when_env_is_development_and_no_debug_var(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "development"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is True

    def test_get_debug_flag_false_when_env_is_production_and_no_debug_var(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is False

    def test_get_debug_flag_false_when_env_is_testing_and_no_debug_var(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "testing"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is False

    def test_get_debug_flag_false_when_env_is_staging_and_no_debug_var(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "staging"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is False

    def test_get_debug_flag_false_when_no_env_and_no_debug_var(self):
        # With PROTEAN_ENV unset, get_env() returns production.
        with patch.dict(os.environ, {}, clear=True):
            if "PROTEAN_ENV" in os.environ:
                del os.environ["PROTEAN_ENV"]
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is False

    def test_get_debug_flag_true_when_debug_is_true(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "true"}):
            assert get_debug_flag() is True

    def test_get_debug_flag_true_when_debug_is_1(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "1"}):
            assert get_debug_flag() is True

    def test_get_debug_flag_true_when_debug_is_yes(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "yes"}):
            assert get_debug_flag() is True

    def test_get_debug_flag_false_when_debug_is_false(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "false"}):
            assert get_debug_flag() is False

    def test_get_debug_flag_false_when_debug_is_0(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "0"}):
            assert get_debug_flag() is False

    def test_get_debug_flag_false_when_debug_is_no(self):
        with patch.dict(os.environ, {"PROTEAN_DEBUG": "no"}):
            assert get_debug_flag() is False

    def test_get_debug_flag_case_insensitive_false_values(self):
        false_values = ["FALSE", "False", "NO", "No", "0"]
        for value in false_values:
            with patch.dict(os.environ, {"PROTEAN_DEBUG": value}):
                assert get_debug_flag() is False, f"Failed for value: {value}"

    def test_get_debug_flag_case_insensitive_true_values(self):
        true_values = ["TRUE", "True", "YES", "Yes", "1", "on", "ON", "On"]
        for value in true_values:
            with patch.dict(os.environ, {"PROTEAN_DEBUG": value}):
                assert get_debug_flag() is True, f"Failed for value: {value}"

    def test_get_debug_flag_empty_string_defaults_to_env_check(self):
        with patch.dict(
            os.environ, {"PROTEAN_ENV": "development", "PROTEAN_DEBUG": ""}
        ):
            assert get_debug_flag() is True

        with patch.dict(os.environ, {"PROTEAN_ENV": "production", "PROTEAN_DEBUG": ""}):
            assert get_debug_flag() is False

    def test_get_debug_flag_whitespace_string_defaults_to_env_check(self):
        with patch.dict(
            os.environ, {"PROTEAN_ENV": "development", "PROTEAN_DEBUG": "   "}
        ):
            assert get_debug_flag() is True

        with patch.dict(
            os.environ, {"PROTEAN_ENV": "production", "PROTEAN_DEBUG": "   "}
        ):
            assert get_debug_flag() is False

    def test_get_debug_flag_overrides_development_env_when_explicitly_false(self):
        with patch.dict(
            os.environ, {"PROTEAN_ENV": "development", "PROTEAN_DEBUG": "false"}
        ):
            assert get_debug_flag() is False

    def test_get_debug_flag_overrides_production_env_when_explicitly_true(self):
        with patch.dict(
            os.environ, {"PROTEAN_ENV": "production", "PROTEAN_DEBUG": "true"}
        ):
            assert get_debug_flag() is True

    def test_get_debug_flag_with_custom_env_and_no_debug_var(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "custom_env"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_debug_flag() is False

    def test_get_debug_flag_with_invalid_debug_value(self):
        # Any value outside the false list turns debug mode on.
        invalid_values = ["invalid", "maybe", "2", "debug", "enable"]
        for value in invalid_values:
            with patch.dict(os.environ, {"PROTEAN_DEBUG": value}):
                assert get_debug_flag() is True, f"Failed for value: {value}"


class TestIntegration:
    def test_both_functions_work_together_development(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "development"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_env() == "development"
            assert get_debug_flag() is True

    def test_both_functions_work_together_production(self):
        with patch.dict(os.environ, {"PROTEAN_ENV": "production"}, clear=True):
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_env() == "production"
            assert get_debug_flag() is False

    def test_both_functions_work_together_with_debug_override(self):
        with patch.dict(
            os.environ, {"PROTEAN_ENV": "production", "PROTEAN_DEBUG": "true"}
        ):
            assert get_env() == "production"
            assert get_debug_flag() is True

    def test_both_functions_with_no_env_vars(self):
        with patch.dict(os.environ, {}, clear=True):
            if "PROTEAN_ENV" in os.environ:
                del os.environ["PROTEAN_ENV"]
            if "PROTEAN_DEBUG" in os.environ:
                del os.environ["PROTEAN_DEBUG"]
            assert get_env() == "production"
            assert get_debug_flag() is False
