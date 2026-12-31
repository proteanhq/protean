"""The identity type a generated slice takes from the project's configuration."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.scaffold import ChangePlan, CreateFileOperation
from protean.scaffold.add_plan import AddPlanError, plan_add_slice
from protean.scaffold.model_parser import parse_model
from protean.scaffold.slice_generator import (
    IRField,
    SliceElement,
    SliceFragment,
    SliceGeneratorError,
    SliceProjector,
    generate_slice_plan,
)
from tests.support.project_tests import passed_count, project_env, run_tests_in

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

_CHECKS = Path(__file__).parent / "project_checks"
_PACKAGE = "scaffolded"

_STR_100 = IRField(kind="standard", type="String", required=True, max_length=100)
_ID = IRField(kind="standard", type="String", required=True)
_KEY = IRField(kind="standard", type="String", identifier=True)

_MODEL = """aggregate Order:
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)
"""


@pytest.fixture
def project(tmp_path) -> Path:
    """Return a project folder with a domain module and no configuration."""
    package = tmp_path / "proj" / "src" / _PACKAGE
    package.mkdir(parents=True)
    (package / "domain.py").write_text(
        "from protean import Domain\n\nscaffolded = Domain(name='scaffolded')\n",
        encoding="utf-8",
    )
    return tmp_path / "proj"


def _configure(project: Path, text: str) -> None:
    (project / "src" / _PACKAGE / "domain.toml").write_text(text, encoding="utf-8")


def _fragment(
    event_id: IRField = _ID, key: IRField | None = None, **fields: IRField
) -> SliceFragment:
    fields = fields or {"name": _STR_100}
    return SliceFragment(
        aggregate=SliceElement("Order", dict(fields)),
        command=SliceElement("CreateOrder", dict(fields)),
        event=SliceElement("OrderCreated", {"order_id": event_id, **fields}),
        projection=(
            None if key is None else SliceElement("OrderView", {"order_id": key})
        ),
        projector=(
            None
            if key is None
            else SliceProjector("OrderViewProjector", "OrderView", "OrderCreated")
        ),
    )


def _plan(project: Path, fragment: SliceFragment | None = None) -> ChangePlan:
    return generate_slice_plan(fragment or _fragment(), _PACKAGE, project_root=project)


def _contents(plan: ChangePlan) -> dict[str, str]:
    contents = {}
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        contents[op.path.rsplit("/", 1)[-1]] = op.content
    return contents


def _refusal(project: Path, fragment: SliceFragment | None = None) -> str:
    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(project, fragment)
    return str(exc_info.value)


@pytest.mark.parametrize(
    ("identity_type", "alias", "key"),
    [
        ("string", "type OrderId = str", "field(identifier=True, max_length=36)"),
        ("integer", "type OrderId = int", "field(identifier=True)"),
        (
            "uuid",
            "import uuid\n\ntype OrderId = uuid.UUID",
            "field(identifier=True)",
        ),
    ],
)
def test_the_configured_identity_type_reaches_every_module(
    project, identity_type, alias, key
):
    _configure(project, f'identity_type = "{identity_type}"\n')

    files = _contents(_plan(project))

    assert files["identity.py"] == (
        f'"""The identity type of the Order aggregate."""\n\n{alias}\n'
    )
    assert (
        "    order_id: OrderId = auto(identifier=True)\n" in files["aggregate_base.py"]
    )
    assert "    order_id: OrderId\n" in files["events.py"]
    assert f"    order_id: OrderId = {key}\n" in files["projection.py"]
    assert "command: CreateOrder) -> OrderId:" in files["command_handlers.py"]
    assert "        return order.order_id\n" in files["command_handlers.py"]


def test_a_project_with_no_config_takes_the_default_identity(project):
    assert "type OrderId = str" in _contents(_plan(project))["identity.py"]


@pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
def test_add_and_a_parsed_model_plan_the_same_slice(project, identity_type):
    _configure(project, f'identity_type = "{identity_type}"\n')

    via_add = plan_add_slice(str(project), "aggregate", "Order")
    via_model = _plan(project, SliceFragment.from_mapping(parse_model(_MODEL)))

    assert via_add.operations
    assert _contents(via_add) == _contents(via_model)


@pytest.mark.parametrize(
    "key", [None, IRField("standard", "String", identifier=True, max_length=64)]
)
def test_a_function_strategy_with_string_identities_raises(project, key):
    """The generator does not know how long the function's identities are."""
    _configure(project, 'identity_strategy = "function"\nidentity_type = "string"\n')

    message = _refusal(project, _fragment(key=key))

    assert "max_length" in message
    assert (
        "order_id: OrderId = field(identifier=True, max_length=N, default_factory=...)"
        in message
    )


def test_a_function_strategy_with_integer_identities_is_accepted(project):
    _configure(project, 'identity_strategy = "function"\nidentity_type = "integer"\n')

    assert "type OrderId = int" in _contents(_plan(project))["identity.py"]


def test_add_reports_a_refused_identity_as_a_usage_error(project):
    _configure(project, 'identity_strategy = "function"\n')

    result = CliRunner().invoke(app, ["add", "aggregate", "Order", "-p", str(project)])

    assert result.exit_code == 2
    assert "max_length" in result.output
    assert not (project / "src" / _PACKAGE / "order").exists()


def test_a_stated_length_on_a_string_identity_is_kept(project):
    files = _contents(
        _plan(
            project,
            _fragment(
                event_id=IRField("standard", "String", required=True, max_length=64),
                key=IRField("standard", "String", identifier=True, max_length=64),
            ),
        )
    )

    assert "    order_id: OrderId = field(max_length=64)\n" in files["events.py"]
    assert (
        "    order_id: OrderId = field(identifier=True, max_length=64)\n"
        in files["projection.py"]
    )


@pytest.mark.parametrize("identity_type", ["integer", "uuid"])
@pytest.mark.parametrize(
    ("fragment", "owner"),
    [
        (
            _fragment(
                event_id=IRField("standard", "String", required=True, max_length=64)
            ),
            "The event 'OrderCreated'",
        ),
        (
            _fragment(
                key=IRField("standard", "String", identifier=True, max_length=64)
            ),
            "The projection 'OrderView'",
        ),
    ],
    ids=["event", "projection"],
)
def test_a_stated_length_on_another_identity_type_raises(
    project, identity_type, fragment, owner
):
    _configure(project, f'identity_type = "{identity_type}"\n')

    assert _refusal(project, fragment) == (
        f"{owner} sets max_length on 'order_id'. The project's identity_type is "
        f"{identity_type!r}, which takes no length. Drop max_length."
    )


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ('identity_type = "string\n', "could not be loaded"),
        ('identity_type = "${SLICE_IDENTITY_NOT_SET}"\n', "SLICE_IDENTITY_NOT_SET"),
        ('identity_type = "text"\n', "identity_type to 'text'"),
        ("identity_type = 7\n", "identity_type to 7"),
        ('identity_strategy = "random"\n', "identity_strategy to 'random'"),
    ],
    ids=["malformed", "unset-variable", "type", "type-not-a-string", "strategy"],
)
def test_a_configuration_without_a_usable_identity_raises(project, config, reason):
    _configure(project, config)

    assert reason in _refusal(project)
    with pytest.raises(AddPlanError, match="identity"):
        plan_add_slice(str(project), "aggregate", "Order")


def test_an_environment_section_that_is_not_a_table_raises(project, monkeypatch):
    monkeypatch.setenv("PROTEAN_ENV", "prod")
    _configure(project, 'prod = "x"\n')

    assert "[prod] must be a table" in _refusal(project)
    result = CliRunner().invoke(app, ["add", "aggregate", "Order", "-p", str(project)])
    assert result.exit_code == 2, result.output


def test_a_config_file_that_is_not_text_raises(project):
    (project / "src" / _PACKAGE / "domain.toml").write_bytes(b"\xff\xfe\x00")

    assert "could not be loaded" in _refusal(project)


def test_a_config_path_that_cannot_be_opened_raises(project):
    (project / "src" / _PACKAGE / "domain.toml").mkdir()

    assert "could not be loaded" in _refusal(project)


@pytest.mark.parametrize(
    "field_name", ["field", "auto", "str", "OrderId", "Self", "classmethod"]
)
def test_a_bounded_field_named_for_something_its_class_reads_raises(
    project, field_name
):
    """``field: str = field(max_length=100)`` rebinds the factory in the class body."""
    message = _refusal(project, _fragment(**{field_name: _STR_100}))

    assert f"Field {field_name!r}" in message
    assert "reserved name" in message


@pytest.mark.parametrize("name", ["OrderId", "field"])
def test_a_key_only_projection_named_for_something_its_module_reads_raises(
    project, name
):
    fragment = _fragment(key=_KEY)
    fragment = replace(
        fragment,
        projection=replace(fragment.projection, name=name),
        projector=replace(fragment.projector, for_=name),
    )

    assert repr(name) in _refusal(project, fragment)


def test_a_bounded_aggregate_field_the_event_omits_cannot_take_the_type_name(project):
    fragment = _fragment(name=_STR_100, OrderId=_STR_100)
    event = replace(fragment.event, fields={"order_id": _ID, "name": _STR_100})

    message = _refusal(project, replace(fragment, event=event))

    assert "Field 'OrderId' on 'Order'" in message


def test_an_unbounded_field_binds_no_name(project):
    plan = _plan(project, _fragment(field=_ID, auto=_ID, name=_STR_100))

    base = _contents(plan)["aggregate_base.py"]
    assert (
        "    auto: str\n    field: str\n    name: str = field(max_length=100)" in base
    )


# Each field's declaration in the type-named form, and its shape.
_OLD_FORMS = {
    "bounded": (
        "name: str = String(max_length=100, required=True)",
        {"name": _STR_100},
    ),
    "unbounded": ("name: str", {"name": _ID}),
    "integer": ("name: int", {"name": IRField("standard", "Integer", required=True)}),
    "float": ("name: float", {"name": IRField("standard", "Float", required=True)}),
    "boolean": ("name: bool", {"name": IRField("standard", "Boolean", required=True)}),
    "date": ("name: date", {"name": IRField("standard", "Date", required=True)}),
    "datetime": (
        "name: datetime",
        {"name": IRField("standard", "DateTime", required=True)},
    ),
}


@pytest.mark.parametrize("shape", list(_OLD_FORMS))
def test_a_field_is_written_as_protean_upgrade_writes_it(project, tmp_path, shape):
    old, fields = _OLD_FORMS[shape]
    old_import = "from protean.fields import String\n" if "String(" in old else ""
    module = tmp_path / "commands.py"
    module.write_text(
        "from datetime import date, datetime\n\n"
        "from protean import Command\n"
        f"{old_import}\n\n"
        'class CreateOrder(Command, part_of="Order"):\n'
        f"    {old}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["upgrade", str(module)])
    assert result.exit_code == 0, result.output
    upgraded = module.read_text(encoding="utf-8").rstrip().splitlines()[-1]

    generated = _contents(_plan(project, _fragment(**fields)))["commands.py"]

    assert generated.rstrip().splitlines()[-1] == upgraded


@pytest.mark.parametrize("identity_type", ["string", "integer", "uuid"])
def test_an_added_slice_runs_with_the_configured_identity_type(tmp_path, identity_type):
    result = CliRunner().invoke(
        app,
        [
            "new",
            _PACKAGE,
            "-o",
            str(tmp_path),
            "--defaults",
            "--skip-setup",
            "-d",
            "include_example=false",
        ],
    )
    assert result.exit_code == 0, result.output
    project = tmp_path / _PACKAGE
    config = project / "src" / _PACKAGE / "domain.toml"
    text = config.read_text(encoding="utf-8")
    assert 'identity_type = "string"' in text
    config.write_text(
        text.replace('identity_type = "string"', f'identity_type = "{identity_type}"'),
        encoding="utf-8",
    )

    added = subprocess.run(
        [sys.executable, "-m", "protean", "add", "aggregate", "Order"],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        check=False,
    )
    assert added.returncode == 0, added.stdout + added.stderr

    checked = run_tests_in(
        project, [_CHECKS / "test_added_order.py"], "tests/scaffolded"
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert passed_count(checked) == 2, checked.stdout
