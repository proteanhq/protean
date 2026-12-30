import re

import pytest

from protean import Aggregate
from protean.fields import auto
from tests.docs.support import DOCS_SRC, load_example

pytestmark = pytest.mark.no_test_domain

EXAMPLES = DOCS_SRC / "reference" / "domain-elements" / "domain-constructor"


def test_all_none_arguments_fall_back_to_the_defaults(monkeypatch):
    monkeypatch.delenv("DOMAIN_ROOT_PATH", raising=False)
    example = load_example("reference/domain-elements/domain-constructor/001/domain.py")

    assert example.domain.name == example.__name__
    assert example.domain.root_path == str((EXAMPLES / "001").resolve())


def test_explicit_root_path_is_used_as_given(monkeypatch):
    monkeypatch.setenv("DOMAIN_ROOT_PATH", "/from/the/environment")
    example = load_example("reference/domain-elements/domain-constructor/002/domain.py")

    assert example.domain.root_path == "/path/to/domain"


def test_root_path_comes_from_the_environment_variable(monkeypatch):
    monkeypatch.setenv("DOMAIN_ROOT_PATH", "/path/to/domain")
    example = load_example("reference/domain-elements/domain-constructor/003/domain.py")

    assert example.domain.root_path == "/path/to/domain"


def test_root_path_is_the_folder_of_the_calling_file(monkeypatch):
    monkeypatch.delenv("DOMAIN_ROOT_PATH", raising=False)
    example = load_example("reference/domain-elements/domain-constructor/004/domain.py")

    assert example.domain.root_path == str((EXAMPLES / "004").resolve())


def test_explicit_name_is_the_domain_name():
    example = load_example("reference/domain-elements/domain-constructor/005/domain.py")

    assert example.domain.name == "ecommerce"


def test_default_name_is_the_module_name():
    example = load_example("reference/domain-elements/domain-constructor/006/domain.py")

    assert example.domain.name == example.__name__
    assert (
        example.domain.name
        == "docs_src_reference_domain_elements_domain_constructor_006_domain"
    )


def test_identity_function_generates_the_identities():
    example = load_example("reference/domain-elements/domain-constructor/007/domain.py")

    class Customer(Aggregate):
        id: str = auto(identifier=True, max_length=14)
        name: str | None = None

    example.domain.register(Customer)

    example.domain.init()

    assert example.domain.config["identity_strategy"] == "function"
    with example.domain.domain_context():
        first = Customer(name="Jane")
        second = Customer(name="John")

    assert re.fullmatch(r"custom-id-\d{4}", first.id)
    assert re.fullmatch(r"custom-id-\d{4}", second.id)


def test_config_overrides_the_default_configuration(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    # Initialising would connect to the PostgreSQL database the config names.
    example = load_example("reference/domain-elements/domain-constructor/008/domain.py")

    assert example.domain.config["identity_strategy"] == "uuid"
    assert example.domain.config["databases"]["default"] == {
        "provider": "postgresql",
        "database_uri": "postgresql://user:pass@localhost/db",
    }
