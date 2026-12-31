import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import protean.domain as domain_module
from protean import Aggregate, Domain
from protean.exceptions import ConfigurationError
from protean.fields import FieldSpec, auto


def test_domain_init_without_root_path():
    domain = Domain()
    assert domain.root_path == str(Path(__file__).parent)


def test_domain_init_with_explicit_root_path():
    test_path = "/test/path"
    domain = Domain(root_path=test_path)
    assert domain.root_path == test_path


def test_domain_init_with_environment_variable(monkeypatch):
    env_path = "/env/path"
    monkeypatch.setenv("DOMAIN_ROOT_PATH", env_path)
    domain = Domain()
    assert domain.root_path == env_path


def test_domain_fallback_to_cwd_in_interactive(monkeypatch):
    original_init = Domain.__init__

    def patched_init(
        self, root_path=None, name="", config=None, identity_function=None
    ):
        # The patched __init__ copies the interactive-shell branch of
        # _guess_caller_path.
        if root_path is None:
            root_path = str(Path.cwd())

        original_init(
            self,
            root_path=root_path,
            name=name,
            config=config,
            identity_function=identity_function,
        )

    monkeypatch.setattr(Domain, "__init__", patched_init)

    domain = Domain()
    assert domain.root_path == str(Path.cwd())


def test_domain_resolution_priority(monkeypatch):
    env_path = "/env/path"
    explicit_path = "/explicit/path"
    monkeypatch.setenv("DOMAIN_ROOT_PATH", env_path)

    domain = Domain(root_path=explicit_path)
    assert domain.root_path == explicit_path

    domain = Domain()
    assert domain.root_path == env_path

    monkeypatch.delenv("DOMAIN_ROOT_PATH")
    domain = Domain()
    assert domain.root_path != env_path
    assert Path(domain.root_path).exists()


def test_domain_frozen_application(monkeypatch):
    # PyInstaller sets sys.frozen and sys._MEIPASS.
    frozen_path = "/frozen/app/path"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", frozen_path, raising=False)

    domain = Domain()
    assert domain.root_path == frozen_path


def test_is_interactive_context():
    domain = Domain()

    interactive_filenames = ["<stdin>", "<ipython-input>", "<string>", "<console>"]
    for filename in interactive_filenames:
        assert domain._is_interactive_context(filename) is True, (
            f"Should identify {filename} as interactive"
        )

    non_interactive_filenames = [
        "/path/to/script.py",
        "script.py",
        "__main__.py",
        "",
        None,
    ]
    for filename in non_interactive_filenames:
        assert domain._is_interactive_context(filename) is False, (
            f"Should identify {filename} as non-interactive"
        )


def test_interactive_path_resolution():
    domain = Domain()

    def simplified_guess_caller_path(filename):
        if domain._is_interactive_context(filename):
            return str(Path.cwd())
        return "non-interactive-path"

    for filename in ["<stdin>", "<ipython-input>", "<string>", "<console>"]:
        path = simplified_guess_caller_path(filename)
        assert path == str(Path.cwd()), (
            f"For {filename}, should return current working directory"
        )

    assert simplified_guess_caller_path("regular_file.py") == "non-interactive-path"


def test_guess_caller_path_inner_exception_handling(monkeypatch):
    domain = Domain()

    mock_frame = type(
        "MockFrame",
        (),
        {"f_code": type("MockCode", (), {"co_filename": "/path/to/file.py"})},
    )

    monkeypatch.setattr(sys, "_getframe", lambda depth: mock_frame)

    def mock_resolve(self, *args, **kwargs):
        raise TypeError("Mock error for testing")

    monkeypatch.setattr(Path, "resolve", mock_resolve)

    result = domain._guess_caller_path()

    assert result == str(Path.cwd())


def test_guess_caller_path_outer_exception_handling(monkeypatch):
    domain = Domain()

    # sys._getframe raises ValueError when the call stack is not that deep
    def mock_getframe(depth):
        raise ValueError("call stack is not deep enough")

    monkeypatch.setattr(sys, "_getframe", mock_getframe)

    result = domain._guess_caller_path()

    assert result == str(Path.cwd())


def test_guess_caller_path_lets_unexpected_errors_through(monkeypatch):
    # _guess_caller_path falls back to cwd only for a shallow call stack. Any
    # other error from frame inspection propagates.
    domain = Domain()

    def mock_getframe(depth):
        raise RuntimeError("frame inspection broke")

    # Patch the module's own ``sys`` name: replacing the real sys._getframe
    # would also break pytest, which calls it while handling the exception.
    monkeypatch.setattr(domain_module, "sys", SimpleNamespace(_getframe=mock_getframe))

    with pytest.raises(RuntimeError, match="frame inspection broke"):
        domain._guess_caller_path()


def test_guess_caller_path_falls_back_on_an_unresolvable_path(monkeypatch):
    domain = Domain()

    # A NUL byte makes Path.resolve() raise ValueError.
    mock_frame = SimpleNamespace(f_code=SimpleNamespace(co_filename="/path/\0/file.py"))
    monkeypatch.setattr(
        domain_module, "sys", SimpleNamespace(_getframe=lambda depth: mock_frame)
    )

    assert domain._guess_caller_path() == str(Path.cwd())


def test_guess_caller_path_interactive_return(monkeypatch):
    domain = Domain()

    mock_frame = type(
        "MockFrame", (), {"f_code": type("MockCode", (), {"co_filename": "<stdin>"})}
    )

    monkeypatch.setattr(sys, "_getframe", lambda depth: mock_frame)

    result = domain._guess_caller_path()

    assert result == str(Path.cwd())


def _register_auto_identity(test_domain, python_type, identity_type):
    customer_cls = type(
        "Customer",
        (Aggregate,),
        {
            "__module__": __name__,
            "__annotations__": {"customer_id": python_type},
            "customer_id": auto(identifier=True),
        },
    )
    test_domain.config["identity_type"] = identity_type
    test_domain.register(customer_cls)
    return customer_cls


@pytest.mark.parametrize(
    "python_type,identity_type",
    [
        (str, "integer"),
        (int, "string"),
        (uuid.UUID, "string"),
        (int, "uuid"),
    ],
)
def test_auto_identity_type_mismatch_raises(test_domain, python_type, identity_type):
    _register_auto_identity(test_domain, python_type, identity_type)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "Customer" in str(exc.value)
    assert "customer_id" in str(exc.value)


@pytest.mark.parametrize(
    "python_type,identity_type",
    [(str, "string"), (int, "integer"), (uuid.UUID, "uuid"), (str, "uuid")],
)
def test_auto_identity_type_match_passes(test_domain, python_type, identity_type):
    customer_cls = _register_auto_identity(test_domain, python_type, identity_type)

    test_domain.init(traverse=False)

    assert isinstance(customer_cls().customer_id, python_type)


def test_auto_identity_type_mismatch_is_collected_by_validate_all(test_domain):
    _register_auto_identity(test_domain, str, "integer")

    test_domain._validator.validate_all()

    assert any(
        error["element"] == "_validate_auto_identity_types"
        and "Customer" in error["message"]
        and "customer_id" in error["message"]
        for error in test_domain._validator.errors
    )


def test_an_auto_field_spec_skips_the_annotation_identity_type_check(test_domain):
    class Customer(Aggregate):
        key = FieldSpec(str, field_kind="auto")

    test_domain.config["identity_type"] = "integer"
    test_domain.register(Customer)

    test_domain.init(traverse=False)

    assert int(Customer().key) > 0


def test_auto_reads_a_shared_types_base_type(test_domain):
    type CustomerId = str

    class Customer(Aggregate):
        customer_id: CustomerId = auto(identifier=True)

    test_domain.register(Customer)
    test_domain.init(traverse=False)

    customer = Customer()

    assert isinstance(customer.customer_id, str)
    assert uuid.UUID(customer.customer_id).version == 4


def test_unknown_identity_type_is_collected_by_validate_all(test_domain):
    test_domain.config["identity_type"] = "bigint"

    test_domain._validator.validate_all()

    assert any(
        error["element"] == "_validate_auto_identity_types"
        and "bigint" in error["message"]
        for error in test_domain._validator.errors
    )
