"""``protean upgrade`` rewrites the methods that a ``HasMany`` field generated."""

import subprocess
import sys
from pathlib import Path

import pytest

from protean.upgrade_rewrite import FileResult, _check_parses, scan
from tests.support.upgrade_cases import Result, case, modules, run
from tests.support.upgrade_roles import upgrade

ROOT = Path(__file__).parents[2]
CASES = ROOT / "tests" / "support" / "upgrade_trees" / "child_methods"
UNTRACED = "Left unchanged: the source does not show one class for"
NOT_FOUND = 'raise ObjectNotFoundError("No linked entities matching criteria found")'


def _shop(tmp_path: Path, code: str = "pass", method: str = "pass") -> Result:
    text = case(CASES / "shop.py", code=code, method=method)
    return run(tmp_path, {"shop.py": text})


def _module(tmp_path: Path, name: str) -> Result:
    return run(tmp_path, {"shop.py": (CASES / name).read_text()})


def _rewritten(result: Result, old: str, new: str) -> dict[str, str]:
    """Return the fixes at ``old``, which the rewrite replaces with ``new``."""
    found = result.at(old)
    assert result.has(new), result.after["shop.py"]
    assert not result.has(old)
    assert not found["OLD_CHILD_METHOD"].startswith("Left unchanged")
    return found


def _left(result: Result, line: str, module: str = "shop.py") -> str:
    """Return the reason at ``line``, which is unchanged and has one finding."""
    found = result.at(line, module)
    assert set(found) == {"OLD_CHILD_METHOD"}
    assert result.has(line, module), result.after[module]
    assert found["OLD_CHILD_METHOD"].startswith("Left unchanged: ")
    assert result.exit_code == 1
    assert f"{module}:" in result.output
    return found["OLD_CHILD_METHOD"]


def _unlisted(result: Result, line: str) -> None:
    assert result.has(line), result.after["shop.py"]
    assert result.at(line) == {}


def _codes(result: FileResult) -> list[str]:
    return [form.finding.code for form in result.forms]


def _outcome(tmp_path: Path, result: Result, script: str) -> str:
    """Run ``script`` after a rewritten module in a fresh process and return what it prints."""
    path = tmp_path / "rewritten.py"
    path.write_text(f"{result.after['shop.py']}\n\nd.init(traverse=False)\n{script}")
    done = subprocess.run(
        [sys.executable, str(path)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[-1]


class TestAdd:
    def test_a_child_that_the_call_builds_is_appended(self, tmp_path):
        line = 'order.add_items(OrderItem(sku="A-1"))'
        result = _shop(tmp_path, f"order = Order(limit=1)\n{line}")

        new = 'order.items.append(OrderItem(sku="A-1"))'
        found = _rewritten(result, line, new)
        assert found == {"OLD_CHILD_METHOD": new}
        assert result.exit_code == 0

    def test_a_method_appends_to_its_own_list(self, tmp_path):
        code = "item = OrderItem(sku=first)\nself.add_items(item)"
        result = _shop(tmp_path, method=code)

        _rewritten(result, "self.add_items(item)", "self.items.append(item)")

    def test_a_list_of_new_children_extends(self, tmp_path):
        line = 'order.add_items([OrderItem(sku="A"), OrderItem(sku="B")])'
        result = _shop(tmp_path, line)

        new = 'order.items.extend([OrderItem(sku="A"), OrderItem(sku="B")])'
        _rewritten(result, line, new)

    def test_an_empty_list_clears(self, tmp_path):
        result = _shop(tmp_path, "order.add_items([])")

        _rewritten(result, "order.add_items([])", "order.items.clear()")

    def test_existing_children_and_parameters_are_reported(self, tmp_path):
        result = _shop(
            tmp_path,
            "existing = order.items[0]\n"
            "order.add_items(existing)\n"
            "order.add_items(wanted)",
        )

        assert "`existing` is a new child" in _left(result, "order.add_items(existing)")
        assert "`wanted` is a new child" in _left(result, "order.add_items(wanted)")

    @pytest.mark.parametrize(
        ("code", "line", "reason"),
        [
            pytest.param(
                "item = OrderItem()\norder.items.append(item)\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code already puts `item` in a list",
                id="added-before",
            ),
            pytest.param(
                "item = OrderItem()\nother = Order(items=[item])\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code already puts `item` in a list",
                id="passed-to-a-constructor",
            ),
            pytest.param(
                "item = OrderItem()\nfor _ in range(2):\n    order.add_items(item)",
                "order.add_items(item)",
                "the loop can add `item` more than once",
                id="bound-outside-the-loop",
            ),
            pytest.param(
                "item = OrderItem()\norder.add_items([item, item])",
                "order.add_items([item, item])",
                "the list holds `item` more than once",
                id="repeated-in-the-list",
            ),
            pytest.param(
                "order.add_items(BasketItem())",
                "order.add_items(BasketItem())",
                "does not show that `BasketItem()` is a new child",
                id="another-class",
            ),
            pytest.param(
                "order.add_items(late)\nlate = OrderItem()",
                "order.add_items(late)",
                "does not show that `late` is a new child",
                id="bound-later",
            ),
            pytest.param(
                "item = OrderItem()\nkept = item\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code already puts `item` in a list",
                id="assigned-to-another-name",
            ),
            pytest.param(
                "order.add_items(*wanted)",
                "order.add_items(*wanted)",
                "Write `order.items.append(...)` for each new child.",
                id="unpacked",
            ),
        ],
    )
    def test_a_child_that_append_can_refuse_is_reported(
        self, tmp_path, code, line, reason
    ):
        assert reason in _left(_shop(tmp_path, code), line)

    def test_a_child_that_a_method_or_a_function_reads_is_appended(self, tmp_path):
        code = "item = OrderItem()\nitem.check()\nprint(item)\norder.add_items(item)"

        result = _shop(tmp_path, code)

        _rewritten(result, "order.add_items(item)", "order.items.append(item)")

    def test_a_child_that_the_loop_builds_is_appended(self, tmp_path):
        code = "for _ in range(2):\n    item = OrderItem()\n    order.add_items(item)"

        result = _shop(tmp_path, code)

        _rewritten(result, "order.add_items(item)", "order.items.append(item)")

    def test_a_call_whose_value_is_used_is_rewritten(self, tmp_path):
        line = "nothing = order.add_items(OrderItem())"
        result = _shop(tmp_path, line)

        _rewritten(result, line, "nothing = order.items.append(OrderItem())")

    def test_a_comment_inside_a_replaced_argument_is_kept(self, tmp_path):
        code = "order.add_items(\n    []  # none\n)"
        result = _shop(tmp_path, code)

        assert "would drop a comment" in _left(result, "order.add_items(")
        assert code.splitlines()[1].strip() in result.after["shop.py"]


class TestRemove:
    def test_a_handler_removes_from_a_loaded_order(self, tmp_path):
        text = case(CASES / "shop.py", code="pass", method="pass").replace(
            "def change(",
            "from protean import handle\n\n\n"
            "class Handler:\n"
            "    @handle(Order)\n"
            "    def drop(self, item, order: Order):\n"
            "        order = d.repository_for(Order).get(item.id)\n"
            "        order.remove_items(item)\n\n\n"
            "def change(",
        )
        result = run(tmp_path, {"shop.py": text})

        _rewritten(result, "order.remove_items(item)", "order.items.remove(item)")

    def test_one_child_is_removed_and_the_new_error_reported(self, tmp_path):
        result = _shop(tmp_path, "order.remove_items(a)")

        found = _rewritten(result, "order.remove_items(a)", "order.items.remove(a)")
        assert found == {
            "OLD_CHILD_METHOD": "order.items.remove(a)",
            "CHILD_REMOVE_RAISES_IF_ABSENT": "`order.items.remove(...)` raises `ValueError` for a child not in the list, and `remove_items` did nothing. Check that the list holds the child first when it can be absent.",
        }
        assert result.exit_code == 0

    def test_several_children_go_in_one_atomic_change(self, tmp_path):
        result = _shop(tmp_path, "order.remove_items([a, b, a])")

        text = result.after["shop.py"]
        assert (
            "    with atomic_change(order):\n"
            "        order.items.remove(a)\n"
            "        order.items.remove(b)\n"
            "    return order\n"
        ) in text
        assert "atomic_change" in text.split("d = Domain")[0]
        assert set(result.at("order.remove_items([a, b, a])")) == {
            "OLD_CHILD_METHOD",
            "CHILD_REMOVE_RAISES_IF_ABSENT",
        }

    def test_a_list_of_one_child_needs_no_block(self, tmp_path):
        result = _shop(tmp_path, "order.remove_items([a, a])")

        _rewritten(result, "order.remove_items([a, a])", "order.items.remove(a)")
        assert "atomic_change" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        "argument",
        [
            "wanted",
            "order.items",
            "obj.items",
            "list(wanted)",
            "wanted if a else b",
            "order.items[1:]",
            "[*wanted]",
        ],
    )
    def test_a_list_is_reported(self, tmp_path, argument):
        line = f"order.remove_items({argument})"

        reason = _left(_shop(tmp_path, line), line)

        assert "Write one `order.items.remove(...)` for each child" in reason

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "order.remove_items([order.items[0], order.items[1]])",
                "one of these is no plain name",
            ),
            ("done = order.remove_items([a, b])", "needs the call to be a statement"),
            (
                "OrderItem().remove_parts([a, b])",
                "the source does not show one class for `OrderItem()`",
            ),
            (
                "d.repository_for(Order).get(a).remove_items([a, b])",
                "this receiver is not a name",
            ),
            ("order.remove_items([])", "the call removes no child. Delete it."),
            (
                "order.remove_items(a, b)",
                "Write `order.items.remove(...)` for each child to go.",
            ),
        ],
    )
    def test_removals_with_no_block_are_reported(self, tmp_path, line, reason):
        assert reason in _left(_shop(tmp_path, line), line)

    def test_the_children_of_a_filter_call_are_reported(self, tmp_path):
        code = "found = order.filter_items(sku=a)\norder.remove_items(found)"

        reason = _left(_shop(tmp_path, code), "order.remove_items(found)")

        assert "`found` is a list, and `remove` takes one child" in reason

    def test_a_comment_inside_the_list_is_kept(self, tmp_path):
        result = _shop(tmp_path, "order.remove_items([\n    a,  # first\n    b,\n])")

        assert "would drop a comment" in _left(result, "order.remove_items([")

    def test_attributes_of_self_go_in_one_atomic_change(self, tmp_path):
        result = _shop(tmp_path, method="self.remove_items([self.head, first])")

        assert (
            "        with atomic_change(self):\n"
            "            self.items.remove(self.head)\n"
            "            self.items.remove(first)\n"
        ) in result.after["shop.py"]

    def test_several_children_of_an_entity_are_reported(self, tmp_path):
        code = "item = OrderItem()\nitem.remove_parts([a, b])"

        reason = _left(_shop(tmp_path, code), "item.remove_parts([a, b])")

        assert "`OrderItem` is not one" in reason

    def test_an_attribute_that_is_a_property_is_reported(self, tmp_path):
        line = "self.remove_items([self.take, first])"

        assert "no plain name" in _left(_shop(tmp_path, method=line), line)

    def test_a_module_that_binds_atomic_change_is_reported(self, tmp_path):
        code = "atomic_change = None\norder.remove_items([a, b])"

        reason = _left(_shop(tmp_path, code), "order.remove_items([a, b])")

        assert "this module binds that name itself" in reason


class TestFilter:
    def test_each_keyword_becomes_a_condition(self, tmp_path):
        line = 'found = order.filter_items(sku="A", quantity=2)'
        result = _shop(tmp_path, line)

        new = '[c for c in order.items if c.sku == "A" and c.quantity == 2]'
        found = _rewritten(result, line, f"found = {new}")
        assert found == {"OLD_CHILD_METHOD": new}

    def test_a_call_in_a_keyword_is_reported(self, tmp_path):
        line = "found = order.filter_items(sku=next_sku())"

        assert "would run `next_sku()` once for each child" in _left(
            _shop(tmp_path, line), line
        )

    @pytest.mark.parametrize(
        ("code", "line", "reason"),
        [
            (
                "found = order.filter_items(a)",
                "found = order.filter_items(a)",
                "`filter_items` takes only keyword arguments",
            ),
            (
                "found = order.filter_items(\n    sku=a,  # why\n)",
                "found = order.filter_items(",
                "would drop a comment",
            ),
            (
                "class Local:\n    found = d.repository_for(Order).get(1).filter_items(sku='A')",
                "found = d.repository_for(Order).get(1).filter_items(sku='A')",
                "a comprehension in a class body",
            ),
        ],
    )
    def test_a_call_with_no_comprehension_is_reported(
        self, tmp_path, code, line, reason
    ):
        assert reason in _left(_shop(tmp_path, code), line)

    def test_unpacked_criteria_are_reported(self, tmp_path):
        line = "found = order.filter_items(**criteria)"

        assert "which attributes `**` names" in _left(_shop(tmp_path, line), line)

    def test_an_argument_called_c_does_not_clash(self, tmp_path):
        line = "found = order.filter_items(sku=c)"
        result = _shop(tmp_path, line)

        _rewritten(result, line, "found = [c1 for c1 in order.items if c1.sku == c]")

    def test_a_call_with_no_keyword_copies_the_list(self, tmp_path):
        line = "found = order.filter_items()"

        _rewritten(_shop(tmp_path, line), line, "found = list(order.items)")

    def test_a_collection_of_datetimes_is_reported(self, tmp_path):
        line = "found = order.filter_items(times=a)"

        assert "to UTC" in _left(_shop(tmp_path, line), line)

    def test_a_call_inside_an_expression_is_rewritten(self, tmp_path):
        line = "count = len(order.filter_items(quantity=-1))"
        result = _shop(tmp_path, line)

        new = "count = len([c for c in order.items if c.quantity == -1])"
        _rewritten(result, line, new)


class TestGetOne:
    LINE = 'item = order.get_one_from_items(sku="A")'

    def test_the_first_match_or_an_error(self, tmp_path):
        result = _shop(tmp_path, self.LINE)

        text = result.after["shop.py"]
        assert (
            '    item = next((c for c in order.items if c.sku == "A"), None)\n'
            "    if item is None:\n"
            f"        {NOT_FOUND}\n"
        ) in text
        assert "from protean.exceptions import ObjectNotFoundError\n" in text
        found = result.at(self.LINE)
        assert set(found) == {"OLD_CHILD_METHOD", "CHILD_LOOKUP_RETURNS_FIRST"}
        assert found["CHILD_LOOKUP_RETURNS_FIRST"] == (
            "When several children match, this now returns the first one, and `get_one_from_items` raised `TooManyObjectsError`. Count the matches first when more than one is an error."
        )
        assert result.exit_code == 0

    def test_the_rewritten_lines_raise_for_no_match_and_return_the_first(
        self, tmp_path
    ):
        result = _shop(tmp_path, f"{self.LINE}\nreturn item")
        script = """
with d.domain_context():
    two = Order(items=[OrderItem(sku="A", quantity=n) for n in (7, 8)])
    found = [change(two, *[None] * 5).quantity]
    try:
        change(Order(items=[OrderItem(sku="B")]), *[None] * 5)
    except ObjectNotFoundError as exc:
        found.append(str(exc))
print(found)
"""
        assert _outcome(tmp_path, result, script) == (
            "[7, 'No linked entities matching criteria found']"
        )

    @pytest.mark.parametrize(
        "line",
        [
            'return order.get_one_from_items(sku="A")',
            'print(order.get_one_from_items(sku="A").quantity)',
            'item = other = order.get_one_from_items(sku="A")',
        ],
    )
    def test_a_lookup_outside_an_assignment_is_reported(self, tmp_path, line):
        reason = _left(_shop(tmp_path, line), line)

        assert "The rewrite covers only `<name> = <call>`" in reason

    def test_a_module_that_binds_the_error_is_reported(self, tmp_path):
        result = _shop(tmp_path, f"ObjectNotFoundError = None\n{self.LINE}")

        assert "needs `ObjectNotFoundError`" in _left(result, self.LINE)

    def test_a_call_with_no_keyword_takes_the_first_child(self, tmp_path):
        line = "item = order.get_one_from_items()"
        result = _shop(tmp_path, line)

        _rewritten(result, line, "item = next(iter(order.items), None)")
        assert result.has(NOT_FOUND)


class TestReceivers:
    def test_an_untraced_receiver_with_a_known_list_is_reported(self, tmp_path):
        text = "from shop import Order\n\n\ndef add(obj, x):\n    obj.add_items(x)\n"
        shop = case(CASES / "shop.py", code="pass", method="pass")
        result = run(tmp_path, {"shop.py": shop, "use.py": text})

        reason = _left(result, "obj.add_items(x)", "use.py")

        assert reason.startswith(f"{UNTRACED} `obj`")

    def test_other_methods_with_the_same_prefix_are_not_listed(self, tmp_path):
        result = _shop(
            tmp_path,
            "obj.add_middleware(a)\nobj.filter_call_sites(b)\norder.remove_items(a)",
        )

        _unlisted(result, "obj.add_middleware(a)")
        _unlisted(result, "obj.filter_call_sites(b)")
        assert result.has("order.items.remove(a)")
        assert result.exit_code == 0

    def test_a_method_the_class_defines_under_no_list_name_is_not_listed(
        self, tmp_path
    ):
        result = _shop(
            tmp_path, method="self.add_note(first)\nself.remove_items(first)"
        )

        _unlisted(result, "self.add_note(first)")
        assert result.has("self.items.remove(first)")

    def test_an_imported_class_wins_over_its_namesake(self, tmp_path):
        result = run(tmp_path, modules(CASES / "two_orders"))

        assert result.has('order.items.append(OrderItem(sku="A"))', "service.py")
        assert result.exit_code == 0

    def test_a_quoted_name_of_two_classes_is_reported(self, tmp_path):
        result = _module(tmp_path, "quoted.py")

        assert _left(result, "order.remove_items(item)").startswith(UNTRACED)

    @pytest.mark.parametrize(
        ("line", "new"),
        [
            ("order.remove_lines(command.a)", "order.lines.remove(command.a)"),
            ("quoted.remove_lines(command.b)", "quoted.lines.remove(command.b)"),
            ("loaded.remove_lines(command.c)", "loaded.lines.remove(command.c)"),
            (
                "d.repository_for(Order).get(command.id).remove_lines(command.d)",
                "d.repository_for(Order).get(command.id).lines.remove(command.d)",
            ),
            ("built.remove_notes(command.e)", "built.notes.remove(command.e)"),
            ("stated.remove_lines(command.f)", "stated.lines.remove(command.f)"),
        ],
    )
    def test_each_receiver_the_source_settles(self, tmp_path, line, new):
        _rewritten(_module(tmp_path, "receivers.py"), line, new)

    @pytest.mark.parametrize(
        "line", ["either.remove_lines(command.g)", "looped.remove_lines(command.h)"]
    )
    def test_a_receiver_with_an_open_binding_is_reported(self, tmp_path, line):
        result = _module(tmp_path, "receivers.py")

        assert _left(result, line).startswith(UNTRACED)

    @pytest.mark.parametrize(
        "code",
        [
            "held = Order()\nfor held in wanted:\n    pass\n{}",
            "held = Order()\ndef swap():\n    nonlocal held\n    held = a\n{}",
            "held = Order()\n[held := each for each in wanted]\n{}",
            "held = Order()\nimport held\n{}",
            "held = Order()\ntry:\n    pass\nexcept ValueError as held:\n    pass\n{}",
            "held = Order()\nmatch a:\n    case held:\n        pass\n{}",
            "held = Order()\nmatch a:\n    case {{**held}}:\n        pass\n{}",
            "def inner(*held):\n    {}",
            "def inner(held):\n    {}",
            "held: list[Order] = a\n{}",
            "class Local:\n    held = Order()\n    {}",
            "held = obj.pop()\n{}",
        ],
    )
    def test_a_name_with_a_value_the_source_does_not_show_is_reported(
        self, tmp_path, code
    ):
        line = "held.remove_items(a)"

        assert UNTRACED in _left(_shop(tmp_path, code.format(line)), line)

    @pytest.mark.parametrize(
        "code",
        [
            "[held.remove_items(a) for held in wanted]",
            "lambda held: held.remove_items(a)",
        ],
    )
    def test_a_name_that_an_expression_binds_is_reported(self, tmp_path, code):
        assert _left(_shop(tmp_path, code), code).startswith(f"{UNTRACED} `held`")

    def test_a_name_bound_by_a_walrus_is_traced(self, tmp_path):
        code = "if held := Order():\n    held.remove_items(a)"

        result = _shop(tmp_path, code)

        _rewritten(result, "held.remove_items(a)", "held.items.remove(a)")

    @pytest.mark.parametrize(
        "header",
        [
            "@staticmethod\n    def other(self, first):",
            "@classmethod\n    def other(self, first):",
            "def other(this, self, first):",
        ],
    )
    def test_a_first_parameter_that_is_no_instance_is_reported(self, tmp_path, header):
        text = case(CASES / "shop.py", code="pass", method="self.remove_items(first)")
        result = run(
            tmp_path,
            {"shop.py": text.replace("def take(self, first, second):", header)},
        )

        line = "self.remove_items(first)"
        assert _left(result, line).startswith(f"{UNTRACED} `self`")

    def test_a_name_bound_to_two_classes_is_reported(self, tmp_path):
        code = "held = Order()\nheld = Basket()\nheld.remove_items(a)"

        reason = _left(_shop(tmp_path, code), "held.remove_items(a)")

        assert reason.startswith(f"{UNTRACED} `held`")


class TestReservedNames:
    def test_a_replay_handler_appends_to_a_reserved_list(self, tmp_path):
        result = _module(tmp_path, "event_sourced.py")

        _rewritten(
            result,
            "self.add_notes(Note(text=event.text))",
            "self.notes.append(Note(text=event.text))",
        )
        assert (
            "        self.notes.remove(event.first)\n"
            "        self.notes.remove(event.second)\n"
        ) in result.after["shop.py"]

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("self.add_notes([])", "self.notes.clear()"),
            (
                "self.add_notes([Note(), event.note])",
                "self.notes.extend([Note(), event.note])",
            ),
            ("self.remove_notes(event.note)", "self.notes.remove(event.note)"),
            ("self.remove_notes([event.note])", "self.notes.remove(event.note)"),
        ],
    )
    def test_each_call_replay_drops_has_a_list_method(self, tmp_path, old, new):
        found = _rewritten(self._replayed(tmp_path, old), old, new)

        assert found == {"OLD_CHILD_METHOD": new}

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            ("self.add_notes()", "Write `self.notes.append(...)` for each child."),
            ("self.remove_notes([])", "the call removes no child. Delete it."),
            ("self.remove_notes([*event.all])", "one `remove` for each child"),
            (
                "a = self.remove_notes([event.a, event.b])",
                "one `remove` for each child",
            ),
        ],
    )
    def test_other_calls_on_a_reserved_name_are_reported(self, tmp_path, line, reason):
        assert reason in _left(self._replayed(tmp_path, line), line)

    def test_a_comment_in_a_call_on_a_reserved_name_is_kept(self, tmp_path):
        code = "self.remove_notes([  # old\n            event.a,\n        ])"
        result = self._replayed(tmp_path, code)

        assert "would drop a comment" in _left(result, "self.remove_notes([  # old")

    @staticmethod
    def _replayed(tmp_path: Path, code: str) -> Result:
        text = (CASES / "event_sourced.py").read_text()
        old = "self.add_notes(Note(text=event.text))"
        assert old in text
        return run(tmp_path, {"shop.py": text.replace(old, code)})

    def test_a_method_the_class_defines_is_not_listed(self, tmp_path):
        result = _module(tmp_path, "event_sourced.py")

        _unlisted(result, "self.add_tags(event.text)")
        assert result.has("self.notes.append(Note(text=event.text))")


class TestRewrittenCode:
    def test_an_absent_child_raises_value_error(self, tmp_path):
        result = _shop(tmp_path, "order.remove_items(a)")
        script = """
with d.domain_context():
    try:
        change(Order(), OrderItem(), *[None] * 4)
    except ValueError as exc:
        print("ValueError")
"""
        assert _outcome(tmp_path, result, script) == "ValueError"

    def test_the_block_checks_an_invariant_after_the_last_removal(self, tmp_path):
        text = (
            case(
                CASES / "shop.py",
                code="order.remove_items([a, b])",
                method="pass",
            )
            .replace("Domain, Entity\n", "Domain, Entity, invariant\n")
            .replace(
                "    def take(",
                "    @invariant.post\n"
                "    def even(self):\n"
                "        if len(self.items) % 2:\n"
                "            raise ValidationError({'items': ['odd']})\n\n"
                "    def take(",
            )
            .replace(
                "from protean.fields import",
                "from protean.exceptions import ValidationError\n"
                "from protean.fields import",
            )
        )
        result = run(tmp_path, {"shop.py": text})
        assert result.has("with atomic_change(order):")
        script = """
with d.domain_context():
    children = [OrderItem(sku=text) for text in "ABCD"]
    order = Order(items=children)
    found = [i.sku for i in change(order, *children[:2], *[None] * 3).items]
    try:
        order.items.remove(children[2])
    except ValidationError as exc:
        found.append(exc.messages)
print(found)
"""
        assert _outcome(tmp_path, result, script) == "['C', 'D', {'items': ['odd']}]"

    def test_the_filtering_tests_pass_after_the_rewrite(self, tmp_path):
        source = (
            ROOT / "tests" / "entity" / "associations" / "test_has_many_filtering.py"
        )
        before = source.read_text()
        target = tmp_path / "project" / source.name
        target.parent.mkdir()
        target.write_text(before)

        result = upgrade(target)

        after = target.read_text()
        lookups = [
            n
            for n, line in enumerate(before.splitlines(), 1)
            if "get_one_from_items" in line
        ]
        assert len(lookups) == 3
        for number in lookups:
            assert before.splitlines()[number - 1] in after.splitlines()
            assert (
                f"{source.name}:{number}: OLD_CHILD_METHOD Left unchanged"
                in result.stdout
            )
        assert before.count("= order.filter_items(") == after.count(
            " = [c for c in order.items if "
        )
        assert before.count("= order.filter_items(") > 0
        assert "filter_items(" not in after
        (target.parent / "conftest.py").write_text(
            "from tests.conftest import *  # noqa: F403\n"
        )
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "-c",
                "/dev/null",
                f"--rootdir={target.parent}",
                str(target),
            ],
            capture_output=True,
            text=True,
            check=False,
            cwd=ROOT,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert f"{before.count('def test_')} passed" in done.stdout


class TestRuns:
    CODE = (
        "order.add_items(OrderItem())\n"
        "order.remove_items([a, b])\n"
        'item = order.get_one_from_items(sku="A")\n'
        "obj.add_items(a)"
    )

    def test_a_second_run_changes_no_file(self, tmp_path):
        first = _shop(tmp_path, self.CODE)

        again = upgrade(tmp_path / "project")

        assert again.stdout.splitlines()[-1] == (
            "0 file(s) rewritten, 1 form(s) left unchanged"
        )
        assert (tmp_path / "project" / "shop.py").read_text() == first.after["shop.py"]

    def test_a_renamed_name_inside_a_call_is_rewritten_too(self, tmp_path):
        text = (
            case(
                CASES / "shop.py",
                code="order.add_items(OrderItem(sku=str(BaseEntity)))",
                method="pass",
            )
            .replace("Domain, Entity\n", "Domain\n")
            .replace("(Entity,", "(BaseEntity,")
            .replace(
                "from protean.fields",
                "from protean.core.entity import BaseEntity\nfrom protean.fields",
            )
        )
        result = run(tmp_path, {"shop.py": text})

        assert result.has("order.items.append(OrderItem(sku=str(Entity)))")

    def test_a_file_that_would_not_parse_keeps_its_forms(self, tmp_path):
        root = tmp_path / "tree"
        root.mkdir()
        code = "order.remove_items(a)"
        text = case(CASES / "shop.py", code=code, method="pass")
        (root / "shop.py").write_text(text)
        (result,) = scan(root)
        assert "CHILD_REMOVE_RAISES_IF_ABSENT" in _codes(result)
        result.rewritten = "def ("

        _check_parses(result)

        assert result.rewritten is None
        assert "CHILD_REMOVE_RAISES_IF_ABSENT" not in _codes(result)
        assert all(
            form.left
            for form in result.forms
            if form.finding.code == "OLD_CHILD_METHOD"
        )
