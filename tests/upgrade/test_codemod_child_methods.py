"""``protean upgrade`` rewrites the methods that a ``HasMany`` field generated."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from protean.upgrade_rewrite import FileResult, _check_compiles, scan
from protean.upgrade_rewrite.findings import TITLES
from tests.support.project_tests import passed_count, run_tests_in
from tests.support.upgrade_cases import Result, case, modules, python, run
from tests.support.upgrade_roles import upgrade

ROOT = Path(__file__).parents[2]
CASES = ROOT / "tests" / "support" / "upgrade_trees" / "child_methods"
UNTRACED = "Left unchanged: the source does not show one class for"
NOT_FOUND = 'raise ObjectNotFoundError("No linked entities matching criteria found")'


def _shop(tmp_path: Path, code: str = "pass", method: str = "pass") -> Result:
    text = case(CASES / "shop.py", code=code, method=method)
    return run(tmp_path, {"shop.py": text})


def _joined(tmp_path: Path, code: str) -> Result:
    return run(tmp_path, {"shop.py": case(CASES / "joined.py", code=code)})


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
                "earlier code can store `item`",
                id="added-before",
            ),
            pytest.param(
                "item = OrderItem()\nother = Order(items=[item])\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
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
                "earlier code can store `item`",
                id="assigned-to-another-name",
            ),
            pytest.param(
                "kept = item = OrderItem()\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="two-names-in-one-statement",
            ),
            pytest.param(
                "obj.put(item := OrderItem())\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="named-inside-a-call",
            ),
            pytest.param(
                "item = OrderItem()\norder.items = order.items + [item]\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="joined-to-a-list",
            ),
            pytest.param(
                "item = OrderItem()\nkept = item if a else b\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="one-outcome-of-a-condition",
            ),
            pytest.param(
                "item = OrderItem()\nfor each in [item]:\n    obj.put(each)\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="looped-over",
            ),
            pytest.param(
                "item = OrderItem()\nyield item\norder.add_items(item)",
                "order.add_items(item)",
                "yield it",
                id="yielded",
            ),
            pytest.param(
                "item = OrderItem()\nobj.put(item)\norder.add_items(item)",
                "order.add_items(item)",
                "pass it to a call",
                id="passed-to-a-method",
            ),
            pytest.param(
                "print = obj.put\nitem = OrderItem()\nprint(item)\norder.add_items(item)",
                "order.add_items(item)",
                "pass it to a call",
                id="passed-to-a-function-with-the-name-of-a-builtin",
            ),
            *(
                pytest.param(
                    f"item = OrderItem()\n{use}\norder.add_items(item)",
                    "order.add_items(item)",
                    "earlier code can store `item`",
                    id=name,
                )
                for name, use in {
                    "captured-by-a-match": "match item:\n    case other:\n        pass",
                    "returned-by-getattr": 'other = getattr(None, "x", item)',
                    "taken-from-a-list": "other = [item][0]",
                    "copied-with-its-list": "other = [item].copy()",
                    "bound-by-with": "with item as other:\n    pass",
                    "used-as-a-key": "a[item] = 1",
                    "returned-by-a-lambda": "a.append((lambda: item)())",
                    "returned-by-a-function": "def make():\n    return item\na.append(make())",
                    "either-of-two": "(item or a).join(order)",
                }.items()
            ),
            pytest.param(
                "item = OrderItem()\nif a:\n    item = b\norder.add_items(item)",
                "order.add_items(item)",
                "does not show that `item` is a new child",
                id="another-value-in-a-branch",
            ),
            pytest.param(
                "item = OrderItem()\nobj.put(item)\nif a:\n    item = OrderItem()\norder.add_items(item)",
                "order.add_items(item)",
                "earlier code can store `item`",
                id="replaced-only-in-a-branch",
            ),
            *(
                pytest.param(
                    f"for each in wanted:\n    {use}\n    order.add_items(item)",
                    "order.add_items(item)",
                    "the loop can add `item` more than once",
                    id=name,
                )
                for name, use in {
                    "second-part-of-and": "kept = 1 if each and (item := OrderItem()) else 2",
                    "one-side-of-a-condition": "kept = (item := OrderItem()).sku if each else 2",
                    "end-of-a-comparison": "kept = 1 if a < b < (item := OrderItem()) else 2",
                    "message-of-an-assertion": "assert each, (item := OrderItem()).sku",
                    "guard-of-a-case": "match each:\n        case 1 if (item := OrderItem()):\n            pass",
                }.items()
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

    def test_a_child_that_earlier_code_only_reads_is_appended(self, tmp_path):
        code = (
            "item = OrderItem()\n"
            "item.check()\n"
            "print(item)\n"
            "kept = 1 if item else 2\n"
            "assert item != a and not isinstance(item, Part)\n"
            "text = f'{item}'\n"
            "item.sku = [each for each in b if item]\n"
            "if item and a:\n"
            "    return [item]\n"
            "order.add_items(item)"
        )

        result = _shop(tmp_path, code)

        _rewritten(result, "order.add_items(item)", "order.items.append(item)")

    @pytest.mark.parametrize(
        "use",
        [
            "item.join(order)",
            "item.join(order=order)",
            "item.join_list(order.items)",
            'item.rename("B").join(order)',
            '(item := OrderItem(sku="A")).join(order)',
        ],
    )
    def test_a_child_whose_method_gets_the_order_is_reported(self, tmp_path, use):
        code = f'item = OrderItem(sku="A")\n{use}\norder.add_items(item)'
        result = _joined(tmp_path, code)

        reason = _left(result, "order.add_items(item)")

        assert "calls a method on `item`" in reason
        assert "a value read from `order`" in reason
        script = """
with d.domain_context():
    print(len(change(Order(), None, None).items))
"""
        assert _outcome(tmp_path, result, script) == "1"

    def test_a_list_with_a_child_whose_method_gets_the_order_is_reported(
        self, tmp_path
    ):
        line = "order.add_items([OrderItem(), item])"
        code = f"item = OrderItem()\nitem.join(order)\n{line}"

        reason = _left(_joined(tmp_path, code), line)

        assert "calls a method on `item`" in reason

    def test_a_child_whose_method_gets_the_loaded_order_is_reported(self, tmp_path):
        loaded = "d.repository_for(Order).get(a)"
        code = f"item = OrderItem()\nitem.join({loaded})\n{loaded}.add_items(item)"

        reason = _left(_joined(tmp_path, code), f"{loaded}.add_items(item)")

        assert f"a value read from `{loaded}`" in reason

    def test_a_child_whose_method_gets_another_loaded_order_is_appended(self, tmp_path):
        loaded = "d.repository_for(Order).get(a)"
        code = "item = OrderItem()\nitem.join(d.repository_for(Order).get(b))"
        result = _joined(tmp_path, f"{code}\n{loaded}.add_items(item)")

        _rewritten(result, f"{loaded}.add_items(item)", f"{loaded}.items.append(item)")

    def test_a_child_whose_method_gets_self_is_reported(self, tmp_path):
        code = "item = OrderItem()\nitem.join(self)\nself.add_items(item)"

        reason = _left(_shop(tmp_path, method=code), "self.add_items(item)")

        assert "a value read from `self`" in reason

    @pytest.mark.parametrize(
        "code",
        [
            'item = OrderItem()\nitem.rename("B")',
            "item = OrderItem()\nitem.rename(a)",
            "item = OrderItem()\nitem.join(order)\nitem = OrderItem()",
            "item = OrderItem()\na.join(order)",
        ],
        ids=["literal", "another-name", "an-earlier-child", "another-object"],
    )
    def test_a_child_whose_methods_do_not_get_the_order_is_appended(
        self, tmp_path, code
    ):
        result = _joined(tmp_path, f"{code}\norder.add_items(item)")

        _rewritten(result, "order.add_items(item)", "order.items.append(item)")

    def test_a_child_that_an_unpacking_binds_is_reported(self, tmp_path):
        code = "first, second = OrderItem(), OrderItem()\norder.add_items(first)"

        reason = _left(_shop(tmp_path, code), "order.add_items(first)")

        assert "does not show that `first` is a new child" in reason

    def test_a_child_that_the_loop_builds_is_appended(self, tmp_path):
        code = "for _ in range(2):\n    item = OrderItem()\n    order.add_items(item)"

        result = _shop(tmp_path, code)

        _rewritten(result, "order.add_items(item)", "order.items.append(item)")

    @pytest.mark.parametrize(
        "use",
        [
            "kept = 1 if (item := OrderItem()) and each else 2",
            "kept = 1 if (item := OrderItem()) < a < b else 2",
            "assert (item := OrderItem()), each",
        ],
    )
    def test_a_child_that_each_pass_of_the_loop_names_is_appended(self, tmp_path, use):
        code = f"for each in wanted:\n    {use}\n    order.add_items(item)"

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

    def test_a_child_entity_appends_to_its_own_list(self, tmp_path):
        code = "item = OrderItem()\nitem.add_parts(Part())"

        _rewritten(
            _shop(tmp_path, code), "item.add_parts(Part())", "item.parts.append(Part())"
        )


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

        found = _rewritten(
            result, "order.remove_items([a, a])", "order.items.remove(a)"
        )
        assert set(found) == {"OLD_CHILD_METHOD", "CHILD_REMOVE_RAISES_IF_ABSENT"}
        assert "atomic_change" not in result.after["shop.py"]

    @pytest.mark.parametrize(
        "header",
        [
            "from protean import atomic_change\nwith atomic_change(order):",
            "import protean as p\nwith p.atomic_change(order):",
            "from protean import atomic_change\nwith obj, atomic_change(order):\n    if a:",
        ],
    )
    def test_several_children_in_an_open_block_are_reported(self, tmp_path, header):
        line = "order.remove_items([a, b])"
        indent = " " * (4 * header.count(":"))

        reason = _left(_shop(tmp_path, f"{header}\n{indent}{line}"), line)

        assert "would run them when it ends" in reason
        assert "with no `with` block of its own" in reason

    def test_several_children_in_an_apply_handler_are_reported(self, tmp_path):
        line = "self.remove_items([first, second])"
        text = case(CASES / "shop.py", code="pass", method=line)
        for old, new in (
            (
                "import Aggregate, Domain, Entity",
                "import Aggregate, Domain, Entity, apply",
            ),
            ("    def take(", "    @apply\n    def take("),
        ):
            assert old in text
            text = text.replace(old, new)

        reason = _left(run(tmp_path, {"shop.py": text}), line)

        assert "an `@apply` handler around this call" in reason

    @pytest.mark.parametrize(
        "line", ["order.remove_items(a)", "order.remove_items([a])"]
    )
    def test_one_child_in_an_open_block_is_removed(self, tmp_path, line):
        code = (
            f"from protean import atomic_change\nwith atomic_change(order):\n    {line}"
        )

        _rewritten(_shop(tmp_path, code), line, "order.items.remove(a)")

    def test_several_children_in_another_block_get_a_block_of_their_own(self, tmp_path):
        code = "with obj.lock():\n    order.remove_items([a, b])"

        result = _shop(tmp_path, code)

        assert result.has("with atomic_change(order):")
        assert result.exit_code == 0

    @pytest.mark.parametrize(
        "line",
        [
            "order.remove_items(order.stale)",
            "order.remove_items(order.old)",
            "order.remove_items(order.gone())",
            "order.remove_items(find_all(order))",
            "order.remove_items(both)",
        ],
    )
    def test_a_value_declared_as_a_collection_is_reported(self, tmp_path, line):
        reason = _left(self._declared(tmp_path), line)

        assert "can be a list or another collection" in reason

    @pytest.mark.parametrize("value", ["order.head", "order.last()", "find_one(order)"])
    def test_a_value_not_declared_as_a_collection_is_removed(self, tmp_path, value):
        result = self._declared(tmp_path)

        _rewritten(
            result, f"order.remove_items({value})", f"order.items.remove({value})"
        )

    @staticmethod
    def _declared(tmp_path: Path) -> Result:
        files = {
            "shop.py": (CASES / "declared_lists.py").read_text(),
            "finders.py": (CASES / "finders.py").read_text(),
        }
        return run(tmp_path, files)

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
            "[each for each in wanted]",
            "a or [b]",
            "wanted + [a]",
            "[a] * 2",
            "(gone := wanted)",
            "wanted.copy()",
            "sorted(wanted)",
        ],
    )
    def test_a_list_is_reported(self, tmp_path, argument):
        line = f"order.remove_items({argument})"

        reason = _left(_shop(tmp_path, line), line)

        assert "Write one `order.items.remove(...)` for each child" in reason

    @pytest.mark.parametrize(
        "code",
        [
            "gone = []\nfor each in wanted:\n    gone += [each]\n{}",
            "gone = obj.pop()\ngone += [a]\n{}",
            "gone = []\nfor gone in obj:\n    pass\n{}",
            "first, *gone = obj\n{}",
            "gone = []\ndef inner(order: Order):\n    {}",
            "gone = obj.filter_items(sku=a)\n{}",
            "first, gone = a, [b]\n{}",
            "[first, gone] = [a, [b]]\n{}",
            "(first, gone), last = (a, [b]), c\n{}",
        ],
    )
    def test_a_name_with_one_binding_to_a_list_is_reported(self, tmp_path, code):
        line = "order.remove_items(gone)"

        reason = _left(_shop(tmp_path, code.format(line)), line)

        assert "`gone` can be a list" in reason

    @pytest.mark.parametrize(
        "code",
        [
            "first, gone = [a], b",
            "first, gone = obj",
            "first, gone = [*obj, [a]]",
            "first, *middle, gone = a, [b], c",
            "for first, gone in obj:\n    pass",
        ],
    )
    def test_a_name_that_an_unpacking_gives_no_known_list_is_removed(
        self, tmp_path, code
    ):
        line = "order.remove_items(gone)"

        result = _shop(tmp_path, f"{code}\n{line}")

        _rewritten(result, line, "order.items.remove(gone)")

    def test_the_old_call_removes_the_children_of_an_unpacked_list(self, tmp_path):
        code = "first, stale = a, [b]\norder.remove_items(stale)"
        result = _joined(tmp_path, code)

        assert "`stale` can be a list" in _left(result, "order.remove_items(stale)")
        script = """
with d.domain_context():
    kept, gone = OrderItem(sku="A"), OrderItem(sku="B")
    order = change(Order(items=[kept, gone]), kept, gone)
    print([item.sku for item in order.items])
"""
        assert _outcome(tmp_path, result, script) == "['A']"

    def test_a_name_that_a_loop_binds_is_removed(self, tmp_path):
        code = "gone = []\n[order.remove_items(gone) for gone in wanted]"

        result = _shop(tmp_path, code)

        assert result.has("[order.items.remove(gone) for gone in wanted]")

    def test_a_filter_call_on_a_quoted_class_gives_a_list(self, tmp_path):
        shop = case(CASES / "shop.py", code="pass", method="pass")
        use = (CASES / "quoted_filter.py").read_text()
        result = run(tmp_path, {"shop.py": shop, "use.py": use})

        reason = _left(result, "order.remove_items(stale)", "use.py")

        assert "`stale` can be a list" in reason

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            ("(order.remove_items([a, b]))", "no parentheses around it"),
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

        assert (
            "`found` can be a list or another collection, and `remove` takes one"
            in reason
        )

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

    def test_a_repeated_attribute_of_self_is_removed_once(self, tmp_path):
        result = _shop(tmp_path, method="self.remove_items([self.head, self.head])")

        assert result.has("self.items.remove(self.head)")
        assert result.after["shop.py"].count(".remove(") == 1

    @pytest.mark.parametrize(
        ("code", "method"),
        [
            ("order.remove_items([obj.next, obj.next])", "pass"),
            ("pass", "self.remove_items([self.take, self.take])"),
        ],
    )
    def test_a_repeated_attribute_that_can_change_is_reported(
        self, tmp_path, code, method
    ):
        line = method if code == "pass" else code

        assert "no plain name" in _left(_shop(tmp_path, code, method), line)

    def test_several_children_of_an_entity_are_reported(self, tmp_path):
        code = "item = OrderItem()\nitem.remove_parts([a, b])"

        reason = _left(_shop(tmp_path, code), "item.remove_parts([a, b])")

        assert "`OrderItem` is not one" in reason

    def test_an_attribute_that_is_a_property_is_reported(self, tmp_path):
        line = "self.remove_items([self.take, first])"

        assert "no plain name" in _left(_shop(tmp_path, method=line), line)

    @pytest.mark.parametrize(
        "binding",
        [
            "atomic_change = None",
            "from elsewhere import atomic_change",
            "try:\n    from protean import atomic_change\nexcept ImportError:\n    atomic_change = None",
        ],
    )
    def test_a_module_that_binds_atomic_change_is_reported(self, tmp_path, binding):
        code = f"{binding}\norder.remove_items([a, b])"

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
            (
                "class Local:\n    if a:\n        found = d.repository_for(Order).get(1).filter_items(sku=slot)",
                "found = d.repository_for(Order).get(1).filter_items(sku=slot)",
                "a comprehension in a class body",
            ),
        ],
    )
    def test_a_call_with_no_comprehension_is_reported(
        self, tmp_path, code, line, reason
    ):
        assert reason in _left(_shop(tmp_path, code), line)

    def test_a_literal_that_python_cannot_build_is_reported(self, tmp_path):
        line = "found = order.filter_items(sku={{1}})"

        assert "would run `{{1}}` once" in _left(_shop(tmp_path, line), line)

    def test_a_keyword_can_read_an_attribute(self, tmp_path):
        line = "found = order.filter_items(sku=a.sku)"

        _rewritten(
            _shop(tmp_path, line),
            line,
            "found = [c for c in order.items if c.sku == a.sku]",
        )

    def test_the_variable_is_not_the_first_name_of_an_attribute(self, tmp_path):
        line = "found = order.filter_items(sku=c.sku)"

        _rewritten(
            _shop(tmp_path, line),
            line,
            "found = [c1 for c1 in order.items if c1.sku == c.sku]",
        )

    def test_a_receiver_that_binds_a_name_is_reported(self, tmp_path):
        line = "found = d.repository_for(Order).get(key := a).filter_items(sku=b)"

        reason = _left(_shop(tmp_path, line), line)

        assert "Python refuses a `:=`" in reason

    def test_a_receiver_that_binds_a_name_can_be_copied(self, tmp_path):
        order = "d.repository_for(Order).get(key := a)"
        line = f"found = {order}.filter_items()"

        _rewritten(_shop(tmp_path, line), line, f"found = list({order}.items)")

    def test_a_child_entity_filters_its_own_list(self, tmp_path):
        code = "item = OrderItem()\nfound = item.filter_parts(c=1)"

        _rewritten(
            _shop(tmp_path, code),
            "found = item.filter_parts(c=1)",
            "found = [c for c in item.parts if c.c == 1]",
        )

    @pytest.mark.parametrize(
        "code",
        [
            "list = a\nfound = order.filter_items()",
            "found = [order.filter_items() for list in wanted]",
        ],
    )
    def test_a_module_that_binds_list_is_reported(self, tmp_path, code):
        line = code.splitlines()[-1]

        assert "needs Python's `list`" in _left(_shop(tmp_path, code), line)

    def test_a_keyword_that_touches_the_call_stays_apart(self, tmp_path):
        line = "return(order).filter_items()"

        _rewritten(_shop(tmp_path, line), line, "return list((order).items)")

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

        assert "Compare with `datetime` objects that have a time zone." in _left(
            _shop(tmp_path, line), line
        )

    @pytest.mark.parametrize("quoted", ["list", "list[str]", "dict[str, int] | None"])
    def test_a_quoted_collection_of_known_types_is_compared(self, tmp_path, quoted):
        line = "found = order.filter_items(tags=a)"
        result = self._tagged(tmp_path, line, quoted)

        _rewritten(result, line, "found = [c for c in order.items if c.tags == a]")

    @pytest.mark.parametrize(
        ("quoted", "reason"),
        [
            ("list[Stamp]", "does not know whether `Stamp`, in the type of `tags`,"),
            ("list[datetime]", "`tags` is a collection that holds `datetime` values."),
        ],
    )
    def test_a_quoted_collection_of_other_types_is_reported(
        self, tmp_path, quoted, reason
    ):
        line = "found = order.filter_items(tags=a)"

        assert reason in _left(self._tagged(tmp_path, line, quoted), line)

    @staticmethod
    def _tagged(tmp_path: Path, code: str, quoted: str) -> Result:
        """Rewrite the shop whose items have a field ``tags`` of a quoted type."""
        text = case(CASES / "shop.py", code=code, method="pass")
        times = "    times = List(content_type=DateTime)\n"
        assert times in text
        text = text.replace(times, f'{times}    tags: "{quoted}" = None\n')
        return run(tmp_path, {"shop.py": text})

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
            'obj.item = order.get_one_from_items(sku="A")',
            'item: OrderItem = order.get_one_from_items(sku="A")',
            'if a: item = order.get_one_from_items(sku="A")',
            'a = 1; item = order.get_one_from_items(sku="A")',
        ],
    )
    def test_a_lookup_outside_an_assignment_is_reported(self, tmp_path, line):
        reason = _left(_shop(tmp_path, line), line)

        assert "The rewrite covers only `<name> = <call>`" in reason

    @pytest.mark.parametrize(
        "code",
        [
            "item = a\ntry:\n    {}\nexcept ObjectNotFoundError:\n    pass",
            "item = a\ntry:\n    {}\nfinally:\n    print(item)",
            "try:\n    {}\nexcept LookupError:\n    item = None",
            "for each in wanted:\n    try:\n        {}\n    except LookupError:\n        pass",
            "item = a\nwith suppress(ObjectNotFoundError):\n    {}",
            "item = a\nwith contextlib.suppress(LookupError):\n    {}",
            "global item\n{}",
            "def inner(order: Order):\n    nonlocal b\n    b = order.get_one_from_items(sku='B')\n{}",
        ],
    )
    def test_a_name_whose_earlier_value_can_be_read_is_reported(self, tmp_path, code):
        line = "b = order." if "nonlocal" in code else self.LINE
        text = code.format(self.LINE)

        reason = _shop(tmp_path, text).at(line)["OLD_CHILD_METHOD"]

        assert reason.startswith("Left unchanged: when no child matches, `")
        assert "kept any earlier value" in reason

    @pytest.mark.parametrize(
        "code",
        [
            "try:\n    {}\nexcept LookupError:\n    return None",
            "item = a\nwith obj.lock():\n    {}",
            "item = a\n{}",
        ],
    )
    def test_a_name_with_no_earlier_value_to_read_is_rewritten(self, tmp_path, code):
        result = _shop(tmp_path, code.format(self.LINE))

        assert result.has('item = next((c for c in order.items if c.sku == "A"), None)')
        assert result.exit_code == 0

    def test_a_module_that_binds_the_error_is_reported(self, tmp_path):
        result = _shop(tmp_path, f"ObjectNotFoundError = None\n{self.LINE}")

        assert "needs `ObjectNotFoundError`" in _left(result, self.LINE)

    @pytest.mark.parametrize(("value", "variable"), [("c", "c1"), ("(c, c1)", "c2")])
    def test_the_variable_is_a_name_that_no_argument_reads(
        self, tmp_path, value, variable
    ):
        code = f"c1 = a\nitem = order.get_one_from_items(sku={value})"
        result = _shop(tmp_path, code.replace("(c, c1)", "c, quantity=c1"))

        text = result.after["shop.py"]
        assert f"next(({variable} for {variable} in order.items if" in text

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            (
                "item = order.get_one_from_items(**criteria)",
                "which attributes `**` names",
            ),
            (
                "item = order.get_one_from_items(sku=next_sku())",
                "would run `next_sku()` once for each child",
            ),
        ],
    )
    def test_a_lookup_with_no_condition_is_reported(self, tmp_path, line, reason):
        assert reason in _left(_shop(tmp_path, line), line)

    @pytest.mark.parametrize(
        ("name", "line"),
        [
            ("next", "item = order.get_one_from_items(sku=a)"),
            ("iter", "item = order.get_one_from_items()"),
        ],
    )
    def test_a_module_that_binds_a_builtin_is_reported(self, tmp_path, name, line):
        result = _shop(tmp_path, f"{name} = a\n{line}")

        assert f"needs Python's `{name}`" in _left(result, line)

    def test_a_call_with_no_keyword_takes_the_first_child(self, tmp_path):
        line = "item = order.get_one_from_items()"
        result = _shop(tmp_path, line)

        _rewritten(result, line, "item = next(iter(order.items), None)")
        assert result.has(NOT_FOUND)


class TestReceivers:
    def test_an_untraced_receiver_with_a_known_list_is_reported(self, tmp_path):
        text = (CASES / "untraced.py").read_text()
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

    @pytest.mark.parametrize("name", ["module_paths.py", "star_import.py"])
    def test_a_class_from_another_kind_of_import_is_traced(self, tmp_path, name):
        shop = case(CASES / "shop.py", code="pass", method="pass")
        use = (CASES / name).read_text()
        result = run(tmp_path, {"shop.py": shop, "use.py": use})

        assert result.has("order.items.remove(item)", "use.py")
        # The import also tells the command which child lists an unknown object can have.
        reason = _left(result, "obj.remove_items(item)", "use.py")
        assert reason.startswith(f"{UNTRACED} `obj`")

    def test_a_type_parameter_with_the_name_of_a_class_is_reported(self, tmp_path):
        result = _module(tmp_path, "receivers.py")

        for name in ("generic", "quoted_generic"):
            line = f"{name}.remove_lines(item)"
            assert _left(result, line).startswith(f"{UNTRACED} `{name}`")

    def test_a_type_parameter_with_another_name_hides_no_class(self, tmp_path):
        result = _module(tmp_path, "receivers.py")

        _rewritten(result, "plain.remove_lines(item)", "plain.lines.remove(item)")

    def test_a_rebound_self_is_reported(self, tmp_path):
        code = "self = first\nself.remove_items(second)"

        reason = _left(_shop(tmp_path, method=code), "self.remove_items(second)")

        assert reason.startswith(f"{UNTRACED} `self`")

    def test_an_imported_class_wins_over_its_namesake(self, tmp_path):
        result = run(tmp_path, modules(CASES / "two_orders"))

        assert result.has('order.items.append(OrderItem(sku="A"))', "service.py")
        assert result.exit_code == 0

    def test_a_quoted_name_of_two_classes_is_reported(self, tmp_path):
        result = _module(tmp_path, "quoted.py")

        assert _left(result, "order.remove_items(item)").startswith(UNTRACED)

    def test_a_quoted_name_of_two_classes_in_other_modules_is_reported(self, tmp_path):
        trees = {
            "sales.py": (CASES / "two_orders" / "store.py").read_text(),
            "returns.py": (CASES / "two_orders" / "depot.py").read_text(),
            "use.py": (CASES / "quoted_filter.py").read_text(),
        }
        result = run(tmp_path, trees)

        assert "`order`" in _left(result, "order.remove_items(stale)", "use.py")

    def test_a_quoted_name_outside_the_domain_folder_is_reported(self, tmp_path):
        shop = case(CASES / "shop.py", code="pass", method="pass")
        use = (CASES / "quoted_filter.py").read_text()
        result = run(tmp_path, {"app/shop.py": shop, "use.py": use})

        reason = _left(result, "order.remove_items(stale)", "use.py")

        assert reason.startswith(f"{UNTRACED} `order`")

    def test_a_list_that_only_an_extending_class_has_is_reported(self, tmp_path):
        shop = case(
            CASES / "shop.py", code="made = Base()\nmade.remove_lids(a)", method="pass"
        )
        end = (
            "\n\nclass Base(Aggregate, domain=d, abstract=True):\n    pass\n"
            "\n\nclass Box(Base, domain=d):\n    lids = HasMany('Part')\n"
        )
        result = run(tmp_path, {"shop.py": shop + end})

        assert "only a class that extends it has the child list `lids`" in _left(
            result, "made.remove_lids(a)"
        )

    @pytest.mark.parametrize(
        "receiver",
        ["d.repository_for(Order).find(a)", "obj.lookup(Order).get(a)"],
    )
    def test_another_call_gives_no_class(self, tmp_path, receiver):
        line = f"{receiver}.remove_items(a)"

        assert _left(_shop(tmp_path, line), line).startswith(UNTRACED)

    def test_a_lookup_on_an_object_that_is_no_domain_gives_no_class(self, tmp_path):
        line = "store.repository_for(Order).get(a).remove_items(a)"
        end = "\n\nclass Store:\n    pass\n\n\nstore = Store()\n"
        text = case(CASES / "shop.py", code=line, method="pass") + end

        assert _left(run(tmp_path, {"shop.py": text}), line).startswith(UNTRACED)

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
            ("self.add_notes(event.note)", "self.notes.append(event.note)"),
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
            (
                "self.remove_notes([*event.all])",
                "does not show which children `*` unpacks",
            ),
            (
                "(self.remove_notes([event.a, event.b]))",
                "one `remove` for each child",
            ),
            (
                "a = self.remove_notes([event.a, event.b])",
                "one `remove` for each child",
            ),
            (
                "self.remove_notes([event.a, event.a])",
                "each read can give another child",
            ),
        ],
    )
    def test_other_calls_on_a_reserved_name_are_reported(self, tmp_path, line, reason):
        assert reason in _left(self._replayed(tmp_path, line), line)

    def test_a_reserved_name_on_another_object_is_not_listed(self, tmp_path):
        line = "other.add_notes(event.note)"
        code = f"other = Ticket()\n        {line}"

        _unlisted(self._replayed(tmp_path, code), line)

    def test_a_comment_in_a_call_on_a_reserved_name_is_kept(self, tmp_path):
        code = "self.remove_notes([  # old\n            event.a,\n        ])"
        result = self._replayed(tmp_path, code)

        assert "would drop a comment" in _left(result, "self.remove_notes([  # old")

    def test_a_base_class_can_hold_the_option_and_the_method(self, tmp_path):
        result = _module(tmp_path, "reserved_names.py")

        _rewritten(
            result, "self.add_notes(event.note)", "self.notes.append(event.note)"
        )
        _unlisted(result, "self.add_tags(event.tag)")
        assert (
            "        self.notes.remove(first)\n"
            "        self.notes.remove(event.second)\n"
        ) in result.after["shop.py"]
        assert result.after["shop.py"].count(".remove(") == 2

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

    def test_the_advised_comparison_finds_what_the_old_call_found(self, tmp_path):
        old = "found = order.filter_items(times=a)"
        result = _shop(
            tmp_path, f"{old}\nreturn found, [c for c in order.items if c.times == b]"
        )
        assert result.has(old)
        found = python("naive_comparison.py", tmp_path / "project")
        assert json.loads(found) == [1, 1, False]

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
        checks = target.parent / "checks"
        checks.mkdir()
        shutil.copyfile(
            CASES / "project_checks" / "conftest.py", checks / "conftest.py"
        )
        done = run_tests_in(
            target.parent, [target], into="checks", env={"PYTHONPATH": str(ROOT)}
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert passed_count(done) == before.count("def test_")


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

        _check_compiles(result)

        assert result.rewritten is None
        assert "CHILD_REMOVE_RAISES_IF_ABSENT" not in _codes(result)
        left = [
            form.left
            for form in result.forms
            if form.finding.code == "OLD_CHILD_METHOD"
        ]
        assert left == [True]

    @pytest.mark.parametrize(
        ("old", "new", "kept"),
        [
            ("order = 1\n", "found = [c for c in (key := [1])]\n", False),
            ("return 1\n", "return 2\n", True),
            ("return 1\n", "return (\n", False),
        ],
        ids=["parses-only", "refused-before-too", "does-not-parse"],
    )
    def test_a_rewrite_that_python_refuses_is_dropped(self, tmp_path, old, new, kept):
        path = tmp_path / "shop.py"
        path.write_text(old)
        (result,) = scan(path)
        result.rewritten = new

        _check_compiles(result)

        assert result.rewritten == (new if kept else None)
        assert result.broken is not kept


@pytest.mark.parametrize(
    ("code", "title"),
    [
        ("OLD_CHILD_METHOD", "Call to a removed child list method"),
        ("OLD_VALUE_OBJECT_FROM_ENTITY", "Value object derived from an entity"),
        ("CHILD_LOOKUP_RETURNS_FIRST", "Lookup returns the first of several matches"),
        (
            "CHILD_REMOVE_RAISES_IF_ABSENT",
            "Remove raises for a child not in the list",
        ),
    ],
)
def test_each_code_has_its_title(code, title):
    assert TITLES[code] == title
