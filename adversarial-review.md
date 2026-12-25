# Adversarial review: #2565

- **Revert-test:** FAIL (`test_a_use_that_is_no_call_takes_the_alias` and `test_a_child_named_outside_an_element_adds_no_link` stayed green; the other 160 of 162 tests in `tests/upgrade/test_association_pass.py` went red). Both guard behaviour that `main` already had, and each kills a mutant of the current code: see finding 21. Neither needs a change. The source was restored, and the upgrade tests passed again (998 passed, 5 skipped for PostgreSQL).
- **Invariants:** 9 / 15 named held under attack
- **Decision coverage:** GAPS (`identity_type="integer"` and `"string"` on a target's `Auto`; "the same domain folder" for a quoted name; "no other finding" on an association with `referenced_as`; the same annotation as `Customer`'s own identifier)
- **Exception paths:** 1 / 1 added or changed raise in the case the code implies
- **Verdict:** FINDINGS_REMAIN

Each finding says who ran it. "Reproduced" means this session ran the old form, the command and the new form. "Panel" means one review agent ran it and this session did not repeat it.

## Invariant attacks (certification ledger)

1. **BROKEN.** The rewrite must keep the link column that `main` uses, through `via` when the name differs from `<parent>_id`.
   - Test: `test_the_child_is_named_in_the_annotation` and `test_an_inherited_identifier_names_the_link` in `tests/upgrade/test_association_pass.py`
   - Attack: a parent identifier written as `code = CODE` with a module-level `CODE = String(identifier=True)`, one whose `String` comes from a project module that re-exports it, and one inherited through `from bases import *`. The old link is `order_code`. The new link is `order_id`, and no `via` is written. The control with a direct `String(identifier=True)` kept `order_code`. See findings 1 and 2.
2. **BROKEN.** A `Reference` to another aggregate must keep the name of its stored column.
   - Test: `test_the_field_takes_the_identifier_type_of_the_target` in `tests/upgrade/test_association_pass.py`
   - Attack: `Cust` with `code = K` and a module-level `K`. The stored `buyer_code` became `buyer_id`. See finding 1.
3. **BROKEN.** Each group of related associations and declarations is rewritten together or left together (the docstring of `associations.py`).
   - Test: `test_two_fields_that_read_one_link_are_left` and `test_a_link_that_must_stay_keeps_the_parent_field` in `tests/upgrade/test_association_pass.py`
   - Attack: `items = HasMany('Item')` beside `main = HasOne('Item')` inside `if True:`. The pass rewrote `items` and left `main`, and the domain no longer loads. See finding 5.
4. **BROKEN.** A second run must change no file.
   - Test: `test_a_second_run_changes_no_file` in `tests/upgrade/test_association_pass.py`
   - Attack: one parent with `items = HasMany('Item')` and `specials = HasMany('Special')`, where `Special` extends `Item`. The second run changed `m.py`. See finding 6.
5. **BROKEN.** A site the command cannot rewrite must stay unchanged and be reported by module and line.
   - Test: `test_a_reference_with_no_new_form_is_left` in `tests/upgrade/test_association_pass.py`
   - Attack: `Reference(Cust, referenced_as='cust-ref')` stopped the whole run with a traceback. Two `Reference` fields with one `referenced_as` were both rewritten to one name. See findings 4 and 7.
6. **BROKEN.** A `Reference` that an index names, or whose link an index names, must stay (`docs/reference/cli/upgrade.md`).
   - Test: same test as 5
   - Attack: `Reference` on an abstract base and the index on its subclass. The run exits 0 with 0 forms left, and `domain.init()` raises. See finding 3.
7. **HELD.** An association must never become `list[X] | None`, and `HasMany` and `HasOne` must never become required.
   - Test: `test_the_child_is_named_in_the_annotation` in `tests/upgrade/test_association_pass.py`
   - Attack: `HasOne(Item, required=True)`, all three declaration styles, quoted and bare targets.
8. **HELD.** A string target must import without `TypeError`.
   - Test: same test as 7
   - Attack: `HasOne("Item")` and `HasMany("Item")`, then the rewritten module imported and its domain initialised.
9. **HELD.** A child's `Reference` to its parent and a child field with the link's name must be deleted, with the link kept.
   - Test: `test_a_link_field_is_deleted_and_reported` in `tests/upgrade/test_association_pass.py`
   - Attack: `referenced_as="isbn"` with a matching `via`, a plain annotated link, only-statement bodies, semicolons, CRLF, tabs.
10. **HELD.** The pass must add no `ValueObjectField` alias when no use of the field stays.
    - Test: `test_the_alias_covers_only_the_call_that_stays` in `tests/upgrade/test_association_pass.py`
    - Attack: a mutant that skips uses outside a call, and a module with one rewritten and one left call.
11. **HELD.** A field that names an aggregate must stay.
    - Test: `test_an_association_with_no_new_form_is_left` in `tests/upgrade/test_association_pass.py`
    - Attack: `HasOne(Customer)`, and the kind check turned off as a mutant.
12. **HELD.** The identifier annotation of a `Reference` must follow the target's own `identity_type`, else its domain's identity type.
    - Test: `test_the_field_takes_the_identifier_type_of_the_target` in `tests/upgrade/test_association_pass.py`, for `uuid` and the domain default only
    - Attack: `identity_type='integer'` on a `string` domain gave `int` with `FIELD_HOLDS_INT`, and `'string'` on an `integer` domain gave `str` with no `FIELD_HOLDS_*`. The code is right, and no test covers these two values (finding 10).
13. **HELD.** A required list or dict of value objects must report `FIELD_REFUSES_EMPTY`.
    - Test: `test_a_required_collection_refuses_an_empty_value` in `tests/upgrade/test_association_pass.py`
    - Attack: the emission for `Dict` turned off as a mutant. The test failed.
14. **HELD.** The command must import nothing from the target.
    - Test: `test_a_module_that_raises_on_import_is_rewritten` in `tests/upgrade/test_association_pass.py`
    - Attack: a module that raises at its top level.
15. **HELD.** `--check` must write no file.
    - Test: `test_check_lists_each_form_and_changes_no_file` in `tests/upgrade/test_association_pass.py`
    - Attack: `--check`, then a write run, on five more projects.

## Exception paths

1. **RAISES.** `src/protean/upgrade_rewrite/associations.py:578` catches `SyntaxError`
   - Stated cause: none in a comment. The code implies a quoted annotation that is not a Python expression.
   - Run: `ast.parse` raises `SyntaxError` on `Item |`, an empty text and a text with a null byte, and `IndentationError`, a subclass, on `  Item`. `_quoted_annotation` returned `None` for each. The block holds only the parse.

The diff adds no `contextlib.suppress` and no log call.

## Findings

### High

1. [high] `src/protean/upgrade_rewrite/classes.py:254-258`: `_identifier_of` returns `False` ("declares none") for a value it does not recognise, so `identifier()` returns the implicit `id`. (fix)
   - Reproduced: `code = CODE`, and a `String` imported from `flds.py`, which re-exports it from `protean.fields`. The child column moves from `order_code` to `order_id`. With the re-export, the run prints "0 form(s) left unchanged" and exits 0.
   - Reproduced: the same guess renames a `Reference` column from `buyer_code` to `buyer_id`.
   - Panel: `code = key()`, `functools.partial`, a tuple assignment and a conditional expression do the same. On SQLite, loading the parent raises `no such column`, and with that column added it loads 0 of 1 children with no error.
   - Direction: read the name back to its binding. When a class-body value may be a field and its binding is not settled, return `None`, so the site is left with the message that already exists. A constant or a function that is provably no field still counts as "none".
2. [high] `src/protean/upgrade_rewrite/classes.py:176`: `_known_base` accepts any name the module does not bind, because `BaseNames.short` (`elements.py:28-38`) returns that name as written. A base from a star import then counts as a Protean or builtin class. (fix)
   - Reproduced: `from bases import *` and `class Order(Keyed)`, where `Keyed` declares `code` as the identifier. The link moves from `order_code` to `order_id`, with 0 forms left.
   - It also makes three statements false: the docstrings of `_known_base` and `identifier`, and the `upgrade.md` entry that a parent whose identifier the source does not settle is left.
   - Direction: with a star import in the module, a bare name that is neither a Protean base nor a builtin is unsettled, or follows the star import into the project.
3. [high] `src/protean/upgrade_rewrite/field_form.py:640` `_indexed`: it reads the indexes of the class that holds the `Reference`, and only from that class's own module. (fix)
   - Reproduced: abstract `Base` with `buyer = Reference(Cust)`, and `Order(Base)` with `Index('buyer_code')`. The run exits 0 with 0 forms left. `domain.init()` then raises "a `str` with no `max_length`". With `Index('buyer')` it raises "references unknown field(s) ['buyer']".
   - Panel: `d.register(Order, indexes=[...])` in another module gives the same failure.
   - Direction: read the options of `descendants()` and the calls that `Elements._declarations` finds in other modules.
4. [high] `src/protean/upgrade_rewrite/field_form.py:931`: `_shadowed_builtin` parses the new statement, and a `referenced_as` that is not an identifier makes `ast.parse` raise `SyntaxError`. (fix)
   - Reproduced: `Reference(Cust, referenced_as='cust-ref')` loads in the old form. `protean upgrade` ends with a traceback, rewrites no file in the tree and lists no finding.
   - Direction: refuse the name in `Links.link_field`, with the `isidentifier()` rule that `_link_reason` applies to `via`, and refuse a keyword such as `from`.

### Medium

5. [medium] `src/protean/upgrade_rewrite/associations.py:266-269`: `_collect` skips an association it cannot place in a class body, so `_shared_link_reason` never sees it. (fix)
   - Reproduced: `items = HasMany('Item')` with `main = HasOne('Item')` inside `if True:`. The old domain loads. After the run, `domain.init()` raises "Fields `Order.main` and `Order.items` both link each `Item` through `Item.order_id`".
   - Panel: a dotted quoted target and `main = MAIN` do the same.
6. [medium] `src/protean/upgrade_rewrite/associations.py:532`: `_connected` does not join associations whose children extend one another. (fix)
   - Reproduced: the first run deletes `Item.order`, leaves `specials`, and says "Rename `Item.order`", a line the same run deleted. The second run rewrites `specials`.
7. [medium] `src/protean/upgrade_rewrite/field_form.py:1280` `_name_reason`: it reads the names in the old class body, so it misses a name that another rewritten `Reference` takes. (fix)
   - Reproduced: `a = Reference(Cust, referenced_as='c', required=True)` and `b = Reference(Cust, referenced_as='c')` become `c: str` and `c: str | None = None`. The last one wins, the required rule is lost, and the run exits 0. `upgrade.md` says the opposite: "The class already has the name of the new field" is left.
   - Panel: names the new form refuses (`_c`, `id`, `str`, `model_config`) are also written.
8. [medium] `src/protean/upgrade_rewrite/classes.py:108`: a quoted name follows the module's import, and `main` looks the name up in the domain's registry. (fix, or record the decision)
   - Reproduced in part: with `from other import Thing as Item` and a registered `Item`, `main` links `HasMany('Item')` to `Item`, and the command reads it as `Thing`. Panel: with no second field on that link, the rewritten field holds `Thing`, and the run deletes `Thing.order`.
   - The issue's decision text says a quoted name resolves through its import. When the alias differs from the class name the two rules disagree, so leaving the site is consistent with both.
9. [medium] `docs/reference/cli/upgrade.md` and `REFERENCE_ATTRIBUTE_REMOVED`: neither says that the new plain field joins copies of the entity's fields. (fix: document it)
   - Panel: with `fact_events=True` and `buyer = Reference(Customer, required=True)`, the fact event gains a required `buyer_code`, and building it from the old payload raises. `value_object_from_entity()` changes the same way. Decision 9 prescribes the plain field, so the annotation is right and the report is incomplete.
10. [medium] Decision coverage. Add one test for each. The first and third were run by hand and the code honours them. (fix)
    - `Auto(identity_type="integer")` on a `string` domain and `"string"` on an `integer` domain. A mutant that accepts only `"uuid"` survives (`field_roles.py`, `_generated_type`).
    - The folder rule for a quoted name. A mutant that drops the folder filter in `_in_folder` (`classes.py:149`) survives, because the `folder` fixture has one domain.
    - "One `OLD_FIELD_FUNCTION` finding at each line and no other" for `HasMany` and `HasOne` with `referenced_as`. `test_check_lists_each_form_and_changes_no_file` compares a filtered set with `<=`, so an extra finding passes.
    - The rewritten `Reference` has the annotation that the same run writes for `Customer`'s own identifier.
11. [medium] Rules whose mutants survive, from the panel's run of 58 mutants against two test files. 24 survived. The ones that change the link name or delete a field need a test: (fix)
    - `associations.py:385`, an abstract parent with no subclass (`base_abstract.py` also declares `Book(Base)`)
    - `associations.py:337`, an explicit `via="<parent>_id"` on a parent that another class extends
    - `associations.py:293`, a value object that holds a field with the link's name
    - `associations.py:490`, a new-form link that unpacks `**`
    - `associations.py:258`, a base class that already has the new field's name
    - `classes.py:227`, `:236` and `:245`, two identifiers, an identifier in a plain base, and one inside an `if`
12. [medium] `tests/upgrade/test_association_pass.py:644`: `test_one_child_of_two_parents` checks the exit code, the absence of "Reference" and the import. It asserts neither parent's new field line. (fix)
13. [medium] Advice in finding messages that leads to another failure. All panel, each followed step by step. (fix)
    - `associations.py:188`: "Import the class" on a dotted quoted name gives a circular import when the child imports its parent. The bare quoted name works, and the message does not offer it.
    - `associations.py:598`: "Rename `Base.c`" on a base's `Reference` gives `IncorrectUsageError`. Deleting the line works.
    - `associations.py:251`: "Declare the child on the parent" for an abstract entity base adds a field that nothing needs.
    - `field_form.py:1280`: "this class already has it. Rename the other one" for `c = Reference(C, referenced_as="c")`, where the only `c` is the `Reference` itself.
14. [medium] `src/protean/upgrade_rewrite/field_form.py:1193` `_ValueObjectStatement`: a `default` on `ValueObject` becomes active. (fix: report or document it)
    - Panel: `Order(id="1").a` was `None` with `ValueObject(A, default=lambda: ...)`, and the new field applies the default. The issue maps `default` to `field()`, so the rewrite is right and the change is unreported.

### Low

15. [low] `src/protean/upgrade_rewrite/classes.py:278`: `is_false` returns `True` for `0` and `0.0` (reproduced), and its docstring says `False` or `None`. The field pass treats `identifier=0` as unsettled. Compare by identity. (fix)
16. [low] `src/protean/upgrade_rewrite/associations.py:371`: `via="state_"`, a name every entity has, is rewritten and then raises on load. Panel. (fix)
17. [low] `src/protean/upgrade_rewrite/associations.py:445`: a deleted name that the child's body reads later (`other = order_id`) raises `NameError` after the rewrite, and a quoted `"ClassVar[str]"` constant is deleted as a link. Panel. (fix)
18. [low] `src/protean/upgrade_rewrite/classes.py:239`: an identifier that a later statement redeclares without `identifier=True` still names the link. Panel. (fix)
19. [low] `docs/reference/cli/upgrade.md:468` and `:122`: a child's `order_id = List()` is rewritten and does not stay, and a body of two deleted statements on one line becomes `pass; pass`. Panel. (fix)
20. [low] `tests/upgrade/test_association_pass.py:693`: `assert "import" in ...` always passes, because the case file starts with an import. The `count("HasMany")` line does the check. (fix)
21. [low] The two tests that stay green with the source off (justified: each kills a mutant, run in this session)
    - `test_a_child_named_outside_an_element_adds_no_link` is the only failure when the parent-kind check at `src/protean/upgrade_rewrite/associations.py:295` is removed (1 failed, 161 passed).
    - `test_a_use_that_is_no_call_takes_the_alias` is the only failure when `_field_alias` in `src/protean/upgrade_rewrite/class_form.py` renames only uses followed by `(` (1 failed, 161 passed).

## Not run

- PostgreSQL, and a replay of stored fact events from an event store.
- The full test suite, which this stage does not run.
- The time `Links` takes on a large project. The implementation report names this gap too.
