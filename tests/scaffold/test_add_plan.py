from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from protean.scaffold import ChangePlan, CreateFileOperation
from protean.scaffold.add_plan import AddPlanError, _resolve_project, plan_add_slice

pytestmark = pytest.mark.no_test_domain


def _write_project(root: Path, package: str, domain_var: str) -> Path:
    package_dir = root / "src" / package
    package_dir.mkdir(parents=True)
    (package_dir / "__init__.py").write_text("")
    (package_dir / "domain.py").write_text(
        "from protean.domain import Domain\n\n"
        f'{domain_var} = Domain(name="{package}")\n'
    )
    shared = package_dir / "shared"
    shared.mkdir()
    (shared / "__init__.py").write_text("")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_plans_the_slice_at_canonical_paths(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    assert isinstance(plan, ChangePlan)
    assert len(plan.operations) > 0, "expected create operations, got none"
    assert all(isinstance(op, CreateFileOperation) for op in plan.operations)

    paths = [op.path for op in plan.operations]
    # The expected paths follow the canonical project layout ADR (ADR-0030).
    assert paths == [
        "src/myproj/order/__init__.py",
        "src/myproj/order/identity.py",
        "src/myproj/order/aggregate_base.py",
        "src/myproj/order/aggregate.py",
        "src/myproj/order/commands.py",
        "src/myproj/order/events.py",
        "src/myproj/order/command_handlers.py",
        "src/myproj/order/projection.py",
        "src/myproj/order/projectors.py",
    ]


def test_planner_writes_nothing(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    before = _snapshot(project)
    plan_add_slice(str(project), "aggregate", "Order")
    after = _snapshot(project)

    assert before == after, "the planner must not touch the filesystem"


def test_every_planned_file_compiles(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    assert len(plan.operations) > 0
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_package_init_is_side_effect_free(tmp_path):
    # A re-export in the slice's ``__init__.py`` would create an import cycle when the
    # domain traverses its modules, and ``domain.init()`` could not load the project
    # (ADR-0030 rule 4).
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")
    init_op = next(
        op
        for op in plan.operations
        if isinstance(op, CreateFileOperation) and op.path.endswith("order/__init__.py")
    )

    body = ast.parse(init_op.content).body
    assert len(body) == 1
    assert isinstance(body[0], ast.Expr)
    assert isinstance(body[0].value, ast.Constant)
    assert isinstance(body[0].value.value, str)


def _content_for(plan: ChangePlan, suffix: str) -> str:
    op = next(
        op
        for op in plan.operations
        if isinstance(op, CreateFileOperation) and op.path.endswith(suffix)
    )
    return op.content


def test_names_follow_the_example_slice(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    aggregate = _content_for(plan, "aggregate.py")
    assert "class Order(OrderBase):" in aggregate
    assert "from .aggregate_base import OrderBase" in aggregate

    base = _content_for(plan, "aggregate_base.py")
    assert "class OrderBase(Aggregate, abstract=True):" in base
    assert "name: str = field(max_length=100)" in base
    assert "def create(cls, name: str)" in base

    assert 'class CreateOrder(Command, part_of="Order"):' in _content_for(
        plan, "commands.py"
    )
    assert 'class OrderCreated(Event, part_of="Order"):' in _content_for(
        plan, "events.py"
    )
    assert 'class OrderCommandHandler(CommandHandler, part_of="Order"):' in (
        _content_for(plan, "command_handlers.py")
    )
    assert "class OrderSummary(Projection):" in _content_for(plan, "projection.py")
    assert (
        "class OrderProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):"
    ) in _content_for(plan, "projectors.py")


def test_no_generated_module_names_the_domain(tmp_path):
    # Each class registers from its folder when the domain initializes (ADR-0051),
    # so no module imports the domain variable or decorates with it.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    assert plan.operations
    for op in plan.operations:
        assert "myproj.domain" not in op.content, op.path
        assert re.search(r"^@\w+\.", op.content, re.MULTILINE) is None, op.path


def _op_for(plan: ChangePlan, suffix: str) -> CreateFileOperation:
    op = next(op for op in plan.operations if op.path.endswith(suffix))
    assert isinstance(op, CreateFileOperation)
    return op


def test_only_the_aggregate_base_is_generated_the_rest_is_hand_owned(tmp_path):
    # A re-run of ``add`` rewrites the ``generated`` base and writes each other file
    # only once. ``hand_owned`` is the safe default (ADR-0035).
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    ownership = {op.path.rsplit("/", 1)[-1]: op.ownership for op in plan.operations}
    assert ownership == {
        "__init__.py": "hand_owned",
        "identity.py": "hand_owned",
        "aggregate_base.py": "generated",
        "aggregate.py": "hand_owned",
        "commands.py": "hand_owned",
        "events.py": "hand_owned",
        "command_handlers.py": "hand_owned",
        "projection.py": "hand_owned",
        "projectors.py": "hand_owned",
    }


def test_generated_base_is_abstract_and_the_subclass_is_concrete(tmp_path):
    # A concrete base would register the base. The invariants on the developer's
    # subclass would then never run.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    base = _op_for(plan, "aggregate_base.py")
    subclass = _op_for(plan, "/aggregate.py")

    assert "from protean import Aggregate" in base.content
    assert "class OrderBase(Aggregate, abstract=True):" in base.content

    # The subclass inherits the field from the base and does not declare it again.
    assert "class Order(OrderBase):" in subclass.content
    assert "field(max_length=100" not in subclass.content


def test_lowercase_name_still_yields_pascal_case_class_and_lowercase_slug(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "order")

    paths = [op.path for op in plan.operations]
    assert paths[0] == "src/myproj/order/__init__.py"
    assert "class Order(OrderBase):" in _content_for(plan, "aggregate.py")


@pytest.mark.parametrize("name", ["order_item", "orderItem", "OrderItem"])
def test_multi_word_name_yields_pascal_case_class_and_snake_case_slug(tmp_path, name):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", name)

    paths = [op.path for op in plan.operations]
    assert paths == [
        "src/myproj/order_item/__init__.py",
        "src/myproj/order_item/identity.py",
        "src/myproj/order_item/aggregate_base.py",
        "src/myproj/order_item/aggregate.py",
        "src/myproj/order_item/commands.py",
        "src/myproj/order_item/events.py",
        "src/myproj/order_item/command_handlers.py",
        "src/myproj/order_item/projection.py",
        "src/myproj/order_item/projectors.py",
    ]

    assert "class OrderItemBase(Aggregate, abstract=True):" in _content_for(
        plan, "aggregate_base.py"
    )
    assert "class OrderItem(OrderItemBase):" in _content_for(plan, "aggregate.py")
    assert 'class CreateOrderItem(Command, part_of="OrderItem"):' in _content_for(
        plan, "commands.py"
    )
    assert 'class OrderItemCreated(Event, part_of="OrderItem"):' in _content_for(
        plan, "events.py"
    )
    assert (
        'class OrderItemCommandHandler(CommandHandler, part_of="OrderItem"):'
        in _content_for(plan, "command_handlers.py")
    )
    assert "class OrderItemSummary(Projection):" in _content_for(plan, "projection.py")
    assert "projector_for=OrderItemSummary, aggregates=[OrderItem]" in _content_for(
        plan, "projectors.py"
    )

    # The slug names the local variable in the base's ``create`` factory and prefixes
    # the id field.
    assert "order_item = cls(name=name)" in _content_for(plan, "aggregate_base.py")
    assert "order_item_id: OrderItemId" in _content_for(plan, "events.py")
    assert "def handle_create_order_item(" in _content_for(plan, "command_handlers.py")
    assert "def on_order_item_created(" in _content_for(plan, "projectors.py")

    for op in plan.operations:
        compile(op.content, op.path, "exec")


def test_all_spellings_of_a_multi_word_name_plan_the_same_slice(tmp_path):
    # A re-run of ``add`` with another spelling must never plan a second copy of the
    # slice.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plans = [
        plan_add_slice(str(project), "aggregate", name)
        for name in ("order_item", "orderItem", "OrderItem")
    ]

    rendered = [[(op.path, op.content) for op in plan.operations] for plan in plans]
    assert rendered[0] == rendered[1] == rendered[2]
    assert {plan.description for plan in plans} == {plans[0].description}


def test_acronym_survives_into_the_class_name(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "HTTPServer")

    assert plan.operations[0].path == "src/myproj/http_server/__init__.py"
    assert "class HTTPServer(HTTPServerBase):" in _content_for(plan, "aggregate.py")
    assert "class HTTPServerBase(Aggregate, abstract=True):" in _content_for(
        plan, "aggregate_base.py"
    )


def test_name_with_no_words_raises(tmp_path):
    # ``_`` is a valid identifier with no words, so no class name derives from it.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "aggregate", "_")

    assert "letter or digit" in str(exc_info.value)


def test_name_whose_words_are_not_identifiers_raises(tmp_path):
    # Dropping the leading underscore of ``_2fa`` leaves ``2fa``, which cannot name a
    # class or a variable.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "aggregate", "_2fa")

    assert "2fa" in str(exc_info.value)


def test_package_is_the_directory_that_holds_domain_py(tmp_path):
    project = _write_project(tmp_path / "proj", "orders", "subdomain")

    plan = plan_add_slice(str(project), "aggregate", "Order")

    # The import root is ``orders``, the name of the package directory, whatever
    # the domain variable is called.
    assert plan.operations[0].path.startswith("src/orders/order/")
    assert all("subdomain" not in op.content for op in plan.operations)


def test_resolves_annotated_and_attribute_form_domain_construction(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text(
        "import protean\nfrom protean.domain import Domain\n\n"
        'app: Domain = protean.Domain(name="myproj")\n'
    )

    assert _resolve_project(str(tmp_path / "proj")) == ("myproj", "app")


def test_resolves_the_project_without_importing_domain_py(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text(
        "import a_module_that_is_not_installed\n"
        "from protean.domain import Domain\n\n"
        'app = Domain(name="myproj")\n'
    )

    assert _resolve_project(str(tmp_path / "proj")) == ("myproj", "app")


def test_unsupported_element_type_raises(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "widget", "Foo")

    assert "aggregate" in str(exc_info.value)


def test_invalid_name_raises(tmp_path):
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "aggregate", "not a name")

    message = str(exc_info.value)
    assert "not a name" in message
    assert "identifier" in message


@pytest.mark.parametrize(
    "name",
    [
        # The slug ``class`` gives ``class = cls(...)``, which does not compile.
        "class",
        "for",
        "import",
        "return",
        "lambda",
        # The class ``None`` gives ``class None:``, which does not compile.
        "None",
        "True",
        # The PascalCase form of ``none`` is the keyword ``None``.
        "none",
        # A trailing underscore is not a word, so the slug is ``class``.
        "class_",
    ],
)
def test_keyword_name_raises(tmp_path, name):
    # A keyword passes ``str.isidentifier`` but cannot name a class or a variable, so
    # the planned code would not compile.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "aggregate", name)

    assert "keyword" in str(exc_info.value)


def test_every_planned_file_compiles_for_an_awkward_name(tmp_path):
    # ``match`` is a soft keyword, so it is a valid name and the planner accepts it.
    project = _write_project(tmp_path / "proj", "myproj", "myproj")

    plan = plan_add_slice(str(project), "aggregate", "match")

    assert len(plan.operations) > 0
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_no_src_directory_raises(tmp_path):
    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path), "aggregate", "Order")

    assert "src" in str(exc_info.value)


def test_no_domain_py_raises(tmp_path):
    (tmp_path / "src").mkdir()

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path), "aggregate", "Order")

    assert "domain.py" in str(exc_info.value)


def test_unparseable_domain_py_raises(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text("def (:\n")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path / "proj"), "aggregate", "Order")

    assert "domain.py" in str(exc_info.value)


def test_domain_py_that_is_not_utf8_raises(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_bytes(
        'myproj = Domain(name="caf\u00e9")\n'.encode("latin-1")
    )

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path / "proj"), "aggregate", "Order")

    assert "domain.py" in str(exc_info.value)


def test_more_than_one_package_raises(tmp_path):
    project = _write_project(tmp_path / "proj", "alpha", "alpha")
    # A second composition root under src/ makes the target ambiguous.
    _write_project(project, "beta", "beta")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(project), "aggregate", "Order")

    message = str(exc_info.value)
    assert "alpha" in message and "beta" in message


def test_domain_py_without_domain_call_raises(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text("x = 1\n")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path / "proj"), "aggregate", "Order")

    assert "Domain" in str(exc_info.value)


def test_domain_py_with_non_name_call_target_raises(tmp_path):
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text("app = make_factory()(name='x')\n")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path / "proj"), "aggregate", "Order")

    assert "Domain" in str(exc_info.value)


def test_generator_rejection_arrives_as_an_add_plan_error(tmp_path):
    # The CLI catches ``AddPlanError`` and prints a usage error, so a
    # ``SliceGeneratorError`` would reach the user as a traceback. ``Repo`` derives the
    # slug ``repo``, which the generated handler uses as the local for its repository.
    _write_project(tmp_path, "myproj", "domain")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path), "aggregate", "Repo")

    assert "repo" in str(exc_info.value)


@pytest.mark.parametrize(
    ("name", "slug"), [("Repo", "repo"), ("CurrentDomain", "current_domain")]
)
def test_name_the_generator_rejects_arrives_as_an_add_plan_error(tmp_path, name, slug):
    # The generated handler and projector bind ``repo`` and read ``current_domain``,
    # so the generator rejects a slug that would shadow either name.
    _write_project(tmp_path, "myproj", "myproj")

    with pytest.raises(AddPlanError) as exc_info:
        plan_add_slice(str(tmp_path), "aggregate", name)

    assert repr(slug) in str(exc_info.value)


def test_default_add_output_matches_the_pre_refactor_golden(tmp_path):
    """``add``'s default slice matches ``golden_add_order.txt`` byte for byte.

    The other tests in this module assert snippets. A renderer change to whitespace,
    ordering, wording or an import group passes all of them. Update the golden file
    only with a decision to change what every generated slice looks like.
    """
    _write_project(tmp_path, "myproj", "myproj")

    plan = plan_add_slice(str(tmp_path), "aggregate", "Order")

    rendered = "".join(f"===== {op.path} =====\n{op.content}" for op in plan.operations)
    golden = (Path(__file__).parent / "golden_add_order.txt").read_text()

    assert rendered == golden


@pytest.mark.parametrize(
    ("name", "domain_var", "expected_slug"),
    [
        ("Order", "myproj", "order"),
        ("OrderItem", "myproj", "order_item"),
        ("orderItem", "myproj", "order_item"),
        ("order_item", "myproj", "order_item"),
        ("aB", "myproj", "a_b"),
        ("XMLHttp", "myproj", "xml_http"),
        ("Order", "domain", "order"),
        ("Order", "_domain", "order"),
        ("Order", "date", "order"),
        ("Order", "app", "order"),
    ],
)
def test_names_and_domain_variables_add_has_always_accepted(
    tmp_path, name, domain_var, expected_slug
):
    # Each rejection rule in the generator can turn a working project into a failure.
    # During review, rules rejected these cases:
    # - ``aB``, whose class and slug do not round-trip.
    # - A domain bound to ``date``, a name the default slice never emits.
    # - A domain bound to ``_domain``, an ordinary private name and not a mangled one.
    # The test fixes the accepted set, so a later rule cannot narrow it unnoticed.
    _write_project(tmp_path, "myproj", domain_var)

    plan = plan_add_slice(str(tmp_path), "aggregate", name)

    assert plan.operations[0].path == f"src/myproj/{expected_slug}/__init__.py"
    for op in plan.operations:
        compile(op.content, op.path, "exec")
